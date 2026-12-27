//! two channel oscilloscope. it sits in the sim loop, so it sees every single step

use crate::bench::{PSU, PSU_SIZE, hang};
use crate::edit::{Hand, Hover, Pick, Placed, Ptr, Target};
use crate::job::{Desk, half, local};
use crate::look::{Canvas, plastic, texture};
use crate::meter::{Tip, alive, find, spot};
use crate::parts::{Kit, THICK, knob, si};
use crate::play::Bridge;
use crate::shapes::{Geo, fillet};
use crate::slab::{CENTER, Ink, MAT, Marks, Pose, Slab, inside, on_board};
use crate::sound::Sfx;
use crate::{Mode, Screen, ui};
use ab_glyph::{Font as _, FontRef, PxScale, ScaleFont};
use bevy::prelude::*;
use serde::{Deserialize, Serialize};
use sim::runner::Brain;
use sim::{Circuit, Part};
use std::collections::VecDeque;
use std::f32::consts::{PI, TAU};
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::{Arc, Mutex};

// ---- the part that measures

/// seconds per division
const TIMES: [f64; 17] = [5e-6, 1e-5, 2e-5, 5e-5, 1e-4, 2e-4, 5e-4, 1e-3, 2e-3, 5e-3, 1e-2, 2e-2, 5e-2, 0.1, 0.2, 0.5, 1.0];
const VOLTS: [f64; 11] = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0];
/// a normal x10 probe
pub const PROBE_OHMS: f64 = 10e6;
/// most points on the screen
const N: usize = 600;
const DIVS: Vec2 = vec2(10.0, 8.0);

/// what the front panel is set to, goes into the save
#[derive(Clone, Copy, PartialEq, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct Panel {
    time: usize,
    volts: [usize; 2],
    /// volts to trigger at, None finds the middle by itself
    level: Option<f64>,
}

impl Default for Panel {
    fn default() -> Self {
        Self { time: 7, volts: [6, 6], level: None }
    }
}

impl Panel {
    pub fn check(mut self) -> Self {
        self.time = self.time.min(TIMES.len() - 1);
        self.volts = self.volts.map(|v| v.min(VOLTS.len() - 1));
        self.level = self.level.filter(|l| l.is_finite());
        self
    }
}

#[derive(Clone, Copy, Default)]
struct Setup {
    /// circuit node of each probe
    at: [Option<usize>; 2],
    span: f64,
    level: Option<f64>,
}

#[derive(Clone, Copy, Default, Debug, PartialEq)]
pub struct Stats {
    pub min: f64,
    pub max: f64,
    pub avg: f64,
    pub hz: Option<f64>,
    pub duty: Option<f64>,
}

/// lowest and highest seen during one point of the trace
type Dot = [(f32, f32); 2];

#[derive(Default)]
struct Shared {
    setup: Setup,
    wave: Vec<Dot>,
    /// how many points fill the screen
    full: usize,
    locked: bool,
    level: f64,
    stats: [Stats; 2],
    version: u32,
}

#[derive(Clone, Default)]
pub struct Link {
    shared: Arc<Mutex<Shared>>,
    /// goes up when the front panel changed
    knob: Arc<AtomicU32>,
}

/// running min, max and edges of one channel
#[derive(Clone, Copy)]
struct Meter {
    lo: f64,
    hi: f64,
    sum: f64,
    n: u64,
    /// middle of the last window, edges are counted around it
    mid: f64,
    swing: f64,
    high: bool,
    first: Option<f64>,
    last: f64,
    edges: u32,
    up: f64,
    /// time spent high between the first and last edge
    up_done: f64,
}

impl Meter {
    fn new(mid: f64, swing: f64, high: bool) -> Self {
        Self { lo: f64::MAX, hi: f64::MIN, sum: 0.0, n: 0, mid, swing, high, first: None, last: 0.0, edges: 0, up: 0.0, up_done: 0.0 }
    }

    /// true on a rising edge
    fn feed(&mut self, v: f64, t: f64, dt: f64) -> bool {
        self.lo = self.lo.min(v);
        self.hi = self.hi.max(v);
        self.sum += v;
        self.n += 1;
        if self.high {
            self.up += dt;
        }
        let gap = (self.swing * 0.12).max(1e-3);
        if self.high && v < self.mid - gap {
            self.high = false;
        } else if !self.high && v > self.mid + gap {
            self.high = true;
            if self.first.is_none() {
                self.first = Some(t);
                self.up = 0.0;
            } else {
                self.edges += 1;
                self.up_done = self.up;
            }
            self.last = t;
            return true;
        }
        false
    }

    fn stats(&self) -> Stats {
        let time = self.first.map_or(0.0, |f| self.last - f);
        let ok = self.edges > 0 && time > 0.0;
        Stats {
            min: self.lo,
            max: self.hi,
            avg: self.sum / self.n.max(1) as f64,
            hz: ok.then(|| self.edges as f64 / time),
            duty: ok.then(|| self.up_done / time),
        }
    }
}

pub struct Scope {
    link: Link,
    /// what each probe is wired to in the circuit
    probe: [usize; 2],
    seen: u32,
    set: Setup,
    dots: VecDeque<Dot>,
    now: Dot,
    filled: f64,
    /// points left until the screen is full, once it triggered
    after: Option<usize>,
    since: f64,
    t: f64,
    meters: [Meter; 2],
    stats: [Stats; 2],
    window: f64,
    high: bool,
}

const EMPTY: Dot = [(f32::MAX, f32::MIN); 2];

