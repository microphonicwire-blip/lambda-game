//! drill, copper sprayer, soldering iron and snips

use crate::Mode;
use crate::bench::Eye;
use crate::edit::{Hand, Hover, Ptr, Target, wisp};
use crate::job::{BLOB, Desk, GOOD, Job, cell, half, local};
use crate::grain::Grain;
use crate::look::plastic;
use crate::parts::{Kit, STUB, THICK, sphere};
use crate::shapes::{Geo, fillet};
use crate::slab::{CENTER, Fresh, Hot, Ink, Marks, Pose, Slab, TraceOf, on_board, ribbon};
use crate::sound::Sfx;
use crate::ui;
use bevy::light::NotShadowCaster;
use bevy::camera::visibility::NoFrustumCulling;
use bevy::prelude::*;
use pcb::{At, NoRoute, WIDTHS};
use std::collections::VecDeque;
use std::f32::consts::TAU;

#[derive(Resource, Clone, Copy, PartialEq, Debug, Default)]
pub enum Tool {
    #[default]
    Hand,
    Drill,
    Spray,
    Iron,
    Snips,
    Meter,
    Fill,
    Text,
}

const BAR: [(Tool, &str); 8] = [
    (Tool::Hand, "hand"),
    (Tool::Drill, "drill"),
    (Tool::Spray, "trace"),
    (Tool::Iron, "solder"),
    (Tool::Snips, "snip"),
    (Tool::Meter, "meter"),
    (Tool::Fill, "fill"),
    (Tool::Text, "text"),
];
const KEYS: [KeyCode; 8] =
    [KeyCode::Digit1, KeyCode::Digit2, KeyCode::Digit3, KeyCode::Digit4, KeyCode::Digit5, KeyCode::Digit6, KeyCode::Digit7, KeyCode::Digit8];
/// the last one is flip
const COUNT: usize = BAR.len() + 1;
const BUTTON: Vec2 = vec2(76.0, 32.0);
/// off the bottom
const LIFT: f32 = crate::ui::FOOT + 12.0;

/// flip asked for by the button
#[derive(Resource, Default)]
pub struct Ask {
    pub flip: bool,
    /// play or edit
    pub mode: bool,
    /// Some(true) is redo
    pub undo: Option<bool>,
}

/// trace the mouse is on
#[derive(Resource, Default)]
pub struct Lit(pub Option<u32>);

/// the row of buttons at the bottom
pub fn bar(screen: Vec2) -> Rect {
    let size = vec2(COUNT as f32 * BUTTON.x, BUTTON.y) + 2.0;
    let min = vec2(((screen.x - size.x) * 0.5).round(), screen.y - LIFT - size.y);
    Rect::from_corners(min, min + size)
}

/// spot of a button, the last one is flip
pub fn button(i: usize, screen: Vec2) -> Rect {
    let at = bar(screen).min + vec2(1.0 + i as f32 * BUTTON.x, 1.0);
    Rect::from_corners(at, at + BUTTON)
}

pub fn choose(
    keys: Res<ButtonInput<KeyCode>>,
    window: Single<&Window>,
    mut ptr: ResMut<Ptr>,
    mode: Res<Mode>,
    (mut hand, saw, hover): (ResMut<Hand>, Res<crate::saw::Saw>, Res<Hover>),
    mut tool: ResMut<Tool>,
    mut ask: ResMut<Ask>,
    mut spray: ResMut<Spray>,
    desk: Res<Desk>,
    mut eye: ResMut<Eye>,
    mut sfx: MessageWriter<Sfx>,
) {
    if !hand.empty() || saw.busy() {
        return;
    }
    let screen = vec2(window.width(), window.height());
    let click = (0..COUNT).find(|i| ptr.pressed && button(*i, screen).contains(ptr.pos));
    if click.is_some() {
        ptr.pressed = false;
    }
    ask.flip |= click == Some(COUNT - 1);
    let mut pick = KEYS.iter().position(|k| keys.just_pressed(*k)).or(click.filter(|c| *c < BAR.len())).map(|i| BAR[i].0);
    if ptr.pressed && hover.target() == Some(Target::Meter) {
        ptr.pressed = false;
        pick = Some(Tool::Meter);
    }
    // esc lets go of whatever the tool was doing first
    if ptr.cancel && keys.just_pressed(KeyCode::Escape) && *tool != Tool::Hand && spray.from.is_none() {
        pick = Some(Tool::Hand);
    }
    let Some(new) = pick else { return };
    if *mode == Mode::Play && !matches!(new, Tool::Hand | Tool::Meter) {
        hand.say("turn the power off first, tab");
        sfx.write(Sfx::Nope);
        return;
    }
    spray.from = None;
    if new == Tool::Hand {
        eye.reset();
    } else if let Some(b) = &desk.job.board {
        if *tool == Tool::Hand {
            eye.close_up(CENTER, half(b));
        }
    }
    if *tool != new {
        *tool = new;
        sfx.write(Sfx::Pick);
    }
    // joints are on the back
    if matches!(new, Tool::Iron | Tool::Snips) && !desk.flipped && desk.job.board.is_some() {
        ask.flip = true;
    }
}

/// models, one of each. the tip is at the origin and they stand up along y
#[derive(Component)]
pub struct Prop(Tool);
/// the bit that spins
#[derive(Component)]
pub struct Bit;
/// solder being fed in
#[derive(Component)]
pub struct Feed;
#[derive(Component)]
pub struct Jaw(f32);

