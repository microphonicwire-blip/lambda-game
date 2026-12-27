//! the laptop on the desk: usb cables, and the "donny" window that opens when you click it

use crate::bench::{Eye, View, hang};
use crate::chip::{DEATHS, Flash, Link, PINS};
use crate::edit::{Hand, Hover, Pick, Placed, Ptr, Stroke, Target, Typing};
use crate::editor::{Editor, Go, Ink, Pos, Term, colours, pos};
use crate::look::Canvas;
use crate::ui;
use crate::gadgets;
use crate::job::{Desk, Job as Project};
use crate::models::Gadget;
use crate::parts::{Fuse, Kind, Kit, USB_PORT};
use crate::play::Bridge;
use crate::serial::{Client, Entry, Job, News};
use crate::shapes::Geo;
use crate::slab::{CENTER, MAT, Pose};
use crate::sound::Sfx;
use crate::Mode;
use bevy::clipboard::Clipboard;
use bevy::prelude::*;
use bevy::tasks::IoTaskPool;
use bevy::text::{FontFeatureTag, FontFeatures, FontSize, LineBreak, LineHeight, TextLayout};
use bevy::ui::{ComputedNode, UiGlobalTransform, UiTransform, Val2};
use bevy::window::FileDragAndDrop;
use std::path::PathBuf;
use std::sync::{Arc, Mutex, mpsc};

/// no wifi to install things with, so the laptop brings these along
const LIBS: [(&str, &str); 1] = [("ssd1306", include_str!("../scripts/lib/ssd1306.py"))];

pub const EXAMPLES: [(&str, &str, &str); 7] = [
    ("blink", "led on pin 4", include_str!("../scripts/blink.py")),
    ("fade", "pwm on pin 4", include_str!("../scripts/fade.py")),
    ("button", "button on 5, led on 4", include_str!("../scripts/button.py")),
    ("voltmeter", "pot on pin 0", include_str!("../scripts/voltmeter.py")),
    ("oled", "sda on 8, scl on 9", include_str!("../scripts/oled.py")),
    ("picture", "upload one, shows on the oled", include_str!("../scripts/picture.py")),
    ("rainbow", "rgb led on 4 5 6", include_str!("../scripts/rainbow.py")),
];

/// everything a chip remembers. the sim thread has the other end of `link`
#[derive(Component, Default)]
pub struct Esp {
    pub flash: Arc<Flash>,
    /// one per pin, then the whole chip
    pub dead: Vec<bool>,
    /// laptop cable its data lines end up at
    pub usb: Option<usize>,
    pub link: Link,
    pub chat: Chat,
    /// why the laptop cant see it
    why: &'static str,
}

/// the laptops side of a connection
#[derive(Default)]
pub struct Chat {
    client: Client,
    term: Term,
    files: Vec<Entry>,
    dir: String,
    on: bool,
    /// file list is out of date
    stale: bool,
    listed: bool,
    /// libraries we already put on it
    sent: Vec<&'static str>,
}

impl Chat {
    /// last lines of the console
    pub fn tail(&self, n: usize) -> String {
        let l = &self.term.lines;
        l[l.len().saturating_sub(n)..].iter().map(|l| format!("> {}\n", l.iter().collect::<String>())).collect()
    }

    /// put libraries on the board that the script wants and it doesnt have
    fn bring_libs(&mut self, code: &str) -> Option<&'static str> {
        let mut last = None;
        for (name, text) in LIBS {
            let file = format!("{name}.py");
            let there = self.dir.is_empty() && self.files.iter().any(|f| f.name == file);
            if code.contains(&format!("import {name}")) && !there && !self.sent.contains(&name) {
                self.sent.push(name);
                self.client.queue(Job::Write(file, text.into()));
                self.client.queue(Job::List(self.dir.clone()));
                last = Some(name);
            }
        }
        last
    }
}

impl Esp {
    /// new link for a fresh sim
    pub fn plug_in(&mut self) -> Link {
        self.link = Link::default();
        self.dead.resize(DEATHS, false);
        self.link.lock().unwrap().dead = self.dead.clone();
        self.link.clone()
    }
}

/// which cable is in this socket
fn plugged(job: &Project, port: u32) -> Option<usize> {
    job.usb.iter().position(|u| *u == Some(port))
}

/// first cable is a to c, the other one c to c
pub fn cable_of(job: &Project, port: u32) -> gadgets::Cable {
    match plugged(job, port) {
        Some(0) => gadgets::Cable::A,
        Some(_) => gadgets::Cable::C,
        None => gadgets::Cable::None,
    }
}

/// tell the sockets and chips whats plugged into them
pub fn ports(desk: Res<Desk>, bridge: Res<Bridge>, mut lap: ResMut<Laptop>, socks: Query<(&Placed, &Gadget)>, mut chips: Query<(&Placed, &mut Esp)>) {
    for (p, g) in socks.iter().filter(|p| p.0.kind == Kind::Usb) {
        let cable = cable_of(&desk.job, p.id);
        let mut l = g.link.lock().unwrap();
        if l.cable != cable {
            l.cable = cable;
        }
    }
    for (p, mut b) in &mut chips {
        let (usb, why) = match bridge.data(p.id) {
            Some(Ok(port)) => (plugged(&desk.job, port), "no cable in its usb port"),
            Some(Err(why)) => (None, why),
            None => (None, ""),
        };
        if b.usb != usb || b.why != why {
            (b.usb, b.why) = (usb, why);
            b.link.lock().unwrap().usb = usb.is_some();
            lap.dirty = true;
        } else if usb.is_some() && !b.link.lock().unwrap().usb {
            b.link.lock().unwrap().usb = true;
        }
    }
}

#[derive(Clone, PartialEq, Default)]
pub struct Doc {
    pub name: Option<String>,
    pub text: String,
}

#[derive(Clone, PartialEq, Debug)]
pub enum Act {
    Close,
    Dock,
    Port(usize),
    Play,
    Run,
    Stop,
    Reset,
    New,
    Save,
    Pick(String),
    Open(String, bool),
    Up,
    Upload,
    Download,
    Delete,
    Folder,
    Examples,
    Example(usize),
    Ok,
    Cancel,
}

#[derive(Clone, PartialEq)]
enum Popup {
    Name { save: bool, text: String },
    Examples,
    /// throw away unsaved work, then do this
    Sure(Act),
    Delete(String),
}

#[derive(PartialEq, Clone, Copy, Default)]
enum Focus {
    #[default]
    Code,
    Console,
}

/// the script in the editor
#[derive(Default)]
struct Page {
    ed: Editor,
    name: Option<String>,
    /// text as last saved
    clean: String,
    /// line that crashed
    oops: Option<usize>,
}

impl Page {
    fn new(d: Doc) -> Self {
        let ed = Editor::new(&d.text);
        Self { clean: ed.text(), ed, name: d.name, oops: None }
    }
}

#[derive(Resource)]
pub struct Laptop {
    pub open: bool,
    /// how far open, 0 to 1
    t: f32,
    pub docked: bool,
    port: usize,
    focus: Focus,
    page: Page,
    popup: Option<Popup>,
    status: String,
    sel: Option<String>,
    /// read this one to the real pc instead of the editor
    fetching: Option<String>,
    hot: Option<Act>,
    clicks: (f32, Pos),
    dragging: bool,
    blink: f32,
    dirty: bool,
    tx: mpsc::Sender<(String, Vec<u8>)>,
    rx: Mutex<mpsc::Receiver<(String, Vec<u8>)>>,
}

impl Default for Laptop {
    fn default() -> Self {
        let (tx, rx) = mpsc::channel();
        Self {
            open: false,
            t: 0.0,
            docked: false,
            port: 0,
            focus: default(),
            page: Page::new(Doc { name: None, text: EXAMPLES[0].2.into() }),
            popup: None,
            status: String::new(),
            sel: None,
            fetching: None,
            hot: None,
            clicks: (0.0, default()),
            dragging: false,
            blink: 0.0,
            dirty: true,
            tx,
            rx: Mutex::new(rx),
        }
    }
}

impl Laptop {
    /// covering most of the screen
    pub fn big(&self) -> bool {
        self.t > 0.0 && !self.docked
    }

    pub fn doc(&self) -> Doc {
        Doc { name: self.page.name.clone(), text: self.page.ed.text() }
    }

    pub fn put(&mut self, d: Doc) {
        self.page = Page::new(d);
        self.dirty = true;
    }

    fn unsaved(&self) -> bool {
        self.page.ed.text() != self.page.clean
    }

    fn say(&mut self, s: impl Into<String>) {
        self.status = s.into();
        self.dirty = true;
    }
}