impl Scope {
    /// adds its probes to the circuit
    pub fn new(link: Link, parts: &mut Vec<Part>) -> Self {
        let probe = [parts.len(), parts.len() + 1];
        for _ in 0..2 {
            parts.push(Part::Drive { a: sim::GND, b: sim::GND, volts: 0.0, ohms: PROBE_OHMS });
        }
        let m = Meter::new(0.0, 0.0, false);
        Self {
            link,
            probe,
            seen: u32::MAX,
            set: default(),
            dots: default(),
            now: EMPTY,
            filled: 0.0,
            after: None,
            since: 0.0,
            t: 0.0,
            meters: [m; 2],
            stats: default(),
            window: 0.0,
            high: true,
        }
    }

    fn publish(&mut self, full: usize, locked: bool, level: f64) {
        let mut s = self.link.shared.lock().unwrap();
        let skip = self.dots.len().saturating_sub(full);
        s.wave.clear();
        s.wave.extend(self.dots.iter().skip(skip));
        (s.full, s.locked, s.level, s.stats) = (full, locked, level, self.stats);
        s.version += 1;
        self.since = 0.0;
        self.after = None;
    }
}

impl Brain for Scope {
    fn step(&mut self, c: &mut Circuit) {
        let knob = self.link.knob.load(Ordering::Relaxed);
        if knob != self.seen {
            self.seen = knob;
            let new = self.link.shared.lock().unwrap().setup;
            if new.at != self.set.at {
                for (p, at) in self.probe.iter().zip(new.at) {
                    if let Part::Drive { a, .. } = &mut c.parts[*p] {
                        *a = at.unwrap_or(sim::GND);
                    }
                }
                c.set_dt(c.dt());
                self.meters = [Meter::new(0.0, 0.0, false); 2];
                self.stats = default();
                self.window = 0.0;
            }
            self.set = new;
            self.dots.clear();
            (self.now, self.filled, self.after, self.since) = (EMPTY, 0.0, None, 0.0);
        }
        if self.set.at == [None; 2] {
            return;
        }
        let dt = c.dt();
        self.t += dt;
        self.since += dt;
        let v = self.probe.map(|p| c.across(p).unwrap_or(0.0));

        // numbers for the bottom line, a fresh set a few times a second
        for k in 0..2 {
            self.meters[k].feed(v[k], self.t, dt);
        }
        self.window += dt;
        if self.window > (self.set.span * 2.0).clamp(0.05, 1.0) {
            self.window = 0.0;
            for k in 0..2 {
                self.stats[k] = self.meters[k].stats();
                let s = self.stats[k];
                self.meters[k] = Meter::new((s.min + s.max) * 0.5, s.max - s.min, self.meters[k].high);
            }
        }

        let source = self.set.at[0].is_none() as usize;
        let s = self.stats[source];
        let level = self.set.level.unwrap_or((s.min + s.max) * 0.5);
        let gap = ((s.max - s.min) * 0.05).max(2e-3);
        let mut rose = false;
        if self.high && v[source] < level - gap {
            self.high = false;
        } else if !self.high && v[source] >= level {
            self.high = true;
            rose = true;
        }

        for k in 0..2 {
            let d = &mut self.now[k];
            *d = (d.0.min(v[k] as f32), d.1.max(v[k] as f32));
        }
        let full = ((self.set.span / dt).round() as usize).clamp(2, N);
        let each = self.set.span / full as f64;
        self.filled += dt;
        if rose && self.after.is_none() && self.dots.len() >= full / 2 && self.set.span < ROLL {
            self.after = Some(full / 2);
        }
        if self.filled < each * 0.999 {
            return;
        }
        self.filled = (self.filled - each).max(0.0);
        self.dots.push_back(self.now);
        self.now = EMPTY;
        while self.dots.len() > full {
            self.dots.pop_front();
        }
        if self.set.span >= ROLL {
            // slow ones scroll by instead of waiting
            if self.since > 0.03 {
                self.publish(full, true, level);
            }
        } else if let Some(left) = &mut self.after {
            *left -= 1;
            if *left == 0 {
                self.publish(full, true, level);
                self.dots.clear();
            }
        } else if self.since > (self.set.span * 2.5).max(0.05) {
            // nothing to lock on to, show it anyway
            self.publish(full, false, level);
        }
    }
}

const ROLL: f64 = 0.9;

// ---- the thing on the desk

pub type Tips = [Option<(Tip, bool)>; 2];

#[derive(Resource, Default)]
pub struct Bench {
    pub panel: Panel,
    /// what the probes touch, and if thats on the back
    pub tips: Tips,
    pub link: Link,
    /// copy of the screen in the corner
    pub big: bool,
    turned: Option<(usize, f32)>,
    drag: Option<(usize, Option<Vec2>)>,
    sent: Option<([Option<usize>; 2], Panel, bool)>,
}

impl Bench {
    pub fn with(panel: Panel, tips: Tips) -> Self {
        Self { panel, tips, ..default() }
    }
}

#[derive(Component)]
pub struct Probe {
    idx: usize,
    /// hovering here while its dragged
    held: Option<Vec3>,
    cable: Entity,
    drawn: (Vec3, Vec3),
    aim: Vec3,
}

#[derive(Component)]
pub struct Turn(usize);

#[derive(Resource)]
pub struct Glass {
    mat: Handle<StandardMaterial>,
    pic: Handle<Image>,
    shown: Option<(u32, Panel, bool, [bool; 2])>,
    wait: f32,
}

/// size of it on top of the supply
const FAT: f32 = 0.66;

