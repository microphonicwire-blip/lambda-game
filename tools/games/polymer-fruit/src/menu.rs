//! the start menu: a conveyor of saves, and a second one to pick an icon from

use crate::bench::View;
use crate::edit::{Pick, Ptr, Typing, ray_box};
use crate::look::Canvas;
use crate::theme::{self, FONT};
use crate::parts::{Kind, Kit, dress};
use crate::saves::{self, Bench, Current, Pending, Save};
use crate::shapes::Geo;
use crate::sound::Sfx;
use crate::{Fade, Mode, Screen, Ui};
use bevy::prelude::*;
use std::path::PathBuf;

/// far enough behind the bench camera to never be in the way
const CENTER: Vec2 = vec2(0.0, 760.0);
const PITCH: f32 = 64.0;
/// distance between the two belts
const GAP: f32 = 84.0;
const BELT_Y: f32 = 6.0;
const NAME_MAX: usize = 20;
const CLEATS: i32 = 26;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Row {
    Saves,
    Icons,
}

#[derive(Default)]
struct Belt {
    offset: f32,
    goal: f32,
    count: usize,
    /// how far along x the mouse grabbed it
    grab: Option<f32>,
}

impl Belt {
    fn picked(&self) -> usize {
        ((self.goal / PITCH).round().max(0.0) as usize).min(self.count.saturating_sub(1))
    }
}

#[derive(Default, PartialEq, Clone)]
enum Phase {
    #[default]
    Browse,
    Naming,
    /// flying into tile `i` of the saves belt
    Zoom { t: f32, i: usize },
}

#[derive(Resource, Default)]
pub struct Menu {
    phase: Phase,
    saves: Vec<(PathBuf, Save)>,
    belts: [Belt; 2],
    pub name: String,
    /// 1 while the icon belt is out
    icons_out: f32,
    /// 1 right after coming back from a save, falls to 0
    back: f32,
    built: bool,
    pressed: Option<Vec2>,
    blink: f32,
    /// changing this one instead of making a new one
    editing: Option<usize>,
    /// delete was clicked once
    sure: bool,
    /// tile thats shrinking away
    dying: Option<(usize, f32)>,
}

/// what you can do to the save in the middle
#[derive(Clone, Copy, PartialEq)]
enum Do {
    Open,
    Edit,
    Copy,
    Delete,
}

const DOS: [(Do, &str); 4] = [(Do::Open, "open"), (Do::Edit, "edit"), (Do::Copy, "copy"), (Do::Delete, "delete")];
const DO_SIZE: Vec2 = vec2(84.0, 36.0);

pub fn do_rect(i: usize, window: Vec2) -> Rect {
    let step = DO_SIZE.x + 8.0;
    let x = (window.x - step * DOS.len() as f32 + 8.0) * 0.5 + step * i as f32;
    Rect { min: vec2(x, window.y - 102.0), max: vec2(x, window.y - 102.0) + DO_SIZE }
}

fn ago(p: &std::path::Path) -> String {
    let Some(s) = p.metadata().and_then(|m| m.modified()).ok().and_then(|t| t.elapsed().ok()).map(|d| d.as_secs()) else { return String::new() };
    let (n, what) = match s {
        0..60 => return "just now".into(),
        60..3600 => (s / 60, "minute"),
        3600..86400 => (s / 3600, "hour"),
        _ => (s / 86400, "day"),
    };
    format!("{n} {what}{} ago", if n == 1 { "" } else { "s" })
}

impl Menu {
    /// index of the save in the middle
    fn middle(&self) -> Option<usize> {
        let quiet = self.phase == Phase::Browse && self.dying.is_none() && self.built;
        self.belts[0].picked().checked_sub(1).filter(|i| quiet && *i < self.saves.len())
    }

    pub fn naming(&self) -> bool {
        self.phase == Phase::Naming
    }

    pub fn name_box(&self) -> String {
        let bar = if self.blink % 1.0 < 0.5 { "|" } else { " " };
        if self.name.is_empty() { format!("give it a name {bar}") } else { format!("{}{bar}", self.name) }
    }
}

#[derive(Component)]
pub struct Tile {
    pub row: Row,
    pub i: usize,
}

/// the model on a tile, sits still until you point at it
#[derive(Component)]
pub struct Model {
    row: Row,
    i: usize,
    lift: f32,
    spin: f32,
}

#[derive(Component)]
pub struct RowRoot(Row);