pub fn setup(mut c: Commands, mut kit: Kit, mut top: ResMut<Assets<crate::slab::TopMat>>) {
    let (steel, black, rubber, grip, tin) = (kit.look.steel.clone(), kit.look.black.clone(), kit.look.rubber.clone(), kit.look.grip.clone(), kit.look.tin.clone());
    let prop = |c: &mut Commands, t: Tool| c.spawn((Prop(t), Transform::default(), Visibility::Hidden)).id();

    // drill
    let root = prop(&mut c, Tool::Drill);
    let teal = kit.rough(Grain::Plastic, 16.0, plastic([18, 120, 128], 0.36));
    let mut bit = Geo::lathe(&[(0.0, 0.0), (0.36, 0.3), (0.36, 9.0), (1.5, 10.5), (1.5, 15.0), (0.0, 15.0)], 16);
    for s in [0.0, 0.5] {
        let twist: Vec<Vec3> = (0..=60).map(|i| { let a = (i as f32 / 60.0 * 3.5 + s) * TAU; vec3(a.cos() * 0.34, 0.35 + i as f32 / 60.0 * 8.3, a.sin() * 0.34) }).collect();
        bit.add(Geo::tube(&twist, 0.16, 8));
    }
    c.spawn((kit.solid(bit, &steel), Bit, Transform::default(), ChildOf(root)));
    let mut chuck = Geo::lathe(&[(2.2, 12.5), (3.6, 15.0), (4.3, 16.5), (4.3, 22.0), (3.4, 23.5)], 28);
    for i in 0..10 {
        let t = Transform::from_rotation(Quat::from_rotation_y(i as f32 / 10.0 * TAU)) * Transform::from_xyz(4.3, 19.3, 0.0);
        chuck.add(Geo::rbox(vec3(0.5, 4.6, 0.9), 0.2).xf(t));
    }
    c.spawn((kit.solid(chuck, &black), Bit, Transform::default(), ChildOf(root)));
    let body = [(5.2, 23.0), (7.4, 25.5), (8.2, 30.0), (7.6, 38.0), (7.9, 58.0), (8.6, 64.0), (8.6, 74.0), (7.4, 77.0), (0.0, 77.5)];
    c.spawn((kit.solid(Geo::lathe(&body, 40), &teal), ChildOf(root)));
    let mut ribs = Geo::default();
    for i in 0..6 {
        ribs.add(Geo::lathe(&[(7.6, 0.0), (8.3, 0.4), (8.3, 1.3), (7.6, 1.7)], 40).at(0.0, 39.5 + i as f32 * 2.9, 0.0));
    }
    c.spawn((kit.solid(ribs, &rubber), ChildOf(root)));

    // copper sprayer
    let root = prop(&mut c, Tool::Spray);
    let nozzle = [(0.0, 0.0), (0.45, 0.0), (0.7, 1.0), (1.6, 7.0), (2.4, 9.0), (2.4, 14.0), (3.4, 15.0), (3.4, 19.0), (0.0, 19.0)];
    c.spawn((kit.solid(Geo::lathe(&nozzle, 28), &steel), ChildOf(root)));
    let copper = kit.look.copper.clone();
    let can = [(3.4, 18.0), (7.8, 21.0), (8.4, 23.0), (8.4, 62.0), (7.8, 64.0), (5.0, 66.0), (0.0, 66.4)];
    c.spawn((kit.solid(Geo::lathe(&can, 44), &copper), ChildOf(root)));
    let mut wrap = Geo::lathe(&[(8.4, 27.0), (8.65, 27.2), (8.65, 56.0), (8.4, 56.2)], 44);
    wrap.add(Geo::rbox(vec3(3.4, 9.0, 4.6), 1.0).at(-7.6, 20.0, 0.0));
    c.spawn((kit.solid(wrap, &black), ChildOf(root)));

    // soldering iron
    let root = prop(&mut c, Tool::Iron);
    let hot = kit.rough(Grain::Brushed, 14.0, StandardMaterial { metallic: 1.0, ..plastic([198, 200, 205], 0.22) });
    c.spawn((kit.solid(Geo::lathe(&[(0.0, 0.0), (0.4, 0.15), (0.55, 0.7), (1.9, 7.0), (1.9, 13.0)], 24), &hot), ChildOf(root)));
    let shaft = [(2.5, 12.0), (2.9, 12.6), (2.9, 31.0), (4.6, 32.0), (5.2, 33.0), (5.2, 34.5)];
    c.spawn((kit.solid(Geo::lathe(&shaft, 28), &steel), ChildOf(root)));
    let blue = kit.rough(Grain::Plastic, 16.0, plastic([28, 74, 156], 0.4));
    let handle = [(5.4, 34.0), (6.4, 36.0), (5.0, 42.0), (4.8, 60.0), (6.0, 84.0), (5.6, 88.0), (0.0, 89.0)];
    c.spawn((kit.solid(Geo::lathe(&handle, 36), &blue), ChildOf(root)));
    let mut foam = Geo::default();
    for i in 0..7 {
        foam.add(Geo::lathe(&[(4.9, 0.0), (5.7, 0.6), (5.7, 1.6), (4.9, 2.2)], 32).at(0.0, 43.0 + i as f32 * 2.5, 0.0));
    }
    c.spawn((kit.solid(foam, &rubber), ChildOf(root)));
    let cord = [vec3(0.0, 88.0, 0.0), vec3(0.0, 108.0, 0.0), vec3(30.0, 170.0, -20.0)];
    c.spawn((kit.solid(Geo::tube(&fillet(&cord, 24.0), 1.8, 12), &black), ChildOf(root)));
    let wire = [vec3(0.0, 0.5, 0.0), vec3(-7.0, 6.0, -3.0), vec3(-17.0, 26.0, -9.0), vec3(-30.0, 90.0, -16.0)];
    c.spawn((kit.solid(Geo::tube(&fillet(&wire, 9.0), 0.38, 10), &tin), Feed, Transform::default(), Visibility::Hidden));

    // the snips from polymer fruit, jaws point at -z
    let root = prop(&mut c, Tool::Snips);
    for s in [-1.0f32, 1.0] {
        let half = c.spawn((Jaw(s), Transform::default(), Visibility::default(), ChildOf(root))).id();
        let mut metal = Geo::default();
        let jaw = |z0: f32, w0: f32, z1: f32, w1: f32, h0: f32, h1: f32| {
            let v = |x: f32, y: f32, z: f32| vec3(x * s, y, z);
            let (a, b) = (
                [v(0.12, -h0, z0), v(w0, -h0, z0), v(w0, h0, z0), v(0.12, h0, z0)],
                [v(0.12, -h1, z1), v(w1, -h1, z1), v(w1, h1, z1), v(0.12, h1, z1)],
            );
            let mut g = Geo::default();
            for i in 0..4 {
                let j = (i + 1) % 4;
                let q = [a[i], a[j], b[j], b[i]];
                g.quad(if s < 0.0 { q } else { [q[3], q[2], q[1], q[0]] });
            }
            g.quad(if s < 0.0 { b } else { [b[3], b[2], b[1], b[0]] });
            g
        };
        metal.add(jaw(2.0, 6.5, -13.0, 5.2, 2.0, 1.7));
        metal.add(jaw(-13.0, 5.2, -24.0, 1.7, 1.7, 0.5));
        metal.add(Geo::tube(&fillet(&[vec3(-2.5 * s, 0.0, 0.0), vec3(-5.5 * s, 0.0, 9.0), vec3(-8.5 * s, 0.0, 16.0)], 4.0), 2.0, 14));
        metal.add(Geo::lathe(&[(4.4, -2.5), (4.4, 2.3), (3.9, 2.7), (0.0, 2.7)], 28));
        c.spawn((kit.solid(metal, &steel), ChildOf(half)));
        let path = [vec3(-7.0 * s, 0.0, 12.5), vec3(-12.5 * s, 0.0, 30.0), vec3(-13.5 * s, 0.0, 60.0), vec3(-10.5 * s, 0.0, 88.0)];
        let mut g = Geo::tube(&fillet(&path, 14.0), 3.6, 18);
        g.add(Geo::lathe(&sphere(3.6), 18).at(-10.5 * s, 0.0, 88.0));
        c.spawn((kit.solid(g, &grip), ChildOf(half)));
    }

    // where a trace would go
    for near in [true, false] {
        let m = top.add(crate::slab::on_top(StandardMaterial {
            base_color: if near { Color::srgba(1.0, 0.62, 0.3, 0.92) } else { Color::srgba(0.25, 0.55, 1.0, 0.95) },
            unlit: true,
            alpha_mode: AlphaMode::Blend,
            depth_bias: 60.0,
            cull_mode: None,
            ..default()
        }));
        c.spawn((Ghost(near), NoFrustumCulling, Mesh3d(kit.meshes.add(Geo::default().mesh())), MeshMaterial3d(m), Transform::default(), Visibility::Hidden, NotShadowCaster));
    }
}

