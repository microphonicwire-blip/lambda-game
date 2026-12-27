//! the bar at the top, and the board, settings and help panels that come out of it

use crate::dial::Pen;
use crate::edit::{Hand, Ptr};
use crate::flow::Flow;
use crate::job::Desk;
use crate::laptop::Laptop;
use crate::saves::Current;
use crate::slab::{Paint, Xray};
use crate::sound::Sfx;
use crate::tools::Ask;
use crate::ui::{self, DIM, FIELD, FOOT, HOVER, INK, LINE, PICK, ROUND, TOP, font, sheet};
use crate::{Mode, Screen};
use bevy::audio::{GlobalVolume, Volume};
use bevy::prelude::*;
use bevy::window::PresentMode;
use serde::{Deserialize, Serialize};

#[derive(Resource, Serialize, Deserialize, Clone, PartialEq, Debug)]
#[serde(default)]
pub struct Settings {
    /// 0 to 10
    pub volume: u8,
    /// shadows and smooth edges
    pub fancy: bool,
    pub vsync: bool,
    pub fps: bool,
}

impl Default for Settings {
    fn default() -> Self {
        Self { volume: 8, fancy: true, vsync: true, fps: false }
    }
}

impl Settings {
    fn file() -> std::path::PathBuf {
        crate::saves::folder().with_file_name(if std::env::var_os("CURIUM_SAVES").is_some() { "test-settings.json" } else { "settings.json" })
    }

    pub fn load() -> Self {
        let mut s: Self = std::fs::read(Self::file()).ok().and_then(|b| serde_json::from_slice(&b).ok()).unwrap_or_default();
        s.volume = s.volume.min(10);
        if std::env::args().any(|a| a == "--fast") {
            s.fancy = false;
        }
        s
    }

    fn save(&self) {
        let p = Self::file();
        let _ = p.parent().map(std::fs::create_dir_all);
        if let Err(e) = std::fs::write(&p, serde_json::to_vec_pretty(self).unwrap()) {
            warn!("cant save settings: {e}");
        }
    }
}