#[derive(Component)]
pub struct RowCleat(i32);

pub fn setup(mut c: Commands, mut kit: Kit, mut menu: ResMut<Menu>) {
    let (alu, rubber) = (kit.look.alu.clone(), kit.look.rubber.clone());
    let cleat = kit.meshes.add(Geo::rbox(vec3(2.2, 1.6, 63.0), 0.7).mesh());
    for row in [Row::Saves, Row::Icons] {
        let root = c.spawn((RowRoot(row), Transform::default(), Visibility::Hidden)).id();
        c.spawn((kit.solid(Geo::rbox(vec3(1400.0, 1.0, 64.0), 0.3).at(0.0, BELT_Y - 0.5, 0.0), &rubber), ChildOf(root)));
        let mut rails = Geo::default();
        for s in [-1.0, 1.0] {
            rails.add(Geo::rbox(vec3(1400.0, 10.5, 4.0), 0.9).at(0.0, 5.25, 34.0 * s));
        }
        c.spawn((kit.solid(rails, &alu), ChildOf(root)));
        for i in 0..CLEATS {
            c.spawn((RowCleat(i), Mesh3d(cleat.clone()), MeshMaterial3d(rubber.clone()), Transform::default(), ChildOf(root)));
        }
        if row == Row::Icons {
            // whatever is on the parts tray can be an icon, new parts show up here by themselves
            for (i, kind) in Kind::TRAY.into_iter().enumerate() {
                tile(&mut c, &mut kit, root, row, i, Some(kind), &kind.name());
            }
        }
    }
    menu.belts[Row::Icons as usize].count = Kind::TRAY.len();
    fruit(&mut c, &mut kit);
}

#[derive(Component)]
pub struct Sign;

/// the name on the desk, with some injection molded fruit
fn fruit(c: &mut Commands, kit: &mut Kit) {
    let root = c.spawn((Sign, Transform::default(), Visibility::default())).id();
    let mut name = Canvas::new(170.0, 40.0, 12.0);
    name.text("polymer fruit", 85.0, 18.0, 19.0, [244, 240, 230], false);
    c.spawn((kit.print(name), Transform::from_xyz(0.0, 0.1, 0.0), ChildOf(root)));

    let mut put = |g: Geo, rgb: [u8; 3], at: Transform| {
        let m = kit.mats.add(crate::look::plastic(rgb, 0.22));
        c.spawn((kit.solid(g, &m), at, ChildOf(root)));
    };
    let ball = |r: f32, squash: f32, dent: f32| -> Geo {
        let ring = |i: i32| {
            let a = i as f32 / 28.0 * std::f32::consts::PI;
            let x = a.sin();
            // pushed in around the stem
            let y = -a.cos() * squash * (1.0 - dent * (-x * x * 9.0).exp());
            (x * r, y * r + r * squash)
        };
        // the mold seam sits at the widest spot
        let mut p: Vec<_> = (0..=28).map(ring).collect();
        p.insert(15, (r * 1.012, r * squash + 0.12));
        p[14].1 -= 0.12;
        Geo::lathe(&p, 48)
    };
    let stem = |top: f32| Geo::tube(&[vec3(0.0, top - 2.0, 0.0), vec3(0.3, top + 2.0, 0.0), vec3(1.6, top + 5.0, 0.4)], 0.7, 10);
    let leaf = |y: f32| Geo::rbox(vec3(9.0, 0.7, 4.6), 0.34).xf(Transform::from_xyz(5.6, y, 0.8).with_rotation(Quat::from_euler(EulerRot::YXZ, 0.5, 0.0, 0.35)));
    let (brown, green) = ([96, 62, 38], [58, 150, 62]);
    let apple = Transform::from_xyz(-97.0, 0.0, 4.0).with_rotation(Quat::from_rotation_y(0.4));
    put(ball(14.0, 0.9, 0.24), [206, 34, 38], apple);
    put(stem(20.5), brown, apple);
    put(leaf(24.5), green, apple);
    let orange = Transform::from_xyz(94.0, 0.0, 4.0).with_rotation(Quat::from_rotation_y(-0.7));
    put(ball(13.5, 0.96, 0.06), [244, 128, 22], orange);
    put(Geo::lathe(&[(2.4, 24.9), (2.2, 25.7), (0.0, 25.9)], 10), green, orange);
    // two halves of a banana that got glued together
    let arc: Vec<Vec3> = (0..=20)
        .map(|i| {
            let a = (i as f32 / 20.0 - 0.5) * 2.1;
            vec3(a.sin() * 25.0, 0.0, a.cos() * 25.0)
        })
        .collect();
    let at = Transform::from_xyz(121.0, 5.6, -14.0).with_rotation(Quat::from_rotation_y(0.5));
    put(Geo::tube(&arc[0..21], 5.55, 20), [250, 208, 40], at);
    for (i, r) in [(0, 0.35), (20, 0.6)] {
        let dir = (arc[i] - arc[if i == 0 { 1 } else { 19 }]).normalize();
        let start = arc[i] - dir;
        let turn = Quat::from_rotation_arc(Vec3::Y, dir);
        let tip = Geo::lathe(&[(5.6, 0.0), (5.2, 1.6), (3.9, 3.6), (2.2, 5.2), (2.0 * r + 0.8, 6.0 + 5.0 * r), (0.0, 6.2 + 5.0 * r)], 20);
        put(tip.xf(Transform::from_translation(start).with_rotation(turn)), if i == 0 { [250, 208, 40] } else { [120, 128, 40] }, at);
    }
    // cherries
    for (x, z) in [(-123.0, 12.0), (-117.0, -6.0)] {
        let t = Transform::from_xyz(x, 0.0, z);
        put(ball(6.4, 0.94, 0.14), [150, 14, 34], t);
        let bow = vec3(-126.0, 3.0, -21.0) - vec3(x, 0.0, z);
        put(Geo::tube(&(0..=10).map(|i| { let u = i as f32 / 10.0; vec3(0.0, 10.4, 0.0).lerp(bow, u) + Vec3::Y * (u * (1.0 - u) * 26.0) }).collect::<Vec<_>>(), 0.5, 8), green, t);
    }
}