/// flying bits of board or metal
#[derive(Component)]
pub struct Scrap {
    v: Vec3,
    age: f32,
    floor: f32,
}

pub fn chips(c: &mut Commands, kit: &mut Kit, at: Vec3, dir: Vec3, n: usize) {
    let dust = kit.paint([206, 196, 150]);
    let mesh = kit.look.crumb(&mut kit.meshes);
    for i in 0..n {
        let a = at.x * 71.7 + at.z * 37.3 + i as f32 * 2.399;
        let v = dir * 34.0 + vec3(a.cos() * 22.0, 26.0 + (a * 3.1).sin().abs() * 30.0, a.sin() * 22.0);
        c.spawn((Scrap { v, age: 0.2, floor: at.y }, Mesh3d(mesh.clone()), MeshMaterial3d(dust.clone()), Transform::from_translation(at).with_rotation(Quat::from_rotation_y(a)), NotShadowCaster));
    }
}

pub fn scraps(time: Res<Time>, mut c: Commands, mut q: Query<(Entity, &mut Scrap, &mut Transform)>) {
    let dt = time.delta_secs();
    for (e, mut s, mut t) in &mut q {
        s.age += dt;
        s.v.y -= 500.0 * dt;
        t.translation += s.v * dt;
        if t.translation.y < s.floor {
            t.translation.y = s.floor;
            s.v = vec3(s.v.x * 0.5, s.v.y.abs() * 0.3, s.v.z * 0.5);
        }
        t.rotate_x(s.v.z * 0.35 * dt);
        t.rotate_z(-s.v.x * 0.35 * dt);
        t.scale = Vec3::splat((1.0 - (s.age - 0.7) / 0.25).clamp(0.0, 1.0));
        if s.age > 0.95 {
            c.entity(e).despawn();
        }
    }
}

#[derive(bevy::ecs::system::SystemParam)]
pub struct Aim<'w, 's> {
    ptr: Res<'w, Ptr>,
    hover: Res<'w, Hover>,
    hand: ResMut<'w, Hand>,
    mode: Res<'w, Mode>,
    tool: Res<'w, Tool>,
    pose: Res<'w, Pose>,
    slab: Single<'w, 's, &'static Transform, With<Slab>>,
    marks: ResMut<'w, Marks>,
    sfx: MessageWriter<'w, Sfx>,
}

impl Aim<'_, '_> {
    pub fn ptr(&self) -> &Ptr {
        &self.ptr
    }

    pub fn tool(&self) -> &Tool {
        &self.tool
    }

    pub fn mode(&self) -> &Mode {
        &self.mode
    }

