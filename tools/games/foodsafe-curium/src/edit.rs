//! input, picking, and everything you can do with your bare hands

use crate::bench::{Bin, Lead, Psu, Stock, port};
use crate::dial::Dial;
use crate::job::{Desk, Fitted, Job, cell, local};
use crate::parts::{Kind, Kit, SPAN, dress, leg_offsets, sphere, turn_quat};
use crate::play::Bridge;
use crate::saw::{self, Saw};
use crate::shapes::Geo;
use crate::slab::{self, CENTER, Ink, MAT, Marks, Pose, Slab, on_board};
use crate::sound::Sfx;
use crate::tools::{Drill, Tool};
use crate::{Mode, Screen};
use bevy::input::ButtonState as KeyState;
use bevy::input::keyboard::{Key, KeyboardInput};
use bevy::input::mouse::{AccumulatedMouseMotion, AccumulatedMouseScroll, MouseScrollUnit};
use bevy::prelude::*;
use pcb::At;

/// a component on the board, what matters about it lives in the project
#[derive(Component, Clone, Debug)]
pub struct Placed {
    pub id: u32,
    pub kind: Kind,
    pub span: f32,
}

#[derive(Component, Clone, Copy, PartialEq, Debug)]
pub enum Target {
    Part,
    Slot(usize),
    Belt,
    Bin,
    Knob(usize),
    Lead(usize),
    Saw,
    Board,
    Laptop,
    Usb(usize),
    Meter,
    /// on the supply
    Switch,
    /// oscilloscope: knobs, auto button, screen and probes
    Dial(usize),
    Auto,
    Scope,
    Probe(usize),
}

/// local box the mouse can hit
#[derive(Component)]
pub struct Pick {
    pub c: Vec3,
    pub h: Vec3,
}

/// mouse state, already sorted by what it should affect
#[derive(Resource, Default)]
pub struct Ptr {
    pub pos: Vec2,
    pub ray: Option<Ray3d>,
    pub pressed: bool,
    pub down: bool,
    pub released: bool,
    pub cancel: bool,
    pub shift: bool,
    pub zoom: f32,
    pub wheel: f32,
    /// shift and scroll
    pub thick: f32,
    pub tray_scroll: f32,
    pub belt_drag: Option<f32>,
    pub pan: Vec2,
    pub delta: Vec2,
    /// scripts drive the mouse instead of the window
    pub fake: bool,
}

impl Ptr {
    pub fn on_plane(&self, y: f32) -> Option<Vec2> {
        let r = self.ray?;
        let t = (y - r.origin.y) / r.direction.y;
        (t > 0.0).then(|| r.get_point(t)).map(|p| vec2(p.x, p.z))
    }
}

/// what the mouse is over
#[derive(Resource, Default)]
pub struct Hover {
    pub hit: Option<(Entity, Target, Vec3)>,
}

impl Hover {
    pub fn target(&self) -> Option<Target> {
        self.hit.map(|h| h.1)
    }
}

#[derive(Debug)]
pub struct Held {
    pub e: Entity,
    pub kind: Kind,
    pub rot: u8,
    pub span: f32,
    /// what the model looks like right now
    drawn: (Kind, f32),
    /// it came off the board, None if its fresh off the tray
    pub from: Option<Fitted>,
    /// undo steps there were after picking it up
    step: usize,
    /// holes it would need that arent there
    pub missing: usize,
}

#[derive(Default, Debug)]
pub enum Grip {
    #[default]
    Empty,
    Part(Held),
    Lead {
        idx: usize,
        port: Option<(u32, usize)>,
    },
    /// the whole board, once youve really dragged it
    Board { lifted: bool },
}

#[derive(Resource, Default)]
pub struct Hand {
    pub grip: Grip,
    /// where the mouse went down when this was grabbed, for drag and drop
    pub grabbed_at: Option<Vec2>,
    /// value panel, for the held part or one on the board
    pub dial: Option<Dial>,
    /// take this one off the tray
    pub fetch: Option<usize>,
    /// something the player should know, goes away by itself
    pub note: Option<(String, f32)>,
    knob: Option<(usize, f32)>,
    belt: Option<f32>,
}

impl Hand {
    pub fn say(&mut self, s: &str) {
        self.note = Some((s.into(), 2.6));
    }

    pub fn empty(&self) -> bool {
        matches!(self.grip, Grip::Empty)
    }
}

/// part dropping into its holes
#[derive(Component)]
pub struct Seat(pub f32);

/// on its way into the bin, positions are relative to the bin
#[derive(Component)]
pub struct Toss {
    pub t: f32,
    pub from: Transform,
}

const HOVER_Y: f32 = 6.0;