// ---- things on the desk

const AT: Vec3 = vec3(-49.0, 0.0, -62.0);
const SCALE: f32 = 0.76;
/// for scripts
pub const MIDDLE: Vec3 = vec3(AT.x, 5.0, AT.z + 6.0);

pub fn example(name: &str) -> Doc {
    let e = EXAMPLES.iter().find(|e| e.0 == name).expect("example");
    Doc { name: None, text: e.2.into() }
}
const SIZE: Vec2 = vec2(82.0, 52.0);
const LID: f32 = 50.0;
const LID_TILT: f32 = -0.42;

#[derive(Component)]
pub struct Cable {
    pub idx: usize,
    pub goal: (Vec3, Vec3),
    skin: Entity,
    drawn: (Vec3, Vec3),
}

/// the cable being dragged and where the mouse went down
#[derive(Resource, Default)]
pub struct UsbDrag(Option<(usize, Option<Vec2>)>);

fn cable_rest(i: usize) -> (Vec3, Vec3) {
    (vec3(-84.0, MAT + 2.8, -28.0 + i as f32 * 15.0), vec3(-1.0, 0.0, 0.12).normalize())
}

/// where the cables come out of the laptop
fn outlet(i: usize) -> Vec3 {
    AT + vec3(SIZE.x * 0.5, 2.6, i as f32 * 14.0) * SCALE
}

/// plugs point along their local -Y, flat side up
fn plug_turn(aim: Vec3) -> Quat {
    let y = -aim;
    let x = aim.cross(Vec3::Y).normalize_or(Vec3::X);
    Quat::from_mat3(&Mat3::from_cols(x, y, x.cross(y)))
}

pub fn setup(mut c: Commands, mut kit: Kit, mut fonts: ResMut<Assets<Font>>) {
    let (alu, black, steel) = (kit.look.alu.clone(), kit.look.black.clone(), kit.look.steel.clone());
    let root = c
        .spawn((
            Transform::from_translation(AT).with_scale(Vec3::splat(SCALE)),
            Visibility::default(),
            Target::Laptop,
            Pick { c: vec3(0.0, 14.0, -6.0), h: vec3(SIZE.x * 0.5, 14.0, SIZE.y * 0.5 + 6.0) },
        ))
        .id();
    c.spawn((kit.solid(Geo::rbox(vec3(SIZE.x, 4.0, SIZE.y), 1.6).at(0.0, 2.4, 0.0), &alu), ChildOf(root)));
    c.spawn((kit.shade(SIZE * 0.5, 2.0, 9.0, 0.6), Transform::from_xyz(0.0, 0.07, 0.0), ChildOf(root)));
    let mut keys = Geo::default();
    for r in 0..5 {
        let n = 13;
        for k in 0..n {
            // space bar
            if r == 4 && (4..9).contains(&k) {
                continue;
            }
            keys.add(Geo::rbox(vec3(4.6, 0.7, 4.0), 0.3).at((k as f32 - 6.0) * 5.5, 4.6, -18.0 + r as f32 * 5.0));
        }
    }
    keys.add(Geo::rbox(vec3(26.6, 0.7, 4.0), 0.3).at(0.0, 4.6, 2.0));
    c.spawn((kit.solid(keys, &black), ChildOf(root)));
    let pad = kit.paint([150, 153, 158]);
    c.spawn((kit.solid(Geo::rbox(vec3(26.0, 0.3, 14.0), 0.14).at(0.0, 4.4, 14.5), &pad), ChildOf(root)));

    let hinge = c
        .spawn((
            Transform::from_xyz(0.0, 4.2, -SIZE.y * 0.5 + 1.0).with_rotation(Quat::from_rotation_x(LID_TILT)),
            Visibility::default(),
            ChildOf(root),
        ))
        .id();
    c.spawn((kit.solid(Geo::rbox(vec3(SIZE.x, LID, 2.4), 1.1).at(0.0, LID * 0.5, 0.0), &alu), ChildOf(hinge)));
    c.spawn((kit.solid(Geo::rbox(vec3(SIZE.x - 3.0, LID - 3.0, 0.4), 0.15).at(0.0, LID * 0.5, 1.15), &black), ChildOf(hinge)));
    c.spawn((kit.solid(Geo::lathe(&[(1.6, -30.0), (1.6, 30.0)], 16).xf(Transform::from_rotation(Quat::from_rotation_z(std::f32::consts::FRAC_PI_2))), &black), ChildOf(hinge)));
    // a little picture of the editor
    let (w, h) = (SIZE.x - 6.0, LID - 7.0);
    let mut s = Canvas::new(w, h, 12.0);
    s.rect(0.0, 0.0, w, h, [14, 14, 14]);
    s.rect(0.0, 0.0, w, 5.0, [34, 34, 34]);
    s.text("donny for esp32", 14.0, 2.5, 1.4, [230, 230, 228], false);
    s.rect(0.0, 5.0, 15.0, h, [20, 20, 20]);
    s.rect(15.0, h - 11.0, w, 11.0, [6, 6, 6]);
    let mut seed = 7u32;
    let mut next = |n: u32| {
        seed = seed.wrapping_mul(1103515245).wrapping_add(12345);
        (seed >> 16) % n
    };
    for row in 0..11 {
        let mut x = 19.0 + [0.0, 0.0, 3.0, 3.0, 6.0][next(5) as usize];
        for _ in 0..1 + next(4) {
            let len = 3.0 + next(9) as f32;
            let c = [[240; 3], [120; 3], [180; 3], [205; 3], [90; 3]][next(5) as usize];
            s.rect(x, 7.5 + row as f32 * 2.2, len, 1.0, c);
            x += len + 1.2;
        }
    }
    for row in 0..5 {
        s.rect(1.5, 8.0 + row as f32 * 2.6, 6.0 + next(6) as f32, 1.1, [140; 3]);
    }
    for row in 0..3 {
        s.rect(17.0, h - 9.0 + row as f32 * 2.4, 8.0 + next(20) as f32, 1.0, [170; 3]);
    }
    let img = kit.images.add(s.image());
    let screen = kit.mats.add(StandardMaterial {
        base_color: Color::BLACK,
        emissive: LinearRgba::WHITE * 90.0,
        emissive_texture: Some(img),
        reflectance: 0.45,
        perceptual_roughness: 0.08,
        ..default()
    });
    let plane = Plane3d::new(Vec3::Z, vec2(w, h) * 0.5).mesh().build();
    c.spawn((Mesh3d(kit.meshes.add(plane)), MeshMaterial3d(screen), Transform::from_xyz(0.0, LID * 0.5, 1.4), ChildOf(hinge)));

    for idx in 0..2 {
        let skin_mat = kit.paint(if idx == 0 { [30, 30, 33] } else { [214, 214, 210] });
        let end = c
            .spawn((
                Transform::from_translation(cable_rest(idx).0),
                Visibility::default(),
                Target::Usb(idx),
                Pick { c: vec3(0.0, 12.0, 0.0), h: vec3(6.5, 13.0, 4.0) },
            ))
            .id();
        // flat metal tip and a moulded grip
        c.spawn((kit.solid(Geo::rbox(vec3(8.2, 6.8, 2.4), 1.1).at(0.0, 3.4, 0.0), &steel), ChildOf(end)));
        c.spawn((kit.solid(Geo::rbox(vec3(11.0, 15.0, 5.4), 2.0).at(0.0, 13.8, 0.0), &skin_mat), ChildOf(end)));
        let mut neck = Geo::lathe(&[(1.9, 20.0), (1.7, 25.0), (0.0, 25.0)], 16);
        for i in 0..3 {
            neck.add(Geo::lathe(&[(1.8, -0.4), (2.2, -0.2), (2.2, 0.2), (1.8, 0.4)], 16).at(0.0, 21.6 + i as f32 * 1.2, 0.0));
        }
        c.spawn((kit.solid(neck, &skin_mat), ChildOf(end)));
        let mut n = Canvas::new(4.0, 4.0, 20.0);
        n.text(["A", "C"][idx], 2.0, 2.0, 2.2, if idx == 0 { [200, 200, 200] } else { [60, 60, 64] }, false);
        c.spawn((
            kit.print(n),
            Transform::from_xyz(0.0, 13.8, 2.75).with_rotation(Quat::from_rotation_x(std::f32::consts::FRAC_PI_2)),
            ChildOf(end),
        ));
        let skin = c.spawn(kit.solid(Geo::default(), &skin_mat)).id();
        c.spawn((
            kit.solid(Geo::rbox(vec3(9.0, 3.0, 7.0), 1.0), &skin_mat),
            Transform::from_translation(outlet(idx) + vec3(4.0, 0.0, 0.0)),
        ));
        c.entity(end).insert(Cable { idx, goal: cable_rest(idx), skin, drawn: default() });
    }

    let face = Image::from_buffer(
        include_bytes!("../assets/donny.png"),
        bevy::image::ImageType::Extension("png"),
        default(),
        true,
        bevy::image::ImageSampler::linear(),
        bevy::asset::RenderAssetUsages::RENDER_WORLD,
    )
    .expect("logo");
    c.insert_resource(Skin {
        text: fonts.add(Font::from_bytes(ui::FACE.to_vec())),
        mono: fonts.add(Font::from_bytes(include_bytes!("../assets/fonts/JetBrainsMono-Regular.ttf").to_vec())),
        face: kit.images.add(face),
    });
}