    pub fn play(&mut self, s: Sfx) {
        self.sfx.write(s);
    }

    pub fn mark(&mut self, at: Vec2, r: f32, ink: Ink) {
        self.marks.0.push((at, r, ink));
    }

    /// where on the board the tool points, if its this one
    pub fn at(&self, tool: Tool, desk: &Desk) -> Option<Vec2> {
        let ready = *self.mode == Mode::Edit && *self.tool == tool && self.hand.empty() && !self.pose.moving(desk);
        let on = matches!(self.hover.target(), Some(Target::Board | Target::Part));
        (ready && on).then(|| on_board(&self.ptr, &self.slab, desk.flipped))?
    }

    /// bench position of a spot on the visible side
    fn world(&self, p: Vec2, up: f32, flipped: bool) -> Vec3 {
        let y = if flipped { -THICK - up } else { up };
        self.slab.transform_point(vec3(p.x, y, p.y))
    }

    pub fn nope(&mut self, why: &str) {
        self.hand.say(why);
        self.sfx.write(Sfx::Nope);
    }
}

#[derive(Resource, Default)]
pub struct Drill {
    pub queue: VecDeque<At>,
    /// hole its on, and how far along
    now: Option<(At, f32)>,
}

impl Drill {
    pub fn busy(&self) -> bool {
        self.now.is_some() || !self.queue.is_empty()
    }
}

/// drops in, through, and out again
const D_IN: f32 = 0.16;
const D_THROUGH: f32 = 0.36;
const D_OUT: f32 = 0.46;
const D_GONE: f32 = 0.64;

pub fn drill(
    time: Res<Time>,
    mut a: Aim,
    mut d: ResMut<Drill>,
    mut desk: ResMut<Desk>,
    stencil: Res<crate::stencil::Stencil>,
    mut prop: Query<(&Prop, &mut Transform, &mut Visibility), Without<Slab>>,
    mut bits: Query<&mut Transform, (With<Bit>, Without<Prop>, Without<Slab>)>,
    mut c: Commands,
    mut kit: Kit,
) {
    let d = &mut *d;
    let Some(b) = desk.job.board.clone() else {
        *d = default();
        if let Some(mut p) = prop.iter_mut().find(|p| p.0.0 == Tool::Drill) {
            p.2.set_if_neq(Visibility::Hidden);
        }
        return;
    };
    for at in d.queue.iter().chain(d.now.iter().map(|n| &n.0)) {
        a.marks.0.push((local(&b, *at), 0.62, Ink::White));
    }
    if let Some(p) = a.at(Tool::Drill, &desk).filter(|_| !stencil.holding()) {
        let at = stencil.snap(&b, p).unwrap_or_else(|| cell(&b, p));
        // queued ones count too
        let close = d.queue.iter().chain(d.now.iter().map(|n| &n.0)).any(|q| pcb::apart(*q, at) < 2.0 * pcb::PAD + pcb::CLEAR);
        let ok = if close { Err(pcb::NoHole::Hole) } else { b.can_drill(at) };
        a.marks.0.push((local(&b, at), 0.85, if ok.is_ok() { Ink::White } else { Ink::Red }));
        if a.ptr.pressed {
            match ok {
                Ok(()) => d.queue.push_back(at),
                Err(why) => a.nope(why.why()),
            }
        } else if a.ptr.cancel && b.leg_hole(at) && !desk.job.taken(at) {
            // filled back in
            desk.change().board.as_mut().unwrap().holes.retain(|h| h.at != at);
            a.sfx.write(Sfx::Back);
        }
    }

    let Some((_, mut t, mut vis)) = prop.iter_mut().find(|p| p.0.0 == Tool::Drill) else { return };
    if d.now.is_none()
        && !a.pose.moving(&desk)
        && let Some(at) = d.queue.pop_front()
    {
        // already there when its doing a row of them
        d.now = Some((at, if *vis == Visibility::Hidden { 0.0 } else { D_IN * 0.35 }));
    }
    let Some((at, now)) = &mut d.now else {
        vis.set_if_neq(Visibility::Hidden);
        return;
    };
    let hurry = 1.0 + (d.queue.len() as f32 * 0.25).min(1.0);
    let (before, dt) = (*now, time.delta_secs() * hurry);
    *now += dt;
    let (at, now) = (*at, *now);
    let hit = |x: f32| before < x && now >= x;
    if hit(0.02) || before == D_IN * 0.35 {
        a.sfx.write(Sfx::Drill);
    }
    let ramp = |x: f32, y: f32| ((now - x) / (y - x)).clamp(0.0, 1.0);
    let ease = |t: f32| t * t * (3.0 - 2.0 * t);
    let depth = 2.2 + THICK;
    // slow through the board, quick everywhere else
    let far = (1.0 - ease(ramp(0.0, D_IN))) + ease(ramp(D_OUT, D_GONE));
    let y = if now < D_THROUGH { 2.5 - ramp(D_IN, D_THROUGH) * (2.5 + depth) } else { -depth + ramp(D_THROUGH, D_OUT) * (depth + 5.0) };
    let spot = a.world(local(&b, at), 0.0, desk.flipped);
    let goal = spot + vec3(far * 34.0, y + far * 46.0, far * -10.0);
    let shake = if (D_IN..D_THROUGH).contains(&now) { vec3((now * 460.0).sin(), 0.0, (now * 390.0).cos()) * 0.05 } else { Vec3::ZERO };
    *t = Transform::from_translation(goal + shake).with_rotation(Quat::from_rotation_z(-far * 0.35)).with_scale(Vec3::splat(0.8));
    vis.set_if_neq(Visibility::Visible);
    for mut bit in &mut bits {
        bit.rotate_y(time.delta_secs() * 47.0);
    }
    if (D_IN + 0.02..D_THROUGH).contains(&now) {
        chips(&mut c, &mut kit, spot, Vec3::ZERO, 2);
    }
    if hit(D_THROUGH) {
        let new = desk.change().board.as_mut().map(|b| b.drill(at));
        if let Some(Err(why)) = new {
            desk.cancel();
            a.nope(why.why());
        }
    }
    if now >= D_GONE || now >= D_OUT && !d.queue.is_empty() {
        d.now = None;
        if d.queue.is_empty() {
            vis.set_if_neq(Visibility::Hidden);
        }
    }
}