/// stacked on the supply, on the left so theres room for the probes
fn place() -> Transform {
    PSU * Transform::from_xyz(-12.0, PSU_SIZE.y * 0.5 + SIZE.y * FAT * 0.5 + 0.6, 6.0).with_scale(Vec3::splat(FAT))
}

const SIZE: Vec3 = vec3(88.0, 50.0, 24.0);
const SCREEN: Vec2 = vec2(52.0, 34.0);
const TRACE: [[u8; 3]; 2] = [[255, 214, 60], [70, 200, 255]];

/// lying next to it
fn rest(i: usize) -> (Vec3, Vec3) {
    (PSU.transform_point(vec3(26.0 + i as f32 * 8.0, PSU_SIZE.y * 0.5 + 1.9, 24.0)), PSU.rotation * Vec3::Z)
}

fn socket(i: usize) -> Vec3 {
    place().transform_point(vec3(SIZE.x * 0.5 + 6.0, -8.0 + i as f32 * 14.0, -2.0))
}

/// highest thing under a cable
fn floor(p: Vec2) -> f32 {
    let half = PSU_SIZE * 0.5 * PSU.scale.x;
    if (p.x - PSU.translation.x).abs() > half.x {
        return MAT;
    }
    let edge = |y: f32, z: f32| PSU.translation + PSU.rotation * vec3(0.0, y * half.y, z * half.z);
    let (back, front, foot) = (edge(1.0, -1.0), edge(1.0, 1.0), edge(-1.0, 1.0));
    let slope = |a: Vec3, b: Vec3| a.y + (b.y - a.y) * (p.y - a.z) / (b.z - a.z);
    if (back.z..front.z).contains(&p.y) {
        slope(back, front)
    } else if (front.z..foot.z).contains(&p.y) {
        slope(front, foot).max(MAT)
    } else {
        MAT
    }
}

pub fn setup(mut c: Commands, mut kit: Kit) {
    let root = c.spawn((place(), Visibility::default())).id();
    let up = Quat::from_rotation_x(PI * 0.5);
    let front = SIZE.z * 0.5;
    let shell = kit.rough(crate::grain::Grain::Plastic, 18.0, plastic([196, 197, 196], 0.5));
    let (dark, steel, black, tin) = (kit.look.panel.clone(), kit.look.steel.clone(), kit.look.black.clone(), kit.look.tin.clone());
    let put = |c: &mut Commands, kit: &mut Kit, g: Geo, m: &Handle<StandardMaterial>| {
        c.spawn((kit.solid(g, m), Transform::default(), ChildOf(root))).id()
    };
    let mut body = Geo::rbox(SIZE, 3.2);
    for x in [-1.0, 1.0] {
        body.add(Geo::rbox(vec3(5.0, SIZE.y + 2.0, SIZE.z + 2.0), 2.4).at(x * (SIZE.x * 0.5 - 1.4), 0.0, 0.0));
    }
    put(&mut c, &mut kit, body, &shell);
    put(&mut c, &mut kit, Geo::rbox(vec3(80.0, 44.0, 1.6), 0.7).at(0.0, 0.0, front), &dark);
    let glass = kit.look.glass.clone();
    put(&mut c, &mut kit, Geo::rbox(vec3(SCREEN.x + 3.0, SCREEN.y + 3.0, 1.2), 0.5).at(-11.0, 2.5, front + 0.7), &glass);

    let pic = kit.images.add(picture(&Panel::default(), None, [false; 2]));
    let mat = kit.mats.add(StandardMaterial {
        emissive_texture: Some(pic.clone()),
        emissive: LinearRgba::WHITE * 130.0,
        depth_bias: 100.0,
        reflectance: 0.6,
        ..plastic([3, 3, 4], 0.08)
    });
    c.spawn((
        Mesh3d(kit.meshes.add(Plane3d::new(Vec3::Y, SCREEN * 0.5))),
        MeshMaterial3d(mat.clone()),
        Transform::from_xyz(-11.0, 2.5, front + 1.36).with_rotation(up),
        Target::Scope,
        Pick { c: Vec3::ZERO, h: vec3(SCREEN.x * 0.5, 1.0, SCREEN.y * 0.5) },
        bevy::light::NotShadowCaster,
        ChildOf(root),
    ));
    c.insert_resource(Glass { mat, pic, shown: None, wait: 0.0 });

    let mut ink = Canvas::new(SIZE.x, SIZE.y, 16.0);
    let grey = [196, 198, 200];
    let mut write = |s: &str, x: f32, y: f32, size: f32, col: [u8; 3]| ink.text(s, SIZE.x * 0.5 + x, SIZE.y * 0.5 - y, size, col, false);
    for (i, (name, x, y)) in KNOBS.into_iter().enumerate() {
        write(name, x, y - 6.4, 1.05, if i == 1 || i == 2 { TRACE[i - 1] } else { grey });
        let k = knob(&mut c, &mut kit, if i == 0 { 4.4 } else { 3.6 }, 5.0, 20);
        c.entity(k).insert((
            Turn(i),
            Target::Dial(i),
            Pick { c: vec3(0.0, 2.5, 0.0), h: vec3(4.8, 3.0, 4.8) },
            Transform::from_xyz(x, y, front + 0.8).with_rotation(up),
            ChildOf(root),
        ));
    }
    write("AUTO", 34.0, -10.7, 1.05, grey);
    let ink = kit.print(ink);
    c.spawn((ink, Transform::from_xyz(0.0, 0.0, front + 0.83).with_rotation(up), ChildOf(root)));
    let white = kit.paint([236, 236, 234]);
    c.spawn((
        kit.solid(Geo::rbox(vec3(6.4, 1.6, 3.4), 0.5), &white),
        Transform::from_xyz(34.0, -7.6, front + 1.2).with_rotation(up),
        Target::Auto,
        Pick { c: Vec3::ZERO, h: vec3(3.6, 1.6, 2.2) },
        ChildOf(root),
    ));

    for i in 0..2 {
        // bnc socket with the plug on it
        let g = Geo::lathe(&[(3.0, 0.0), (3.0, 1.0), (2.3, 1.3), (2.3, 2.0), (2.9, 2.2), (2.9, 5.0), (2.0, 5.6), (0.0, 5.6)], 28);
        c.spawn((kit.solid(g, &steel), Transform::from_xyz(SIZE.x * 0.5 + 0.6, -8.0 + i as f32 * 14.0, -2.0).with_rotation(Quat::from_rotation_z(-PI * 0.5)), ChildOf(root)));

        let (at, aim) = rest(i);
        let end = c
            .spawn((
                Transform::from_translation(at).with_rotation(Quat::from_rotation_arc(Vec3::NEG_Y, aim)).with_scale(Vec3::splat(TIP)),
                Visibility::default(),
                Target::Probe(i),
                Pick { c: vec3(0.0, 11.0, 0.0), h: vec3(2.6, 12.0, 2.6) },
            ))
            .id();
        let grip = [(0.0, 1.5), (0.5, 1.5), (0.75, 3.0), (1.5, 6.0), (1.5, 7.0), (2.3, 7.4), (2.3, 7.9), (1.6, 8.3), (1.75, 19.0), (1.1, 22.0), (0.0, 22.0)];
        c.spawn((kit.solid(Geo::lathe(&grip, 24), &black), ChildOf(end)));
        let ring = kit.paint(TRACE[i]);
        c.spawn((kit.solid(Geo::lathe(&[(1.72, 0.0), (1.9, 0.2), (1.9, 1.2), (1.75, 1.4)], 24).at(0.0, 17.0, 0.0), &ring), ChildOf(end)));
        c.spawn((kit.solid(Geo::lathe(&[(0.0, -5.0), (0.25, -4.7), (0.34, -4.2), (0.34, 1.8)], 12), &tin), ChildOf(end)));
        let cable = c.spawn(kit.solid(Geo::default(), &black)).id();
        c.entity(end).insert(Probe { idx: i, held: None, cable, drawn: default(), aim });
    }
}