/// where a plug goes, and which way
fn socket(at: &GlobalTransform, deep: f32) -> (Vec3, Vec3) {
    let aim = at.rotation() * Vec3::Z;
    (at.transform_point(USB_PORT) + aim * deep, aim)
}

/// drag a cable to a socket, works while the sim runs too
pub fn drag_usb(
    mut ptr: ResMut<Ptr>,
    hover: Res<Hover>,
    hand: Res<Hand>,
    pose: Res<Pose>,
    mut drag: ResMut<UsbDrag>,
    mut desk: ResMut<Desk>,
    parts: Query<(&Placed, &GlobalTransform)>,
    mut cables: Query<&mut Cable>,
    mut sfx: MessageWriter<Sfx>,
) {
    if ptr.pressed
        && hand.empty()
        && drag.0.is_none()
        && let Some(Target::Usb(i)) = hover.target()
    {
        if desk.flipped {
            desk.flipped = false;
        }
        if desk.job.usb[i].is_some() {
            desk.change().usb[i] = None;
        }
        drag.0 = Some((i, Some(ptr.pos)));
        ptr.pressed = false;
        sfx.write(Sfx::Pick);
        return;
    }
    let Some((i, down)) = &mut drag.0 else { return };
    let i = *i;
    let y = pose.surface() + 3.0;
    let at = ptr.on_plane(y);
    let near = at.and_then(|at| {
        let free = parts.iter().filter(|p| p.0.kind == Kind::Usb && plugged(&desk.job, p.0.id).is_none());
        let far = |t: &GlobalTransform| {
            let p = t.transform_point(USB_PORT);
            vec2(p.x, p.z).distance(at)
        };
        free.filter(|p| far(p.1) < 14.0).min_by(|a, b| far(a.1).total_cmp(&far(b.1)))
    });
    let dragged = down.is_some_and(|p| p.distance(ptr.pos) > 14.0);
    let use_it = (ptr.pressed && down.is_none()) || (ptr.released && dragged);
    if ptr.released {
        *down = None;
    }
    let goal = match (&near, at) {
        (Some(p), _) => Some(socket(p.1, -7.0)),
        (None, Some(at)) => Some((vec3(at.x, y + 3.0, at.y), Vec3::Z)),
        _ => None,
    };
    if let (Some(goal), Some(mut cable)) = (goal, cables.iter_mut().find(|k| k.idx == i)) {
        cable.goal = goal;
    }
    if ptr.cancel {
        drag.0 = None;
        sfx.write(Sfx::Back);
    } else if use_it {
        if let Some((p, _)) = near {
            desk.change().usb[i] = Some(p.id);
            sfx.write(Sfx::Plug);
        } else {
            sfx.write(Sfx::Back);
        }
        drag.0 = None;
    }
    // nobody else gets this click
    (ptr.pressed, ptr.cancel) = (false, false);
}

pub fn cables(
    time: Res<Time>,
    drag: Res<UsbDrag>,
    desk: Res<Desk>,
    pose: Res<Pose>,
    parts: Query<(&Placed, &GlobalTransform)>,
    mut c: Commands,
    mut meshes: ResMut<Assets<Mesh>>,
    mut q: Query<(&mut Cable, &mut Transform)>,
) {
    let k = 1.0 - (-time.delta_secs() * 20.0).exp();
    for (mut l, mut t) in &mut q {
        if drag.0.is_none_or(|d| d.0 != l.idx) {
            let at = desk.job.usb[l.idx].and_then(|id| parts.iter().find(|p| p.0.id == id));
            l.goal = at.map_or_else(|| cable_rest(l.idx), |p| socket(p.1, 5.6));
        }
        let (goal, aim) = l.goal;
        let turn = plug_turn(aim);
        let at = if t.translation.distance(goal) < 0.02 { goal } else { t.translation.lerp(goal, k) };
        let rot = if t.rotation.angle_between(turn) < 0.003 { turn } else { t.rotation.slerp(turn, k) };
        let dir = rot * Vec3::NEG_Y;
        if l.drawn == (at, dir) {
            continue;
        }
        l.drawn = (at, dir);
        (t.translation, t.rotation) = (at, rot);
        const R: f32 = 1.5;
        let half = desk.job.board.as_ref().map_or(Vec2::splat(-1.0), crate::job::half);
        let top = pose.surface();
        // over the board and the front edge of the laptop
        let floor = |p: Vec2| {
            let lap = (p - vec2(AT.x, AT.z)).abs().cmplt(SIZE * SCALE * 0.5 + 1.0).all();
            if (p - CENTER).abs().cmplt(half + 1.0).all() { top } else if lap { 4.4 * SCALE } else { MAT }
        };
        let path = hang(outlet(l.idx) + vec3(8.0, 0.0, 0.0), vec3(0.3, 0.0, 1.0).normalize(), at, dir, 24.5, R, floor);
        c.entity(l.skin).insert(Mesh3d(meshes.add(Geo::tube(&crate::shapes::fillet(&path, 1.0), R, 12).skin())));
    }
}

// ---- talking to boards

/// bytes and news from every chip
pub fn sync(mode: Res<Mode>, mut lap: ResMut<Laptop>, mut boards: Query<(&mut Esp, &mut Fuse, &GlobalTransform), With<Placed>>, mut kit: Kit, mut c: Commands, mut sfx: MessageWriter<Sfx>) {
    let lap = &mut *lap;
    for (mut b, mut body, at) in &mut boards {
        let b = &mut *b;
        let (input, ready, powered) = {
            let mut l = b.link.lock().unwrap();
            if let Some(f) = l.flash.take() {
                b.flash = Arc::new(f);
            }
            if !l.dead.is_empty() && l.dead != b.dead {
                b.dead = l.dead.clone();
                sfx.write(Sfx::Pop);
                crate::edit::puff(&mut c, &mut kit, at.transform_point(vec3(0.0, 4.0, 0.0)));
                body.burnt |= b.dead.last() == Some(&true);
            }
            (std::mem::take(&mut l.from_chip), l.to_chip.is_empty(), l.powered && *mode == Mode::Play)
        };

        let mine = b.usb == Some(lap.port);
        let chat = &mut b.chat;
        let on = powered && b.usb.is_some();
        if on != chat.on {
            chat.on = on;
            chat.client.lost();
            chat.stale = true;
            chat.listed = false;
            chat.files.clear();
            chat.sent.clear();
            if !on {
                chat.term.push("\r\n");
            }
            lap.dirty = true;
        }
        if !on {
            continue;
        }
        let was = (chat.client.running(), chat.client.progress().map(|p| (p.1 * 100.0) as u32));
        let (out, news) = chat.client.tick(&input, ready);
        if !out.is_empty() {
            b.link.lock().unwrap().to_chip.extend(out);
        }
        if chat.stale && chat.client.idle() {
            chat.stale = false;
            chat.client.queue(Job::List(chat.dir.clone()));
        }
        if was != (chat.client.running(), chat.client.progress().map(|p| (p.1 * 100.0) as u32)) {
            lap.dirty = true;
        }
        for n in news {
            lap.dirty |= mine;
            match n {
                News::Text(t) => {
                    // remember which line blew up
                    if mine && let Some(i) = t.rfind("File \"<stdin>\", line ") {
                        lap.page.oops = t[i + 21..].split([',', '\r', '\n']).next().and_then(|n| n.trim().parse().ok());
                    }
                    if t.contains("KeyboardInterrupt") {
                        lap.page.oops = None;
                    }
                    chat.term.push(&t);
                }
                News::Files(d, f) => {
                    if d == chat.dir {
                        chat.files = f;
                        chat.listed = true;
                    }
                }
                News::Opened(name, data) => {
                    if lap.fetching.take_if(|f| *f == name).is_some() {
                        lap.say(format!("got {name}, pick where to put it"));
                        save_to_pc(short(&name).to_string(), data);
                    } else if data.contains(&0) || std::str::from_utf8(&data).is_err() {
                        lap.say(format!("{name} isnt text"));
                    } else {
                        lap.put(Doc { text: String::from_utf8_lossy(&data).into_owned(), name: Some(name) });
                        lap.status.clear();
                    }
                }
                News::Saved(name) => {
                    lap.say(format!("saved {name}"));
                    chat.stale = true;
                }
                News::Removed(name) => {
                    lap.say(format!("deleted {name}"));
                    chat.stale = true;
                }
                News::Failed(e) => {
                    lap.fetching = None;
                    lap.say(e);
                    chat.stale = true;
                }
                News::Finished => chat.stale = true,
            }
        }
    }
}