#[derive(Resource)]
pub struct Spray {
    pub from: Option<At>,
    width: usize,
    /// what the preview was made for, so its only routed when something changes
    last: Option<(At, At, usize, u8, usize)>,
    path: Result<Vec<(u8, At)>, NoRoute>,
}

impl Default for Spray {
    fn default() -> Self {
        // as thick as still fits between two chip pins
        let width = WIDTHS.iter().position(|w| *w == 0.4).unwrap();
        Self { from: None, width, last: None, path: Err(NoRoute::Joined) }
    }
}

impl Spray {
    pub fn width(&self) -> f32 {
        WIDTHS[self.width]
    }

    pub fn label(&self) -> String {
        let w = self.width();
        let mut s = format!("{w} mm, good for {:.1} A", pcb::rated(w));
        if self.from.is_some() {
            s += &match &self.path {
                Ok(p) => {
                    let vias = p.windows(2).filter(|w| w[0].0 != w[1].0).count();
                    let len: f32 = p.windows(2).filter(|w| w[0].0 == w[1].0).map(|w| pcb::apart(w[0].1, w[1].1)).sum();
                    let dive = if vias > 0 { format!(", {vias} via{}\nblue goes on the other side", if vias > 1 { "s" } else { "" }) } else { String::new() };
                    format!("\n{len:.1} mm{dive}")
                }
                Err(e) => format!("\n{}", e.why()),
            };
        }
        s
    }
}

/// preview, one for this side and one for the other
#[derive(Component)]
pub struct Ghost(bool);

/// closest thing a trace can start or end on
fn snap(j: &Job, side: u8, p: Vec2) -> At {
    let b = j.board.as_ref().unwrap();
    let near = b.holes.iter().map(|h| (local(b, h.at).distance(p), h.at)).filter(|h| h.0 < 1.5).min_by(|a, b| a.0.total_cmp(&b.0));
    if let Some((_, at)) = near {
        return at;
    }
    let at = cell(b, p);
    let corner = p + half(b);
    match b.trace_near(side, corner.x, corner.y, 0.35) {
        // a spot thats really on the trace
        Some((_, s)) => {
            let d = |q: At| local(b, q).distance(p);
            if d(s.1) < d(s.2) { s.1 } else { s.2 }
        }
        None => at,
    }
}