/// name and place of every knob
const KNOBS: [(&str, f32, f32); 4] = [("TIME", 34.0, 14.6), ("CH1 V", 20.6, 14.6), ("CH2 V", 20.6, 1.0), ("TRIGGER", 34.0, 1.0)];

pub fn hint(t: Target, b: &Bench) -> Option<String> {
    let p = &b.panel;
    Some(match t {
        Target::Dial(0) => format!("{} per square\ndrag or scroll", si(TIMES[p.time], "s")),
        Target::Dial(k @ (1 | 2)) => format!("channel {k}, {} per square\ndrag or scroll", si(VOLTS[p.volts[k - 1]], "V")),
        Target::Dial(_) => match p.level {
            Some(l) => format!("triggers at {}\nauto puts it back in the middle", si(l, "V")),
            None => "triggers in the middle by itself\nturn it to set your own level".into(),
        },
        Target::Auto => "auto\npicks settings that fit the signal".into(),
        Target::Scope => "oscilloscope\nclick for a bigger one".into(),
        Target::Probe(i) => format!("scope probe {}\ndrag it onto a leg, a hole or a trace", i + 1),
        _ => return None,
    })
}

/// picture in the corner, above the toolbar
fn corner(w: &Window) -> Rect {
    let s = vec2(576.0, 384.0) * ((w.width() * 0.4) / 576.0).clamp(0.5, 1.3);
    let low = crate::tools::bar(vec2(w.width(), w.height())).min.y - 8.0;
    Rect::from_corners(vec2(8.0, low - s.y), vec2(8.0 + s.x, low))
}

/// the big screen is in front of everything, so it gets the mouse first
pub fn cover(mut ptr: ResMut<Ptr>, mut b: ResMut<Bench>, screen: Res<Screen>, laptop: Res<crate::laptop::Laptop>, window: Single<&Window>, mut sfx: MessageWriter<Sfx>) {
    if !b.big || *screen != Screen::Bench || laptop.big() || b.drag.is_some() || !corner(&window).contains(ptr.pos) {
        return;
    }
    ptr.ray = None;
    let turn = ptr.wheel;
    (ptr.wheel, ptr.zoom, ptr.thick, ptr.tray_scroll) = (0.0, 0.0, 0.0, 0.0);
    if turn != 0.0 {
        let mut p = b.panel;
        if ptr.shift {
            for k in 0..2 {
                // both at once when both are on
                if b.tips[k].is_some() {
                    p.volts[k] = nudge(p.volts[k], turn.signum(), VOLTS.len());
                }
            }
        } else {
            p.time = nudge(p.time, turn.signum(), TIMES.len());
        }
        if p != b.panel {
            b.panel = p;
            sfx.write(Sfx::Detent);
        }
    }
    if ptr.pressed {
        ptr.pressed = false;
        b.big = false;
        sfx.write(Sfx::ButtonUp);
    }
}

/// clockwise zooms in, like the real ones
fn nudge(i: usize, steps: f32, n: usize) -> usize {
    (i as f32 - steps).clamp(0.0, n as f32 - 1.0) as usize
}

