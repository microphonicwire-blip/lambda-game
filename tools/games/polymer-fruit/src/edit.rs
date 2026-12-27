//! input, picking, and everything you can do with your hands in edit mode

use crate::dial::Dial;
use crate::bench::{Bin, Eye, Lead, Psu, Stock, on_toolbar, park_lead};
use crate::board::{Hole, TOP, over_board};
use crate::parts::{Kind, Kit, Tint, dress, leg_offsets, sphere, turn, turn_quat};
use crate::play::Bridge;
use crate::shapes::Geo;
use crate::sound::Sfx;
use crate::wires::{self, Crimper, Job, LIFTED, Route, WireShape};
use crate::{Mode, Screen, Ui};
use bevy::input::ButtonState as KeyState;
use bevy::input::keyboard::{Key, KeyboardInput};
use bevy::input::mouse::{AccumulatedMouseMotion, AccumulatedMouseScroll, MouseScrollUnit};
use bevy::prelude::*;
use std::collections::HashSet;

/// a component that is plugged into the board
#[derive(Component, Clone, Debug)]
pub struct Placed {
    pub kind: Kind,
    pub holes: Vec<Hole>,
    pub rot: u8,
    pub span: i32,
}

#[derive(Component, Clone, Copy, PartialEq, Debug)]
pub enum Target {
    Part,
    Slot(usize),
    Belt,
    Bin,
    Knob(usize),
    Lead(usize),
    Usb(usize),
    Laptop,
    Hand,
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

pub struct Held {
    pub e: Entity,
    pub kind: Kind,
    pub rot: u8,
    pub span: i32,
    /// wires only, vector from one end to the other
    delta: Vec2,
    route: Route,
    /// where it came from, None if its fresh off the tray
    pub from: Option<(Placed, Option<WireShape>)>,
}

#[derive(Default)]
pub enum Grip {
    #[default]
    Empty,
    Part(Held),
    /// fresh wire, one end at a time
    Wire { e: Entity, start: Option<Hole>, color: Tint },
    Lead { idx: usize, from: Option<Hole> },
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
    knob: Option<(usize, f32)>,
    belt: Option<f32>,
}

/// part dropping into its holes
#[derive(Component)]
pub struct Seat(f32);

/// on its way into the bin, positions are relative to the bin
#[derive(Component)]
pub struct Toss {
    t: f32,
    from: Transform,
}

#[derive(Component)]
pub struct Marker(usize);

const HOVER_Y: f32 = 6.0;

pub fn setup(mut c: Commands, mut kit: Kit) {
    let good = kit.look.good.clone();
    let ring = Geo::lathe(&[(0.95, 0.0), (1.25, 0.0), (1.25, 0.12), (0.95, 0.12), (0.95, 0.0)], 24);
    let mesh = kit.meshes.add(ring.mesh());
    // an arduino has 30 legs
    for i in 0..30 {
        c.spawn((
            Marker(i),
            Mesh3d(mesh.clone()),
            MeshMaterial3d(good.clone()),
            Transform::default(),
            Visibility::Hidden,
            bevy::light::NotShadowCaster,
        ));
    }
}

pub fn read_input(
    window: Single<&Window>,
    cam: Single<(&Camera, &GlobalTransform)>,
    buttons: Res<ButtonInput<MouseButton>>,
    keys: Res<ButtonInput<KeyCode>>,
    motion: Res<AccumulatedMouseMotion>,
    scroll: Res<AccumulatedMouseScroll>,
    hover: Res<Hover>,
    mode: Res<Mode>,
    screen: Res<Screen>,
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
        p.wheel = scroll.delta.y * if scroll.unit == MouseScrollUnit::Line { 1.0 } else { 0.02 };
        p.pan = if buttons.pressed(MouseButton::Middle) { motion.delta } else { Vec2::ZERO };
        p.cancel = buttons.just_pressed(MouseButton::Right);
    }
    p.cancel |= keys.just_pressed(KeyCode::Escape);
    p.shift = keys.any_pressed([KeyCode::ShiftLeft, KeyCode::ShiftRight]);
    p.ray = cam.viewport_to_world(at, p.pos).ok();
    if *screen == Screen::Bench && (on_toolbar(p.pos, window.width()) || crate::menu::back_rect(window.width()).contains(p.pos)) {
        p.ray = None;
    }