pub fn read_input(
    window: Single<&Window>,
    cam: Single<(&Camera, &GlobalTransform)>,
    buttons: Res<ButtonInput<MouseButton>>,
    keys: Res<ButtonInput<KeyCode>>,
    motion: Res<AccumulatedMouseMotion>,
    scroll: Res<AccumulatedMouseScroll>,
    hover: Res<Hover>,
    (mode, screen, tool): (Res<Mode>, Res<Screen>, Res<Tool>),
    mut ptr: ResMut<Ptr>,
) {
    let (cam, at) = *cam;
    let p = &mut *ptr;
    if !p.fake {
        if let Some(pos) = window.cursor_position() {
            p.delta = pos - p.pos;
            p.pos = pos;
        }
        p.pressed = buttons.just_pressed(MouseButton::Left);
        p.down = buttons.pressed(MouseButton::Left);
        p.released = buttons.just_released(MouseButton::Left);
        // some systems turn it sideways while shift is down
        let turn = if scroll.delta.y == 0.0 && keys.any_pressed([KeyCode::ShiftLeft, KeyCode::ShiftRight]) { scroll.delta.x } else { scroll.delta.y };
        p.wheel = turn * if scroll.unit == MouseScrollUnit::Line { 1.0 } else { 0.02 };
        p.pan = if buttons.pressed(MouseButton::Middle) { motion.delta } else { Vec2::ZERO };
        p.cancel = buttons.just_pressed(MouseButton::Right);
    }
    p.cancel |= keys.just_pressed(KeyCode::Escape);
    p.shift = keys.any_pressed([KeyCode::ShiftLeft, KeyCode::ShiftRight]);
    p.ray = cam.viewport_to_world(at, p.pos).ok();
    let size = vec2(window.width(), window.height());
    if *screen == Screen::Bench
        && (p.pos.y > size.y - crate::ui::FOOT || crate::tools::bar(size).contains(p.pos))
    {
        p.ray = None;
    }

    // the wheel does whatever makes sense for the thing under the mouse
    let on_tray = *mode == Mode::Edit && matches!(hover.target(), Some(Target::Belt | Target::Slot(_)));
    let on_knob = matches!(hover.target(), Some(Target::Knob(_) | Target::Dial(_)));
    // only with shift, its too easy to scroll without noticing
    let on_width = *mode == Mode::Edit && matches!(*tool, Tool::Spray | Tool::Text) && p.shift && !on_tray && !on_knob;
    p.thick = if on_width { p.wheel } else { 0.0 };
    p.tray_scroll = if on_tray { p.wheel } else { 0.0 };
    p.zoom = if on_tray || on_knob || on_width { 0.0 } else { p.wheel };
}

pub fn ray_box(ray: &Ray3d, at: &GlobalTransform, pick: &Pick) -> Option<f32> {
    let inv = at.affine().inverse();
    let (o, d) = (inv.transform_point3(ray.origin) - pick.c, inv.transform_vector3(*ray.direction));
    let (a, b) = ((-pick.h - o) / d, (pick.h - o) / d);
    let (near, far) = (a.min(b).max_element(), a.max(b).min_element());
    (near <= far && far > 0.0).then_some(near)
}

pub fn hover(
    ptr: Res<Ptr>,
    hand: Res<Hand>,
    (mode, tool): (Res<Mode>, Res<Tool>),
    desk: Res<Desk>,
    slab: Single<(Entity, &Transform), With<Slab>>,
    targets: Query<(Entity, &Target, &Pick, &GlobalTransform)>,
    mut hover: ResMut<Hover>,
) {
    let mut best: Option<(f32, Entity, Target)> = None;
    if let Some(ray) = &ptr.ray {
        let mut offer = |t: f32, e: Entity, target: Target| {
            if best.is_none_or(|b| t < b.0) {
                best = Some((t, e, target));
            }
        };
        let busy = !hand.empty();
        // a board in the hand is always closer than the bin behind it
        let carried = matches!(hand.grip, Grip::Board { .. });
        for (e, target, pick, at) in &targets {
            // dont grab the thing already in your hand
            let skip = match target {
                Target::Part | Target::Laptop | Target::Meter => busy,
                // plugs are in the way when youre working on whats under them
                Target::Lead(_) | Target::Usb(_) | Target::Probe(_) => busy || *tool != Tool::Hand,
                // tucked away
                Target::Slot(_) | Target::Belt | Target::Bin | Target::Saw => *mode == Mode::Play,
                _ => false,
            };
            if !skip && let Some(t) = ray_box(ray, at, pick) {
                offer(t, e, *target);
            }
        }
        let (e, at) = *slab;
        if let Some(p) = on_board(&ptr, at, desk.flipped).filter(|p| !carried && slab::inside(&desk.job, *p)) {
            let y = if desk.flipped { -crate::parts::THICK } else { 0.0 };
            offer(at.transform_point(vec3(p.x, y, p.y)).distance(ray.origin), e, Target::Board);
        }
    }
    hover.hit = best.map(|(t, e, target)| (e, target, ptr.ray.unwrap().get_point(t)));
}

/// where a part would land
pub struct Fit {
    pub holes: Vec<At>,
    /// not drilled yet
    pub missing: Vec<At>,
    /// something is in the way
    pub bad: Vec<At>,
}

impl Fit {
    fn free(&self) -> bool {
        self.missing.is_empty() && self.bad.is_empty()
    }
}

/// longest and shortest a resistor can be bent, in millimetres
const BEND: (f32, f32) = (7.6, 36.0);

pub fn fit(job: &Job, kind: Kind, at: Vec2, span: f32, rot: u8) -> Option<Fit> {
    let b = job.board.as_ref()?;
    let open = |h: At| b.leg_hole(h) && !job.taken(h);
    let legs = leg_offsets(kind, span, rot);
    let first = at + legs[0];
    let spots = b.holes.iter().filter(|h| !h.via && !job.taken(h.at));
    if kind.bendy() {
        // any two free holes with the mouse between them
        let all: Vec<At> = spots.map(|h| h.at).collect();
        let along = (legs[1] - legs[0]).normalize();
        let mut best: Option<(f32, [At; 2])> = None;
        for (i, a) in all.iter().enumerate() {
            for c in &all[i + 1..] {
                let (p, q) = (local(b, *a), local(b, *c));
                let d = p.distance(q);
                if d < BEND.0 || d > BEND.1 {
                    continue;
                }
                // a long one can be grabbed anywhere along it
                let off = pcb::point_gap(at.into(), p.lerp(q, 0.3).into(), p.lerp(q, 0.7).into());
                let turn = (q - p).normalize().dot(along);
                let score = off + at.distance((p + q) * 0.5) * 0.3 + (1.0 - turn.abs()) * 1.6;
                if off < 4.0 && best.is_none_or(|b| score < b.0) {
                    best = Some((score, if turn < 0.0 { [*c, *a] } else { [*a, *c] }));
                }
            }
        }
        if let Some((_, holes)) = best {
            return Some(Fit { holes: holes.to_vec(), missing: vec![], bad: vec![] });
        }
    } else {
        let mut best: Option<(f32, Vec<At>)> = None;
        for h in spots {
            let shift = local(b, h.at) - first;
            let holes: Vec<At> = legs.iter().map(|l| cell(b, at + *l + shift)).collect();
            if shift.length() < 4.6 && holes.iter().all(|h| open(*h)) && best.as_ref().is_none_or(|b| shift.length() < b.0) {
                best = Some((shift.length(), holes));
            }
        }
        if let Some((_, holes)) = best {
            return Some(Fit { holes, missing: vec![], bad: vec![] });
        }
    }
    fresh_fit(job, kind, at, span, rot)
}