pub fn knobs(ptr: Res<Ptr>, hover: Res<Hover>, mut b: ResMut<Bench>, mut turns: Query<(&Turn, &mut Transform)>, mut sfx: MessageWriter<Sfx>) {
    if ptr.pressed {
        match hover.target() {
            Some(Target::Dial(k)) => b.turned = Some((k, 0.0)),
            Some(Target::Scope) => {
                b.big = !b.big;
                sfx.write(Sfx::ButtonDown);
            }
            Some(Target::Auto) => {
                sfx.write(Sfx::ButtonDown);
                let fresh = {
                    let s = b.link.shared.lock().unwrap();
                    auto(&b.panel, &s.stats, s.setup.at.map(|a| a.is_some()))
                };
                b.panel = fresh;
            }
            _ => {}
        }
    }
    if !ptr.down && b.turned.is_some() {
        b.turned = None;
    }
    let move_ = match (b.turned, hover.target()) {
        (Some((k, rest)), _) => {
            let rest = rest + (ptr.delta.x - ptr.delta.y) * 0.05;
            b.turned = Some((k, rest.fract()));
            Some((k, rest.trunc()))
        }
        (None, Some(Target::Dial(k))) if ptr.wheel != 0.0 => Some((k, ptr.wheel.signum())),
        _ => None,
    };
    if let Some((k, steps)) = move_.filter(|m| m.1 != 0.0) {
        let mut p = b.panel;
        match k {
            0 => p.time = nudge(p.time, steps, TIMES.len()),
            1 | 2 => p.volts[k - 1] = nudge(p.volts[k - 1], steps, VOLTS.len()),
            _ => {
                let (level, off) = {
                    let s = b.link.shared.lock().unwrap();
                    (s.level, s.setup.at[0].is_none() as usize)
                };
                let step = VOLTS[p.volts[off]] * 0.1;
                p.level = Some((((p.level.unwrap_or(level) / step).round() + steps as f64) * step).clamp(-100.0, 100.0));
            }
        }
        if p != b.panel {
            b.panel = p;
            sfx.write(Sfx::Detent);
        }
    }
    for (t, mut at) in &mut turns {
        let a = match t.0 {
            0 => -(b.panel.time as f32) * 0.35,
            k @ (1 | 2) => -(b.panel.volts[k - 1] as f32) * 0.5,
            _ => b.panel.level.map_or(0.0, |l| (l / VOLTS[b.panel.volts[0]]) as f32 * 0.6),
        };
        at.set_if_neq(at.with_rotation(Quat::from_rotation_x(PI * 0.5) * Quat::from_rotation_y(-a % TAU)));
    }
}

/// settings that show about three periods and use the height
fn auto(p: &Panel, stats: &[Stats; 2], on: [bool; 2]) -> Panel {
    let mut new = Panel { level: None, ..*p };
    let room = if on == [true; 2] { 3.2 } else { 6.0 };
    for k in 0..2 {
        if on[k] {
            let top = stats[k].max.max(-stats[k].min).max(stats[k].max - stats[k].min);
            new.volts[k] = VOLTS.iter().position(|v| v * room >= top).unwrap_or(VOLTS.len() - 1);
        }
    }
    let hz = (0..2).filter(|k| on[*k]).find_map(|k| stats[k].hz);
    if let Some(hz) = hz {
        let want = 3.0 / hz / DIVS.x as f64;
        new.time = TIMES.iter().position(|t| *t >= want * 0.8).unwrap_or(TIMES.len() - 1);
    }
    new
}

/// probes move in both modes
pub fn drag(
    mut ptr: ResMut<Ptr>,
    (hover, hand, pose, desk): (Res<Hover>, Res<Hand>, Res<Pose>, Res<Desk>),
    slab: Single<&Transform, With<Slab>>,
    mut b: ResMut<Bench>,
    mut probes: Query<&mut Probe>,
    mut marks: ResMut<Marks>,
    mut sfx: MessageWriter<Sfx>,
) {
    for i in 0..2 {
        if b.tips[i].is_some_and(|t| !alive(&desk.job, t.0)) {
            b.tips[i] = None;
        }
    }
    if ptr.pressed
        && b.drag.is_none()
        && hand.empty()
        && let Some(Target::Probe(i)) = hover.target()
    {
        b.tips[i] = None;
        b.drag = Some((i, Some(ptr.pos)));
        ptr.pressed = false;
        sfx.write(Sfx::Pick);
    }
    let Some((i, down)) = b.drag else { return };
    let dragged = down.is_some_and(|p| p.distance(ptr.pos) > 14.0);
    let use_it = (ptr.pressed && down.is_none()) || (ptr.released && dragged);
    if ptr.released {
        b.drag = Some((i, None));
    }
    let on = on_board(&ptr, &slab, desk.flipped).filter(|p| !pose.moving(&desk) && inside(&desk.job, *p));
    let tip = on.and_then(|p| find(&desk.job, p, desk.flipped));
    if let Some(t) = tip {
        marks.0.push((spot(&desk.job, t), if matches!(t, Tip::Trace(_)) { 0.5 } else { 0.95 }, Ink::White));
    }
    let Some(mut p) = probes.iter_mut().find(|p| p.idx == i) else { return };
    let y = pose.surface();
    p.held = match tip {
        Some(t) => Some(touch(&desk, &slab, t, desk.flipped) + Vec3::Y * 2.5),
        None => ptr.on_plane(y + 6.0).map(|p| vec3(p.x, y + 6.0, p.y)).or(p.held),
    };
    if ptr.cancel || use_it {
        b.tips[i] = tip.filter(|_| !ptr.cancel).map(|t| (t, desk.flipped));
        p.held = None;
        b.drag = None;
        sfx.write(if b.tips[i].is_some() { Sfx::Plug } else { Sfx::Back });
    }
    // nobody else gets to use this click
    (ptr.pressed, ptr.cancel) = (false, false);
}