/// what somebody should check when it doesnt show up
fn trouble(b: &Esp) -> String {
    let l = b.link.lock().unwrap();
    let (v, en) = (l.v33, l.en);
    if b.dead.last() == Some(&true) {
        "the chip is burnt. anything over 4 V on 3V3 does that".into()
    } else if b.usb.is_none() {
        format!("theres a chip on the board, but {}", b.why)
    } else if v < 2.95 {
        format!("the chip only gets {v:.2} V on 3V3, it needs 3 to 3.6. usb is 5 V, so put a regulator in between")
    } else {
        format!("EN of the chip is at {en:.2} V, so its switched off. pull it up to 3V3 with 10k")
    }
}

fn short(path: &str) -> &str {
    path.rsplit('/').next().unwrap_or(path)
}

fn inside(dir: &str, name: &str) -> String {
    if dir.is_empty() { name.to_string() } else { format!("{dir}/{name}") }
}

fn save_to_pc(name: String, data: Vec<u8>) {
    let pick = rfd::AsyncFileDialog::new().set_file_name(name).save_file();
    IoTaskPool::get()
        .spawn(async move {
            if let Some(f) = pick.await
                && let Err(e) = f.write(&data).await
            {
                error!("couldnt write that: {e}");
            }
        })
        .detach();
}

/// real file picker, whatever gets picked shows up in `rx`
fn pick_files(tx: mpsc::Sender<(String, Vec<u8>)>, title: &str) {
    let pick = rfd::AsyncFileDialog::new().set_title(title).pick_files();
    IoTaskPool::get()
        .spawn(async move {
            for f in pick.await.unwrap_or_default() {
                let data = f.read().await;
                let _ = tx.send((f.file_name(), data));
            }
        })
        .detach();
}

// ---- the window

#[derive(Resource)]
pub struct Skin {
    text: Handle<Font>,
    mono: Handle<Font>,
    face: Handle<Image>,
}

#[derive(Component)]
pub struct Window3;
#[derive(Component)]
pub struct Button3(pub Act);

const CHAR: Vec2 = vec2(8.4, 19.0);
const HEAD: f32 = 46.0;
const BAR: f32 = 40.0;
const SIDE: f32 = 226.0;
const FOOT: f32 = 26.0;
const GUTTER: f32 = 46.0;

/// where things are, in window pixels
#[derive(Clone, Copy)]
struct Plan {
    win: Rect,
    /// width of the file list
    side: f32,
    code: Rect,
    console: Rect,
}

impl Plan {
    fn new(w: f32, h: f32, docked: bool) -> Self {
        let win = if docked {
            Rect::new(w - (w * 0.5).min(860.0) - 8.0, ui::TOP + 8.0, w - 8.0, h - ui::FOOT - 8.0)
        } else {
            Rect::from_center_size(vec2(w * 0.5, h * 0.5), vec2((w * 0.92).min(1240.0), (h * 0.9).min(800.0)))
        };
        let side = if win.width() < 760.0 { 172.0 } else { SIDE };
        let (x, y) = (win.min.x + side, win.min.y + HEAD + BAR);
        let bottom = win.max.y - FOOT;
        let split = bottom - ((bottom - y) * 0.32).round();
        Self { win, side, code: Rect::new(x + GUTTER, y + 6.0, win.max.x, split), console: Rect::new(x + 12.0, split + 8.0, win.max.x - 6.0, bottom) }
    }

    fn rows(r: Rect) -> usize {
        ((r.height() / CHAR.y) as usize).max(1)
    }

    fn cols(r: Rect) -> usize {
        ((r.width() - 10.0) / CHAR.x).max(8.0) as usize
    }
}

pub fn run(
    time: Res<Time>,
    window: Single<&Window>,
    (mut ptr, mut keys): (ResMut<Ptr>, ResMut<ButtonInput<KeyCode>>),
    (hover, hand, desk, saw): (Res<Hover>, Res<Hand>, Res<Desk>, Res<crate::saw::Saw>),
    mut lap: ResMut<Laptop>,
    mut mode: ResMut<Mode>,
    mut typing: ResMut<Typing>,
    mut eye: ResMut<Eye>,
    mut boards: Query<&mut Esp, With<Placed>>,
    buttons: Query<(&Button3, &ComputedNode, &UiGlobalTransform)>,
    mut drops: MessageReader<FileDragAndDrop>,
    mut clip: ResMut<Clipboard>,
    mut sfx: MessageWriter<Sfx>,
) {
    let strokes = std::mem::take(&mut typing.strokes);
    let dropped: Vec<PathBuf> = drops
        .read()
        .filter_map(|d| match d {
            FileDragAndDrop::DroppedFile { path_buf, .. } => Some(path_buf.clone()),
            _ => None,
        })
        .collect();
    let l = &mut *lap;
    let dt = time.delta_secs();
    let was_open = l.open;
    if !l.open {
        if l.t > 0.0 {
            l.t = (l.t - dt / 0.16).max(0.0);
            l.dirty = true;
        }
        if ptr.pressed && hover.target() == Some(Target::Laptop) && hand.empty() && !saw.busy() {
            ptr.pressed = false;
            l.open = true;
            l.dirty = true;
            sfx.write(Sfx::Mode);
            // whatever has a cable is the interesting one
            let plugged: Vec<usize> = (0..2).filter(|i| desk.job.usb[*i].is_some()).collect();
            if let Some(p) = plugged.first()
                && !plugged.contains(&l.port)
            {
                l.port = *p;
            }
            if !plugged.is_empty() {
                mode.set_if_neq(Mode::Play);
            }
        }
    }
    if !l.open || !was_open {
        return;
    }
    typing.inbox.clear();
    if l.t < 1.0 {
        l.t = (l.t + dt / 0.2).min(1.0);
        l.dirty = true;
    }
    let before = l.blink;
    l.blink += dt;
    l.dirty |= (before * 2.0) as u32 != (l.blink * 2.0) as u32;
    l.clicks.0 -= dt;

    let mut board = boards.iter_mut().find(|b| b.usb == Some(l.port));
    let plan = Plan::new(window.width(), window.height(), l.docked);

    // buttons
    let scale = window.scale_factor();
    let hot = buttons.iter().find(|(_, n, t)| n.contains_point(**t, ptr.pos * scale)).map(|b| b.0.0.clone());
    if hot != l.hot {
        l.hot = hot.clone();
        l.dirty = true;
    }
    let mut acts: Vec<Act> = vec![];
    let code_at = |l: &Laptop| {
        let p = (ptr.pos - plan.code.min) / CHAR;
        pos(l.page.ed.top + p.y.max(0.0) as usize, l.page.ed.left + (p.x + 0.5).max(0.0) as usize)
    };
    if ptr.pressed {
        l.blink = 0.0;
        l.dirty = true;
        if let Some(a) = hot {
            acts.push(a);
        } else if l.popup.is_some() {
        } else if !plan.win.contains(ptr.pos) {
            if !l.docked {
                acts.push(Act::Close);
            }
        } else if plan.console.contains(ptr.pos) {
            l.focus = Focus::Console;
        } else if ptr.pos.x > plan.code.min.x - GUTTER && (plan.code.min.y..plan.code.max.y).contains(&ptr.pos.y) {
            l.focus = Focus::Code;
            let at = code_at(l);
            if l.clicks.0 > 0.0 && l.clicks.1 == at {
                l.page.ed.click(at, false);
                l.page.ed.pick_word();
            } else {
                l.page.ed.click(at, ptr.shift);
                l.dragging = true;
            }
            l.clicks = (0.35, at);
        }
    } else if ptr.down && l.dragging {
        let at = code_at(l);
        if ptr.delta != Vec2::ZERO {
            l.page.ed.click(at, true);
            l.dirty = true;
        }
    }
    if !ptr.down {
        l.dragging = false;
    }
    if ptr.wheel != 0.0 && l.popup.is_none() {
        l.dirty = true;
        if plan.console.contains(ptr.pos) {
            if let Some(b) = &mut board {
                let t = &mut b.chat.term;
                t.up = (t.up as f32 + (ptr.wheel * 3.0).round()).clamp(0.0, t.lines.len().saturating_sub(3) as f32) as usize;
            }
        } else if ptr.pos.x > plan.code.min.x - GUTTER {
            l.page.ed.scroll(-(ptr.wheel * 3.0).round());
        }
    }

    // keyboard
    for s in strokes {
        l.dirty = true;
        l.blink = 0.0;
        keyboard(l, s, &plan, board.as_deref_mut(), &mut clip, &mut acts);
    }

    // files dragged onto the window, or picked with the button
    let mut files: Vec<(String, Vec<u8>)> = l.rx.lock().unwrap().try_iter().collect();
    for p in dropped {
        match std::fs::read(&p) {
            Ok(d) => files.push((p.file_name().unwrap_or_default().to_string_lossy().into_owned(), d)),
            Err(e) => l.say(format!("couldnt read that: {e}")),
        }
    }
    for (name, data) in files {
        match &mut board {
            Some(b) if b.chat.on => {
                if data.len() > 2_000_000 {
                    l.say(format!("{name} is {}, the board only has 2 MB for files", size(data.len())));
                    continue;
                }
                if b.chat.client.running() {
                    b.chat.client.stop();
                }
                let to = inside(&b.chat.dir, &name);
                l.say(format!("uploading {to}"));
                b.chat.client.queue(Job::Write(to, data));
            }
            _ => l.say("plug in a board first"),
        }
    }

    for a in acts {
        l.dirty = true;
        sfx.write(Sfx::Detent);
        act(l, a, board.as_deref_mut(), &mut mode, &mut eye);
    }
    if !l.open {
        sfx.write(Sfx::Back);
    }
    // nothing behind the window gets any of this, unless its docked and you point next to it
    keys.clear();
    if !l.docked || plan.win.contains(ptr.pos) {
        (ptr.pressed, ptr.released, ptr.cancel, ptr.wheel, ptr.zoom, ptr.tray_scroll, ptr.pan, ptr.ray) = (false, false, false, 0.0, 0.0, 0.0, Vec2::ZERO, None);
    }
}