/// foam pad, model and label. no kind means the plus
fn tile(c: &mut Commands, kit: &mut Kit, root: Entity, row: Row, i: usize, kind: Option<Kind>, name: &str) {
    let foam = kit.look.foam.clone();
    let t = c
        .spawn((
            Tile { row, i },
            Pick { c: vec3(0.0, 14.0, 0.0), h: vec3(29.0, 14.0, 31.0) },
            Transform::default(),
            Visibility::default(),
            ChildOf(root),
        ))
        .id();
    c.spawn((kit.solid(Geo::rbox(vec3(50.0, 6.0, 38.0), 1.6).at(0.0, 3.0, -8.0), &foam), ChildOf(t)));
    let model = c
        .spawn((Model { row, i, lift: 0.0, spin: 0.0 }, Transform::from_xyz(0.0, 6.0, -8.0), Visibility::default(), ChildOf(t)))
        .id();
    match kind {
        Some(kind) => {
            let (mid, half) = kind.bounds(4);
            let size = (30.0 / (half.max_element() * 2.0)).min(3.6);
            let at = Transform::from_translation(vec3(-mid.x, 0.0, -mid.z) * size).with_scale(Vec3::splat(size));
            let part = c.spawn((at, Visibility::default(), ChildOf(model))).id();
            dress(c, kit, part, kind, 4);
        }
        None => {
            let green = kit.paint([44, 168, 92]);
            let mut plus = Geo::rbox(vec3(27.0, 8.0, 8.5), 1.8);
            plus.add(Geo::rbox(vec3(8.5, 8.0, 27.0), 1.8));
            c.spawn((kit.solid(plus.at(0.0, 5.0, 0.0), &green), ChildOf(model)));
        }
    }
    let mut label = Canvas::new(60.0, 8.0, 14.0);
    let size = (72.0 / name.chars().count().max(1) as f32).min(4.0);
    label.text(name, 30.0, 4.0, size, [232, 234, 236], false);
    c.spawn((kit.print(label), Transform::from_xyz(0.0, 0.08, 19.0), ChildOf(t)));
}

/// refill the saves belt from disk
pub fn build(mut menu: ResMut<Menu>, mut c: Commands, mut kit: Kit, roots: Query<(Entity, &RowRoot)>, tiles: Query<(Entity, &Tile)>) {
    if menu.built {
        return;
    }
    menu.built = true;
    menu.saves = saves::list(&saves::folder());
    tiles.iter().filter(|t| t.1.row == Row::Saves).for_each(|t| c.entity(t.0).despawn());
    let Some((root, _)) = roots.iter().find(|r| r.1.0 == Row::Saves) else { return };
    tile(&mut c, &mut kit, root, Row::Saves, 0, None, "new save");
    for (i, (_, s)) in menu.saves.iter().enumerate() {
        tile(&mut c, &mut kit, root, Row::Saves, i + 1, Some(s.icon), &s.name);
    }
    let count = menu.saves.len() + 1;
    let b = &mut menu.belts[Row::Saves as usize];
    b.count = count;
    b.goal = b.goal.min((count - 1) as f32 * PITCH);
}