pub fn spray(
    mut a: Aim,
    mut s: ResMut<Spray>,
    mut lit: ResMut<Lit>,
    mut desk: ResMut<Desk>,
    slab: Single<Entity, With<Slab>>,
    mut ghosts: Query<(Entity, &Ghost, &mut Mesh3d, &mut Visibility), Without<Prop>>,
    fresh: Query<(&Fresh, &TraceOf)>,
    mut prop: Query<(&Prop, &mut Transform, &mut Visibility), (Without<Slab>, Without<Ghost>)>,
    mut c: Commands,
    mut kit: Kit,
) {
    let s = &mut *s;
    lit.0 = None;
    let side = desk.side();
    let mut show = false;
    if *a.tool != Tool::Spray || desk.job.board.is_none() {
        s.from = None;
    }
    let spot = a.at(Tool::Spray, &desk);
    if let Some(p) = spot {
        if a.ptr.thick != 0.0 {
            let i = (s.width as i32 + if a.ptr.thick > 0.0 { 1 } else { -1 }).clamp(0, WIDTHS.len() as i32 - 1);
            s.width = i as usize;
            a.sfx.write(Sfx::Detent);
        }
        let w = s.width();
        let at = snap(&desk.job, side, p);
        let b = desk.job.board.as_ref().unwrap();
        let on_hole = b.hole_at(at).is_some();
        let ring = if on_hole { 1.05 } else { (w * 0.5 + 0.25).max(0.45) };
        if let Some(from) = s.from {
            a.marks.0.push((local(b, from), if b.hole_at(from).is_some() { 1.05 } else { ring.min(0.8) }, Ink::Green));
            let key = (from, at, s.width, side, b.traces.len() * 4096 + b.holes.len());
            if s.last != Some(key) {
                s.last = Some(key);
                s.path = if from == at { Err(NoRoute::Joined) } else { b.route(b.end(side, from), b.end(side, at), w, side) };
                if let Ok(path) = &s.path {
                    for (e, g, mut m, _) in &mut ghosts {
                        // the other side is blue and dashed
                        let geo = if g.0 {
                            let skip: Vec<_> = pcb::Trace { id: 0, width: w, path: path.clone(), burnt: vec![] }.steps().into_iter().filter(|t| t.0 != side).collect();
                            ribbon(b, path, w, &skip, Some(side))
                        } else {
                            crate::slab::dashed(b, path, w, side)
                        };
                        m.0 = kit.meshes.add(geo.mesh());
                        c.entity(e).insert(ChildOf(*slab));
                    }
                }
            }
            show = s.path.is_ok();
            a.marks.0.push((local(b, at), ring, if show || from == at { Ink::White } else { Ink::Red }));
            if let Ok(path) = &s.path {
                let vias = path.windows(2).filter(|w| w[0].0 != w[1].0).map(|w| w[0].1);
                // a ring where it goes through the board
                a.marks.0.extend(vias.flat_map(|v| [(local(b, v), 0.95, Ink::Blue), (local(b, v), 0.55, Ink::White)]));
            }
            if a.ptr.pressed && from != at {
                match s.path.clone() {
                    Ok(path) => {
                        // keep going from there unless it ended on something
                        let open = !on_hole && b.nets().at(side, at).is_none();
                        desk.change().board.as_mut().unwrap().lay(path, w);
                        s.from = open.then_some(at);
                        s.last = None;
                        show = false;
                        a.sfx.write(Sfx::Spray);
                    }
                    Err(e) => a.nope(e.why()),
                }
            } else if a.ptr.cancel {
                s.from = None;
                a.sfx.write(Sfx::Back);
            }
        } else {
            let corner = p + half(b);
            let on = b.trace_near(side, corner.x, corner.y, 0.3).map(|t| t.0.id);
            lit.0 = on.filter(|_| !on_hole);
            let room = b.room(b.end(side, at), w);
            a.marks.0.push((local(b, at), ring, if room { Ink::White } else { Ink::Red }));
            if a.ptr.pressed {
                if room {
                    s.from = Some(at);
                    s.last = None;
                    a.sfx.write(Sfx::Pick);
                } else {
                    a.nope("too close to something else");
                }
            } else if a.ptr.cancel
                && let Some(id) = on
            {
                desk.change().board.as_mut().unwrap().scrape(id);
                a.sfx.write(Sfx::Strip);
            }
        }
    } else if a.ptr.cancel {
        s.from = None;
    }
    for (_, _, _, mut v) in &mut ghosts {
        v.set_if_neq(if show { Visibility::Inherited } else { Visibility::Hidden });
    }

    // nozzle rides along with the paint, or waits over the cursor
    let Some((_, mut t, mut vis)) = prop.iter_mut().find(|p| p.0.0 == Tool::Spray) else { return };
    let busy = fresh.iter().filter(|f| f.0.t * f.0.speed < f.1.length).min_by(|a, b| b.0.t.total_cmp(&a.0.t));
    let mut goal = None;
    if let (Some((f, of)), Some(b)) = (busy, &desk.job.board)
        && let Some(tr) = b.traces.iter().find(|t| t.id == of.id)
    {
        let mut left = f.t * f.speed;
        for w in tr.path.windows(2).filter(|w| w[0].0 == w[1].0) {
            let len = pcb::apart(w[0].1, w[1].1);
            if left <= len {
                let p = local(b, w[0].1).lerp(local(b, w[1].1), left / len.max(1e-3));
                goal = Some((a.world(p, 2.0, desk.flipped), 0.95));
                break;
            }
            left -= len;
        }
    }
    let goal = goal.or(spot.map(|p| (a.world(p, 4.0, desk.flipped) + vec3(2.5, 0.0, 1.5), 1.05)));
    vis.set_if_neq(if goal.is_some() { Visibility::Visible } else { Visibility::Hidden });
    if let Some((p, lean)) = goal {
        *t = Transform::from_translation(p).with_rotation(Quat::from_euler(EulerRot::YXZ, -0.6, 0.0, -lean)).with_scale(Vec3::splat(0.32));
    }
}

/// how fast solder flows, a good joint is about half a second
const FLOW: f32 = 1.9;

#[derive(Default)]
pub struct Melt {
    joint: Option<(u32, usize)>,
    /// seconds on it
    t: f32,
    good: bool,
}