fn act(l: &mut Laptop, a: Act, board: Option<&mut Esp>, mode: &mut ResMut<Mode>, eye: &mut Eye) {
    // things that dont need a board
    match &a {
        Act::Close => {
            l.open = false;
            if l.docked {
                eye.reset();
            }
            return;
        }
        Act::Dock => {
            l.docked = !l.docked;
            // slide the board into the free half
            if l.docked {
                eye.goal = View { focus: vec2(66.0, 14.0), dist: 330.0, ..eye.goal };
            } else {
                eye.reset();
            }
            return;
        }
        Act::Port(p) => {
            l.port = *p;
            l.sel = None;
            return l.status.clear();
        }
        Act::Play => {
            mode.set_if_neq(Mode::Play);
            return;
        }
        Act::New | Act::Example(_) | Act::Open(_, false) if l.unsaved() && !matches!(l.popup, Some(Popup::Sure(_))) => {
            return l.popup = Some(Popup::Sure(a));
        }
        Act::New => {
            l.popup = None;
            return l.put(Doc::default());
        }
        Act::Examples => return l.popup = Some(Popup::Examples),
        Act::Example(i) => {
            l.popup = None;
            l.put(Doc { name: None, text: EXAMPLES[*i].2.into() });
            if let Some(b) = board.filter(|b| b.chat.on && b.chat.client.idle()) && let Some(lib) = b.chat.bring_libs(EXAMPLES[*i].2) {
                l.say(format!("putting {lib}.py on the board too"));
            }
            return;
        }
        Act::Cancel => return l.popup = None,
        Act::Pick(n) => return l.sel = Some(n.clone()),
        Act::Save if l.page.name.is_none() => return l.popup = Some(Popup::Name { save: true, text: "main.py".into() }),
        Act::Folder => return l.popup = Some(Popup::Name { save: false, text: String::new() }),
        Act::Delete => return l.popup = l.sel.clone().map(Popup::Delete),
        Act::Ok => {
            let next = match l.popup.clone() {
                Some(Popup::Name { save: true, text }) if !text.trim().is_empty() => {
                    l.page.name = Some(text.trim().trim_start_matches('/').to_string());
                    Some(Act::Save)
                }
                Some(Popup::Sure(a)) => {
                    // stays up so `act` knows it was asked
                    act(l, a, board, mode, eye);
                    return l.popup = None;
                }
                _ => None,
            };
            if let Some(n) = next {
                l.popup = None;
                return act(l, n, board, mode, eye);
            }
        }
        _ => {}
    }
    let Some(b) = board.filter(|b| b.chat.on) else {
        l.popup = None;
        return l.say("nothing to talk to. the panel on the left says why");
    };
    let chat = &mut b.chat;
    if a == Act::Stop {
        return chat.client.stop();
    }
    if a == Act::Reset {
        chat.client.lost();
        chat.stale = true;
        chat.term.push("\r\n");
        b.link.lock().unwrap().reset = true;
        return;
    }
    // everything else needs the prompt, so whatever is running has to stop
    if chat.client.running() {
        chat.client.stop();
    }
    match a {
        Act::Run => {
            l.page.oops = None;
            l.focus = Focus::Console;
            l.status.clear();
            chat.term.up = 0;
            chat.term.push("%Run\r\n");
            let code = l.page.ed.text();
            if let Some(lib) = chat.bring_libs(&code) {
                l.say(format!("putting {lib}.py on the board first"));
            }
            chat.client.queue(Job::Run(code));
        }
        Act::Save => {
            let name = l.page.name.clone().unwrap();
            l.page.clean = l.page.ed.text();
            l.say(format!("saving {name}"));
            chat.client.queue(Job::Write(name, l.page.clean.clone().into_bytes()));
        }
        Act::Open(name, true) => {
            chat.dir = inside(&chat.dir, &name);
            chat.stale = true;
            l.sel = None;
        }
        Act::Open(name, false) => {
            l.popup = None;
            chat.client.queue(Job::Read(inside(&chat.dir, &name)));
        }
        Act::Up => {
            chat.dir = chat.dir.rsplit_once('/').map(|d| d.0.to_string()).unwrap_or_default();
            chat.stale = true;
            l.sel = None;
        }
        Act::Upload => pick_files(l.tx.clone(), "put a file on the esp32"),
        Act::Download => {
            if let Some(s) = &l.sel {
                let p = inside(&chat.dir, s);
                l.fetching = Some(p.clone());
                chat.client.queue(Job::Read(p));
            }
        }
        Act::Ok => {
            match l.popup.take() {
                Some(Popup::Name { save: false, text }) if !text.trim().is_empty() => {
                    chat.client.queue(Job::Mkdir(inside(&chat.dir, text.trim())))
                }
                Some(Popup::Delete(name)) => {
                    l.sel = None;
                    chat.client.queue(Job::Remove(inside(&chat.dir, &name)));
                }
                _ => {}
            };
        }
        _ => {}
    }
}