    // the wheel does whatever makes sense for the thing under the mouse
    let on_tray = *mode == Mode::Edit && matches!(hover.target(), Some(Target::Belt | Target::Slot(_)));
    let on_knob = matches!(hover.target(), Some(Target::Knob(_) | Target::Dial(_)));
    p.tray_scroll = if on_tray { p.wheel } else { 0.0 };
    p.zoom = if on_tray || on_knob { 0.0 } else { p.wheel };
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
    mode: Res<Mode>,
    targets: Query<(Entity, &Target, &Pick, &GlobalTransform)>,
    placed: Query<&Placed>,
    wires: Query<(Entity, &WireShape), With<Placed>>,
    room: Res<crate::hand::Room>,
    mut hover: ResMut<Hover>,
) {
    let mut best: Option<(f32, Entity, Target)> = None;
    if let Some(ray) = &ptr.ray {
        let mut offer = |t: f32, e: Entity, target: Target| {
            if best.is_none_or(|b| t < b.0) {
                best = Some((t, e, target));
            }
        };
        let busy = !matches!(hand.grip, Grip::Empty);
        for (e, target, pick, at) in &targets {
            // dont grab the thing already in your hand
            let skip = match target {
                Target::Part => busy || !placed.contains(e),
                Target::Lead(_) | Target::Probe(_) => busy,
                // tucked away
                Target::Slot(_) | Target::Belt | Target::Bin => *mode == Mode::Play,
                Target::Hand => *mode == Mode::Edit || room.held,
                _ => false,
            };
            if !skip && let Some(t) = ray_box(ray, at, pick) {
                offer(t, e, *target);
            }
        }
        if !busy {
            for (e, w) in &wires {
                if let Some(t) = w.hit(ray) {
                    offer(t, e, Target::Part);
                }
            }
        }
    }
    hover.hit = best.map(|(t, e, target)| (e, target, ptr.ray.unwrap().get_point(t)));
}

/// where a part would land
struct Fit {
    mid: Vec2,
    holes: Vec<Hole>,
    free: bool,
}