pub fn run(
    time: Res<Time>,
    ptr: Res<Ptr>,
    keys: Res<ButtonInput<KeyCode>>,
    window: Single<&Window>,
    mut menu: ResMut<Menu>,
    mut typing: ResMut<Typing>,
    tiles: Query<(&Tile, &Pick, &GlobalTransform)>,
    mut fade: ResMut<Fade>,
    mut screen: ResMut<Screen>,
    mut pending: ResMut<Pending>,
    mut current: ResMut<Current>,
    mut ui: ResMut<Ui>,
    mut sfx: MessageWriter<Sfx>,
    mut cam: Single<&mut Transform, With<Camera3d>>,
) {
    let dt = time.delta_secs();
    let m = &mut *menu;
    m.blink += dt;
    let inbox = std::mem::take(&mut typing.inbox);
    let size = vec2(window.width(), window.height());
    let button = m.middle().and_then(|_| DOS.iter().enumerate().find(|(i, _)| do_rect(*i, size).contains(ptr.pos))).map(|b| b.1.0);
    // no picking while something is on its way out
    if let Some((i, t)) = &mut m.dying {
        *t += dt / 0.22;
        if *t >= 1.0 {
            if let Err(e) = saves::remove(&m.saves[*i - 1].0) {
                error!("couldnt delete it: {e}");
            }
            m.dying = None;
            m.built = false;
        }
    }
    let zooming = matches!(m.phase, Phase::Zoom { .. }) || m.dying.is_some() || !m.built;

    // what the mouse is on
    let hit = ptr.ray.filter(|_| !zooming && button.is_none()).and_then(|ray| {
        tiles
            .iter()
            .filter(|t| t.0.row == Row::Saves || m.phase == Phase::Naming)
            .filter_map(|(t, p, at)| ray_box(&ray, at, p).map(|d| (d, t.row, t.i)))
            .min_by(|a, b| a.0.total_cmp(&b.0))
    });
    let at = ptr.on_plane(BELT_Y);
    let row_under = at.map(|p| if p.y > CENTER.y + GAP * 0.5 && m.phase == Phase::Naming { Row::Icons } else { Row::Saves });

    // drag, wheel and arrow keys move a belt. while naming the saves belt holds still
    let mut clicked = None;
    if !zooming {
        let naming = m.phase == Phase::Naming;
        if ptr.pressed && button.is_none() {
            m.pressed = Some(ptr.pos);
            if let (Some(p), Some(r)) = (at, row_under) && (r == Row::Icons) == naming {
                m.belts[r as usize].grab = Some(p.x);
            }
        }
        for b in &mut m.belts {
            if let (Some(from), Some(p)) = (b.grab, at) {
                b.offset -= p.x - from;
                b.grab = Some(p.x);
                b.goal = b.offset;
            }
        }
        if ptr.released {
            if m.pressed.take().is_some_and(|p| p.distance(ptr.pos) < 8.0) {
                clicked = hit.map(|h| (h.1, h.2));
            }
            for b in &mut m.belts {
                if b.grab.take().is_some() {
                    b.goal = b.picked() as f32 * PITCH;
                }
            }
        }
        let live = &mut m.belts[if naming { Row::Icons } else { Row::Saves } as usize];
        let steps = keys.just_pressed(KeyCode::ArrowRight) as i32 as f32
            - keys.just_pressed(KeyCode::ArrowLeft) as i32 as f32
            - if ptr.wheel.abs() > 0.4 { ptr.wheel.signum() } else { ptr.wheel };
        if steps != 0.0 {
            let max = live.count.saturating_sub(1) as f32 * PITCH;
            live.goal = (live.goal + steps * PITCH).clamp(0.0, max);
        }
    }
    for b in &mut m.belts {
        let before = (b.offset / PITCH).round();
        if b.grab.is_none() {
            b.offset = b.offset.lerp(b.goal, 1.0 - (-dt * 14.0).exp());
        }
        if (b.offset / PITCH).round() != before {
            sfx.write(Sfx::Tray);
        }
    }

    match m.phase.clone() {
        Phase::Browse => {
            // enter opens whatever is in the middle
            if inbox.contains(&'\n') && !zooming {
                clicked = Some((Row::Saves, m.belts[0].picked()));
            }
            if ptr.cancel && !m.sure && !zooming {
                fade.a = 1.0;
                *screen = Screen::Title;
                sfx.write(Sfx::Back);
                return;
            }
            let chosen = m.middle();
            let mut todo = button.filter(|_| ptr.pressed);
            if keys.just_pressed(KeyCode::Delete) {
                todo = Some(Do::Delete);
            }
            if ptr.pressed && todo != Some(Do::Delete) || steps_away(&keys, &ptr) || ptr.cancel {
                m.sure = false;
            }
            if let (Some(i), Some(what)) = (chosen, todo) {
                let (path, save) = m.saves[i].clone();
                match what {
                    Do::Open => clicked = Some((Row::Saves, i + 1)),
                    Do::Edit => {
                        m.phase = Phase::Naming;
                        m.editing = Some(i);
                        m.name = save.name;
                        let icon = Kind::TRAY.iter().position(|k| std::mem::discriminant(k) == std::mem::discriminant(&save.icon) && k.name() == save.icon.name());
                        m.belts[1].goal = icon.unwrap_or(0) as f32 * PITCH;
                        sfx.write(Sfx::Pick);
                    }
                    Do::Copy => {
                        let mut twin = save;
                        twin.name = next_name(&twin.name, &m.saves);
                        match saves::write(&saves::new_path(&saves::folder()), &twin) {
                            Ok(()) => m.belts[0].goal = PITCH,
                            Err(e) => error!("couldnt copy {}: {e}", path.display()),
                        }
                        m.built = false;
                        sfx.write(Sfx::Pick);
                    }
                    Do::Delete if m.sure => {
                        m.sure = false;
                        m.dying = Some((i + 1, 0.0));
                        sfx.write(Sfx::Bin);
                    }
                    Do::Delete => {
                        m.sure = true;
                        sfx.write(Sfx::Detent);
                    }
                }
            }
            match clicked {
                Some((Row::Saves, 0)) => {
                    m.phase = Phase::Naming;
                    m.name.clear();
                    m.editing = None;
                    m.belts[0].goal = 0.0;
                    sfx.write(Sfx::Pick);
                }
                Some((Row::Saves, i)) => {
                    m.phase = Phase::Zoom { t: 0.0, i };
                    sfx.write(Sfx::Mode);
                }
                _ => {}
            }
        }
        Phase::Naming => {
            let mut go = clicked == Some((Row::Saves, m.editing.map_or(0, |i| i + 1)));
            for ch in inbox {
                match ch {
                    '\n' => go = true,
                    '\u{8}' => drop(m.name.pop()),
                    c if !c.is_control() && m.name.chars().count() < NAME_MAX => m.name.push(c),
                    _ => continue,
                }
                m.blink = 0.0;
                sfx.write(Sfx::Detent);
            }
            if let Some((Row::Icons, i)) = clicked {
                m.belts[1].goal = i as f32 * PITCH;
                sfx.write(Sfx::Pick);
            }
            if ptr.cancel {
                m.phase = Phase::Browse;
                sfx.write(Sfx::Back);
            } else if go && m.name.trim().is_empty() {
                sfx.write(Sfx::Nope);
            } else if go && let Some(i) = m.editing {
                let (path, save) = &mut m.saves[i];
                save.name = m.name.trim().to_string();
                save.icon = Kind::TRAY[m.belts[1].picked()];
                if let Err(e) = saves::touch_up(path, save) {
                    error!("couldnt rename it: {e}");
                }
                m.phase = Phase::Browse;
                m.built = false;
                sfx.write(Sfx::Mode);
            } else if go {
                m.phase = Phase::Zoom { t: 0.0, i: 0 };
                sfx.write(Sfx::Mode);
            }
        }
        Phase::Zoom { t, i } => {
            let t = t + dt / 0.45;
            m.phase = Phase::Zoom { t, i };
            // black just before we would fly through the model
            fade.a = ((t - 0.35) / 0.55).clamp(0.0, 1.0);
            if t >= 1.0 {
                let (path, save) = if i == 0 {
                    let save = Save::new(m.name.trim().to_string(), Kind::TRAY[m.belts[1].picked()]);
                    let path = saves::new_path(&saves::folder());
                    if let Err(e) = saves::write(&path, &save) {
                        error!("couldnt create the save: {e}");
                    }
                    (path, save)
                } else {
                    m.saves[i - 1].clone()
                };
                *current = Current { path: Some(path), on_disk: Some(save.clone()), ..default() };
                pending.0 = Some(save);
                *screen = Screen::Bench;
                *m = Menu { belts: std::mem::take(&mut m.belts), ..default() };
                m.belts[0].goal = 0.0;
                m.belts[0].offset = 0.0;
                return;
            }
        }
    }

    // both belts have to fit once the icons come out
    let want = (m.phase == Phase::Naming || matches!(m.phase, Phase::Zoom { i: 0, .. })) as u8 as f32;
    m.icons_out = m.icons_out.lerp(want, 1.0 - (-dt * 10.0).exp());
    m.back = m.back.lerp(0.0, 1.0 - (-dt * 9.0).exp());
    let out = m.icons_out;
    let wide = (1.6 / (window.width() / window.height().max(1.0))).max(1.0);
    let mut view = View {
        focus: CENTER + vec2(0.0, out * GAP * 0.35),
        dist: (325.0 + out * 60.0) * wide,
        yaw: 0.0,
        pitch: 0.95,
    };
    let near = View { focus: CENTER + vec2(0.0, -8.0), dist: 34.0, yaw: 0.0, pitch: 0.7 };
    let mix = |a: View, b: View, k: f32| View {
        focus: a.focus.lerp(b.focus, k),
        dist: a.dist.lerp(b.dist, k),
        yaw: 0.0,
        pitch: a.pitch.lerp(b.pitch, k),
    };
    view = mix(view, near, m.back);
    if let Phase::Zoom { t, i } = m.phase {
        let x = i as f32 * PITCH - m.belts[0].offset;
        view = mix(view, View { focus: near.focus + vec2(x, 0.0), ..near }, t * t * (3.0 - 2.0 * t));
    }
    cam.set_if_neq(view.transform());

    let hint = match m.phase {
        Phase::Browse if m.sure => "click delete again to really delete it",
        Phase::Browse => "pick a save, or start a new one. scroll or drag for more, esc goes back",
        Phase::Naming if m.editing.is_some() => "type a name, scroll to pick an icon, then enter. esc goes back",
        Phase::Naming => "type a name, scroll to pick an icon, then enter or click the plus. esc goes back",
        Phase::Zoom { .. } => "",
    };
    ui.set_if_neq(Ui { hint: hint.into(), ..default() });
}