fn keyboard(l: &mut Laptop, s: Stroke, plan: &Plan, board: Option<&mut Esp>, clip: &mut Clipboard, acts: &mut Vec<Act>) {
    use KeyCode as K;
    let paste = |clip: &mut Clipboard| clip.fetch_text().poll_result().and_then(|r| r.ok()).unwrap_or_default();
    if let Some(p) = &mut l.popup {
        match (s.code, p) {
            (K::Escape, _) => acts.push(Act::Cancel),
            (K::Enter | K::NumpadEnter, Popup::Examples) => {}
            (K::Enter | K::NumpadEnter, _) => acts.push(Act::Ok),
            (K::Backspace, Popup::Name { text, .. }) => drop(text.pop()),
            (_, Popup::Name { text, .. }) if !s.ctrl => {
                text.extend(s.text.chars().filter(|c| !c.is_control() && !"\\:*?\"<>|".contains(*c)));
            }
            _ => {}
        }
        return;
    }
    match (s.code, s.ctrl) {
        (K::Escape, _) => return acts.push(Act::Close),
        (K::F5, _) => return acts.push(Act::Run),
        (K::F2, _) => return acts.push(Act::Stop),
        (K::KeyS, true) => return acts.push(Act::Save),
        (K::KeyN, true) => return acts.push(Act::New),
        _ => {}
    }
    if l.focus == Focus::Console {
        let Some(b) = board.filter(|b| b.chat.on) else { return };
        b.chat.term.up = 0;
        let bytes: Vec<u8> = match (s.code, s.ctrl) {
            (K::KeyC, true) => return b.chat.client.stop(),
            (K::KeyD, true) => vec![4],
            (K::KeyV, true) => paste(clip).replace("\r\n", "\r").replace('\n', "\r").into_bytes(),
            (K::ArrowUp, _) => b"\x1b[A".to_vec(),
            (K::ArrowDown, _) => b"\x1b[B".to_vec(),
            (K::ArrowRight, _) => b"\x1b[C".to_vec(),
            (K::ArrowLeft, _) => b"\x1b[D".to_vec(),
            (K::Home, _) => vec![1],
            (K::End, _) => vec![5],
            (K::Enter | K::NumpadEnter, _) => vec![b'\r'],
            (K::Backspace, _) => vec![0x7f],
            (K::Tab, _) => vec![b'\t'],
            (_, false) => s.text.into_bytes(),
            _ => return,
        };
        return b.chat.client.type_in(&bytes);
    }
    let e = &mut l.page.ed;
    let (rows, cols) = (Plan::rows(plan.code), Plan::cols(plan.code));
    match (s.code, s.ctrl) {
        (K::KeyA, true) => e.select_all(),
        (K::KeyZ, true) if s.shift => e.redo(),
        (K::KeyZ, true) => e.undo(),
        (K::KeyY, true) => e.redo(),
        (K::KeyC | K::KeyX, true) => {
            let t = e.selected();
            if !t.is_empty() {
                let _ = clip.set_text(t);
                if s.code == K::KeyX {
                    e.insert("");
                }
            }
        }
        (K::KeyV, true) => {
            let t = paste(clip);
            if !t.is_empty() {
                e.insert(&t);
            }
        }
        (K::Slash, true) => e.comment(),
        (K::ArrowLeft, c) => e.go(if c { Go::WordLeft } else { Go::Left }, s.shift),
        (K::ArrowRight, c) => e.go(if c { Go::WordRight } else { Go::Right }, s.shift),
        (K::ArrowUp, _) => e.go(Go::Up, s.shift),
        (K::ArrowDown, _) => e.go(Go::Down, s.shift),
        (K::Home, c) => e.go(if c { Go::Start } else { Go::Home }, s.shift),
        (K::End, c) => e.go(if c { Go::Finish } else { Go::End }, s.shift),
        (K::PageUp, _) => e.go(Go::PageUp(rows - 1), s.shift),
        (K::PageDown, _) => e.go(Go::PageDown(rows - 1), s.shift),
        (K::Enter | K::NumpadEnter, _) => e.newline(),
        (K::Backspace, _) => e.backspace(),
        (K::Delete, _) => e.delete(),
        (K::Tab, _) => e.tab(s.shift),
        (_, false) if !s.text.is_empty() => {
            e.typed(&s.text);
            l.page.oops = None;
        }
        _ => return,
    }
    l.page.ed.reveal(rows, cols);
}

fn size(n: usize) -> String {
    match n {
        0..1000 => format!("{n} B"),
        1000..1_000_000 => format!("{:.1} KB", n as f32 / 1e3),
        _ => format!("{:.1} MB", n as f32 / 1e6),
    }
}

// shades
const PAPER: Color = Color::srgb(0.045, 0.045, 0.045);
const PANEL: Color = ui::BACK;
const HEADER: Color = Color::srgb(0.105, 0.105, 0.105);
const DARK: Color = Color::srgb(0.02, 0.02, 0.02);
const LINE: Color = ui::LINE;
const INK: Color = ui::INK;
const DIM: Color = ui::DIM;
/// the main button and whatever is picked
const MAIN: Color = ui::PICK;

fn ink(i: Ink) -> Color {
    Color::srgb_u8(255, 255, 255).with_luminance(match i {
        Ink::Keyword => 1.0,
        Ink::Builtin => 0.72,
        Ink::Plain | Ink::Name => 0.56,
        Ink::Number => 0.8,
        Ink::Text => 0.46,
        Ink::Comment => 0.27,
    })
}

/// spawns bits of the window
struct Pen<'a> {
    skin: &'a Skin,
    hot: &'a Option<Act>,
}

type Kids<'w> = ChildSpawnerCommands<'w>;

impl Pen<'_> {
    fn font(&self, mono: bool, px: f32) -> TextFont {
        let f = if mono { &self.skin.mono } else { &self.skin.text };
        // no ligatures, every character stays on the grid
        let plain = FontFeatures::builder().set(FontFeatureTag::STANDARD_LIGATURES, 0).set(FontFeatureTag::CONTEXTUAL_ALTERNATES, 0).build();
        TextFont { font: f.clone().into(), font_size: FontSize::Px(px), font_features: plain, ..default() }
    }

    fn text(&self, c: &mut Kids, s: impl Into<String>, px: f32, col: Color) {
        c.spawn((Text::new(s), self.font(false, px), TextColor(col), TextLayout { linebreak: LineBreak::NoWrap, ..default() }));
    }

    fn button(&self, c: &mut Kids, a: Act, s: &str, back: Color) {
        let lit = self.hot.as_ref() == Some(&a);
        c.spawn((
            Button3(a),
            Node {
                padding: UiRect::axes(px(10), px(4)),
                border: UiRect::all(px(1)),
                border_radius: BorderRadius::all(px(ui::ROUND)),
                align_items: AlignItems::Center,
                ..default()
            },
            BackgroundColor(if back == MAIN { if lit { Color::WHITE } else { MAIN } } else if lit { ui::HOVER } else { back }),
            BorderColor::all(LINE),
        ))
        .with_children(|c| self.text(c, s, 13.0, ui::on(back == MAIN)));
    }

    /// coloured monospace text on the character grid
    fn grid(&self, c: &mut Kids, at: Vec2, spans: Vec<(String, Color)>) {
        c.spawn((
            Text::default(),
            self.font(true, 14.0),
            LineHeight::Px(CHAR.y),
            TextLayout { linebreak: LineBreak::NoWrap, ..default() },
            Node { position_type: PositionType::Absolute, left: px(at.x), top: px(at.y), ..default() },
        ))
        .with_children(|c| {
            for (s, col) in spans {
                c.spawn((TextSpan::new(s), self.font(true, 14.0), LineHeight::Px(CHAR.y), TextColor(col)));
            }
        });
    }

    fn block(&self, c: &mut Kids, at: Vec2, size: Vec2, col: Color) {
        c.spawn((
            Node { position_type: PositionType::Absolute, left: px(at.x), top: px(at.y), width: px(size.x), height: px(size.y), ..default() },
            BackgroundColor(col),
        ));
    }
}

fn area(r: Rect, from: Vec2) -> Node {
    Node {
        position_type: PositionType::Absolute,
        left: px(r.min.x - from.x),
        top: px(r.min.y - from.y),
        width: px(r.width()),
        height: px(r.height()),
        overflow: Overflow::clip(),
        ..default()
    }
}