/// where the metal ends up
fn touch(desk: &Desk, slab: &Transform, t: Tip, back: bool) -> Vec3 {
    let p = spot(&desk.job, t);
    let up = if back { -THICK - 0.9 } else if matches!(t, Tip::Leg(..)) { 0.6 } else { 0.1 };
    slab.transform_point(vec3(p.x, up, p.y))
}

/// tell the sim where the probes are
pub fn sync(mut b: ResMut<Bench>, bridge: Res<Bridge>, placed: Query<(Entity, &Placed)>) {
    let at = b.tips.map(|t| match t?.0 {
        Tip::Leg(id, k, at) => bridge.node(at, Some((placed.iter().find(|p| p.1.id == id)?.0, k))),
        Tip::Hole(at) => bridge.node(at, None),
        Tip::Trace(s) => bridge.step_node(s),
    });
    let now = Some((at, b.panel, bridge.running()));
    if b.sent == now {
        return;
    }
    let fresh = b.sent.map(|s| s.2) != Some(bridge.running());
    b.sent = now;
    let mut s = b.link.shared.lock().unwrap();
    s.setup = Setup { at, span: TIMES[b.panel.time] * DIVS.x as f64, level: b.panel.level };
    if fresh || at == [None; 2] {
        s.wave.clear();
        s.stats = default();
        s.version += 1;
    }
    drop(s);
    b.link.knob.fetch_add(1, Ordering::Relaxed);
}

pub fn cables(
    time: Res<Time>,
    (b, desk, pose): (Res<Bench>, Res<Desk>, Res<Pose>),
    slab: Single<&Transform, (With<Slab>, Without<Probe>)>,
    mut c: Commands,
    mut meshes: ResMut<Assets<Mesh>>,
    mut q: Query<(&mut Probe, &mut Transform), Without<Slab>>,
) {
    let k = 1.0 - (-time.delta_secs() * 20.0).exp();
    for (mut p, mut t) in &mut q {
        let on = b.tips[p.idx].filter(|t| alive(&desk.job, t.0) && t.1 == desk.flipped && !pose.moving(&desk));
        // legs get it from the outside, so it doesnt go through the part
        let out = on.and_then(|(t, _)| {
            let Tip::Leg(id, ..) = t else { return None };
            let holes = &desk.job.part(id)?.holes;
            let b = desk.job.board.as_ref()?;
            let mid = holes.iter().map(|h| local(b, *h)).sum::<Vec2>() / holes.len() as f32;
            (spot(&desk.job, t) - mid).try_normalize()
        });
        let out = out.unwrap_or(vec2(if p.idx == 0 { -0.7 } else { 0.7 }, 0.7));
        let down = vec3(-out.x * 0.45, -1.0, -out.y * 0.45).normalize();
        let (goal, aim) = match (p.held, on) {
            (Some(at), _) => (at, down),
            // the needle is a bit longer than the origin
            (_, Some((tip, back))) => (touch(&desk, &slab, tip, back), down),
            _ => rest(p.idx),
        };
        let goal = if aim == down { goal - down * 5.0 * TIP } else { goal };
        let at = if t.translation.distance(goal) < 0.02 { goal } else { t.translation.lerp(goal, k) };
        let dir = p.aim.lerp(aim, k).normalize_or(aim);
        let dir = if dir.distance(aim) < 0.002 { aim } else { dir };
        if p.drawn == (at, dir) {
            continue;
        }
        p.drawn = (at, dir);
        p.aim = dir;
        t.translation = at;
        t.rotation = Quat::from_rotation_arc(Vec3::NEG_Y, dir);
        const R: f32 = 0.8;
        let half = desk.job.board.as_ref().map_or(Vec2::splat(-1.0), half);
        let top = pose.surface();
        let under = |p: Vec2| if (p - CENTER).abs().cmplt(half + 1.0).all() { top } else { floor(p) };
        let path = hang(socket(p.idx), PSU.rotation * Vec3::X, at, dir, 21.5 * TIP, R, under);
        c.entity(p.cable).insert(Mesh3d(meshes.add(Geo::tube(&fillet(&path, 1.0), R, 10).skin())));
    }
}

#[derive(Component)]
pub struct Corner;

/// draw the screen, thirty times a second is plenty
pub fn show(
    time: Res<Time>,
    b: Res<Bench>,
    mode: Res<Mode>,
    window: Single<&Window>,
    mut glass: ResMut<Glass>,
    mut kit: Kit,
    mut big: Query<(&mut Node, &mut ImageNode, &mut Visibility), With<Corner>>,
    mut c: Commands,
) {
    glass.wait -= time.delta_secs();
    let play = *mode == Mode::Play;
    let on = b.tips.map(|t| t.is_some());
    let s = b.link.shared.lock().unwrap();
    let key = Some((s.version, b.panel, play, on));
    if glass.shown != key && glass.wait <= 0.0 {
        glass.shown = key;
        glass.wait = 1.0 / 30.0;
        let pic = picture(&b.panel, play.then_some(&*s), on);
        // a new one every time, writing over the old one skips its small sizes
        glass.pic = kit.images.add(pic);
        if let Some(mut m) = kit.mats.get_mut(&glass.mat) {
            m.emissive_texture = Some(glass.pic.clone());
        }
    }
    drop(s);
    let r = corner(&window);
    let Ok((mut node, mut img, mut vis)) = big.single_mut() else {
        c.spawn((Corner, Node { position_type: PositionType::Absolute, border: UiRect::all(px(1)), ..default() }, BorderColor::all(ui::LINE), ImageNode::new(glass.pic.clone()), GlobalZIndex(4), Visibility::Hidden));
        return;
    };
    vis.set_if_neq(if b.big { Visibility::Inherited } else { Visibility::Hidden });
    if img.image != glass.pic {
        img.image = glass.pic.clone();
    }
    let new = Node { left: px(r.min.x), top: px(r.min.y), width: px(r.width()), height: px(r.height()), ..node.clone() };
    node.set_if_neq(new);
}