/// where it would go if you drilled for it. lines up with holes that already exist
pub fn fresh_fit(job: &Job, kind: Kind, at: Vec2, span: f32, rot: u8) -> Option<Fit> {
    let b = job.board.as_ref()?;
    let open = |h: At| b.leg_hole(h) && !job.taken(h);
    let legs = leg_offsets(kind, span, rot);
    let first = at + legs[0];
    let near = b.holes.iter().filter(|h| !h.via && !job.taken(h.at)).map(|h| local(b, h.at) - first).filter(|d| d.length() < 1.3);
    let snap = near.min_by(|a, b| a.length().total_cmp(&b.length())).unwrap_or(Vec2::ZERO);
    let start = cell(b, first + snap);
    let mut f = Fit { holes: vec![], missing: vec![], bad: vec![] };
    for l in &legs {
        let h = cell(b, local(b, start) + *l - legs[0]);
        f.holes.push(h);
        if open(h) {
            continue;
        }
        if b.can_drill(h).is_ok() { f.missing.push(h) } else { f.bad.push(h) }
    }
    Some(f)
}

fn smooth(dt: f32, rate: f32) -> f32 {
    1.0 - (-dt * rate).exp()
}

/// drag or scroll the supply knobs, works in both modes
pub fn knobs(ptr: Res<Ptr>, hover: Res<Hover>, mut hand: ResMut<Hand>, mut psu: ResMut<Psu>, mut sfx: MessageWriter<Sfx>, bridge: Res<Bridge>) {
    if ptr.pressed
        && matches!(hand.grip, Grip::Empty)
        && let Some(Target::Knob(k)) = hover.target()
    {
        hand.knob = Some((k, 0.0));
    }
    if !ptr.down {
        hand.knob = None;
    }
    let (which, mut steps) = match (&mut hand.knob, hover.target()) {
        (Some((k, rest)), _) => {
            *rest += (ptr.delta.x - ptr.delta.y) * 0.2;
            let whole = rest.trunc();
            *rest -= whole;
            (*k, whole)
        }
        (None, Some(Target::Knob(k))) => (k, ptr.wheel),
        _ => return,
    };
    if steps == 0.0 {
        return;
    }
    let (value, coarse, max) = if which == 0 { (&mut 0.0, 0.5, 60.0) } else { (&mut 0.0, 0.1, 10.0) };
    *value = if which == 0 { psu.volts } else { psu.amps };
    let step = if ptr.shift { coarse / if which == 0 { 50.0 } else { 10.0 } } else { coarse };
    if hand.knob.is_none() {
        steps = steps.signum() * steps.abs().max(1.0).round();
    }
    let new = (((*value + steps * step) / step).round() * step).clamp(0.0, max);
    if new != *value {
        sfx.write(Sfx::Detent);
    }
    if which == 0 { psu.volts = new } else { psu.amps = new }
    psu.touched = 1.4;
    bridge.supply(&psu);
}

