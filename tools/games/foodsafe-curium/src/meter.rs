//! the multimeter. volts and waves while the power is on, ohms and diodes while its off

use crate::Mode;
use crate::bench::hang;
use crate::dial::Pen;
use crate::edit::{Pick, Placed, Ptr, Target};
use crate::gadgets;
use crate::job::{Desk, Job, half, local};
use crate::grain::Grain;
use crate::look::{Canvas, plastic};
use crate::parts::{Kit, THICK, si};
use crate::play::{Bridge, netlist};
use crate::probe::Reading;
use crate::shapes::Geo;
use crate::slab::{Ink, MAT, Marks, Pose, Slab, inside, on_board};
use crate::sound::Sfx;
use crate::tools::Tool;
use bevy::platform::collections::HashMap;
use bevy::prelude::*;
use crate::ui;
use bevy::text::FontSize;
use pcb::{At, Step};
use sim::{Circuit, Part};
use std::f32::consts::FRAC_PI_2;

/// what a tip is touching
#[derive(Clone, Copy, PartialEq, Debug, serde::Serialize, serde::Deserialize)]
pub enum Tip {
    /// from the top you touch the leg, from the back the copper around it
    Leg(u32, usize, At),
    Hole(At),
    Trace(Step),
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Rest {
    Ohms(f64),
    /// forward volts
    Diode(f64),
    Open,
}

#[derive(Resource, Default)]
pub struct Meter {
    /// red and black, and if they came from the back
    tips: [Option<(Tip, bool)>; 2],
    big: String,
    small: String,
    wave: Vec<f32>,
    /// what the resistance was worked out for
    known: Option<([Option<(Tip, bool)>; 2], Rest)>,
}

impl Meter {
    pub fn text(&self) -> String {
        format!("{} | {}", self.big, self.small.replace('\n', " | "))
    }
}

/// what the mouse would touch
pub fn find(job: &Job, p: Vec2, flipped: bool) -> Option<Tip> {
    let b = job.board.as_ref()?;
    let holes = b.holes.iter().map(|h| (local(b, h.at).distance(p) - h.pad(), h.at)).filter(|h| h.0 < 0.5);
    if let Some((_, at)) = holes.min_by(|a, b| a.0.total_cmp(&b.0)) {
        let leg = job.leg_near(local(b, at), 0.1).filter(|_| !flipped);
        return Some(leg.map_or(Tip::Hole(at), |(id, k, _)| Tip::Leg(id, k, at)));
    }
    let c = p + half(b);
    b.trace_near(if flipped { pcb::BOTTOM } else { pcb::TOP }, c.x, c.y, 0.35).map(|t| Tip::Trace(t.1))
}

pub fn alive(job: &Job, t: Tip) -> bool {
    let Some(b) = &job.board else { return false };
    match t {
        Tip::Leg(id, k, at) => job.part(id).is_some_and(|p| p.holes.get(k) == Some(&at)),
        Tip::Hole(at) => b.holes.iter().any(|h| h.at == at),
        Tip::Trace(s) => b.traces.iter().any(|t| !t.burnt.contains(&s) && t.steps().contains(&s)),
    }
}

pub fn spot(job: &Job, t: Tip) -> Vec2 {
    let b = job.board.as_ref().unwrap();
    match t {
        Tip::Leg(_, _, at) | Tip::Hole(at) => local(b, at),
        Tip::Trace(s) => (local(b, s.1) + local(b, s.2)) * 0.5,
    }
}

fn name(job: &Job, t: Tip) -> String {
    let leg = |id: u32, k: usize| job.part(id).map(|p| format!("{} {}", p.kind.name(), p.kind.leg_names()[k]));
    match t {
        Tip::Leg(id, k, _) => leg(id, k).unwrap_or_default(),
        Tip::Hole(at) => match job.parts.iter().find_map(|p| Some((p.id, p.holes.iter().position(|h| *h == at)?))) {
            Some((id, k)) => format!("copper at {}", leg(id, k).unwrap_or_default()),
            None => "a hole".into(),
        },
        Tip::Trace(_) => "a trace".into(),
    }
}

/// like a real one: a little current through whatever is between the tips
pub fn rest(job: &Job, a: Tip, b: Tip) -> Option<Rest> {
    let links: HashMap<u32, gadgets::Link> = job
        .parts
        .iter()
        .map(|p| {
            let l = gadgets::Link::default();
            l.lock().unwrap().dead = p.burnt.contains(&true);
            (p.id, l)
        })
        .collect();
    let n = netlist(job, &links, 0.0, 0.0);
    let node = |t: Tip| match t {
        Tip::Leg(id, k, _) => n.legs.get(&id)?.get(k).copied(),
        Tip::Hole(at) => n.copper.node(at),
        Tip::Trace(s) => n.copper.step_node(s),
    };
    let (a, b) = (node(a)?, node(b)?);
    if a == b {
        return Some(Rest::Ohms(0.0));
    }
    let test = |volts: f64, ohms: f64| {
        let mut parts = n.parts.clone();
        // the supply is off, so its not there
        parts[0] = Part::Resistor { a: 0, b: 0, ohms: 1.0 };
        parts.push(Part::Drive { a, b, volts, ohms });
        let at = parts.len() - 1;
        // steps this long have every capacitor charged right away
        let mut c = Circuit::new(n.nodes, parts, 1000.0);
        for p in &job.parts {
            for (k, _) in p.burnt.iter().enumerate().filter(|b| *b.1) {
                if let Some(i) = n.index.get(&p.id) {
                    c.set_burnt(i + k);
                }
            }
        }
        (0..12).for_each(|_| c.step());
        let v = c.across(at).unwrap_or(0.0);
        (v, ohms * v / (volts - v).max(1e-12))
    };
    let (_, mut ohms) = test(0.4, 1e3);
    if ohms > 1e5 {
        ohms = test(0.4, 1e6).1;
    }
    if ohms > 5e3 {
        // something that gets easier with more volts is a diode
        let (v, more) = test(3.2, 2e3);
        if more < ohms * 0.5 && v < 3.1 {
            return Some(Rest::Diode(v));
        }
    }
    // backwards diodes leak about 10M
    Some(if ohms > 9e6 { Rest::Open } else { Rest::Ohms(ohms.max(0.0)) })
}

fn hertz(f: f32) -> String {
    let f = f as f64;
    if f < 10.0 { format!("{f:.2} Hz") } else { si(f, "Hz") }
}

/// the big number and the line under it
fn live(r: &Reading) -> (String, String) {
    let big = format!("{:.2} V", if r.volts.abs() < 0.005 { 0.0 } else { r.volts });
    let mut s = String::new();
    if r.hi - r.lo > 0.05 {
        s = format!("{:.2} to {:.2} V", r.lo, r.hi);
        if r.hz > 0.0 {
            s += &format!("\n{}, high {:.0}% of the time", hertz(r.hz), r.duty * 100.0);
        }
    }
    (big, s)
}

pub fn run(
    (mode, tool, pose): (Res<Mode>, Res<Tool>, Res<Pose>),
    desk: Res<Desk>,
    bridge: Res<Bridge>,
    slab: Single<&Transform, With<Slab>>,
    placed: Query<(Entity, &Placed)>,
    mut ptr: ResMut<Ptr>,
    mut marks: ResMut<Marks>,
    mut m: ResMut<Meter>,
    mut sfx: MessageWriter<Sfx>,
) {
    if *tool != Tool::Meter {
        if m.tips != [None; 2] || !m.big.is_empty() {
            *m = default();
            bridge.probe.lock().unwrap().on = None;
        }
        return;
    }
    let job = &desk.job;
    for i in 0..2 {
        if m.tips[i].is_some_and(|t| !alive(job, t.0)) {
            m.tips[i] = None;
        }
    }
    let at = on_board(&ptr, &slab, desk.flipped).filter(|p| !pose.moving(&desk) && inside(job, *p));
    if let Some(t) = at.and_then(|p| find(job, p, desk.flipped)) {
        marks.0.push((spot(job, t), if matches!(t, Tip::Trace(_)) { 0.5 } else { 0.95 }, Ink::White));
        for (i, hit) in [ptr.pressed, ptr.cancel].into_iter().enumerate() {
            if hit {
                m.tips[i] = Some((t, desk.flipped));
                sfx.write(Sfx::Plug);
            }
        }
        // buttons stay pressable everywhere else
        if ptr.pressed || ptr.cancel {
            (ptr.pressed, ptr.cancel) = (false, false);
        }
    }

    let (big, small, wave);
    if *mode == Mode::Play && bridge.running() {
        let node = |t: Tip| match t {
            Tip::Leg(id, k, at) => bridge.node(at, Some((placed.iter().find(|p| p.1.id == id)?.0, k))),
            Tip::Hole(at) => bridge.node(at, None),
            Tip::Trace(s) => bridge.step_node(s),
        };
        // black is clipped to ground until you put it somewhere
        let red = m.tips[0].and_then(|t| node(t.0));
        let on = red.map(|r| (r, m.tips[1].and_then(|t| node(t.0)).unwrap_or(0)));
        let mut l = bridge.probe.lock().unwrap();
        l.on = on;
        let read = l.read.clone().filter(|_| on.is_some());
        drop(l);
        (big, small) = match (&read, on) {
            (Some(r), _) => live(r),
            (None, Some(_)) => ("...".into(), String::new()),
            _ => ("-.-- V".into(), "click something with the red tip".into()),
        };
        wave = read.filter(|r| r.hi - r.lo > 0.05).map(|r| r.wave).unwrap_or_default();
        m.known = None;
    } else {
        let mut text = ("---".to_string(), "left click puts the red tip down, right click the black one".to_string());
        if let [Some(a), Some(b)] = m.tips {
            if desk.is_changed() || m.known.is_none_or(|k| k.0 != m.tips) {
                let new = rest(job, a.0, b.0).unwrap_or(Rest::Open);
                if matches!(new, Rest::Ohms(o) if o < 30.0) && m.known.is_none_or(|k| k.0 != m.tips || k.1 != new) {
                    sfx.write(Sfx::Beep);
                }
                m.known = Some((m.tips, new));
            }
            text = match m.known.unwrap().1 {
                Rest::Ohms(o) if o < 30.0 => (si((o * 1e3).round() / 1e3, "Ω"), "connected".into()),
                Rest::Ohms(o) => (si(o, "Ω"), String::new()),
                Rest::Diode(v) => (format!("{v:.2} V"), "a diode, red is its + side".into()),
                Rest::Open => ("open".into(), "not connected, or only the other way around".into()),
            };
        }
        (big, small, wave) = (text.0, text.1, vec![]);
    }
    let who = |i: usize| m.tips[i].map(|t| name(job, t.0));
    let black = who(1).unwrap_or_else(|| if *mode == Mode::Play { "ground".into() } else { "nowhere".into() });
    let small = format!("red on {}, black on {black}\n{small}", who(0).unwrap_or("nowhere".into()));
    if m.big != big || m.small != small || m.wave != wave {
        (m.big, m.small, m.wave) = (big, small, wave);
    }
}

// ---- the thing on the desk

const AT: Vec3 = vec3(111.0, MAT, 34.0);
const SIZE: Vec3 = vec3(25.0, 7.0, 44.0);

#[derive(Component)]
pub struct Screen;
/// 0 is red
#[derive(Component)]
pub struct Stick {
    i: usize,
    cable: Entity,
    drawn: Vec3,
}

/// probes are 34 long, tip at the origin and standing up
const LONG: f32 = 34.0;

pub fn setup(mut c: Commands, mut kit: Kit) {
    let (black, steel) = (kit.look.black.clone(), kit.look.steel.clone());
    let yellow = kit.rough(Grain::Rubber, 26.0, plastic([222, 160, 20], 0.5));
    let root = c
        .spawn((
            Target::Meter,
            Pick { c: vec3(0.0, SIZE.y * 0.5, 0.0), h: SIZE * 0.5 },
            Transform::from_translation(AT - Vec3::Y * MAT),
            Visibility::default(),
        ))
        .id();
    c.spawn((kit.shade(vec2(SIZE.x, SIZE.z) * 0.5, 2.4, 7.0, 0.6), Transform::from_xyz(0.0, 0.08, 0.0), ChildOf(root)));
    let mut put = |c: &mut Commands, g: Geo, m: &Handle<StandardMaterial>| c.spawn((kit.solid(g, m), ChildOf(root))).id();
    put(&mut c, Geo::rbox(SIZE, 2.4).at(0.0, SIZE.y * 0.5, 0.0), &yellow);
    put(&mut c, Geo::rbox(vec3(SIZE.x - 3.4, 0.8, SIZE.z - 4.0), 0.35).at(0.0, SIZE.y, 0.0), &black);
    let mut knob = Geo::lathe(&[(5.4, 0.0), (5.2, 1.5), (4.8, 1.9), (0.0, 1.9)], 36);
    knob.add(Geo::rbox(vec3(1.5, 1.2, 9.6), 0.5).at(0.0, 2.2, 0.0));
    put(&mut c, knob.at(0.0, SIZE.y + 0.3, 5.0), &black);
    put(&mut c, Geo::rbox(vec3(0.5, 0.1, 3.0), 0.04).at(0.0, SIZE.y + 3.15, 2.4), &steel);
    let mut ink = Canvas::new(SIZE.x - 4.0, SIZE.z - 5.0, 20.0);
    let grey = [205, 208, 212];
    for (s, x, y) in [("V", 3.4, 24.6), ("Ω", 17.6, 24.6), ("HZ", 3.4, 29.0), ("OFF", 10.5, 32.0)] {
        ink.text(s, x, y - 1.6, 1.2, grey, false);
    }
    ink.text("COM", 5.5, 34.6, 0.9, grey, false);
    ink.text("VΩ", 15.5, 34.6, 0.9, grey, false);
    let ink = kit.print(ink);
    c.spawn((ink, Transform::from_xyz(0.0, SIZE.y + 0.44, 0.0), ChildOf(root)));
    let lcd = kit.mats.add(StandardMaterial { reflectance: 0.5, ..plastic([255, 255, 255], 0.08) });
    let plane = Plane3d::new(Vec3::Y, vec2(LCD.x, LCD.y) * 0.5).mesh().build();
    c.spawn((Screen, Mesh3d(kit.meshes.add(plane)), MeshMaterial3d(lcd), Transform::from_xyz(0.0, SIZE.y + 0.46, -12.6), ChildOf(root)));

    for i in 0..2 {
        let paint = kit.paint(if i == 0 { [160, 12, 14] } else { [24, 24, 26] });
        let g = Geo::lathe(&[(2.1, 0.0), (2.1, 5.0), (1.5, 6.5), (0.0, 6.5)], 20);
        c.spawn((kit.solid(g, &paint), Transform::from_translation(jack(i)).with_rotation(Quat::from_rotation_x(FRAC_PI_2))));
        let (at, turn) = idle(i);
        let end = c.spawn((Transform::from_translation(at).with_rotation(turn).with_scale(Vec3::splat(FAT)), Visibility::default())).id();
        c.spawn((kit.solid(Geo::lathe(&[(0.0, 0.0), (0.45, 1.2), (0.6, 7.0), (0.6, 9.0)], 14), &steel), ChildOf(end)));
        let grip = [(0.0, 8.0), (1.2, 8.0), (1.5, 10.0), (3.2, 11.0), (3.2, 12.2), (2.1, 13.2), (2.3, 40.0), (1.6, 45.0), (1.4, 48.0), (0.0, 48.0)];
        c.spawn((kit.solid(Geo::lathe(&grip, 26), &paint), ChildOf(end)));
        let cable = c.spawn(kit.solid(Geo::default(), &paint)).id();
        c.entity(end).insert(Stick { i, cable, drawn: Vec3::MAX });
    }
}

/// size of the probes
const FAT: f32 = LONG / 48.0;
const LCD: Vec2 = vec2(18.0, 9.0);

/// where the leads plug into the meter
fn jack(i: usize) -> Vec3 {
    AT + vec3(if i == 0 { 5.0 } else { -5.0 }, 2.4, SIZE.z * 0.5 - 0.5)
}

/// lying on the desk next to it
fn idle(i: usize) -> (Vec3, Quat) {
    let to = vec3(-0.35, 0.0, -1.0).normalize();
    (vec3(99.0 + i as f32 * 7.0, 2.4, 98.0), Quat::from_rotation_arc(Vec3::Y, to))
}

pub fn show(
    time: Res<Time>,
    (m, desk, tool, pose): (Res<Meter>, Res<Desk>, Res<Tool>, Res<Pose>),
    slab: Single<&Transform, (With<Slab>, Without<Stick>)>,
    mut sticks: Query<(&mut Stick, &mut Transform), Without<Slab>>,
    lcd: Single<&MeshMaterial3d<StandardMaterial>, With<Screen>>,
    mut last: Local<Option<String>>,
    mut c: Commands,
    mut kit: Kit,
) {
    let k = 1.0 - (-time.delta_secs() * 22.0).exp();
    for (mut s, mut t) in &mut sticks {
        let i = s.i;
        let goal = m.tips[i].filter(|t| alive(&desk.job, t.0) && t.1 == desk.flipped && !pose.moving(&desk)).map(|(t, back)| {
            let p = spot(&desk.job, t);
            // legs stick out a bit on the back
            let up = if back { -THICK - 0.9 } else if matches!(t, Tip::Leg(..)) { 0.6 } else { 0.1 };
            // leaning apart so they dont poke each other
            let other = m.tips[1 - i].map_or(if i == 0 { f32::MIN } else { f32::MAX }, |o| spot(&desk.job, o.0).x);
            let right = if p.x == other { i == 0 } else { p.x > other };
            let lean = Quat::from_rotation_z(if right { -0.5 } else { 0.4 }) * Quat::from_rotation_x(0.55);
            (slab.transform_point(vec3(p.x, up, p.y)), lean)
        });
        let (at, turn) = goal.unwrap_or_else(|| idle(i));
        let at = if t.translation.distance(at) < 0.02 { at } else { t.translation.lerp(at, k) };
        let turn = if t.rotation.angle_between(turn) < 0.003 { turn } else { t.rotation.slerp(turn, k) };
        t.set_if_neq(Transform::from_translation(at).with_rotation(turn).with_scale(Vec3::splat(FAT)));
        let end = at + turn * Vec3::Y * LONG;
        if s.drawn == end {
            continue;
        }
        s.drawn = end;
        let half = desk.job.board.as_ref().map_or(Vec2::splat(-1.0), half);
        let top = pose.surface();
        let floor = |p: Vec2| if (p - crate::slab::CENTER).abs().cmplt(half + 1.0).all() { top } else { MAT };
        let path = hang(jack(i) + Vec3::Z * 6.0, Vec3::Z, end, turn * Vec3::NEG_Y, 0.0, 0.9, floor);
        c.entity(s.cable).insert(Mesh3d(kit.meshes.add(Geo::tube(&crate::shapes::fillet(&path, 1.0), 0.9, 10).skin())));
    }

    let text = if *tool == Tool::Meter { m.big.clone() } else { String::new() };
    if last.as_ref() == Some(&text) {
        return;
    }
    let mut s = Canvas::new(LCD.x, LCD.y, 14.0);
    s.rect(0.0, 0.0, LCD.x, LCD.y, if text.is_empty() { [96, 104, 92] } else { [168, 186, 150] });
    s.text(&text, LCD.x * 0.5, LCD.y * 0.5, if text.chars().count() > 7 { 2.4 } else { 3.2 }, [26, 32, 26], false);
    let img = kit.images.add(s.image());
    if let Some(mut m) = kit.mats.get_mut(&lcd.0) {
        m.base_color_texture = Some(img);
    }
    *last = Some(text);
}

#[derive(Component)]
pub struct Panel;

/// same numbers in the corner, for when youre zoomed in
pub fn draw(m: Res<Meter>, tool: Res<Tool>, screen: Res<crate::Screen>, pen: Res<Pen>, old: Query<Entity, With<Panel>>, mut c: Commands) {
    if !(m.is_changed() || tool.is_changed() || screen.is_changed()) {
        return;
    }
    old.iter().for_each(|e| c.entity(e).despawn());
    if *tool != Tool::Meter || *screen != crate::Screen::Bench {
        return;
    }
    let ink = ui::INK;
    let font = |s: f32| TextFont { font: pen.0.clone().into(), font_size: FontSize::Px(s), ..default() };
    c.spawn((
        Panel,
        Node {
            position_type: PositionType::Absolute,
            left: px(8),
            top: px(ui::TOP + 8.0),
            width: px(250),
            padding: UiRect::all(px(14)),
            row_gap: px(6),
            flex_direction: FlexDirection::Column,
            border: UiRect::all(px(1)),
            border_radius: BorderRadius::all(px(ui::ROUND)),
            ..default()
        },
        BackgroundColor(ui::BACK),
        BorderColor::all(ui::LINE),
    ))
    .with_children(|c| {
        c.spawn((Text::new(m.big.clone()), font(32.0), TextColor(ink)));
        c.spawn((Text::new(m.small.trim_end().to_string()), font(12.0), TextColor(ink.with_alpha(0.7))));
        let (lo, hi) = m.wave.iter().fold((f32::MAX, f32::MIN), |a, v| (a.0.min(*v), a.1.max(*v)));
        if m.wave.is_empty() || hi - lo < 0.02 {
            return;
        }
        const H: f32 = 64.0;
        let w = 222.0 / m.wave.len() as f32;
        c.spawn((Node { width: px(222), height: px(H + 6.0), ..default() }, BackgroundColor(ui::FIELD))).with_children(|c| {
            let y = |v: f32| 3.0 + (hi - v) / (hi - lo) * (H - 2.0);
            let mut was = m.wave[0];
            for (i, v) in m.wave.iter().enumerate() {
                // joined up with the one before
                let (a, b) = (y(was.max(*v)), y(was.min(*v)));
                was = *v;
                c.spawn((
                    Node { position_type: PositionType::Absolute, left: px(i as f32 * w), top: px(a), width: px(w.max(1.0) + 0.4), height: px(b - a + 2.0), ..default() },
                    BackgroundColor(ui::INK),
                ));
            }
        });
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::job::Fitted;
    use crate::parts::{Kind, Tint};
    use pcb::{Board, TOP};

    #[test]
    fn ohms_with_the_power_off() {
        let mut b = Board::new(80, 60);
        let holes = |k: Kind| match k {
            Kind::Resistor(_) => vec![(10, 10), (26, 10)],
            Kind::Led(_) => vec![(34, 10), (38, 10)],
            Kind::Fuse(_) => vec![(10, 30), (26, 30)],
            _ => vec![(40, 30), (48, 30)],
        };
        let kinds = [Kind::Resistor(4700.0), Kind::Led(Tint::Red), Kind::Fuse(1.0), Kind::Ceramic(100e-9)];
        for h in kinds.iter().flat_map(|k| holes(*k)) {
            b.drill(h).unwrap();
        }
        let path = b.route(b.end(TOP, (26, 10)), b.end(TOP, (34, 10)), 0.25, TOP).unwrap();
        b.lay(path.clone(), 0.25);
        let mut j = Job { board: Some(b), ..default() };
        let ids = kinds.map(|k| {
            let mut f = Fitted::new(k, holes(k), 0);
            f.solder.fill(1.0);
            j.put(f)
        });
        let leg = |i: usize, k: usize| Tip::Leg(ids[i], k, holes(kinds[i])[k]);
        let Some(Rest::Ohms(r)) = rest(&j, leg(0, 0), leg(0, 1)) else { panic!() };
        assert!((r - 4700.0).abs() < 10.0, "{r}");
        // along the trace
        let Some(Rest::Ohms(r)) = rest(&j, leg(0, 1), leg(1, 0)) else { panic!() };
        assert!((0.001..0.1).contains(&r), "{r}");
        let Some(Rest::Diode(v)) = rest(&j, leg(1, 0), leg(1, 1)) else { panic!() };
        assert!((1.4..2.0).contains(&v), "{v}");
        assert_eq!(rest(&j, leg(1, 1), leg(1, 0)), Some(Rest::Open));
        assert_eq!(rest(&j, leg(3, 0), leg(3, 1)), Some(Rest::Open));
        assert_eq!(rest(&j, leg(0, 0), leg(2, 0)), Some(Rest::Open));
        let Some(Rest::Ohms(r)) = rest(&j, leg(2, 0), leg(2, 1)) else { panic!() };
        assert!(r < 1.0, "{r}");
        j.part_mut(ids[2]).unwrap().burnt = vec![true];
        assert_eq!(rest(&j, leg(2, 0), leg(2, 1)), Some(Rest::Open));
        // a joint nobody soldered: the leg and the copper around it arent the same thing
        j.part_mut(ids[0]).unwrap().solder[0] = 0.0;
        assert_eq!(rest(&j, leg(0, 0), Tip::Hole((10, 10))), Some(Rest::Open));
        assert_eq!(rest(&j, leg(0, 1), Tip::Hole((26, 10))), Some(Rest::Ohms(0.0)));
    }
}