pub fn draw(
    time: Res<Time>,
    menu: Res<Menu>,
    ptr: Res<Ptr>,
    screen: Res<Screen>,
    mut roots: Query<(&RowRoot, &mut Transform, &mut Visibility)>,
    mut tiles: Query<(&Tile, &Pick, &GlobalTransform, &mut Transform, &mut Visibility), Without<RowRoot>>,
    mut cleats: Query<(&RowCleat, &ChildOf, &mut Transform), (Without<RowRoot>, Without<Tile>)>,
    mut models: Query<(&mut Model, &mut Transform), (Without<RowRoot>, Without<Tile>, Without<RowCleat>)>,
    mut sign: Single<&mut Transform, (With<Sign>, Without<RowRoot>, Without<Tile>, Without<RowCleat>, Without<Model>)>,
) {
    // out of the way of the name box
    sign.set_if_neq(Transform::from_xyz(CENTER.x, 0.0, CENTER.y - 74.0 - menu.icons_out * 90.0));
    let on = *screen == Screen::Menu;
    for (r, mut t, mut v) in &mut roots {
        let (z, shown) = match r.0 {
            Row::Saves => (0.0, on),
            Row::Icons => (GAP + (1.0 - menu.icons_out) * 130.0, on && menu.icons_out > 0.01),
        };
        t.set_if_neq(Transform::from_xyz(CENTER.x, 0.0, CENTER.y + z));
        v.set_if_neq(if shown { Visibility::Inherited } else { Visibility::Hidden });
    }
    if !on {
        return;
    }
    let mut hover = None;
    for (tile, pick, at, mut t, mut v) in &mut tiles {
        let x = tile.i as f32 * PITCH - menu.belts[tile.row as usize].offset;
        let dying = menu.dying.filter(|d| tile.row == Row::Saves && d.0 == tile.i);
        let left = dying.map_or(1.0, |d| (1.0 - d.1).clamp(0.001, 1.0));
        t.set_if_neq(Transform::from_xyz(x, BELT_Y, 0.0).with_scale(Vec3::splat(left)));
        // long lists dont need drawing past the edges
        v.set_if_neq(if x.abs() < 480.0 { Visibility::Inherited } else { Visibility::Hidden });
        if ptr.ray.is_some_and(|r| ray_box(&r, at, pick).is_some()) {
            hover = Some((tile.row, tile.i));
        }
    }
    for (cleat, parent, mut t) in &mut cleats {
        let Ok((r, ..)) = roots.get(parent.0) else { continue };
        let len = CLEATS as f32 * PITCH;
        let x = (cleat.0 as f32 + 0.5) * PITCH - menu.belts[r.0 as usize].offset;
        t.set_if_neq(Transform::from_xyz((x + len * 0.5).rem_euclid(len) - len * 0.5, BELT_Y + 0.3, 0.0));
    }
    let dt = time.delta_secs();
    for (mut m, mut t) in &mut models {
        let chosen = match m.row {
            Row::Icons => menu.belts[1].picked() == m.i,
            Row::Saves => menu.belts[0].picked() == m.i && menu.phase == Phase::Browse,
        };
        let up = chosen || hover == Some((m.row, m.i));
        if !up && m.lift < 0.001 {
            continue;
        }
        m.lift = m.lift.lerp(up as u8 as f32, 1.0 - (-dt * 12.0).exp());
        if up {
            m.spin += dt * 1.3;
        } else {
            // settle back facing forward
            m.spin = m.spin.rem_euclid(std::f32::consts::TAU) * (-dt * 9.0).exp();
        }
        *t = Transform::from_xyz(0.0, 6.0 + m.lift * 7.0, -8.0)
            .with_rotation(Quat::from_rotation_y(m.spin))
            .with_scale(Vec3::splat(1.0 + m.lift * 0.1));
    }
}