pub fn iron(
    time: Res<Time>,
    mut a: Aim,
    mut m: Local<Melt>,
    mut hot: ResMut<Hot>,
    mut desk: ResMut<Desk>,
    mut prop: Query<(&Prop, &mut Transform, &mut Visibility), (Without<Slab>, Without<Feed>)>,
    mut feed: Single<(&mut Transform, &mut Visibility), (With<Feed>, Without<Slab>)>,
    mut c: Commands,
    mut kit: Kit,
) {
    let dt = time.delta_secs();
    let Some((_, mut t, mut vis)) = prop.iter_mut().find(|p| p.0.0 == Tool::Iron) else { return };
    let spot = a.at(Tool::Iron, &desk);
    if spot.is_none() || !a.ptr.down {
        *m = default();
    }
    let Some(p) = spot else {
        vis.set_if_neq(Visibility::Hidden);
        feed.1.set_if_neq(Visibility::Hidden);
        return;
    };
    let b = desk.job.board.clone().unwrap();
    let near = desk.job.leg_near(p, 2.2);
    if desk.flipped {
        // circles on whatever still needs doing
        for f in &desk.job.parts {
            for (h, s) in f.holes.iter().zip(&f.solder) {
                if *s < GOOD {
                    a.marks.0.push((local(&b, *h), 1.15, if *s > 0.0 { Ink::Red } else { Ink::White }));
                }
            }
        }
    }
    let mut touch = None;
    if let Some((id, leg, at)) = near {
        if desk.flipped {
            a.marks.0.push((local(&b, at), 1.4, Ink::Green));
        }
        touch = Some(at);
        if a.ptr.pressed {
            if desk.flipped {
                m.joint = Some((id, leg));
                desk.change();
                a.sfx.write(Sfx::Sizzle);
            } else {
                a.nope("solder goes on the back, press f to flip it");
            }
        } else if a.ptr.cancel && desk.job.part(id).is_some_and(|f| f.solder[leg] > 0.0) {
            let j = desk.change();
            j.part_mut(id).unwrap().solder[leg] = 0.0;
            j.bridges.retain(|x| x.0 != at && x.1 != at);
            a.sfx.write(Sfx::Strip);
        }
    }
    let mut melting = false;
    if let Some((id, leg)) = m.joint {
        let Some(at) = desk.job.part(id).map(|f| f.holes[leg]) else { return };
        // slipped off
        if near.is_none_or(|n| (n.0, n.1) != (id, leg)) {
            m.joint = None;
        } else {
            touch = Some(at);
            melting = true;
            let before = m.t;
            m.t += dt;
            *hot = Hot { joint: Some((id, leg)), heat: 1.0 };
            let f = desk.job.part_mut(id).unwrap();
            let old = f.solder[leg];
            f.solder[leg] = (old + dt * FLOW).min(BLOB + 0.4);
            let new = f.solder[leg];
            if old < 1.0 && new >= 1.0 && !m.good {
                m.good = true;
                a.sfx.write(Sfx::Ting);
            }
            if old < BLOB && new >= BLOB {
                // too much, it runs into the neighbours
                let holes: Vec<At> = b.holes.iter().map(|h| h.at).filter(|h| *h != at && pcb::apart(*h, at) < 2.7).collect();
                for h in holes {
                    let pair = (at.min(h), at.max(h));
                    if !desk.job.bridges.contains(&pair) {
                        desk.job.bridges.push(pair);
                    }
                }
                a.nope("thats a blob. right click sucks it off");
            }
            if (before / 0.6).floor() != (m.t / 0.6).floor() {
                a.sfx.write(Sfx::Sizzle);
            }
            if (before / 0.22).floor() != (m.t / 0.22).floor() || before == 0.0 {
                let at = a.world(local(&b, at), 1.5, true);
                wisp(&mut c, &mut kit, at);
            }
        }
    }
    let up = if melting { 0.6 } else { 4.5 };
    let tip = a.world(touch.map_or(p, |h| local(&b, h)), up, desk.flipped);
    let goal = tip + if melting { vec3(0.75, 0.0, 0.3) } else { vec3(2.0, 0.0, 1.0) };
    let k = if *vis == Visibility::Hidden { 1.0 } else { 1.0 - (-dt * 40.0).exp() };
    *t = Transform::from_translation(t.translation.lerp(goal, k)).with_rotation(Quat::from_euler(EulerRot::YXZ, -0.5, 0.0, -0.85)).with_scale(Vec3::splat(0.7));
    vis.set_if_neq(Visibility::Visible);
    feed.1.set_if_neq(if melting { Visibility::Visible } else { Visibility::Hidden });
    // it gets used up
    *feed.0 = Transform::from_translation(tip + vec3(-0.5, -(m.t * 9.0 % 1.0) * 0.3, 0.0)).with_scale(Vec3::splat(0.8));
}

#[derive(Resource, Default)]
pub struct Snip {
    queue: VecDeque<(u32, usize)>,
    now: Option<((u32, usize), f32)>,
}

const S_IN: f32 = 0.13;
const S_BITE: f32 = 0.2;
const S_OUT: f32 = 0.36;

pub fn snips(
    time: Res<Time>,
    mut a: Aim,
    mut s: ResMut<Snip>,
    mut desk: ResMut<Desk>,
    mut prop: Query<(&Prop, &mut Transform, &mut Visibility), Without<Slab>>,
    mut jaws: Query<(&Jaw, &mut Transform), (Without<Prop>, Without<Slab>)>,
    mut c: Commands,
    mut kit: Kit,
) {
    let Some((_, mut t, mut vis)) = prop.iter_mut().find(|p| p.0.0 == Tool::Snips) else { return };
    let s = &mut *s;
    let long = |j: &Job, l: (u32, usize)| j.part(l.0).is_some_and(|f| !f.cut[l.1] && f.kind.tail_len() > STUB + 0.2);
    if let Some(p) = a.at(Tool::Snips, &desk) {
        let b = desk.job.board.clone().unwrap();
        if let Some((id, leg, at)) = desk.job.leg_near(p, 2.6) {
            let ok = desk.flipped && long(&desk.job, (id, leg));
            a.marks.0.push((local(&b, at), 1.4, if ok { Ink::Green } else { Ink::Grey }));
            if a.ptr.pressed {
                if !desk.flipped {
                    a.nope("the long legs are on the back, press f to flip it");
                } else if !ok {
                    a.nope("short enough already");
                } else if desk.job.part(id).is_some_and(|f| f.solder[leg] < GOOD) {
                    a.nope("solder it first");
                } else if !s.queue.contains(&(id, leg)) {
                    s.queue.push_back((id, leg));
                }
            }
        }
    }
    if s.now.is_none() {
        s.now = s.queue.pop_front().map(|l| (l, 0.0));
    }
    let Some((leg, now)) = &mut s.now else {
        vis.set_if_neq(Visibility::Hidden);
        return;
    };
    let (before, leg) = (*now, *leg);
    *now += time.delta_secs() * if s.queue.is_empty() { 1.0 } else { 1.5 };
    let now = *now;
    let Some((b, at)) = desk.job.board.clone().zip(desk.job.part(leg.0).map(|f| f.holes[leg.1])) else {
        s.now = None;
        return;
    };
    let ramp = |x: f32, y: f32| ((now - x) / (y - x)).clamp(0.0, 1.0);
    let far = (1.0 - ramp(0.0, S_IN)).powi(2) + ramp(S_BITE + 0.05, S_OUT).powi(2);
    let open = 0.26 * (1.0 - ramp(S_IN, S_BITE)) + 0.2 * ramp(S_BITE + 0.03, S_OUT);
    let spot = a.world(local(&b, at), STUB - THICK + 0.5, desk.flipped);
    // comes in from the front right
    let turn = Quat::from_euler(EulerRot::YXZ, 0.6, -0.12, 0.0);
    let back = turn * Vec3::Z;
    *t = Transform::from_translation(spot + back * (0.55 * 23.0 + far * 40.0) + Vec3::Y * far * 12.0).with_rotation(turn).with_scale(Vec3::splat(0.55));
    vis.set_if_neq(Visibility::Visible);
    for (j, mut jt) in &mut jaws {
        jt.rotation = Quat::from_rotation_y(-j.0 * open);
    }
    if before < S_BITE && now >= S_BITE {
        a.sfx.write(Sfx::Snip);
        if let Some(f) = desk.change().part_mut(leg.0) {
            f.cut[leg.1] = true;
        }
        let tin = kit.look.tin.clone();
        let len = 8.0;
        let g = Geo::lathe(&[(0.0, -len * 0.5), (0.27, -len * 0.5), (0.27, len * 0.5), (0.0, len * 0.5)], 10);
        c.spawn((kit.solid(g, &tin), Transform::from_translation(spot + Vec3::Y * len * 0.5), Scrap { v: vec3(-46.0, 90.0, 30.0), age: 0.0, floor: spot.y - 0.8 }));
    }
    if now >= S_OUT {
        s.now = None;
    }
}