/// throw the window away and build it again whenever something changed
pub fn draw(
    window: Single<&Window>,
    mut lap: ResMut<Laptop>,
    (mode, desk): (Res<Mode>, Res<Desk>),
    skin: Res<Skin>,
    cam: Single<(&Camera, &GlobalTransform)>,
    boards: Query<&Esp, With<Placed>>,
    old: Query<Entity, With<Window3>>,
    mut last: Local<Vec2>,
    mut c: Commands,
) {
    let full = vec2(window.width(), window.height());
    if !(lap.dirty || *last != full || mode.is_changed()) {
        return;
    }
    *last = full;
    lap.dirty = false;
    old.iter().for_each(|e| c.entity(e).despawn());
    if lap.t <= 0.0 {
        return;
    }
    let l = &*lap;
    let pen = Pen { skin: &skin, hot: &l.hot };
    let plan = Plan::new(full.x, full.y, l.docked);
    let win = plan.win;
    let t = 1.0 - (1.0 - l.t).powi(3);
    let from = cam.0.world_to_viewport(cam.1, AT + vec3(0.0, 26.0, -34.0) * SCALE).unwrap_or(full * 0.5);
    let shift = (from - win.center()) * (1.0 - t);
    let board = boards.iter().find(|b| b.usb == Some(l.port));
    let chat = board.map(|b| &b.chat);

    c.spawn((
        Window3,
        Node { position_type: PositionType::Absolute, width: percent(100), height: percent(100), ..default() },
        BackgroundColor(Color::BLACK.with_alpha(if l.docked { 0.0 } else { 0.45 * t })),
        GlobalZIndex(20),
    ))
    .with_children(|c| {
        c.spawn((
            Node { border: UiRect::all(px(1)), border_radius: BorderRadius::all(px(ui::ROUND)), ..area(win, Vec2::ZERO) },
            BackgroundColor(PAPER),
            BorderColor::all(LINE),
            UiTransform { translation: Val2::px(shift.x, shift.y), scale: Vec2::splat(0.12 + 0.88 * t), ..default() },
        ))
        .with_children(|c| {
            header(c, &pen, l, &boards, &desk.job);
            side(c, &pen, l, &plan, board, boards.iter().next(), &desk.job, *mode);
            code(c, &pen, l, &plan, chat);
            console(c, &pen, l, &plan, chat);
            // status line
            c.spawn((
                Node {
                    position_type: PositionType::Absolute,
                    left: px(0),
                    right: px(0),
                    bottom: px(0),
                    height: px(FOOT),
                    padding: UiRect::axes(px(12), px(0)),
                    align_items: AlignItems::Center,
                    justify_content: JustifyContent::SpaceBetween,
                    border_radius: BorderRadius::bottom(px(ui::ROUND)),
                    ..default()
                },
                BackgroundColor(HEADER),
            ))
            .with_children(|c| {
                let doing = chat.and_then(|c| c.client.progress()).and_then(|(j, p)| match j {
                    Job::Write(n, d) => Some(format!("writing {n}, {:.0}% of {}", p * 100.0, size(d.len()))),
                    Job::Read(n) => Some(format!("reading {n}")),
                    _ => None,
                });
                pen.text(c, doing.unwrap_or_else(|| l.status.clone()), 12.0, INK);
                let p = l.page.ed.cur;
                let state = match chat {
                    Some(c) if c.on && c.client.running() => "running",
                    Some(c) if c.on => "ready",
                    _ => "not connected",
                };
                pen.text(c, format!("{state}    line {}, col {}", p.line + 1, p.col + 1), 12.0, DIM);
            });
            if let Some(p) = &l.popup {
                popup(c, &pen, p, l);
            }
        });
    });
}

fn header(c: &mut Kids, pen: &Pen, l: &Laptop, boards: &Query<&Esp, With<Placed>>, job: &Project) {
    c.spawn((
        Node {
            position_type: PositionType::Absolute,
            left: px(0),
            right: px(0),
            height: px(HEAD),
            padding: UiRect::axes(px(10), px(0)),
            column_gap: px(9),
            align_items: AlignItems::Center,
            border_radius: BorderRadius::top(px(ui::ROUND)),
            ..default()
        },
        BackgroundColor(HEADER),
    ))
    .with_children(|c| {
        c.spawn((
            ImageNode::new(pen.skin.face.clone()),
            Node { width: px(32), height: px(32), border_radius: BorderRadius::all(px(ui::ROUND)), ..default() },
        ));
        pen.text(c, "donny for esp32", 15.0, INK);
        c.spawn(Node { width: px(14), ..default() });
        for i in 0..2 {
            let state = match boards.iter().find(|b| b.usb == Some(i)) {
                Some(b) if b.chat.on => "esp32-c3",
                _ if job.usb[i].is_some() => "plugged in",
                _ => "empty",
            };
            pen.button(c, Act::Port(i), &format!("usb-{}: {state}", ["a", "c"][i]), if l.port == i { MAIN } else { PANEL });
        }
        c.spawn(Node { flex_grow: 1.0, ..default() });
        pen.button(c, Act::Dock, if l.docked { "big" } else { "dock" }, PANEL);
        pen.button(c, Act::Close, "close", PANEL);
    });
}

fn side(c: &mut Kids, pen: &Pen, l: &Laptop, plan: &Plan, board: Option<&Esp>, any: Option<&Esp>, job: &Project, mode: Mode) {
    let r = Rect::new(plan.win.min.x, plan.win.min.y + HEAD, plan.win.min.x + plan.side, plan.win.max.y - FOOT);
    c.spawn((
        Node { flex_direction: FlexDirection::Column, padding: UiRect::all(px(10)), row_gap: px(3), ..area(r, plan.win.min) },
        BackgroundColor(PANEL),
    ))
    .with_children(|c| {
        let note = |c: &mut Kids, s: &str| {
            c.spawn((
                Text::new(s),
                pen.font(false, 13.0),
                TextColor(DIM),
                Node { margin: UiRect::vertical(px(6)), max_width: px(plan.side - 20.0), ..default() },
            ));
        };
        if mode == Mode::Edit {
            note(c, "the bench is switched off");
            c.spawn(Node { ..default() }).with_children(|c| pen.button(c, Act::Play, "press play", MAIN));
            return;
        }
        if job.usb[l.port].is_none() {
            return note(c, "nothing on this cable. solder a usb-c port to a board and drag the plug into it");
        }
        let Some(b) = board.filter(|b| b.chat.on) else {
            // the one on this cable, or any chip if none of them got that far
            return note(c, &board.or(any).map_or("theres no esp32 on the board, the port only gives power".into(), trouble));
        };
        let row = || Node { column_gap: px(5), margin: UiRect::bottom(px(5)), ..default() };
        c.spawn(row()).with_children(|c| {
            pen.button(c, Act::Upload, "upload", MAIN);
            pen.button(c, Act::Folder, "+ folder", HEADER);
        });
        let chat = &b.chat;
        let path = format!("/{}", chat.dir);
        pen.text(c, path, 12.0, DIM);
        if !chat.listed {
            return note(c, if chat.client.running() { "a script is running. stop it to see the files" } else { "looking..." });
        }
        let gone: Vec<String> = PINS.iter().zip(&b.dead).filter(|d| *d.1).map(|p| p.0.1.to_string()).collect();
        if !gone.is_empty() {
            note(c, &format!("burnt pins: {}", gone.join(", ")));
        }
        let line = |c: &mut Kids, a: Act, name: &str, right: String, dir: bool| {
            let picked = l.sel.as_deref() == Some(name);
            let lit = pen.hot.as_ref() == Some(&a);
            c.spawn((
                Button3(a),
                Node {
                    padding: UiRect::axes(px(8), px(4)),
                    border_radius: BorderRadius::all(px(ui::ROUND)),
                    justify_content: JustifyContent::SpaceBetween,
                    column_gap: px(8),
                    overflow: Overflow::clip(),
                    ..default()
                },
                BackgroundColor(if picked { MAIN } else if lit { HEADER } else { Color::NONE }),
            ))
            .with_children(|c| {
                pen.text(c, if dir { format!("{name}/") } else { name.into() }, 13.0, ui::on(picked));
                pen.text(c, right, 12.0, DIM);
            });
        };
        if !chat.dir.is_empty() {
            line(c, Act::Up, "..", "back".into(), true);
        }
        let room = ((r.height() - 170.0) / 27.0).max(3.0) as usize;
        for f in chat.files.iter().take(room) {
            // first click picks it, second one opens it
            let a = if f.dir || l.sel.as_deref() == Some(f.name.as_str()) { Act::Open(f.name.clone(), f.dir) } else { Act::Pick(f.name.clone()) };
            line(c, a, &f.name, if f.dir { "folder".into() } else { size(f.size) }, f.dir);
        }
        if chat.files.len() > room {
            note(c, &format!("and {} more", chat.files.len() - room));
        }
        if let Some(s) = &l.sel {
            c.spawn(Node { margin: UiRect::top(px(8)), column_gap: px(5), ..default() }).with_children(|c| {
                pen.button(c, Act::Open(s.clone(), false), "open", HEADER);
                pen.button(c, Act::Download, "to pc", HEADER);
                pen.button(c, Act::Delete, "delete", HEADER);
            });
        }
    });
}