fn fit(at: Vec2, legs: &[Vec2], used: &HashSet<Hole>) -> Option<Fit> {
    let first = at + legs[0];
    let mut best: Option<(f32, Fit)> = None;
    for h in Hole::all() {
        let shift = h.pos() - first;
        let d = shift.length();
        if d > 4.6 {
            continue;
        }
        let holes: Vec<Hole> = legs.iter().filter_map(|l| Hole::near(at + *l + shift, 0.3)).collect();
        if holes.len() != legs.len() {
            continue;
        }
        let free = holes.iter().all(|h| !used.contains(h));
        // legs sharing a strip are shorted together, almost never what you want
        let shorted = (1..holes.len()).any(|i| holes[..i].iter().any(|h| h.net() == holes[i].net()));
        // prefer free spots, then the closest one
        let score = d + if free { 0.0 } else { 2.0 } + if shorted { 1.5 } else { 0.0 };
        if best.as_ref().is_none_or(|b| score < b.0) {
            best = Some((score, Fit { mid: at + shift, holes, free }));
        }
    }
    best.map(|b| b.1)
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
    placed: Query<'w, 's, (Entity, &'static Placed)>,
    leads: Query<'w, 's, &'static mut Lead>,
    probes: Query<'w, 's, &'static crate::scope::Probe>,
    shapes: Query<'w, 's, &'static mut WireShape>,
    at: Query<'w, 's, &'static mut Transform, (Without<Lead>, Without<Marker>)>,
    bin: Single<'w, 's, (Entity, &'static GlobalTransform, &'static mut Bin)>,
}

pub fn edit(
    time: Res<Time>,
    ptr: Res<Ptr>,
    keys: Res<ButtonInput<KeyCode>>,
    hover: Res<Hover>,
    mode: Res<Mode>,
    (stock, find): (Res<Stock>, Res<crate::find::Find>),
    mut hand: ResMut<Hand>,
    mut crimper: ResMut<Crimper>,
    mut w: World3,
    mut c: Commands,
    mut kit: Kit,
    mut sfx: MessageWriter<Sfx>,
    mut marks: Query<(&Marker, &mut Transform, &mut Visibility, &mut MeshMaterial3d<StandardMaterial>)>,
) {
    let mut show: Vec<(Hole, bool)> = vec![];
    if *mode == Mode::Edit {
        // drop when clicking again, or when letting go after a real drag
        let dragged = hand.grabbed_at.is_some_and(|p| p.distance(ptr.pos) > 14.0);
        let use_it = (ptr.pressed && hand.grabbed_at.is_none()) || (ptr.released && dragged);
        if ptr.released {
            hand.grabbed_at = None;
        }

        let mut used: HashSet<Hole> = w.placed.iter().flat_map(|(_, p)| p.holes.clone()).collect();
        used.extend(w.leads.iter().filter_map(|l| l.hole));
        used.extend(w.probes.iter().filter_map(|p| p.hole));

        let ctrl = keys.any_pressed([KeyCode::ControlLeft, KeyCode::ControlRight, KeyCode::SuperLeft, KeyCode::SuperRight]);
        let free = !ctrl && !find.open() && hand.dial.is_none();
        let copy = free && keys.just_pressed(KeyCode::KeyC);
        let bin = free && keys.any_just_pressed([KeyCode::KeyX, KeyCode::Delete]);

        let grip = std::mem::take(&mut hand.grip);
        hand.grip = match grip {
            // right click one thats already placed to change its value
            Grip::Empty if ptr.cancel && !ptr.pressed => {
                if let Some((e, Target::Part, _)) = hover.hit
                    && let Ok((_, p)) = w.placed.get(e)
                    && p.kind.typed_hint().is_some()
                    && !p.kind.refits()
                {
                    hand.dial = Some(Dial::new(e, p.kind, ptr.pos, false));
                    sfx.write(Sfx::Pick);
                }
                Grip::Empty
            }
            Grip::Empty if copy || bin => match hover.hit {
                Some((e, Target::Part, _)) if w.placed.contains(e) => {
                    if bin {
                        toss(e, &mut w, &mut c, &mut sfx);
                        Grip::Empty
                    } else {
                        sfx.write(Sfx::Pick);
                        twin(e, &w, &mut c, &mut kit)
                    }
                }
                _ => Grip::Empty,
            },
            Grip::Part(h) if bin => {
                toss(h.e, &mut w, &mut c, &mut sfx);
                Grip::Empty
            }
            Grip::Empty if hand.fetch.is_some() => {
                let at = ptr.on_plane(TOP + 12.0).unwrap_or(Vec2::ZERO);
                let on = Hover { hit: hand.fetch.take().map(|i| (Entity::PLACEHOLDER, Target::Slot(i), vec3(at.x, TOP + 12.0, at.y))) };
                let grip = pick_up(&ptr, &on, &stock, &mut hand, &mut w, &mut c, &mut kit, &mut sfx);
                hand.grabbed_at = None;
                grip
            }
            Grip::Empty if ptr.pressed => pick_up(&ptr, &hover, &stock, &mut hand, &mut w, &mut c, &mut kit, &mut sfx),
            Grip::Empty => Grip::Empty,
            other if ptr.cancel => {
                sfx.write(Sfx::Back);
                put_back(other, &mut w, &mut c);
                Grip::Empty
            }
            Grip::Part(h) => hold_part(h, &time, &ptr, &keys, &hover, use_it, &used, &mut w, &mut c, &mut kit, &mut sfx, &mut show),
            Grip::Wire { e, start, color } => {
                let fresh = WireArgs { e, start, color };
                hold_wire(fresh, &time, &ptr, &keys, &hover, use_it, &mut used, &mut w, &mut crimper, &mut c, &mut kit, &mut sfx, &mut show)
            }
            Grip::Lead { idx, from } => hold_lead(idx, from, &ptr, use_it, &used, &mut w, &mut sfx, &mut show),
        };
    } else if !matches!(hand.grip, Grip::Empty) {
        put_back(std::mem::take(&mut hand.grip), &mut w, &mut c);
    }

    for (m, mut t, mut v, mut mat) in &mut marks {
        let want = show.get(m.0);
        v.set_if_neq(if want.is_some() { Visibility::Inherited } else { Visibility::Hidden });
        if let Some((h, ok)) = want {
            let p = h.pos();
            t.set_if_neq(Transform::from_xyz(p.x, TOP + 0.05, p.y));
            let m = if *ok { &kit.look.good } else { &kit.look.bad };
            if mat.0 != *m {
                mat.0 = m.clone();
            }
        }
    }
}

fn fresh_part(c: &mut Commands, kit: &mut Kit, kind: Kind, span: i32, at: Vec3) -> Entity {
    let e = c.spawn((Transform::from_translation(at), Visibility::default())).id();
    dress(c, kit, e, kind, span);
    e
}

/// another one just like it, straight into your hand
fn twin(e: Entity, w: &World3, c: &mut Commands, kit: &mut Kit) -> Grip {
    let Ok((_, p)) = w.placed.get(e) else { return Grip::Empty };
    let (kind, rot, span) = (p.kind, p.rot, p.span);
    let (e, delta, route) = match w.shapes.get(e) {
        Ok(s) => (wires::spawn(c, kit, WireShape { humps: default(), layer: 0, ..*s }), s.b - s.a, s.route),
        _ => {
            let at = w.at.get(e).copied().unwrap_or_default();
            let new = fresh_part(c, kit, kind, span, at.translation + Vec3::Y * HOVER_Y);
            c.entity(new).insert(Transform { translation: at.translation + Vec3::Y * HOVER_Y, ..at });
            (new, Vec2::ZERO, Route::XFirst)
        }
    };
    Grip::Part(Held { e, kind, rot, span, delta, route, from: None })
}

fn pick_up(ptr: &Ptr, hover: &Hover, stock: &Stock, hand: &mut Hand, w: &mut World3, c: &mut Commands, kit: &mut Kit, sfx: &mut MessageWriter<Sfx>) -> Grip {
    let Some((e, target, point)) = hover.hit else { return Grip::Empty };
    let grip = match target {
        Target::Slot(i) => match stock.0[i] {
            Kind::Wire(color) => {
                let p = vec2(point.x, point.z);
                let shape = WireShape {
                    a: p,
                    b: p + vec2(26.0, 0.0),
                    lift_a: 8.0,
                    lift_b: 13.0,
                    ..WireShape::new(color)
                };
                Grip::Wire { e: wires::spawn(c, kit, shape), start: None, color }
            }
            kind => {
                let e = fresh_part(c, kit, kind, 4, point);
                if kind.typed_hint().is_some() && !ptr.shift {
                    hand.dial = Some(Dial::new(e, kind, ptr.pos, true));
                }
                Grip::Part(Held { e, kind, rot: 0, span: 4, delta: Vec2::ZERO, route: Route::XFirst, from: None })
            }
        },
        Target::Part => {
            let Ok((_, p)) = w.placed.get(e) else { return Grip::Empty };
            let p = p.clone();
            c.entity(e).remove::<(Placed, Seat)>();
            let shape = w.shapes.get(e).ok().copied();
            Grip::Part(Held {
                e,
                kind: p.kind,
                rot: p.rot,
                span: p.span,
                delta: shape.map_or(Vec2::ZERO, |s| s.b - s.a),
                route: shape.map_or(Route::XFirst, |s| s.route),
                from: Some((p, shape)),
            })
        }
        Target::Lead(idx) => {
            let mut from = None;
            for mut l in &mut w.leads {
                if l.idx == idx {
                    from = l.hole.take();
                }
            }
            Grip::Lead { idx, from }
        }
        _ => return Grip::Empty,
    };
    sfx.write(Sfx::Pick);
    hand.grabbed_at = Some(ptr.pos);
    grip
}

fn put_back(grip: Grip, w: &mut World3, c: &mut Commands) {
    match grip {
        Grip::Empty => {}
        Grip::Part(h) => match h.from {
            None => c.entity(h.e).despawn(),
            Some((p, shape)) => {
                if let (Some(s), Ok(mut now)) = (shape, w.shapes.get_mut(h.e)) {
                    *now = s;
                } else {
                    // legs may have been stretched while holding it
                    let mid = p.holes.iter().map(|h| h.pos()).sum::<Vec2>() / p.holes.len() as f32;
                    if h.span != p.span || h.kind != p.kind {
                        c.queue(Redress { e: h.e, kind: p.kind, span: p.span });
                    }
                    if let Ok(mut t) = w.at.get_mut(h.e) {
                        *t = Transform::from_xyz(mid.x, TOP + HOVER_Y, mid.y).with_rotation(turn_quat(p.rot));
                    }
                    c.entity(h.e).insert(Seat(0.0));
                }
                c.entity(h.e).insert(p);
            }
        },
        Grip::Wire { e, .. } => c.entity(e).despawn(),
        Grip::Lead { idx, from } => {
            for mut l in &mut w.leads {
                if l.idx == idx {
                    park_lead(&mut l, from);
                }
            }
        }
    }
}

struct Redress {
    e: Entity,
    kind: Kind,
    span: i32,
}

impl Command for Redress {
    type Out = ();
    fn apply(self, world: &mut World) {
        let mut state = bevy::ecs::system::SystemState::<(Commands, Kit)>::new(world);
        if let Ok((mut c, mut kit)) = state.get_mut(world) {
            c.entity(self.e).despawn_related::<Children>();
            dress(&mut c, &mut kit, self.e, self.kind, self.span);
        }
        state.apply(world);
    }
}

/// a spot under the mouse for things that arent over a hole
fn float_at(ptr: &Ptr, hover: &Hover, up: f32) -> Option<Vec3> {
    let ray = ptr.ray?;
    // stay in front of the tray and bin
    if let Some((_, Target::Bin | Target::Belt | Target::Slot(_), p)) = hover.hit {
        return Some(p - *ray.direction * 16.0);
    }
    ptr.on_plane(TOP + up).map(|p| vec3(p.x, TOP + up, p.y))
}

/// lob it at the bin, `tosses` gets rid of it
fn toss(e: Entity, w: &mut World3, c: &mut Commands, sfx: &mut MessageWriter<Sfx>) {
    let Ok(at) = w.at.get(e) else { return };
    let from = GlobalTransform::from(*at).reparented_to(w.bin.1);
    c.entity(e)
        .remove::<(WireShape, Seat, Placed, Pick, Target)>()
        .insert((Toss { t: 0.0, from }, from, ChildOf(w.bin.0)));
    sfx.write(Sfx::Pick);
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
    used: &HashSet<Hole>,
    w: &mut World3,
    c: &mut Commands,
    kit: &mut Kit,
    sfx: &mut MessageWriter<Sfx>,
    show: &mut Vec<(Hole, bool)>,
) -> Grip {
    let is_wire = matches!(h.kind, Kind::Wire(_));
    if keys.just_pressed(KeyCode::KeyR) {
        // chips only fit one way or upside down
        h.rot = (h.rot + if h.kind.straddles() { 2 } else { 1 }) % 4;
        if is_wire {
            h.delta = turn(h.delta, 1);
            h.route = match h.route {
                Route::XFirst => Route::ZFirst,
                Route::ZFirst => Route::XFirst,
                r => r,
            };
        }
        sfx.write(Sfx::Detent);
    }
    if matches!(h.kind, Kind::Resistor(_) | Kind::Diode | Kind::Zener(_) | Kind::Fuse(_)) {
        let d = keys.just_pressed(KeyCode::KeyE) as i32 - keys.just_pressed(KeyCode::KeyQ) as i32;
        let span = (h.span + d).clamp(3, 14);
        if span != h.span {
            h.span = span;
            c.entity(h.e).despawn_related::<Children>();
            dress(c, kit, h.e, h.kind, span);
            sfx.write(Sfx::Detent);
        }
    }
    let legs = if is_wire { vec![h.delta * -0.5, h.delta * 0.5] } else { leg_offsets(h.kind, h.span, h.rot) };

    let over_bin = hover.target() == Some(Target::Bin);
    let over_tray = matches!(hover.target(), Some(Target::Belt | Target::Slot(_)));
    let spot = ptr.on_plane(TOP).filter(|_| !over_bin && !over_tray);
    let found = spot.filter(|p| over_board(*p)).and_then(|p| fit(p, &legs, used));
    if let Some(f) = &found {
        show.extend(f.holes.iter().map(|h| (*h, f.free)));
    }

    // follow the mouse
    let k = smooth(time.delta_secs(), 30.0);
    let goal = match &found {
        Some(f) => Some(vec3(f.mid.x, TOP + HOVER_Y, f.mid.y)),
        None => float_at(ptr, hover, 12.0),
    };
    if let Some(goal) = goal {
        if let Ok(mut s) = w.shapes.get_mut(h.e) {
            let mid = vec2(goal.x, goal.z);
            s.a = s.a.lerp(mid + legs[0], k);
            s.b = s.b.lerp(mid + legs[1], k);
            s.route = h.route;
            s.humps = default();
            let lift = s.lift_a.lerp(goal.y - TOP, k);
            (s.lift_a, s.lift_b) = (lift, lift);
        } else if let Ok(mut t) = w.at.get_mut(h.e) {
            t.translation = t.translation.lerp(goal, k);
            t.rotation = t.rotation.slerp(turn_quat(h.rot), k);
        }
    }

    if !use_it {
        return Grip::Part(h);
    }
    if over_bin {
        toss(h.e, w, c, sfx);
        return Grip::Empty;
    }
    if over_tray {
        c.entity(h.e).despawn();
        sfx.write(Sfx::Back);
        return Grip::Empty;
    }
    match found {
        Some(f) if f.free => {
            if is_wire {
                let mut shape = *w.shapes.get(h.e).unwrap();
                (shape.a, shape.b) = (f.holes[0].pos(), f.holes[1].pos());
                shape.layer = shape.free_layer(others(w, h.e).iter());
                (shape.lift_a, shape.lift_b) = (0.0, 0.0);
                *w.shapes.get_mut(h.e).unwrap() = shape;
                sfx.write(Sfx::Plug);
            } else {
                if let Ok(mut t) = w.at.get_mut(h.e) {
                    t.translation = vec3(f.mid.x, TOP + HOVER_Y, f.mid.y);
                    t.rotation = turn_quat(h.rot);
                }
                let (pc, ph) = h.kind.bounds(h.span);
                c.entity(h.e).insert((Seat(0.0), Target::Part, Pick { c: pc, h: ph }));
            }
            c.entity(h.e).insert(Placed { kind: h.kind, holes: f.holes, rot: h.rot, span: h.span });
            if ptr.shift && !is_wire {
                let at = vec3(f.mid.x, TOP + 16.0, f.mid.y);
                let e = fresh_part(c, kit, h.kind, h.span, at);
                return Grip::Part(Held { e, from: None, ..h });
            }
            Grip::Empty
        }
        _ => {
            sfx.write(Sfx::Nope);
            Grip::Part(h)
        }
    }
}

fn others(w: &World3, me: Entity) -> Vec<WireShape> {
    w.placed.iter().filter(|p| p.0 != me).filter_map(|p| w.shapes.get(p.0).ok().copied()).collect()
}

struct WireArgs {
    e: Entity,
    start: Option<Hole>,
    color: Tint,
}

fn hold_wire(
    WireArgs { e, start, color }: WireArgs,
    time: &Time,
    ptr: &Ptr,
    keys: &ButtonInput<KeyCode>,
    hover: &Hover,
    use_it: bool,
    used: &mut HashSet<Hole>,
    w: &mut World3,
    crimper: &mut Crimper,
    c: &mut Commands,
    kit: &mut Kit,
    sfx: &mut MessageWriter<Sfx>,
    show: &mut Vec<(Hole, bool)>,
) -> Grip {
    used.extend(start);
    let over_bin = hover.target() == Some(Target::Bin);
    let over_tray = matches!(hover.target(), Some(Target::Belt | Target::Slot(_)));
    let hole = ptr
        .on_plane(TOP)
        .filter(|p| over_board(*p) && !over_bin && !over_tray)
        .and_then(|p| Hole::near(p, 2.2));
    let free = hole.is_some_and(|h| !used.contains(&h));
    if let Some(h) = hole {
        show.push((h, free));
    }
    let around = others(w, e);
    let Ok(mut s) = w.shapes.get_mut(e) else { return Grip::Wire { e, start, color } };
    if keys.just_pressed(KeyCode::KeyR) {
        s.route = s.route.next();
        sfx.write(Sfx::Detent);
    }

    let k = smooth(time.delta_secs(), 34.0);
    let goal = hole.map(|h| h.pos().extend(LIFTED)).or_else(|| {
        float_at(ptr, hover, LIFTED + 3.0).map(|p| vec3(p.x, p.z, p.y - TOP))
    });
    if let Some(g) = goal {
        let at = g.truncate();
        if let Some(from) = start {
            s.a = from.pos();
            s.b = s.b.lerp(at, k);
            s.lift_b = s.lift_b.lerp(g.z, k);
            let mut plan = *s;
            plan.b = at;
            s.layer = plan.free_layer(around.iter());
        } else {
            s.a = s.a.lerp(at, k);
            s.b = s.a + vec2(26.0, 0.0);
            s.lift_a = s.lift_a.lerp(g.z, k);
            s.lift_b = s.lift_a + 5.0;
        }
    }

    if !use_it {
        return Grip::Wire { e, start, color };
    }
    if over_bin {
        crimper.jobs.retain(|j| j.wire != e);
        toss(e, w, c, sfx);
        return Grip::Empty;
    }
    if over_tray {
        c.entity(e).despawn();
        sfx.write(Sfx::Back);
        return Grip::Empty;
    }
    let Some(h) = hole.filter(|_| free) else {
        sfx.write(Sfx::Nope);
        return Grip::Wire { e, start, color };
    };
    match start {
        None => {
            s.a = h.pos();
            s.lift_a = LIFTED;
            crimper.jobs.push_back(Job { wire: e, second: false });
            Grip::Wire { e, start: Some(h), color }
        }
        Some(a) => {
            s.b = h.pos();
            s.lift_b = LIFTED;
            s.layer = s.free_layer(around.iter());
            crimper.jobs.push_back(Job { wire: e, second: true });
            c.entity(e).insert(Placed { kind: Kind::Wire(color), holes: vec![a, h], rot: 0, span: 0 });
            if ptr.shift {
                let shape = WireShape { a: h.pos(), b: h.pos() + vec2(26.0, 0.0), lift_a: 14.0, lift_b: 19.0, ..WireShape::new(color) };
                return Grip::Wire { e: wires::spawn(c, kit, shape), start: None, color };
            }
            Grip::Empty
        }
    }
}

fn hold_lead(
    idx: usize,
    from: Option<Hole>,
    ptr: &Ptr,
    use_it: bool,
    used: &HashSet<Hole>,
    w: &mut World3,
    sfx: &mut MessageWriter<Sfx>,
    show: &mut Vec<(Hole, bool)>,
) -> Grip {
    let at = ptr.on_plane(TOP);
    let hole = at.and_then(|p| Hole::near(p, 2.2));
    let free = hole.is_some_and(|h| !used.contains(&h));
    if let Some(h) = hole {
        show.push((h, free));
    }
    let Some(mut l) = w.leads.iter_mut().find(|l| l.idx == idx) else { return Grip::Empty };
    if let Some(p) = hole.map(|h| h.pos()).or(at) {
        l.goal = vec3(p.x, TOP + 9.0, p.y);
        l.aim = Vec3::NEG_Y;
    }
    if !use_it {
        return Grip::Lead { idx, from };
    }
    if let (Some(h), true) = (hole, free) {
        park_lead(&mut l, Some(h));
        sfx.write(Sfx::Plug);
        Grip::Empty
    } else if at.is_some_and(over_board) {
        sfx.write(Sfx::Nope);
        Grip::Lead { idx, from }
    } else {
        park_lead(&mut l, None);
        sfx.write(Sfx::Back);
        Grip::Empty
    }
}

#[derive(Clone, Debug)]
pub struct Stroke {
    pub code: KeyCode,
    pub text: String,
    pub ctrl: bool,
    pub shift: bool,
}

/// value being typed for whatever is held or under the mouse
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
pub fn type_value(
    time: Res<Time>,
    mode: Res<Mode>,
    hover: Res<Hover>,
    mut typing: ResMut<Typing>,
    mut hand: ResMut<Hand>,
    mut stock: ResMut<Stock>,
    mut placed: Query<&mut Placed>,
    mut c: Commands,
    mut kit: Kit,
    mut sfx: MessageWriter<Sfx>,
) {
    let inbox = std::mem::take(&mut typing.inbox);
    let (onto, kind) = match (&hand.grip, hover.hit) {
        (Grip::Part(h), _) => (h.e, h.kind),
        (Grip::Empty, Some((e, Target::Slot(i), _))) => (e, stock.0[i]),
        (Grip::Empty, Some((e, Target::Part, _))) => match placed.get(e) {
            // a different size display has different legs, pick it up first
            Ok(p) if !p.kind.refits() => (e, p.kind),
            _ => return typing.text.clear(),
        },
        _ => return typing.text.clear(),
    };
    typing.idle += time.delta_secs();
    if typing.onto != Some(onto) || typing.idle > 2.5 || *mode != Mode::Edit {
        typing.text.clear();
        typing.onto = Some(onto);
    }
    if *mode != Mode::Edit || kind.typed_hint().is_none() {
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
    set_kind(onto, new, &mut hand, &mut placed, &mut stock, &mut c, &mut kit);
}

/// give a held, placed or tray part a new value
pub fn set_kind(onto: Entity, new: Kind, hand: &mut Hand, placed: &mut Query<&mut Placed>, stock: &mut Stock, c: &mut Commands, kit: &mut Kit) {
    let same = |k: &Kind| k.same(new);
    let span;
    if let Grip::Part(h) = &mut hand.grip {
        h.kind = new;
        span = h.span;
        // next one off the tray gets the same value
        if h.from.is_none() {
            stock.0.iter_mut().filter(|k| same(k)).for_each(|k| *k = new);
        }
    } else if let Ok(mut p) = placed.get_mut(onto) {
        p.kind = new;
        span = p.span;
    } else {
        stock.0.iter_mut().filter(|k| same(k)).for_each(|k| *k = new);
        return;
    }
    c.entity(onto).despawn_related::<Children>();
    dress(c, kit, onto, new, span);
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
        t.translation.y = TOP + HOVER_Y * (1.0 - s.0 * s.0);
        if s.0 >= 1.0 {
            sfx.write(Sfx::Plug);
            c.entity(e).remove::<Seat>();
        }
    }
}

pub fn switch_mode(
    keys: Res<ButtonInput<KeyCode>>,
    ptr: Res<Ptr>,
    window: Single<&Window>,
    mut mode: ResMut<Mode>,
    mut sfx: MessageWriter<Sfx>,
) {
    let clicked = ptr.pressed && on_toolbar(ptr.pos, window.width());
    if keys.just_pressed(KeyCode::Tab) || keys.just_pressed(KeyCode::Space) || clicked {
        *mode = if *mode == Mode::Edit { Mode::Play } else { Mode::Edit };
        sfx.write(Sfx::Mode);
    }
}

/// the hint line and the label next to the mouse
pub fn hints(
    hover: Res<Hover>,
    hand: Res<Hand>,
    mode: Res<Mode>,
    ptr: Res<Ptr>,
    placed: Query<&Placed>,
    leads: Query<&Lead>,
    bridge: Res<Bridge>,
    morgue: crate::parts::Morgue,
    stock: Res<Stock>,
    (typing, find, scope): (Res<Typing>, Res<crate::find::Find>, Res<crate::scope::Bench>),
    mut ui: ResMut<Ui>,
) {
    let hint = match (&*mode, &hand.grip) {
        _ if find.open() => find.hint(),
        (Mode::Play, _) => "hold buttons, flip switches, twist pots, point at holes to measure, comma and period change the speed",
        (_, Grip::Empty) => "grab parts from the tray or press f to find one. right click changes a value, c copies, x bins, ctrl z undoes",
        (_, Grip::Wire { start: None, .. }) => "click the first hole",
        (_, Grip::Wire { .. }) => "click the second hole. r changes the route, esc cancels",
        (_, Grip::Lead { .. }) => "click a hole to plug it in",
        (_, Grip::Part(h)) => match h.kind {
            Kind::Resistor(_) | Kind::Zener(_) | Kind::Fuse(_) => "type a value, r rotates, q and e bend the legs, shift click places more",
            Kind::Diode => "r rotates, q and e bend the legs, shift click places more, bin deletes",
            Kind::Buzzer | Kind::Passive => "a or p for active or passive, r rotates, shift click places more",
            k if k.typed_hint().is_some() => "type a value, r rotates, shift click places more, bin deletes",
            Kind::Wire(_) => "drop it somewhere else or throw it in the bin",
            _ => "r rotates, shift click places more, bin deletes",
        },
    };
    let hole = ptr.on_plane(TOP).filter(|p| over_board(*p)).and_then(|p| Hole::near(p, 1.5));
    let volts = |h: Hole| bridge.volts(h).map(|v| crate::parts::si((v * 1e4).round() / 1e4, "V"));
    let sized = |k: Kind| match k.typed_hint() {
        Some(_) if !typing.text.is_empty() => format!("{}\n> {}", k.name(), typing.text),
        Some(hint) => format!("{}\n{hint}", k.name()),
        None => k.name(),
    };
    let label = match (hover.hit, &hand.grip) {
        (Some((_, Target::Laptop, _)), Grip::Empty) => "laptop\nclick to open donny".into(),
        (Some((_, Target::Hand, _)), Grip::Empty) => "spare hand\nclick to grab, click again to let go".into(),
        (Some((_, Target::Usb(i), _)), Grip::Empty) => format!("usb cable {}\ndrag it into a board", i + 1),
        (_, Grip::Part(h)) if h.kind.typed_hint().is_some() => sized(h.kind),
        (_, Grip::Part(_) | Grip::Wire { .. } | Grip::Lead { .. }) => {
            hole.map(|h| h.name()).unwrap_or_default()
        }
        (Some((e, Target::Part, _)), _) => match placed.get(e) {
            Ok(p) => {
                let editable = *mode == Mode::Edit && !p.kind.refits();
                let mut s = if editable { sized(p.kind) } else { p.kind.name() };
                if morgue.dead(e) {
                    s = format!("burnt {s}");
                }
                if let (Kind::Led(_) | Kind::Diode | Kind::Zener(_) | Kind::Buzzer | Kind::Npn | Kind::Pnp | Kind::Fet | Kind::Motor, Some(a)) = (p.kind, bridge.amps(e)) {
                    s += &format!("  {}", crate::parts::si((a * 1e7).round() / 1e7, "A"));
                }
                if !matches!(p.kind, Kind::Wire(_) | Kind::Resistor(_) | Kind::Ceramic(_)) {
                    for (n, h) in p.kind.leg_names().iter().zip(&p.holes) {
                        s += &format!("\n{n}: {}", h.name());
                        if let Some(v) = volts(*h) {
                            s += &format!("  {v}");
                        }
                    }
                }
                s
            }
            _ => String::new(),
        },
        (Some((_, Target::Slot(i), _)), _) => sized(stock.0[i]),
        (Some((_, Target::Knob(k), _)), _) => {
            format!("{}\ndrag or scroll, shift for fine", ["voltage", "current limit"][k])
        }
        (Some((_, Target::Lead(i), _)), _) => {
            let l = leads.iter().find(|l| l.idx == i).and_then(|l| l.hole);
            format!("{} lead{}", ["+", "-"][i], l.map(|h| format!("\n{}", h.name())).unwrap_or_default())
        }
        (Some((_, Target::Bin, _)), _) => String::new(),
        (Some((_, t @ (Target::Dial(_) | Target::Auto | Target::Scope | Target::Probe(_)), _)), _) => crate::scope::hint(t, &scope).unwrap_or_default(),
        _ => hole
            .map(|h| match volts(h) {
                Some(v) => format!("{}\n{v}", h.name()),
                None => h.name(),
            })
            .unwrap_or_default(),
    };
    ui.set_if_neq(Ui { hint: hint.into(), label, rate: bridge.rate(), pace: bridge.pace() });
}

/// kept for scripts: look somewhere right now
pub fn look_at(eye: &mut Eye, v: crate::bench::View) {
    eye.goal = v;
}

/// little puff that rises off a dead led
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

    #[test]
    fn button_prefers_the_trench() {
        let legs = leg_offsets(Kind::Button, 4, 0);
        for hole in ["e11", "f11"] {
            let f = fit(Hole::parse(hole).unwrap().pos(), &legs, &HashSet::new()).unwrap();
            let names: Vec<String> = f.holes.iter().map(|h| h.name()).collect();
            assert_eq!(names, ["f10", "e10", "f12", "e12"]);
        }
    }
}