pub fn hide(mut big: Query<&mut Visibility, With<Corner>>) {
    for mut v in &mut big {
        v.set_if_neq(Visibility::Hidden);
    }
}

// ---- drawing

const W: usize = 768;
const H: usize = 512;

struct Pic {
    px: Vec<[u8; 4]>,
}

impl Pic {
    fn dot(&mut self, x: i32, y: i32, c: [u8; 3], a: f32) {
        if x < 0 || y < 0 || x >= W as i32 || y >= H as i32 {
            return;
        }
        let p = &mut self.px[y as usize * W + x as usize];
        for k in 0..3 {
            p[k] = (p[k] as f32 + (c[k] as f32 - p[k] as f32) * a.clamp(0.0, 1.0)) as u8;
        }
    }

    fn bar(&mut self, x: f32, y: f32, w: f32, h: f32, c: [u8; 3], a: f32) {
        for j in y as i32..(y + h) as i32 {
            for i in x as i32..(x + w) as i32 {
                self.dot(i, j, c, a);
            }
        }
    }

    /// returns where it ended, `right` puts that end at x
    fn text(&mut self, s: &str, x: f32, y: f32, size: f32, c: [u8; 3], right: bool) -> f32 {
        let font = FontRef::try_from_slice(ui::FACE).unwrap();
        let f = font.as_scaled(PxScale::from(size));
        let width: f32 = s.chars().map(|ch| f.h_advance(f.glyph_id(ch))).sum();
        let mut pen = if right { x - width } else { x };
        for ch in s.chars() {
            let id = f.glyph_id(ch);
            let g = id.with_scale_and_position(f.scale(), ab_glyph::point(pen, y));
            pen += f.h_advance(id);
            if let Some(o) = font.outline_glyph(g) {
                let b = o.px_bounds();
                o.draw(|i, j, a| self.dot(b.min.x as i32 + i as i32, b.min.y as i32 + j as i32, c, a));
            }
        }
        pen
    }
}

/// size of the probes
const TIP: f32 = 0.8;