fn code(c: &mut Kids, pen: &Pen, l: &Laptop, plan: &Plan, chat: Option<&Chat>) {
    let bar = Rect::new(plan.win.min.x + plan.side, plan.win.min.y + HEAD, plan.win.max.x, plan.win.min.y + HEAD + BAR);
    c.spawn(Node { align_items: AlignItems::Center, column_gap: px(6), padding: UiRect::axes(px(12), px(0)), ..area(bar, plan.win.min) })
        .with_children(|c| {
            let busy = chat.is_some_and(|c| c.on && c.client.running());
            pen.button(c, Act::Run, "run", MAIN);
            pen.button(c, Act::Stop, "stop", if busy { MAIN } else { HEADER });
            pen.button(c, Act::Reset, "reset", HEADER);
            c.spawn(Node { width: px(10), ..default() });
            let name = l.page.name.as_deref().unwrap_or("untitled");
            pen.text(c, format!("{name}{}", if l.unsaved() { " *" } else { "" }), 14.0, INK);
            c.spawn(Node { flex_grow: 1.0, ..default() });
            pen.button(c, Act::Examples, "examples", HEADER);
            pen.button(c, Act::New, "new", HEADER);
            pen.button(c, Act::Save, if plan.win.width() < 760.0 { "save" } else { "save to board" }, HEADER);
        });

    let e = &l.page.ed;
    let (rows, cols) = (Plan::rows(plan.code), Plan::cols(plan.code));
    let shown = e.top..(e.top + rows + 1).min(e.lines.len());
    // line numbers
    let gutter = Rect::new(plan.code.min.x - GUTTER, plan.code.min.y, plan.code.min.x - 10.0, plan.code.max.y);
    c.spawn(area(gutter, plan.win.min)).with_children(|c| {
        let nums = shown
            .clone()
            .map(|n| {
                let col = if l.page.oops == Some(n + 1) { Color::WHITE } else if n == e.cur.line { INK } else { DIM.with_alpha(0.7) };
                (format!("{:>4}\n", n + 1), col)
            })
            .collect();
        pen.grid(c, Vec2::ZERO, nums);
    });
    c.spawn(area(plan.code, plan.win.min)).with_children(|c| {
        let spot = |p: Pos| vec2((p.col as f32 - e.left as f32) * CHAR.x, (p.line as f32 - e.top as f32) * CHAR.y);
        if let Some(n) = l.page.oops.map(|n| n - 1).filter(|n| shown.contains(n)) {
            pen.block(c, vec2(0.0, spot(pos(n, 0)).y), vec2(plan.code.width(), CHAR.y), Color::srgb(0.2, 0.2, 0.2));
        } else if l.focus == Focus::Code && shown.contains(&e.cur.line) {
            pen.block(c, vec2(0.0, spot(e.cur).y), vec2(plan.code.width(), CHAR.y), Color::srgb(0.075, 0.075, 0.075));
        }
        if let Some((a, b)) = e.selection() {
            for n in shown.clone().filter(|n| (a.line..=b.line).contains(n)) {
                let from = if n == a.line { a.col } else { 0 };
                let to = if n == b.line { b.col } else { e.lines[n].len() + 1 };
                let x = spot(pos(n, from.max(e.left)));
                let w = to.saturating_sub(from.max(e.left)) as f32 * CHAR.x;
                pen.block(c, x, vec2(w, CHAR.y), Color::srgb(0.24, 0.24, 0.24));
            }
        }
        let inks = colours(&e.lines, shown.clone(), false);
        let mut spans: Vec<(String, Color)> = vec![];
        for (n, inks) in shown.clone().zip(inks) {
            for (ch, i) in e.lines[n].iter().zip(inks).skip(e.left).take(cols + 2) {
                let col = ink(i);
                match spans.last_mut() {
                    Some((s, k)) if *k == col => s.push(*ch),
                    _ => spans.push((ch.to_string(), col)),
                }
            }
            match spans.last_mut() {
                Some((s, _)) => s.push('\n'),
                None => spans.push(("\n".into(), INK)),
            }
        }
        pen.grid(c, Vec2::ZERO, spans);
        if l.focus == Focus::Code && l.blink % 1.0 < 0.5 && l.popup.is_none() {
            pen.block(c, spot(e.cur) + vec2(-1.0, 1.0), vec2(2.0, CHAR.y - 2.0), Color::WHITE);
        }
    });
}

fn console(c: &mut Kids, pen: &Pen, l: &Laptop, plan: &Plan, chat: Option<&Chat>) {
    let r = plan.console;
    let back = Rect::new(plan.win.min.x + plan.side, r.min.y - 8.0, plan.win.max.x, r.max.y);
    c.spawn((Node { border: UiRect::top(px(1)), ..area(back, plan.win.min) }, BackgroundColor(DARK), BorderColor::all(LINE)));
    let Some(chat) = chat else { return };
    c.spawn(area(r, plan.win.min)).with_children(|c| {
        let (rows, cols) = (Plan::rows(r), Plan::cols(r));
        // long lines wrap, count rows from the bottom
        let mut out: Vec<String> = vec![];
        let t = &chat.term;
        let end = t.lines.len() - t.up.min(t.lines.len() - 1);
        let mut cursor = None;
        for (n, line) in t.lines[..end].iter().enumerate().rev() {
            let mut parts: Vec<String> = line.chunks(cols).map(|c| c.iter().collect()).collect();
            if n + 1 == t.lines.len() {
                while parts.len() <= t.col / cols {
                    parts.push(String::new());
                }
                cursor = Some((parts.len() - t.col / cols, t.col % cols));
            } else if parts.is_empty() {
                parts.push(String::new());
            }
            out.extend(parts.into_iter().rev());
            if out.len() >= rows {
                break;
            }
        }
        out.truncate(rows);
        out.reverse();
        let n = out.len();
        let bad = Color::WHITE;
        let mut spans = vec![];
        let mut trace = false;
        for s in out {
            trace = (trace && s.starts_with(' ')) || s.starts_with("Traceback") || (trace && s.contains("Error"));
            let col = if trace || s.contains("Error:") { bad } else if s.starts_with(">>>") { Color::WHITE } else { INK.with_alpha(0.62) };
            spans.push((s + "\n", col));
        }
        pen.grid(c, Vec2::ZERO, spans);
        if let Some((up, col)) = cursor
            && l.focus == Focus::Console
            && l.blink % 1.0 < 0.5
            && n >= up
        {
            pen.block(c, vec2(col as f32 * CHAR.x, (n - up) as f32 * CHAR.y + 1.0), vec2(CHAR.x, CHAR.y - 2.0), INK.with_alpha(0.55));
        }
    });
}

fn popup(c: &mut Kids, pen: &Pen, p: &Popup, l: &Laptop) {
    c.spawn((
        Node {
            position_type: PositionType::Absolute,
            width: percent(100),
            height: percent(100),
            align_items: AlignItems::Center,
            justify_content: JustifyContent::Center,
            ..default()
        },
        BackgroundColor(Color::BLACK.with_alpha(0.5)),
    ))
    .with_children(|c| {
        c.spawn((
            Node {
                flex_direction: FlexDirection::Column,
                min_width: px(340),
                padding: UiRect::all(px(18)),
                row_gap: px(10),
                border_radius: BorderRadius::all(px(ui::ROUND)),
                ..default()
            },
            BackgroundColor(PANEL),
        ))
        .with_children(|c| {
            let buttons = |c: &mut Kids, yes: &str, col: Color| {
                c.spawn(Node { column_gap: px(8), justify_content: JustifyContent::End, ..default() }).with_children(|c| {
                    pen.button(c, Act::Cancel, "cancel", HEADER);
                    pen.button(c, Act::Ok, yes, col);
                });
            };
            match p {
                Popup::Name { save, text } => {
                    pen.text(c, if *save { "save on the board as" } else { "new folder" }, 14.0, INK);
                    c.spawn((Node { padding: UiRect::axes(px(10), px(8)), border_radius: BorderRadius::all(px(ui::ROUND)), ..default() }, BackgroundColor(DARK)))
                        .with_children(|c| pen.text(c, format!("{text}{}", if l.blink % 1.0 < 0.5 { "|" } else { "" }), 15.0, INK));
                    if *save {
                        pen.text(c, "main.py starts by itself when the board powers up", 12.0, DIM);
                    }
                    buttons(c, if *save { "save" } else { "make it" }, MAIN);
                }
                Popup::Sure(_) => {
                    pen.text(c, "the script has changes that arent saved", 14.0, INK);
                    buttons(c, "throw them away", MAIN);
                }
                Popup::Delete(n) => {
                    pen.text(c, format!("delete {n} from the board?"), 14.0, INK);
                    buttons(c, "delete", HEADER);
                }
                Popup::Examples => {
                    pen.text(c, "examples", 14.0, INK);
                    for (i, (name, about, _)) in EXAMPLES.into_iter().enumerate() {
                        let a = Act::Example(i);
                        let lit = pen.hot.as_ref() == Some(&a);
                        c.spawn((
                            Button3(a),
                            Node { justify_content: JustifyContent::SpaceBetween, column_gap: px(30), padding: UiRect::axes(px(10), px(7)), border_radius: BorderRadius::all(px(ui::ROUND)), ..default() },
                            BackgroundColor(if lit { MAIN } else { HEADER }),
                        ))
                        .with_children(|c| {
                            pen.text(c, name, 14.0, ui::on(lit));
                            pen.text(c, about, 12.0, if lit { ui::DARK } else { DIM });
                        });
                    }
                    c.spawn(Node { justify_content: JustifyContent::End, ..default() }).with_children(|c| pen.button(c, Act::Cancel, "cancel", HEADER));
                }
            }
        });
    });
}