fn steps_away(keys: &ButtonInput<KeyCode>, ptr: &Ptr) -> bool {
    keys.any_just_pressed([KeyCode::ArrowLeft, KeyCode::ArrowRight]) || ptr.wheel != 0.0
}

/// blinky, blinky 2, blinky 3
fn next_name(name: &str, saves: &[(PathBuf, Save)]) -> String {
    let base = name.trim_end_matches(|c: char| c.is_ascii_digit()).trim_end();
    let base: String = if base.is_empty() { name } else { base }.chars().take(NAME_MAX - 4).collect();
    (2..).map(|n| format!("{base} {n}")).find(|n| saves.iter().all(|s| s.1.name != *n)).unwrap()
}

#[derive(Component)]
pub struct Bar;

#[derive(Component)]
pub struct About;

#[derive(Component)]
pub struct DoButton(usize);

pub fn draw_bar(
    menu: Res<Menu>,
    screen: Res<Screen>,
    ptr: Res<Ptr>,
    window: Single<&Window>,
    mut bar: Single<&mut Visibility, With<Bar>>,
    mut about: Single<&mut Text, With<About>>,
    mut buttons: Query<(&DoButton, &mut BackgroundColor, &Children)>,
    mut inks: Query<&mut TextColor>,
    time: Res<Time>,
    mut last: Local<(PathBuf, String, u64)>,
) {
    let on = menu.middle().filter(|_| *screen == Screen::Menu);
    bar.set_if_neq(if on.is_some() { Visibility::Inherited } else { Visibility::Hidden });
    let Some((path, save)) = on.map(|i| &menu.saves[i]) else { return };
    let key = (path.clone(), save.name.clone(), time.elapsed_secs() as u64 / 10);
    if *last != key {
        *last = key;
        about.set_if_neq(Text(format!("{}, {}, {}", save.name, save.about(), ago(path))));
    }
    for (b, mut color, kids) in &mut buttons {
        let over = do_rect(b.0, vec2(window.width(), window.height())).contains(ptr.pos);
        let c = match (DOS[b.0].0, over) {
            (Do::Delete, _) if menu.sure => theme::BAD,
            (Do::Open, false) => theme::ON,
            (Do::Open, true) => Color::WHITE,
            (_, true) => theme::HOVER,
            _ => theme::BACK,
        };
        color.set_if_neq(BackgroundColor(c));
        if let Ok(mut i) = inks.get_mut(kids[0]) {
            i.set_if_neq(TextColor(theme::ink_on(c)));
        }
    }
}