#[derive(Component)]
pub struct Bar;
#[derive(Component)]
pub struct Button(usize);

pub fn hud(mut c: Commands, mut fonts: ResMut<Assets<Font>>) {
    let face = fonts.add(Font::from_bytes(ui::FACE.to_vec()));
    c.spawn((
        Bar,
        Visibility::Hidden,
        Node { width: percent(100), bottom: px(LIFT), position_type: PositionType::Absolute, justify_content: JustifyContent::Center, ..default() },
    ))
    .with_children(|c| {
        c.spawn(ui::sheet(Node::default())).with_children(|c| {
            for i in 0..COUNT {
                let (key, name) = BAR.get(i).map_or(("f".into(), "flip"), |b| ((i + 1).to_string(), b.1));
                c.spawn((
                    Button(i),
                    Node {
                        width: px(BUTTON.x),
                        height: px(BUTTON.y),
                        column_gap: px(7),
                        align_items: AlignItems::Center,
                        justify_content: JustifyContent::Center,
                        border: UiRect::left(px((i > 0) as u8 as f32)),
                        ..default()
                    },
                    BackgroundColor(Color::NONE),
                    BorderColor::all(ui::LINE),
                    children![(Text::new(key), ui::font(&face, 11.0), TextColor(ui::DIM)), (Text::new(name), ui::font(&face, 13.0), TextColor(ui::INK))],
                ));
            }
        });
    });
}

pub fn draw_bar(
    window: Single<&Window>,
    ptr: Res<Ptr>,
    (mode, screen, tool, desk, saw): (Res<Mode>, Res<crate::Screen>, Res<Tool>, Res<Desk>, Res<crate::saw::Saw>),
    mut bar: Single<&mut Visibility, With<Bar>>,
    mut q: Query<(&Button, &mut BackgroundColor, &Children)>,
    mut texts: Query<(&mut TextColor, &mut Text)>,
) {
    let on = *screen == crate::Screen::Bench && !saw.busy();
    bar.set_if_neq(if on { Visibility::Inherited } else { Visibility::Hidden });
    let size = vec2(window.width(), window.height());
    for (b, mut bg, kids) in &mut q {
        // greyed out while the power is on
        let off = *mode == Mode::Play && BAR.get(b.0).is_some_and(|t| !matches!(t.0, Tool::Hand | Tool::Meter));
        let picked = BAR.get(b.0).map_or(desk.flipped, |t| t.0 == *tool);
        for (i, kid) in kids.iter().enumerate() {
            let Ok((mut ink, mut text)) = texts.get_mut(kid) else { continue };
            let see = if off { 0.3 } else { 1.0 } * if i == 0 { 0.6 } else { 1.0 };
            ink.set_if_neq(TextColor(ui::on(picked).with_alpha(see)));
            // f looks for parts while drilling
            let key = if *tool == Tool::Drill { "" } else { "f" };
            if b.0 == BAR.len() && i == 0 && text.0 != key {
                text.0 = key.into();
            }
        }
        let want = if picked {
            ui::PICK
        } else if !off && button(b.0, size).contains(ptr.pos) {
            ui::HOVER
        } else {
            Color::NONE
        };
        bg.set_if_neq(BackgroundColor(want));
    }
}

/// for the hint line
pub fn hint(t: Tool, spray: &Spray, desk: &Desk) -> &'static str {
    let (todo, legs) = desk.job.todo();
    match t {
        Tool::Drill => "click to drill, right click fills a hole back in. f shows where the pins of a part go",
        Tool::Spray if spray.from.is_some() => "click where it should go, shift + scroll for thickness, right click stops",
        Tool::Spray => "click a hole to start a trace, shift + scroll for thickness, right click scrapes one off",
        Tool::Iron if legs == 0 => "nothing to solder yet, put some parts in first",
        Tool::Iron if todo > 0 => "hold the mouse on a leg until it flows. right click sucks solder off",
        Tool::Iron => "every leg is soldered. 5 snips them short, tab turns on the power",
        Tool::Snips => "click a leg to cut it short. you dont have to, it just looks better",
        Tool::Meter => "",
        Tool::Fill if desk.job.board.as_ref().is_some_and(|b| b.fills[desk.side() as usize].is_empty()) => "click a leg to fill this side with copper thats joined to it, usually ground",
        Tool::Fill => "click more legs to join them to the fill, or again to take them out. right click clears this side",
        Tool::Text => "click where the text goes, click old text to change it, right click deletes it",
        Tool::Hand => "",
    }
}