/// hand the settings to everything that cares
pub fn apply(
    s: Res<Settings>,
    mut volume: ResMut<GlobalVolume>,
    mut window: Single<&mut Window>,
    cam: Single<(Entity, &Msaa), With<Camera3d>>,
    mut suns: Query<&mut DirectionalLight>,
    mut c: Commands,
) {
    if !s.is_changed() {
        return;
    }
    *volume = GlobalVolume::new(Volume::Linear((s.volume as f32 / 10.0).powi(2) * 1.5));
    window.present_mode = if s.vsync { PresentMode::AutoVsync } else { PresentMode::AutoNoVsync };
    let want = if s.fancy { Msaa::Sample4 } else { Msaa::Off };
    if *cam.1 != want {
        c.entity(cam.0).insert(want);
    }
    for mut l in &mut suns {
        l.shadow_maps_enabled = s.fancy;
        // shadows get blurry further away
        l.soft_shadow_size = s.fancy.then_some(6.0);
    }
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Page {
    Board,
    Settings,
    Help,
}

#[derive(Resource, Default)]
pub struct Open(pub Option<Page>);

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Act {
    /// just text
    None,
    Saves,
    Mode(Mode),
    Undo,
    Redo,
    Xray,
    Flow,
    Page(Page),
    Paint(Paint),
    Print,
    Gerber,
    Louder(i8),
    Fancy(bool),
    Vsync(bool),
    Fps(bool),
}

#[derive(Clone, PartialEq, Debug)]
pub struct Item {
    r: Rect,
    act: Act,
    text: String,
    on: bool,
    /// cant do it right now
    off: bool,
    size: f32,
}

fn button(r: Rect, act: Act, text: impl Into<String>, on: bool) -> Item {
    Item { r, act, text: text.into(), on, off: false, size: 13.0 }
}

fn text(x: f32, y: f32, s: impl Into<String>, size: f32, dim: bool) -> Item {
    Item { r: Rect::new(x, y, x, y), act: Act::None, text: s.into(), on: false, off: dim, size }
}

const MODE_W: f32 = 76.0;

/// everything in the top bar
fn top(w: f32, screen: Screen, mode: Mode, page: Option<Page>, (xray, flow): (bool, bool), steps: (bool, bool)) -> Vec<Item> {
    let mut out = vec![];
    let mut x = w;
    let mut right = |act: Act, s: &str, wide: f32, on: bool, off: bool| {
        x -= wide;
        out.push(Item { off, ..button(Rect::new(x, 0.0, x + wide, TOP), act, s, on) });
    };
    let is = |p: Page| page == Some(p);
    right(Act::Page(Page::Help), "help", 58.0, is(Page::Help), false);
    right(Act::Page(Page::Settings), "settings", 76.0, is(Page::Settings), false);
    if screen == Screen::Bench {
        right(Act::Page(Page::Board), "board", 62.0, is(Page::Board), false);
        right(Act::Xray, "x-ray", 58.0, xray, false);
        if mode == Mode::Play {
            right(Act::Flow, "current", 68.0, flow, false);
        } else {
            right(Act::Redo, "redo", 56.0, false, !steps.1);
            right(Act::Undo, "undo", 56.0, false, !steps.0);
        }
        out.push(button(Rect::new(0.0, 0.0, 66.0, TOP), Act::Saves, "saves", false));
        for (i, (m, s)) in [(Mode::Edit, "edit"), (Mode::Play, "play")].into_iter().enumerate() {
            let x = w * 0.5 + (i as f32 - 1.0) * MODE_W;
            out.push(button(Rect::new(x, 0.0, x + MODE_W, TOP), Act::Mode(m), s, mode == m));
        }
    }
    out
}

pub fn saves_button() -> Rect {
    Rect::new(0.0, 0.0, 66.0, TOP)
}

const KEYS: [(&str, &str); 26] = [
    ("1 - 8", "tools"),
    ("tab", "power on and off"),
    ("f", "flip the board"),
    ("x", "see the copper on the other side"),
    ("v", "see the current, when the power is on"),
    ("ctrl z, ctrl y", "undo, redo"),
    ("/", "find a part"),
    ("scroll", "zoom, or move the tray"),
    ("middle mouse", "move around"),
    ("h", "back to the normal view"),
    ("esc, right click", "let go, cancel"),
    ("", ""),
    ("r", "rotate a part"),
    ("d", "drill holes for the part you hold"),
    ("type a number", "change its value"),
    ("shift click", "place more of the same"),
    ("right click", "change a part thats on the board"),
    ("", ""),
    ("shift scroll", "trace thickness"),
    ("right click", "scrape off a trace, fill a hole"),
    ("f while drilling", "shows where the pins of a part go"),
    ("arrows", "rotate text"),
    ("", ""),
    ("laptop", "code for the esp32, ctrl enter runs it"),
    ("oscilloscope", "drag its probes, click its screen, scroll there for time"),
    ("f1", "this list"),
];

fn panel(page: Page, screen: Vec2, desk: &Desk, s: &Settings, note: &str) -> (Rect, Vec<Item>) {
    // squeezes together in a small window
    let line = ((screen.y - TOP - FOOT - 72.0) / KEYS.len() as f32).min(20.0);
    let (w, h) = match page {
        Page::Board => (300.0, 288.0),
        Page::Settings => (300.0, 196.0),
        Page::Help => (430.0, 56.0 + KEYS.len() as f32 * line),
    };
    let r = Rect::new(screen.x - w - 8.0, TOP + 8.0, screen.x - 8.0, TOP + 8.0 + h);
    let mut out = vec![];
    let (x, y) = (r.min.x + 16.0, r.min.y + 14.0);
    let right = r.max.x - 16.0;
    match page {
        Page::Board => {
            out.push(text(x, y, "board", 15.0, false));
            let Some(b) = &desk.job.board else {
                out.push(text(x, y + 30.0, "nothing on the bench yet. cut one from a blank", 13.0, true));
                return (r, out);
            };
            let about = format!("{:.1} x {:.1} mm, {} holes, {} traces", b.w as f32 * pcb::G, b.h as f32 * pcb::G, b.holes.len(), b.traces.len());
            out.push(text(x, y + 26.0, about, 13.0, true));
            out.push(text(x, y + 58.0, "colour", 13.0, true));
            let step = (right - x + 6.0) / 7.0;
            for (i, p) in Paint::ALL.into_iter().enumerate() {
                let x = x + step * i as f32;
                out.push(button(Rect::new(x, y + 80.0, x + step - 6.0, y + 80.0 + step - 6.0), Act::Paint(p), "", desk.job.paint == p));
            }
            out.push(text(x, y + 132.0, "print", 13.0, true));
            out.push(button(Rect::new(right - 150.0, y + 126.0, right, y + 154.0), Act::Print, if desk.job.plain { "only your text" } else { "outlines and names" }, !desk.job.plain));
            out.push(button(Rect::new(x, y + 176.0, right, y + 206.0), Act::Gerber, "export gerbers", false));
            out.push(text(x, y + 216.0, if note.is_empty() { "a zip any board house can make it from" } else { note }, 12.0, true));
        }
        Page::Settings => {
            out.push(text(x, y, "settings", 15.0, false));
            let row = |i: usize| y + 34.0 + i as f32 * 36.0;
            let two = |out: &mut Vec<Item>, i: usize, name: &str, on: bool, act: fn(bool) -> Act, says: [&str; 2]| {
                out.push(text(x, row(i) + 5.0, name, 13.0, true));
                for (k, v) in [true, false].into_iter().enumerate() {
                    let x = right - 128.0 + k as f32 * 64.0;
                    out.push(button(Rect::new(x, row(i), x + 64.0, row(i) + 28.0), act(v), says[k], on == v));
                }
            };
            out.push(text(x, row(0) + 5.0, "volume", 13.0, true));
            out.push(button(Rect::new(right - 128.0, row(0), right - 92.0, row(0) + 28.0), Act::Louder(-1), "-", false));
            out.push(button(Rect::new(right - 36.0, row(0), right, row(0) + 28.0), Act::Louder(1), "+", false));
            out.push(text(right - 78.0, row(0) + 5.0, format!("{}%", s.volume as u32 * 10), 13.0, false));
            two(&mut out, 1, "graphics", s.fancy, Act::Fancy, ["full", "fast"]);
            two(&mut out, 2, "vsync", s.vsync, Act::Vsync, ["on", "off"]);
            two(&mut out, 3, "fps counter", s.fps, Act::Fps, ["on", "off"]);
        }
        Page::Help => {
            out.push(text(x, y, "keys", 15.0, false));
            for (i, (k, what)) in KEYS.iter().enumerate() {
                let y = y + 30.0 + i as f32 * line;
                out.push(text(x, y, *k, 13.0, false));
                out.push(text(x + 140.0, y, *what, 13.0, true));
            }
        }
    }
    (r, out)
}

pub fn run(
    window: Single<&Window>,
    (mode, screen, mut open, mut xray, mut flow): (Res<Mode>, Res<Screen>, ResMut<Open>, ResMut<Xray>, ResMut<Flow>),
    mut keys: ResMut<ButtonInput<KeyCode>>,
    mut ptr: ResMut<Ptr>,
    mut s: ResMut<Settings>,
    mut desk: ResMut<Desk>,
    (mut hand, mut ask, saw, lap, mut leaving): (ResMut<Hand>, ResMut<Ask>, Res<crate::saw::Saw>, Res<Laptop>, ResMut<crate::menu::Leaving>),
    current: Res<Current>,
    mut note: Local<String>,
    mut sfx: MessageWriter<Sfx>,
) {
    let size = vec2(window.width(), window.height());
    // the laptop window can cover all of it
    if lap.big() {
        open.0 = None;
        return;
    }
    if keys.just_pressed(KeyCode::F1) {
        open.0 = if open.0 == Some(Page::Help) { None } else { Some(Page::Help) };
        sfx.write(Sfx::Mode);
    }
    let mut items = top(size.x, *screen, *mode, open.0, (xray.0, flow.0), (true, true));
    let mut inside = ptr.pos.y < TOP;
    if let Some(p) = open.0 {
        let (r, more) = panel(p, size, &desk, &s, &note);
        inside |= r.contains(ptr.pos);
        items.extend(more);
        if keys.just_pressed(KeyCode::Escape) || (ptr.pressed && !inside) {
            open.0 = None;
            keys.clear_just_pressed(KeyCode::Escape);
            (ptr.pressed, ptr.cancel) = (false, false);
            return;
        }
    }
    if !inside {
        return;
    }
    ptr.ray = None;
    if !std::mem::take(&mut ptr.pressed) || leaving.0 {
        return;
    }
    let Some(act) = items.iter().find(|i| i.act != Act::None && i.r.contains(ptr.pos)).map(|i| i.act) else { return };
    let mut set = s.clone();
    let mut sound = Sfx::Detent;
    match act {
        Act::None => {}
        Act::Saves => leaving.0 = true,
        Act::Mode(m) => {
            if *mode != m && !saw.busy() {
                ask.mode = true;
            }
            return;
        }
        Act::Undo | Act::Redo => {
            ask.undo = Some(act == Act::Redo);
            return;
        }
        Act::Xray => xray.0 = !xray.0,
        Act::Flow => flow.0 = !flow.0,
        Act::Page(p) => {
            note.clear();
            open.0 = if open.0 == Some(p) { None } else { Some(p) };
            sound = Sfx::Mode;
        }
        Act::Paint(p) => {
            if desk.job.paint != p {
                desk.change().paint = p;
                sound = Sfx::Spray;
            }
        }
        Act::Print => {
            let plain = !desk.job.plain;
            desk.change().plain = plain;
        }
        Act::Gerber => {
            let name = current.on_disk.as_ref().map_or("board", |s| &s.name);
            *note = match crate::gerber::export(&desk.job, name) {
                Ok(p) => {
                    info!("gerbers in {}", p.display());
                    hand.say(&format!("saved to {}", p.display()));
                    format!("saved {} in the gerbers folder", p.file_name().unwrap_or_default().to_string_lossy())
                }
                Err(e) => {
                    sound = Sfx::Nope;
                    format!("that didnt work: {e}")
                }
            };
        }
        Act::Louder(d) => set.volume = set.volume.saturating_add_signed(d).min(10),
        Act::Fancy(v) => set.fancy = v,
        Act::Vsync(v) => set.vsync = v,
        Act::Fps(v) => set.fps = v,
    }
    if *s != set {
        *s = set;
        s.save();
    }
    sfx.write(sound);
}

#[derive(Component)]
pub struct Drawn;

pub fn draw(
    window: Single<&Window>,
    (mode, screen, open, xray, flow, s, desk, ptr, lap): (Res<Mode>, Res<Screen>, Res<Open>, Res<Xray>, Res<Flow>, Res<Settings>, Res<Desk>, Res<Ptr>, Res<Laptop>),
    current: Res<Current>,
    hand: Res<Hand>,
    pen: Res<Pen>,
    old: Query<Entity, With<Drawn>>,
    mut last: Local<Option<(Vec<Item>, usize, Option<usize>, String, Vec2)>>,
    mut c: Commands,
) {
    let size = vec2(window.width(), window.height());
    let mut items = top(size.x, *screen, *mode, open.0, (xray.0, flow.0), desk.can());
    let bar = items.len();
    let mut sheet_at = None;
    if let Some(p) = open.0 {
        let note = hand.note.as_ref().filter(|n| n.0.starts_with("saved to")).map_or("", |_| "saved, its in the gerbers folder");
        let (r, more) = panel(p, size, &desk, &s, note);
        items.extend(more);
        sheet_at = Some(r);
    }
    let hot = items.iter().position(|i| i.act != Act::None && !i.off && i.r.contains(ptr.pos)).filter(|_| !lap.big());
    let name = match (*screen, &current.on_disk) {
        (Screen::Bench, Some(s)) => s.name.clone(),
        (Screen::Bench, None) => String::new(),
        _ => "foodsafe curium".into(),
    };
    let now = Some((items, bar, hot, name, size));
    if *last == now {
        return;
    }
    *last = now;
    old.iter().for_each(|e| c.entity(e).despawn());
    let (items, bar, hot, name, _) = last.as_ref().unwrap();
    let spot = |r: Rect| Node { position_type: PositionType::Absolute, left: px(r.min.x), top: px(r.min.y), width: px(r.width()), height: px(r.height()), ..default() };
    c.spawn((
        Drawn,
        Node { border: UiRect::bottom(px(1)), ..spot(Rect::new(0.0, 0.0, size.x, TOP)) },
        BackgroundColor(ui::BACK),
        BorderColor::all(LINE),
        GlobalZIndex(8),
    ))
    .with_children(|c| {
        let x = if *screen == Screen::Bench { 80.0 } else { 16.0 };
        c.spawn((Node { position_type: PositionType::Absolute, left: px(x), top: px(9), ..default() }, Text::new(name.clone()), font(&pen.0, 13.0), TextColor(DIM)));
    });
    if let Some(r) = sheet_at {
        c.spawn((Drawn, sheet(spot(r)), GlobalZIndex(30)));
    }
    for (i, it) in items.iter().enumerate() {
        let z = GlobalZIndex(if i < *bar { 9 } else { 31 });
        if it.act == Act::None {
            let col = if it.off { DIM } else { INK };
            c.spawn((Drawn, z, Node { width: Val::Auto, height: Val::Auto, ..spot(it.r) }, Text::new(it.text.clone()), font(&pen.0, it.size), TextColor(col), TextLayout { linebreak: bevy::text::LineBreak::NoWrap, ..default() }));
            continue;
        }
        let lit = *hot == Some(i);
        let (back, edge) = match it.act {
            Act::Paint(p) => {
                let [r, g, b] = p.rgb();
                // a bit brighter than the paint, its lit on the bench
                let b = Color::srgb_u8(r, g, b).mix(&Color::WHITE, 0.12);
                (b, if it.on { PICK } else if lit { DIM } else { LINE })
            }
            _ => (if it.on { PICK } else if lit { HOVER } else if i < *bar { Color::NONE } else { FIELD }, LINE),
        };
        let border = if i < *bar { UiRect::ZERO } else { UiRect::all(px(if matches!(it.act, Act::Paint(_)) && it.on { 2.0 } else { 1.0 })) };
        c.spawn((
            Drawn,
            z,
            Node { align_items: AlignItems::Center, justify_content: JustifyContent::Center, border, border_radius: BorderRadius::all(px(if i < *bar { 0.0 } else { ROUND })), ..spot(it.r) },
            BackgroundColor(back),
            BorderColor::all(edge),
        ))
        .with_child((Text::new(it.text.clone()), font(&pen.0, it.size), TextColor(if it.off { DIM.with_alpha(0.45) } else { ui::on(it.on) })));
    }
}

/// middle of a button, for scripts
pub fn find(name: &str, size: Vec2, screen: Screen, open: &Open, desk: &Desk, s: &Settings) -> Option<Vec2> {
    let mut all = top(size.x, screen, Mode::Edit, None, (false, false), (true, true));
    if let Some(p) = open.0 {
        all.extend(panel(p, size, desk, s, "").1);
    }
    all.iter().find(|i| i.act != Act::None && (i.text == name || format!("{:?}", i.act).to_lowercase() == name)).map(|i| i.r.center())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn buttons_dont_overlap_and_fit() {
        let desk = Desk::load(crate::play::tests::computer(true));
        for size in [vec2(960.0, 540.0), vec2(1920.0, 1080.0)] {
            let bar = top(size.x, Screen::Bench, Mode::Edit, None, (false, false), (true, true));
            let mut all = vec![bar];
            for p in [Page::Board, Page::Settings, Page::Help] {
                let (r, items) = panel(p, size, &desk, &Settings::default(), "");
                assert!(r.max.y <= size.y && items.iter().all(|i| r.contains(i.r.min) && r.contains(i.r.max)), "{p:?} {size}");
                all.push(items);
            }
            for set in all {
                let b: Vec<&Item> = set.iter().filter(|i| i.act != Act::None).collect();
                for (i, x) in b.iter().enumerate() {
                    assert!(b[i + 1..].iter().all(|y| { let o = x.r.intersect(y.r); o.width() < 0.1 || o.height() < 0.1 }), "{}", x.text);
                }
            }
        }
    }
}