fn picture(p: &Panel, live: Option<&Shared>, on: [bool; 2]) -> Image {
    let mut pic = Pic { px: vec![[3, 3, 4, 255]; W * H] };
    let (left, top, w, h) = (12.0, 34.0, W as f32 - 24.0, H as f32 - 34.0 - 74.0);
    let grey = [120, 122, 126];
    let sq = vec2(w, h) / DIVS;
    for i in 0..=10 {
        let x = left + sq.x * i as f32;
        pic.bar(x.min(left + w - 1.0), top, 1.0, h, [255; 3], if i == 5 { 0.28 } else { 0.11 });
    }
    for j in 0..=8 {
        pic.bar(left, (top + sq.y * j as f32).min(top + h - 1.0), w, 1.0, [255; 3], if j == 4 { 0.28 } else { 0.11 });
    }
    // two signals share the screen, one gets all of it
    let zero = |k: usize| if on == [true; 2] { [4.4, 0.6][k] } else { 1.0 };
    let y = |k: usize, v: f32| top + h - (zero(k) + v / VOLTS[p.volts[k]] as f32) * sq.y;
    for k in (0..2).filter(|k| on[*k]) {
        let y0 = y(k, 0.0);
        for i in 0..9 {
            pic.bar(left, y0 - 4.0 + i as f32 * 0.99, 9.0 - (i as f32 - 4.0).abs() * 2.0, 1.0, TRACE[k], 1.0);
        }
    }
    if let Some(s) = live.filter(|s| s.wave.len() > 1) {
        let step = w / (s.full - 1).max(1) as f32;
        let start = if s.wave.len() < s.full && s.locked { (s.full - s.wave.len()) as f32 * step } else { 0.0 };
        for k in (0..2).filter(|k| on[*k]).rev() {
            let at = |x: f32| {
                // span of heights at this column, joined up with the next point
                let f = ((x - start) / step).clamp(0.0, (s.wave.len() - 1) as f32);
                let (i, u) = (f as usize, f.fract());
                let (a, b) = (s.wave[i][k], s.wave[(i + 1).min(s.wave.len() - 1)][k]);
                (a.0 + (b.0 - a.0) * u, a.1 + (b.1 - a.1) * u)
            };
            for x in start as i32..w as i32 {
                let (a, b) = (at(x as f32), at(x as f32 + 1.0));
                let (lo, hi) = (a.0.min(b.0), a.1.max(b.1));
                let (y1, y2) = (y(k, hi).clamp(top, top + h), y(k, lo).clamp(top, top + h));
                if y1 == y2 && (y1 == top || y1 == top + h) {
                    continue;
                }
                let (from, to) = (y1 - 1.2, y2 + 1.2);
                for j in from.floor() as i32..=to.ceil() as i32 {
                    let cover = (to - j as f32).min(j as f32 + 1.0 - from).clamp(0.0, 1.0);
                    // steep parts are dimmer, like a real beam
                    let a = cover * (6.0 / (to - from)).clamp(0.55, 1.0);
                    pic.dot(left as i32 + x, j, TRACE[k], a);
                }
            }
        }
        // trigger level
        let src = !on[0] as usize;
        let ty = y(src, s.level as f32).clamp(top, top + h);
        for i in 0..11 {
            let n = 10.0 - (i as f32 - 5.0).abs() * 2.0;
            pic.bar(left + w - n, ty - 5.0 + i as f32, n, 1.0, [235; 3], 1.0);
        }
    }

    // top line
    let state = match live {
        None => "turn on the power",
        Some(_) if on == [false; 2] => "put a probe on something",
        Some(s) if s.wave.is_empty() => "waiting",
        Some(_) if TIMES[p.time] * DIVS.x as f64 >= ROLL => "rolling",
        Some(s) if s.locked => "triggered",
        Some(_) => "no trigger",
    };
    pic.text(state, left, 24.0, 21.0, [236; 3], false);
    pic.text(&format!("{} / square", si(TIMES[p.time], "s")), left + w, 24.0, 21.0, [236; 3], true);
    // one line per channel
    for k in 0..2 {
        let line = H as f32 - 46.0 + k as f32 * 29.0;
        let col = if on[k] { TRACE[k] } else { grey };
        pic.text(&format!("{}", k + 1), left, line, 21.0, col, false);
        pic.text(&format!("{} / sq", si(VOLTS[p.volts[k]], "V")), left + 22.0, line, 21.0, col, false);
        let Some(s) = live.filter(|s| on[k] && !s.wave.is_empty()).map(|s| s.stats[k]) else { continue };
        let round = |v: f64| if v.abs() < 5e-4 { 0.0 } else { v };
        let mut x = left + 150.0;
        let duty = s.duty.filter(|_| s.max - s.min > 0.02).map(|d| format!("{:.0}%", d * 100.0));
        let hz = s.hz.filter(|_| s.max - s.min > 0.02).map(|f| si(f, "Hz"));
        for (name, v, wide) in [
            ("pp", Some(si(round(s.max - s.min), "V")), 134.0),
            ("avg", Some(si(round(s.avg), "V")), 146.0),
            ("max", Some(si(round(s.max), "V")), 146.0),
            ("", hz, 112.0),
            ("", duty, 60.0),
        ] {
            let mid = if name.is_empty() { x } else { pic.text(name, x, line, 19.0, grey, false) + 7.0 };
            if let Some(v) = v {
                pic.text(&v, mid, line, 21.0, [226; 3], false);
            }
            x += wide;
        }
    }
    texture(W, H, pic.px, true)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// a square wave of 0 to 5 V on node 1 for this many seconds
    fn run(hz: f64, high: f64, time: usize, secs: f64, dt: f64) -> Link {
        let mut parts = vec![Part::Drive { a: 1, b: 0, volts: 0.0, ohms: 50.0 }];
        let link = Link::default();
        let mut scope = Scope::new(link.clone(), &mut parts);
        link.shared.lock().unwrap().setup = Setup { at: [Some(1), None], span: TIMES[time] * 10.0, level: None };
        link.knob.fetch_add(1, Ordering::Relaxed);
        let mut c = Circuit::new(2, parts, dt);
        for i in 0..(secs / dt) as u64 {
            let on = (i as f64 * dt * hz).fract() < high;
            c.set_drive(0, if on { 5.0 } else { 0.0 }, 50.0);
            c.step();
            scope.step(&mut c);
        }
        link
    }

    #[test]
    fn reads_a_square_wave() {
        for (hz, high, time, dt) in [(1000.0, 0.25, 7, 1e-6), (50.0, 0.5, 10, 1e-5), (20_000.0, 0.5, 2, 1e-6)] {
            let l = run(hz, high, time, 0.7, dt);
            let s = l.shared.lock().unwrap();
            let st = s.stats[0];
            assert!((st.hz.unwrap() / hz - 1.0).abs() < 0.01, "{st:?}");
            assert!((st.duty.unwrap() - high).abs() < 0.03, "{st:?}");
            assert!((st.max - 5.0).abs() < 0.01 && st.min.abs() < 0.01);
            assert!((st.avg - 5.0 * high).abs() < 0.1, "{st:?}");
            assert!(s.locked);
            // the edge sits in the middle of the screen
            let mid = s.wave.len() / 2;
            assert!(s.wave[mid - 6][0].1 < 1.0 && s.wave[mid + 6][0].0 > 4.0, "{hz}");
        }
    }

    #[test]
    fn steady_voltage_still_shows() {
        let l = run(1.0, 1.1, 7, 0.4, 1e-6);
        let s = l.shared.lock().unwrap();
        assert!(!s.locked && s.wave.len() == s.full && s.stats[0].hz.is_none());
        assert!((s.wave[5][0].0 - 5.0).abs() < 0.01);
    }

    #[test]
    fn auto_fits() {
        let s = Stats { min: 0.0, max: 5.0, avg: 2.5, hz: Some(440.0), duty: Some(0.5) };
        let p = auto(&Panel::default(), &[s; 2], [true, false]);
        assert!(VOLTS[p.volts[0]] * 6.0 >= 5.0 && VOLTS[p.volts[0]] <= 1.0);
        let periods = TIMES[p.time] * 10.0 * 440.0;
        assert!((2.0..8.0).contains(&periods), "{periods}");
    }

    #[test]
    fn broken_settings_are_fixed() {
        let p: Panel = serde_json::from_str(r#"{"time":99,"volts":[50,0]}"#).unwrap();
        let p = p.check();
        assert_eq!((p.time, p.volts), (TIMES.len() - 1, [VOLTS.len() - 1, 0]));
    }
}