/// going back to the menu, waits for the screen to go black
#[derive(Resource, Default)]
pub struct Leaving(pub bool);

pub fn leave(
    time: Res<Time>,
    window: Single<&Window>,
    ptr: Res<Ptr>,
    mut leaving: ResMut<Leaving>,
    mut fade: ResMut<Fade>,
    mut screen: ResMut<Screen>,
    mut mode: ResMut<Mode>,
    mut menu: ResMut<Menu>,
    mut bridge: ResMut<crate::play::Bridge>,
    mut bench: Bench,
    mut sfx: MessageWriter<Sfx>,
) {
    if ptr.pressed && back_rect(window.width()).contains(ptr.pos) && !leaving.0 {
        leaving.0 = true;
        sfx.write(Sfx::Mode);
    }
    if !leaving.0 {
        return;
    }
    fade.a = (fade.a + time.delta_secs() / 0.22).min(1.0);
    if fade.a >= 1.0 {
        bench.store();
        // stop the sim, nobody is watching
        *bridge = default();
        *mode = Mode::Edit;
        leaving.0 = false;
        *screen = Screen::Menu;
        menu.back = 1.0;
        menu.built = false;
    }
}

pub const BACK_W: f32 = 80.0;

/// the saves button, just left of edit and play
pub fn back_rect(w: f32) -> Rect {
    let x = crate::toolbar(w).min.x - 8.0;
    Rect { min: vec2(x - BACK_W, 14.0), max: vec2(x, 14.0 + crate::TOOLBAR.y) }
}