#[derive(bevy::ecs::system::SystemParam)]
pub struct World3<'w, 's> {
    leads: Query<'w, 's, &'static mut Lead>,
    parts: Query<'w, 's, (&'static Placed, &'static GlobalTransform)>,
    at: Query<'w, 's, &'static mut Transform, (Without<Lead>, Without<Slab>)>,
    slab: Single<'w, 's, &'static Transform, With<Slab>>,
    bin: Single<'w, 's, (Entity, &'static GlobalTransform), With<Bin>>,
    desk: ResMut<'w, Desk>,
    pose: ResMut<'w, Pose>,
    saw: ResMut<'w, Saw>,
    drill: ResMut<'w, Drill>,
    marks: ResMut<'w, Marks>,
    stock: Res<'w, Stock>,
    sfx: MessageWriter<'w, Sfx>,
}

pub fn edit(
    time: Res<Time>,
    ptr: Res<Ptr>,
    keys: Res<ButtonInput<KeyCode>>,
    hover: Res<Hover>,
    mode: Res<Mode>,
    mut tool: ResMut<Tool>,
    mut hand: ResMut<Hand>,
    mut w: World3,
    mut c: Commands,
    mut kit: Kit,
) {
    if let Some((_, t)) = &mut hand.note {
        *t -= time.delta_secs();
        if *t < 0.0 {
            hand.note = None;
        }
    }
    // drop when clicking again, or when letting go after a real drag
    let dragged = hand.grabbed_at.is_some_and(|p| p.distance(ptr.pos) > 14.0);
    let use_it = (ptr.pressed && hand.grabbed_at.is_none()) || (ptr.released && dragged);
    if ptr.released {
        hand.grabbed_at = None;
    }
    if *mode == Mode::Play && matches!(hand.grip, Grip::Part(_) | Grip::Board { .. }) {
        put_back(std::mem::take(&mut hand.grip), &mut w, &mut c);
    }

    let grip = std::mem::take(&mut hand.grip);
    hand.grip = match grip {
        // right click one thats already placed to change its value
        Grip::Empty if ptr.cancel && !ptr.pressed && *mode == Mode::Edit && *tool == Tool::Hand => {
            if let Some((e, Target::Part, _)) = hover.hit
                && let Ok((p, _)) = w.parts.get(e)
                && p.kind.typed_hint().is_some()
                && !p.kind.refits()
            {
                if w.desk.job.part(p.id).is_some_and(Fitted::loose) {
                    hand.dial = Some(Dial::new(Some(p.id), p.kind, ptr.pos, false));
                    w.sfx.write(Sfx::Pick);
                } else {
                    hand.say("its soldered in, desolder it first");
                    w.sfx.write(Sfx::Nope);
                }
            }
            Grip::Empty
        }
        Grip::Empty if hand.fetch.is_some() && *mode == Mode::Edit => {
            let at = ptr.on_plane(w.pose.surface() + 12.0).unwrap_or(CENTER);
            let on = Hover { hit: hand.fetch.take().map(|i| (Entity::PLACEHOLDER, Target::Slot(i), vec3(at.x, w.pose.surface() + 12.0, at.y))) };
            let grip = pick_up(&ptr, &on, &mode, &mut tool, &mut hand, &mut w, &mut c, &mut kit);
            hand.grabbed_at = None;
            grip
        }
        Grip::Empty if ptr.pressed => pick_up(&ptr, &hover, &mode, &mut tool, &mut hand, &mut w, &mut c, &mut kit),
        Grip::Empty => Grip::Empty,
        other if ptr.cancel => {
            w.sfx.write(Sfx::Back);
            put_back(other, &mut w, &mut c);
            Grip::Empty
        }
        Grip::Part(h) => hold_part(h, &time, &ptr, &keys, &hover, use_it, &mut hand, &mut w, &mut c, &mut kit),
        Grip::Lead { idx, .. } => hold_lead(idx, &ptr, use_it, &mut w),
        Grip::Board { lifted } => hold_board(lifted, &ptr, &hover, dragged, &mut hand, &mut w, &mut c, &mut kit),
    };
}

fn fresh_part(c: &mut Commands, kit: &mut Kit, kind: Kind, span: f32, at: Transform) -> Entity {
    let e = c.spawn((at, Visibility::default())).id();
    dress(c, kit, e, kind, span);
    e
}

fn pick_up(ptr: &Ptr, hover: &Hover, mode: &Mode, tool: &mut ResMut<Tool>, hand: &mut Hand, w: &mut World3, c: &mut Commands, kit: &mut Kit) -> Grip {
    let Some((e, target, point)) = hover.hit else { return Grip::Empty };
    let edit = *mode == Mode::Edit;
    let grip = match target {
        Target::Slot(i) if edit => {
            // taking a part means youre done with the tool
            tool.set_if_neq(Tool::Hand);
            let kind = w.stock.0[i];
            let e = fresh_part(c, kit, kind, SPAN, Transform::from_translation(point));
            if kind.typed_hint().is_some() && !ptr.shift {
                hand.dial = Some(Dial::new(None, kind, ptr.pos, true));
            }
            // they go in from the front
            w.desk.flipped &= kind == Kind::Blank;
            Grip::Part(Held { e, kind, rot: 0, span: SPAN, drawn: (kind, SPAN), from: None, step: 0, missing: 0 })
        }
        Target::Part if edit && **tool == Tool::Hand => {
            let Ok((p, at)) = w.parts.get(e) else { return Grip::Empty };
            let (id, at) = (p.id, at.compute_transform());
            if !w.desk.job.part(id).is_some_and(Fitted::loose) {
                hand.say("its soldered in, desolder it first");
                w.sfx.write(Sfx::Nope);
                return Grip::Empty;
            }
            let Some(f) = w.desk.change().take(id) else { return Grip::Empty };
            let (kind, span) = (f.kind, if f.kind.bendy() { f.span() } else { SPAN });
            let e = fresh_part(c, kit, kind, span, at);
            Grip::Part(Held { e, kind, rot: f.rot, span, drawn: (kind, span), from: Some(f), step: w.desk.steps(), missing: 0 })
        }
        Target::Board if edit && **tool == Tool::Hand && !w.pose.moving(&w.desk) => {
            hand.grabbed_at = Some(ptr.pos);
            return Grip::Board { lifted: false };
        }
        Target::Lead(idx) => {
            w.desk.flipped = false;
            Grip::Lead { idx, port: None }
        }
        _ => return Grip::Empty,
    };
    w.sfx.write(Sfx::Pick);
    hand.grabbed_at = Some(ptr.pos);
    grip
}

fn put_back(grip: Grip, w: &mut World3, c: &mut Commands) {
    match grip {
        Grip::Part(h) => {
            c.entity(h.e).despawn();
            match h.from {
                Some(_) if w.desk.steps() == h.step => w.desk.cancel(),
                // drilled something since
                Some(f) => drop(w.desk.job.put(f)),
                None => {}
            }
        }
        Grip::Board { .. } => w.pose.hold = None,
        // the lead was never unplugged as far as the project knows
        Grip::Empty | Grip::Lead { .. } => {}
    }
}

/// a spot under the mouse for things that arent over a hole
fn float_at(ptr: &Ptr, hover: &Hover, y: f32) -> Option<Vec3> {
    let ray = ptr.ray?;
    // stay in front of the tray and bin
    if let Some((_, Target::Bin | Target::Belt | Target::Slot(_), p)) = hover.hit {
        return Some(p - *ray.direction * 16.0);
    }
    ptr.on_plane(y).map(|p| vec3(p.x, y, p.y))
}

/// lob it at the bin, `tosses` gets rid of it
pub fn toss(e: Entity, at: Transform, bin: (Entity, &GlobalTransform), c: &mut Commands) {
    let from = GlobalTransform::from(at).reparented_to(bin.1);
    c.entity(e).insert((Toss { t: 0.0, from }, from, ChildOf(bin.0)));
}

/// flight time, then how long it takes to shrink to nothing
const FLY: f32 = 0.28;
const SHRINK: f32 = 0.12;

pub fn tosses(time: Res<Time>, mut c: Commands, mut q: Query<(Entity, &mut Toss, &mut Transform)>, mut bin: Single<&mut Bin>, mut sfx: MessageWriter<Sfx>) {
    for (e, mut j, mut t) in &mut q {
        let before = j.t;
        j.t += time.delta_secs();
        let u = (j.t / FLY).min(1.0);
        t.translation = j.from.translation.lerp(Vec3::Y * 20.0, u) + Vec3::Y * (u * (1.0 - u) * 90.0);
        t.rotation = j.from.rotation * Quat::from_rotation_x(u * 2.5);
        let gone = ((j.t - FLY) / SHRINK).clamp(0.0, 1.0);
        t.scale = j.from.scale * (1.0 - gone);
        if before < FLY && j.t >= FLY {
            bin.bump = 1.0;
            sfx.write(Sfx::Bin);
        }
        if gone >= 1.0 {
            c.entity(e).despawn();
        }
    }
}

fn hold_part(
    mut h: Held,
    time: &Time,
    ptr: &Ptr,
    keys: &ButtonInput<KeyCode>,
    hover: &Hover,
    use_it: bool,
    hand: &mut Hand,
    w: &mut World3,
    c: &mut Commands,
    kit: &mut Kit,
) -> Grip {
    if keys.just_pressed(KeyCode::KeyR) {
        h.rot = (h.rot + 1) % 4;
        w.sfx.write(Sfx::Detent);
    }
    if h.kind.bendy() {
        let d = keys.just_pressed(KeyCode::KeyE) as i32 - keys.just_pressed(KeyCode::KeyQ) as i32;
        let span = (h.span / 2.54 + d as f32).round().clamp(3.0, 14.0) * 2.54;
        if d != 0 {
            h.span = span;
            w.sfx.write(Sfx::Detent);
        }
    }
    let top = w.pose.surface();
    let over_bin = hover.target() == Some(Target::Bin);
    let over_tray = matches!(hover.target(), Some(Target::Belt | Target::Slot(_)));
    let k = smooth(time.delta_secs(), 30.0);

    if h.kind == Kind::Blank {
        let on_saw = hover.target() == Some(Target::Saw);
        let goal = if on_saw { Some(saw::CORNER + vec3(60.0, 5.0, -60.0)) } else { float_at(ptr, hover, top + 8.0) };
        if let (Some(g), Ok(mut t)) = (goal, w.at.get_mut(h.e)) {
            t.translation = t.translation.lerp(g, k);
        }
        if !use_it {
            return Grip::Part(h);
        }
        let on_mat = ptr.on_plane(MAT).is_some_and(|p| ((p - CENTER).abs()).cmplt(vec2(95.0, 58.0)).all());
        if over_bin || over_tray {
            return drop_off(h, over_bin, w, c);
        }
        if !on_saw && !on_mat {
            w.sfx.write(Sfx::Nope);
            return Grip::Part(h);
        }
        if w.desk.job.board.is_some() || w.saw.busy() {
            hand.say("one board at a time, drag the old one to the bin first");
            w.sfx.write(Sfx::Nope);
            return Grip::Part(h);
        }
        let at = w.at.get(h.e).map_or(Vec3::ZERO, |t| t.translation);
        c.entity(h.e).despawn();
        w.sfx.write(Sfx::Plug);
        if on_saw {
            w.saw.load();
        } else {
            w.desk.change().board = Some(pcb::Board::new(pcb::BLANK, pcb::BLANK));
            w.desk.flipped = false;
            w.pose.from = Some((at, 1.0));
        }
        return Grip::Empty;
    }

    let spot = on_board(ptr, &w.slab, false).filter(|p| !over_bin && !over_tray && slab::inside(&w.desk.job, *p) && w.pose.turn == 0.0);
    let found = spot.and_then(|p| fit(&w.desk.job, h.kind, p, h.span, h.rot));
    h.missing = found.as_ref().map_or(0, |f| f.missing.len());
    let busy = w.drill.busy();
    if let (Some(f), Some(b)) = (&found, &w.desk.job.board) {
        for at in &f.holes {
            let ink = if f.bad.contains(at) {
                Ink::Red
            } else if f.missing.contains(at) {
                Ink::White
            } else {
                Ink::Green
            };
            w.marks.0.push((local(b, *at), 1.0, ink));
        }
        if keys.just_pressed(KeyCode::KeyD) && !busy {
            if f.bad.is_empty() && !f.missing.is_empty() {
                w.drill.queue.extend(&f.missing);
            } else {
                w.sfx.write(Sfx::Nope);
            }
        }
    }

    // follow the mouse
    let mut span = h.span;
    let goal = match (&found, &w.desk.job.board) {
        (Some(f), Some(b)) => {
            let ghost = Fitted::new(h.kind, f.holes.clone(), h.rot);
            if h.kind.bendy() {
                span = ghost.span();
            }
            let mut t = **w.slab * ghost.pose(b);
            // let the drill get in there
            t.translation.y += if busy { 30.0 } else { HOVER_Y };
            Some(t)
        }
        _ => float_at(ptr, hover, top + 12.0).map(|p| Transform::from_translation(p).with_rotation(turn_quat(h.rot))),
    };
    if h.drawn.0 != h.kind || (h.drawn.1 - span).abs() > 0.01 {
        h.drawn = (h.kind, span);
        c.entity(h.e).despawn_related::<Children>();
        dress(c, kit, h.e, h.kind, span);
    }
    if let (Some(g), Ok(mut t)) = (goal, w.at.get_mut(h.e)) {
        t.translation = t.translation.lerp(g.translation, k);
        t.rotation = t.rotation.slerp(g.rotation, k);
    }

    if !use_it {
        return Grip::Part(h);
    }
    if over_bin || over_tray {
        return drop_off(h, over_bin, w, c);
    }
    match found {
        Some(f) if f.free() => {
            let mut new = Fitted::new(h.kind, f.holes, h.rot);
            if let Some(old) = &h.from {
                new = Fitted { pot: old.pot, right: old.right, burnt: old.burnt.clone(), cut: old.cut.clone(), flash: old.flash.clone(), ..new };
                // picking it up already made an undo step
                w.desk.job.put(new);
            } else {
                w.desk.change().put(new);
            }
            c.entity(h.e).despawn();
            if ptr.shift {
                let at = w.at.get(h.e).copied().unwrap_or_default();
                let e = fresh_part(c, kit, h.kind, span, at.with_translation(at.translation + Vec3::Y * 10.0));
                return Grip::Part(Held { e, from: None, drawn: (h.kind, span), ..h });
            }
            Grip::Empty
        }
        Some(f) => {
            hand.say(if f.bad.is_empty() { "no holes there yet, press d to drill them" } else { "something is in the way" });
            w.sfx.write(Sfx::Nope);
            Grip::Part(h)
        }
        None => {
            if w.desk.job.board.is_none() {
                hand.say("no board yet, get a blank one from the tray");
            }
            w.sfx.write(Sfx::Nope);
            Grip::Part(h)
        }
    }
}

/// into the bin, or back where it came from
fn drop_off(h: Held, bin: bool, w: &mut World3, c: &mut Commands) -> Grip {
    if bin {
        let at = w.at.get(h.e).copied().unwrap_or_default();
        toss(h.e, at, *w.bin, c);
        w.sfx.write(Sfx::Pick);
    } else {
        c.entity(h.e).despawn();
        w.sfx.write(Sfx::Back);
    }
    Grip::Empty
}

fn hold_lead(idx: usize, ptr: &Ptr, use_it: bool, w: &mut World3) -> Grip {
    // closest free opening to the mouse
    let mut best: Option<(f32, (u32, usize), (Vec3, Vec3))> = None;
    if let Some(ray) = ptr.ray {
        for (p, at) in w.parts.iter().filter(|p| p.0.kind == Kind::Terminal) {
            for side in 0..2 {
                let (pos, aim) = port(at, side);
                let to = pos - ray.origin;
                let off = (to - *ray.direction * to.dot(*ray.direction)).length();
                let free = w.desk.job.leads[1 - idx] != Some((p.id, side));
                if free && off < 8.0 && best.is_none_or(|b| off < b.0) {
                    best = Some((off, (p.id, side), (pos, aim)));
                }
            }
        }
    }
    let y = w.pose.surface() + 14.0;
    let float = ptr.on_plane(y);
    let Some(mut l) = w.leads.iter_mut().find(|l| l.idx == idx) else { return Grip::Empty };
    if let Some((_, _, (pos, aim))) = best {
        // lined up in front of it
        (l.goal, l.aim) = (pos - aim * 9.0, aim);
    } else if let Some(p) = float {
        (l.goal, l.aim) = (vec3(p.x, y, p.y), vec3(0.0, -0.5, -1.0).normalize());
    }
    let port = best.map(|b| b.1);
    if !use_it {
        return Grip::Lead { idx, port };
    }
    w.sfx.write(if port.is_some() { Sfx::Plug } else { Sfx::Back });
    if w.desk.job.leads[idx] != port {
        w.desk.change().leads[idx] = port;
    }
    Grip::Empty
}

fn hold_board(lifted: bool, ptr: &Ptr, hover: &Hover, dragged: bool, hand: &mut Hand, w: &mut World3, c: &mut Commands, kit: &mut Kit) -> Grip {
    let y = w.pose.surface().max(MAT + 14.0) + 12.0;
    let lifted = lifted || dragged;
    if lifted {
        w.pose.hold = float_at(ptr, hover, y);
    }
    if ptr.down {
        return Grip::Board { lifted };
    }
    w.pose.hold = None;
    if !lifted {
        return Grip::Empty;
    }
    if hover.target() == Some(Target::Bin)
        && let Some(b) = &w.desk.job.board
    {
        let green = kit.paint(w.desk.job.paint.rgb());
        let at = **w.slab;
        let size = crate::job::half(b) * 2.0;
        let e = c.spawn((kit.solid(Geo::rbox(vec3(size.x, crate::parts::THICK, size.y), 0.1), &green), at)).id();
        toss(e, at, *w.bin, c);
        let job = w.desk.change();
        *job = crate::job::Job::default();
        w.desk.flipped = false;
        hand.say("ctrl z gets it back");
    } else {
        w.sfx.write(Sfx::Back);
    }
    Grip::Empty
}

/// ctrl z and ctrl y
pub fn undo(keys: Res<ButtonInput<KeyCode>>, mode: Res<Mode>, hand: Res<Hand>, mut desk: ResMut<Desk>, mut drill: ResMut<Drill>, mut ask: ResMut<crate::tools::Ask>, mut sfx: MessageWriter<Sfx>) {
    use KeyCode as K;
    let asked = ask.undo.take();
    if *mode != Mode::Edit || !hand.empty() || asked.is_none() && !keys.any_pressed([K::ControlLeft, K::ControlRight, K::SuperLeft, K::SuperRight]) {
        return;
    }
    let shift = keys.any_pressed([K::ShiftLeft, K::ShiftRight]);
    let redo = asked.unwrap_or(keys.just_pressed(K::KeyY) || shift && keys.just_pressed(K::KeyZ));
    if !redo && asked.is_none() && !keys.just_pressed(K::KeyZ) {
        return;
    }
    drill.queue.clear();
    let did = if redo { desk.redo() } else { desk.undo() };
    sfx.write(if did { Sfx::Back } else { Sfx::Nope });
}

#[derive(Clone, Debug)]
pub struct Stroke {
    pub code: KeyCode,
    pub text: String,
    pub ctrl: bool,
    pub shift: bool,
}

/// value being typed for whatever is held
#[derive(Resource, Default)]
pub struct Typing {
    /// whole key presses, for the laptop
    pub strokes: Vec<Stroke>,
    pub inbox: Vec<char>,
    pub text: String,
    /// what it was before the typing started
    base: Option<Kind>,
    onto: Option<Entity>,
    idle: f32,
}

pub fn read_keys(mut keys: MessageReader<KeyboardInput>, held: Res<ButtonInput<KeyCode>>, mut typing: ResMut<Typing>) {
    for k in keys.read().filter(|k| k.state == KeyState::Pressed) {
        use KeyCode as K;
        // altgr shows up as ctrl and alt, and people need their brackets
        let alt = held.pressed(K::AltRight);
        let stroke = Stroke {
            code: k.key_code,
            text: match &k.logical_key {
                Key::Character(s) => s.to_string(),
                Key::Space => " ".into(),
                _ => String::new(),
            },
            ctrl: !alt && held.any_pressed([K::ControlLeft, K::ControlRight, K::SuperLeft, K::SuperRight]),
            shift: held.any_pressed([K::ShiftLeft, K::ShiftRight]),
        };
        typing.strokes.push(stroke);
        match &k.logical_key {
            Key::Character(s) => typing.inbox.extend(s.chars()),
            Key::Space => typing.inbox.push(' '),
            Key::Backspace => typing.inbox.push('\u{8}'),
            Key::Enter => typing.inbox.push('\n'),
            _ => {}
        }
    }
}

/// resistors, caps and displays take their value straight from the keyboard
pub fn type_value(time: Res<Time>, mut typing: ResMut<Typing>, mut hand: ResMut<Hand>, mut stock: ResMut<Stock>, mut c: Commands, mut kit: Kit, mut sfx: MessageWriter<Sfx>) {
    let inbox = std::mem::take(&mut typing.inbox);
    let Grip::Part(Held { e, kind, .. }) = hand.grip else { return typing.text.clear() };
    typing.idle += time.delta_secs();
    if typing.onto != Some(e) || typing.idle > 2.5 {
        typing.text.clear();
        typing.onto = Some(e);
    }
    if kind.typed_hint().is_none() {
        return;
    }
    let before = typing.text.clone();
    if before.is_empty() {
        typing.base = Some(kind);
    }
    for ch in inbox {
        match ch.to_ascii_lowercase() {
            '\u{8}' => drop(typing.text.pop()),
            '\n' => typing.text.clear(),
            ch if kind.takes(ch) && typing.text.len() < 9 => typing.text.push(ch),
            _ => continue,
        }
        typing.idle = 0.0;
    }
    if typing.text == before {
        return;
    }
    sfx.write(Sfx::Detent);
    let Some(new) = typing.base.unwrap_or(kind).typed(&typing.text).filter(|n| *n != kind) else { return };
    set_kind(new, &mut hand, &mut stock, &mut c, &mut kit);
}

/// give the held part a new value
pub fn set_kind(new: Kind, hand: &mut Hand, stock: &mut Stock, c: &mut Commands, kit: &mut Kit) {
    let Grip::Part(h) = &mut hand.grip else { return };
    h.kind = new;
    h.drawn.0 = new;
    // next one off the tray gets the same value
    if h.from.is_none() {
        stock.0.iter_mut().filter(|k| k.same(new)).for_each(|k| *k = new);
    }
    c.entity(h.e).despawn_related::<Children>();
    dress(c, kit, h.e, new, h.drawn.1);
}

/// drag the conveyor by its belt
pub fn drag_belt(mut ptr: ResMut<Ptr>, hover: Res<Hover>, mut hand: ResMut<Hand>, mode: Res<Mode>, rig: Single<&GlobalTransform, With<crate::bench::Rig>>) {
    ptr.belt_drag = None;
    if !ptr.down || *mode != Mode::Edit {
        hand.belt = None;
        return;
    }
    // where the mouse is along the belt
    let along = ptr.ray.map(|r| {
        let inv = rig.affine().inverse();
        let (o, d) = (inv.transform_point3(r.origin), inv.transform_vector3(*r.direction));
        o.z + d.z * (6.0 - o.y) / d.y
    });
    if ptr.pressed && matches!(hand.grip, Grip::Empty) && hover.target() == Some(Target::Belt) {
        hand.belt = along;
    }
    if let (Some(last), Some(now)) = (hand.belt, along) {
        ptr.belt_drag = Some(now - last);
        hand.belt = Some(now);
    }
}

pub fn seat(time: Res<Time>, mut c: Commands, mut q: Query<(Entity, &mut Seat, &mut Transform)>, mut sfx: MessageWriter<Sfx>) {
    for (e, mut s, mut t) in &mut q {
        s.0 = (s.0 + time.delta_secs() / 0.11).min(1.0);
        t.translation.y = HOVER_Y * (1.0 - s.0 * s.0);
        if s.0 >= 1.0 {
            sfx.write(Sfx::Plug);
            c.entity(e).remove::<Seat>();
        }
    }
}

pub fn switch_mode(
    keys: Res<ButtonInput<KeyCode>>,
    (ptr, hover, hand): (Res<Ptr>, Res<Hover>, Res<Hand>),
    mut ask: ResMut<crate::tools::Ask>,
    mut mode: ResMut<Mode>,
    mut tool: ResMut<Tool>,
    mut desk: ResMut<Desk>,
    saw: Res<Saw>,
    mut sfx: MessageWriter<Sfx>,
) {
    let clicked = std::mem::take(&mut ask.mode) || ptr.pressed && hover.target() == Some(Target::Switch) && hand.empty();
    if !saw.busy() && (keys.just_pressed(KeyCode::Tab) || keys.just_pressed(KeyCode::Space) || clicked) {
        *mode = if *mode == Mode::Edit { Mode::Play } else { Mode::Edit };
        // the meter works in both
        if *tool != Tool::Meter {
            tool.set_if_neq(Tool::Hand);
        }
        // buttons are on the front
        if desk.flipped {
            desk.flipped = false;
        }
        sfx.write(Sfx::Mode);
    }
}

#[derive(Component)]
pub struct Puff {
    v: Vec3,
    age: f32,
}

pub fn puff(c: &mut Commands, kit: &mut Kit, at: Vec3) {
    let mesh = kit.meshes.add(Geo::lathe(&sphere(1.0), 16).mesh());
    for i in 0..9 {
        let a = i as f32 * 2.4;
        c.spawn((
            Puff { v: vec3(a.cos() * 5.0, 16.0 + i as f32 * 3.0, a.sin() * 5.0), age: -0.03 * i as f32 },
            Mesh3d(mesh.clone()),
            MeshMaterial3d(kit.look.smoke.clone()),
            Transform::from_translation(at).with_scale(Vec3::ZERO),
            bevy::light::NotShadowCaster,
        ));
    }
}

/// one little curl of smoke
pub fn wisp(c: &mut Commands, kit: &mut Kit, at: Vec3) {
    let mesh = kit.meshes.add(Geo::lathe(&sphere(0.4), 12).mesh());
    c.spawn((
        Puff { v: vec3(at.x.sin() * 3.0, 17.0, at.z.sin() * 3.0), age: 0.0 },
        Mesh3d(mesh),
        MeshMaterial3d(kit.look.smoke.clone()),
        Transform::from_translation(at).with_scale(Vec3::ZERO),
        bevy::light::NotShadowCaster,
    ));
}

pub fn puffs(time: Res<Time>, mut c: Commands, mut q: Query<(Entity, &mut Puff, &mut Transform)>) {
    let dt = time.delta_secs();
    for (e, mut p, mut t) in &mut q {
        p.age += dt;
        if p.age < 0.0 {
            continue;
        }
        t.translation += p.v * dt;
        p.v *= (-dt * 1.1).exp();
        let life = p.age / 1.5;
        t.scale = Vec3::splat((1.4 + life * 5.0) * (1.0 - life.powi(3)).max(0.0));
        if life >= 1.0 {
            c.entity(e).despawn();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::parts::Tint;
    use pcb::Board;

    fn job(holes: &[At]) -> Job {
        let mut b = Board::new(80, 80);
        holes.iter().for_each(|h| b.drill(*h).unwrap());
        Job { board: Some(b), ..default() }
    }

    #[test]
    fn parts_find_their_holes() {
        let j = job(&[(20, 20), (24, 20), (40, 40)]);
        let near = local(j.board.as_ref().unwrap(), (22, 20)) + vec2(0.9, -1.1);
        let f = fit(&j, Kind::Led(Tint::Red), near, SPAN, 0).unwrap();
        assert!(f.free());
        assert_eq!(f.holes, [(20, 20), (24, 20)]);
        // turned around, so the legs swap
        let f = fit(&j, Kind::Led(Tint::Red), near, SPAN, 2).unwrap();
        assert_eq!(f.holes, [(24, 20), (20, 20)]);
    }

    #[test]
    fn missing_holes_are_listed() {
        let j = job(&[(20, 20)]);
        let at = local(j.board.as_ref().unwrap(), (22, 20));
        let f = fit(&j, Kind::Led(Tint::Red), at + vec2(0.4, 0.4), SPAN, 0).unwrap();
        // uses the one that is there
        assert_eq!((f.holes, f.missing), (vec![(20, 20), (24, 20)], vec![(24, 20)]));
        let f = fit(&j, Kind::Button, local(j.board.as_ref().unwrap(), (1, 1)), SPAN, 0).unwrap();
        assert!(!f.bad.is_empty());
    }

    #[test]
    fn resistors_bend_to_fit() {
        let mut j = job(&[(20, 20), (33, 29), (60, 60)]);
        let b = j.board.clone().unwrap();
        let at = (local(&b, (20, 20)) + local(&b, (33, 29))) * 0.5;
        let f = fit(&j, Kind::Resistor(220.0), at, SPAN, 0).unwrap();
        assert_eq!(f.holes, [(20, 20), (33, 29)]);
        j.put(Fitted::new(Kind::Resistor(220.0), f.holes, 0));
        // taken now
        assert!(!fit(&j, Kind::Resistor(220.0), at, SPAN, 0).unwrap().free());
    }
}