#[derive(Component)]
pub struct NameBox;

pub fn hud(mut c: Commands, mut fonts: ResMut<Assets<Font>>) {
    let font = fonts.add(Font::from_bytes(FONT.to_vec()));
    let ink = TextColor(theme::INK);
    let text = |size: f32| TextFont { font: font.clone().into(), font_size: bevy::text::FontSize::Px(size), ..default() };
    c.spawn((
        Bar,
        Visibility::Hidden,
        Node {
            width: percent(100),
            bottom: px(66),
            position_type: PositionType::Absolute,
            flex_direction: FlexDirection::Column,
            align_items: AlignItems::Center,
            row_gap: px(10),
            ..default()
        },
    ))
    .with_children(|c| {
        c.spawn((
            Node { padding: UiRect::axes(px(12), px(5)), border: theme::line(), ..default() },
            theme::framed(theme::BACK),
        ))
        .with_child((About, Text::default(), text(15.0), ink));
        c.spawn(Node { column_gap: px(8), ..default() }).with_children(|c| {
            for (i, (_, name)) in DOS.iter().enumerate() {
                c.spawn((
                    DoButton(i),
                    Node {
                        width: px(DO_SIZE.x),
                        height: px(DO_SIZE.y),
                        align_items: AlignItems::Center,
                        justify_content: JustifyContent::Center,
                        border: theme::line(),
                        ..default()
                    },
                    theme::framed(Color::NONE),
                ))
                .with_child((Text::new(*name), text(15.0), ink));
            }
        });
    });
    c.spawn((
        NameBox,
        Visibility::Hidden,
        Node { width: percent(100), top: px(12), position_type: PositionType::Absolute, justify_content: JustifyContent::Center, ..default() },
    ))
    .with_children(|c| {
        c.spawn((
            Node { min_width: px(320), padding: UiRect::axes(px(22), px(12)), justify_content: JustifyContent::Center, border: theme::line(), ..default() },
            theme::framed(theme::BACK),
        ))
        .with_child((
            Text::default(),
            text(22.0),
            ink,
        ));
    });
}

pub fn draw_name(
    menu: Res<Menu>,
    screen: Res<Screen>,
    root: Single<(&mut Visibility, &Children), With<NameBox>>,
    kids: Query<&Children>,
    mut texts: Query<&mut Text>,
) {
    let (mut vis, inner) = root.into_inner();
    let on = *screen == Screen::Menu && menu.naming();
    vis.set_if_neq(if on { Visibility::Inherited } else { Visibility::Hidden });
    if on
        && let Ok(k) = kids.get(inner[0])
        && let Ok(mut t) = texts.get_mut(k[0])
    {
        t.set_if_neq(Text(menu.name_box()));
    }
}
