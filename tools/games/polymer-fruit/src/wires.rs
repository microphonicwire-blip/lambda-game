//! solid core jumper wire that lies flat on the board, plus the tool that cuts and strips it

use crate::board::TOP;
use crate::parts::{Kit, Tint};
use crate::shapes::{Geo, fillet, length, slice};
use crate::sound::Sfx;
use bevy::prelude::*;
use std::collections::VecDeque;

pub const R: f32 = 0.78;
const R_COPPER: f32 = 0.34;
/// how long the way up is for its height
const RAMP: f32 = 0.45;
/// how deep the bare end goes into the hole
const DEPTH: f32 = 4.2;
const HOVER: f32 = 7.0;

#[derive(Clone, Copy, PartialEq, Debug, serde::Serialize, serde::Deserialize)]
pub enum Route {
    XFirst,
    ZFirst,
    Straight,
    /// out to this line, along it, and back in
    AlongZ(f32),
    AlongX(f32),
}

/// how many separate things one wire can climb over
pub const HUMPS: usize = 5;

/// something it has to climb over, in millimetres along the wire
#[derive(Clone, Copy, PartialEq, Debug, Default)]
pub struct Hump {
    pub from: f32,
    pub to: f32,
    pub top: f32,
}

impl Route {
    pub fn next(self) -> Self {
        match self {
            Route::XFirst => Route::ZFirst,
            Route::ZFirst => Route::Straight,
            _ => Route::XFirst,
        }
    }
}

#[derive(Component, Clone, Copy, PartialEq, Debug)]
pub struct WireShape {
    /// bench positions of both ends
    pub a: Vec2,
    pub b: Vec2,
    pub route: Route,
    /// stacks over wires it crosses
    pub layer: u8,
    pub lift_a: f32,
    pub lift_b: f32,
    /// 0 is fully insulated, 1 is ready to plug in
    pub strip_a: f32,
    pub strip_b: f32,
    pub color: Tint,
    pub humps: [Hump; HUMPS],
}

impl WireShape {
    pub fn new(color: Tint) -> Self {
        Self {
            a: Vec2::ZERO,
            b: Vec2::ZERO,
            route: Route::XFirst,
            layer: 0,
            lift_a: 0.0,
            lift_b: 0.0,
            strip_a: 0.0,
            strip_b: 0.0,
            color,
            humps: default(),
        }
    }

    pub fn mid(&self) -> Vec2 {
        (self.a + self.b) * 0.5
    }

    fn lift(&self) -> f32 {
        (self.lift_a + self.lift_b) * 0.5
    }

    /// flat outline seen from above
    pub fn plan(&self) -> Vec<Vec2> {
        let corner = match self.route {
            Route::XFirst => vec2(self.b.x, self.a.y),
            Route::ZFirst => vec2(self.a.x, self.b.y),
            Route::Straight => return vec![self.a, self.b],
            Route::AlongZ(_) | Route::AlongX(_) => {
                let (p, q) = match self.route {
                    Route::AlongZ(z) => (vec2(self.a.x, z), vec2(self.b.x, z)),
                    Route::AlongX(x) => (vec2(x, self.a.y), vec2(x, self.b.y)),
                    _ => unreachable!(),
                };
                let mut out = vec![self.a, p, q, self.b];
                out.dedup_by(|a, b| a.distance(*b) < 0.3);
                return out;
            }
        };
        if corner.distance(self.a) < 0.3 || corner.distance(self.b) < 0.3 {
            return vec![self.a, self.b];
        }
        vec![self.a, corner, self.b]
    }

    /// centerline, height 0 is the board surface
    pub fn path(&self) -> Vec<Vec3> {
        let plan = self.plan();
        let total: f32 = plan.windows(2).map(|w| w[0].distance(w[1])).sum::<f32>().max(0.01);
        let rest = R + self.layer as f32 * R * 2.05;
        let mut pts = vec![vec3(self.a.x, self.lift_a - DEPTH, self.a.y)];
        let mut s = 0.0;
        // where it bends, seen from above or from the side
        let mut stops: Vec<(f32, Vec2)> = vec![(0.0, plan[0])];
        for w in plan.windows(2) {
            let len = w[0].distance(w[1]);
            for h in self.humps.iter().filter(|h| h.top > 0.0) {
                let ramp = h.top * RAMP;
                for x in [h.from - ramp, h.from, h.to, h.to + ramp] {
                    if x > s + 0.05 && x < s + len - 0.05 {
                        stops.push((x, w[0].lerp(w[1], (x - s) / len)));
                    }
                }
            }
            s += len;
            stops.push((s, w[1]));
        }
        stops.sort_by(|a, b| a.0.total_cmp(&b.0));
        for (s, p) in stops {
            let over = self.humps.iter().filter(|h| h.top > 0.0).map(|h| {
                let out = (h.from - s).max(s - h.to).max(0.0) / (h.top * RAMP);
                (h.top + 0.25) * (1.0 - out).max(0.0)
            });
            let y = rest + over.fold(0.0, f32::max);
            pts.push(vec3(p.x, y + self.lift_a.lerp(self.lift_b, s / total), p.y));
        }
        pts.push(vec3(self.b.x, self.lift_b - DEPTH, self.b.y));
        fillet(&pts, 1.25)
    }

    /// distance along a ray to this wire, if it passes close enough
    pub fn hit(&self, ray: &Ray3d) -> Option<f32> {
        let mut best = None;
        for w in self.path().windows(2) {
            for k in 0..=(w[0].distance(w[1]) / 0.6) as i32 {
                let p = w[0].move_towards(w[1], k as f32 * 0.6) + Vec3::Y * TOP;
                if p.y < TOP {
                    continue;
                }
                let t = (p - ray.origin).dot(*ray.direction);
                if ray.get_point(t).distance(p) < 1.15 && best.is_none_or(|b| t < b) {
                    best = Some(t);
                }
            }
        }
        best
    }

    /// they share a spot on the board, seen from above
    pub fn crosses(&self, o: &WireShape) -> bool {
        let (mine, theirs) = (self.plan(), o.plan());
        mine.windows(2).any(|m| theirs.windows(2).any(|t| gap(m[0], m[1], t[0], t[1]) < R * 1.9))
    }

    /// first layer where this wire doesnt cut through another one
    pub fn free_layer<'a>(&self, others: impl Iterator<Item = &'a WireShape>) -> u8 {
        let used: Vec<u8> = others.filter(|o| self.crosses(o)).map(|o| o.layer).collect();
        (0..=u8::MAX).find(|l| !used.contains(l)).unwrap_or(0)
    }
}

/// shortest distance between two flat segments
fn gap(a: Vec2, b: Vec2, c: Vec2, d: Vec2) -> f32 {
    let side = |p: Vec2, q: Vec2, r: Vec2| (q - p).perp_dot(r - p);
    if side(a, b, c) * side(a, b, d) < 0.0 && side(c, d, a) * side(c, d, b) < 0.0 {
        return 0.0;
    }
    let to = |p: Vec2, a: Vec2, b: Vec2| {
        let t = ((p - a).dot(b - a) / a.distance_squared(b).max(1e-6)).clamp(0.0, 1.0);
        p.distance(a.lerp(b, t))
    };
    to(a, c, d).min(to(b, c, d)).min(to(c, a, b)).min(to(d, a, b))
}

/// insulation and copper, centered between both ends and level with the lift
pub fn geometry(s: &WireShape) -> (Geo, Geo) {
    let mid = s.mid();
    let path: Vec<Vec3> = s.path().iter().map(|p| *p - vec3(mid.x, s.lift(), mid.y)).collect();
    let len = length(&path);
    let bare = DEPTH + 0.15;
    let (from, to) = (bare * s.strip_a, len - bare * s.strip_b);
    let skin = Geo::tube(&slice(&path, from, to), R, 14);
    let mut copper = Geo::default();
    copper.add(Geo::tube(&slice(&path, 0.0, from + 0.4), R_COPPER, 10));
    copper.add(Geo::tube(&slice(&path, to - 0.4, len), R_COPPER, 10));
    (skin, copper)
}

#[derive(Component)]
pub struct WireMeshes {
    skin: Entity,
    copper: Entity,
}

pub fn spawn(c: &mut Commands, kit: &mut Kit, shape: WireShape) -> Entity {
    let paint = kit.paint(shape.color.wire_rgb());
    let copper_mat = kit.look.copper.clone();
    let root = c.spawn((shape, Transform::default(), Visibility::default())).id();
    let skin = c.spawn((kit.solid(Geo::default(), &paint), ChildOf(root))).id();
    let copper = c.spawn((kit.solid(Geo::default(), &copper_mat), ChildOf(root))).id();
    c.entity(root).insert(WireMeshes { skin, copper });
    root
}

pub fn rebuild(
    mut wires: Query<(&WireShape, &WireMeshes, &mut Transform), Changed<WireShape>>,
    mut c: Commands,
    mut meshes: ResMut<Assets<Mesh>>,
) {
    for (shape, parts, mut t) in &mut wires {
        let (skin, copper) = geometry(shape);
        c.entity(parts.skin).insert(Mesh3d(meshes.add(skin.mesh())));
        c.entity(parts.copper).insert(Mesh3d(meshes.add(copper.mesh())));
        let m = shape.mid();
        t.translation = vec3(m.x, TOP + shape.lift(), m.y);
    }
}

/// one wire end waiting to be cut, stripped and plugged in
#[derive(Clone, Copy)]
pub struct Job {
    pub wire: Entity,
    pub second: bool,
}

#[derive(Resource, Default)]
pub struct Crimper {
    pub jobs: VecDeque<Job>,
    t: f32,
}

#[derive(Component)]
pub struct Pliers {
    halves: [Entity; 2],
}

/// loose bit of insulation
#[derive(Component)]
pub struct Scrap {
    v: Vec3,
    age: f32,
}

pub fn spawn_pliers(c: &mut Commands, kit: &mut Kit) {
    let (steel, grip) = (kit.look.steel.clone(), kit.look.grip.clone());
    let root = c.spawn((Pliers { halves: [Entity::PLACEHOLDER; 2] }, Transform::default(), Visibility::Hidden)).id();
    let halves = [-1.0, 1.0].map(|s: f32| {
        let half = c.spawn((Transform::default(), Visibility::default(), ChildOf(root))).id();
        // jaw runs from the pivot to the tip at -Z, the handle crosses over to the other side
        let mut metal = Geo::default();
        let jaw = |z0: f32, w0: f32, z1: f32, w1: f32, h0: f32, h1: f32| {
            let v = |x: f32, y: f32, z: f32| vec3(x * s, y, z);
            let (a, b) = ([v(0.12, -h0, z0), v(w0, -h0, z0), v(w0, h0, z0), v(0.12, h0, z0)],
                          [v(0.12, -h1, z1), v(w1, -h1, z1), v(w1, h1, z1), v(0.12, h1, z1)]);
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
        metal.add(jaw(-13.0, 5.2, -24.0, 1.7, 1.7, 0.9));
        metal.add(Geo::tube(&fillet(&[vec3(-2.5 * s, 0.0, 0.0), vec3(-5.5 * s, 0.0, 9.0), vec3(-8.5 * s, 0.0, 16.0)], 4.0), 2.0, 14));
        metal.add(Geo::lathe(&[(4.4, -2.5), (4.4, 2.3), (3.9, 2.7), (0.0, 2.7)], 28));
        c.spawn((kit.solid(metal, &steel), ChildOf(half)));
        let path = [vec3(-7.0 * s, 0.0, 12.5), vec3(-12.5 * s, 0.0, 30.0), vec3(-13.5 * s, 0.0, 60.0), vec3(-10.5 * s, 0.0, 88.0)];
        let mut g = Geo::tube(&fillet(&path, 14.0), 3.6, 18);
        g.add(Geo::lathe(&crate::parts::sphere(3.6), 18).at(-10.5 * s, 0.0, 88.0));
        c.spawn((kit.solid(g, &grip), ChildOf(half)));
        half
    });
    c.entity(root).insert(Pliers { halves });
}

/// tool size, a bit smaller than life so you can see the board
const TOOL: f32 = 0.7;
const T_IN: f32 = 0.16;
const T_BITE: f32 = 0.24;
const T_STRIP: f32 = 0.40;
const T_DROP: f32 = 0.50;
const T_END: f32 = 0.62;

/// slide in, snip, strip, push the end into its hole
pub fn run_crimper(
    time: Res<Time>,
    mut job: ResMut<Crimper>,
    mut wires: Query<&mut WireShape>,
    pliers: Single<(&Pliers, &mut Transform, &mut Visibility)>,
    mut halves: Query<&mut Transform, Without<Pliers>>,
    mut c: Commands,
    mut kit: Kit,
    mut sfx: MessageWriter<Sfx>,
) {
    let (tool, mut at, mut vis) = pliers.into_inner();
    let Some(j) = job.jobs.front().copied() else {
        vis.set_if_neq(Visibility::Hidden);
        return;
    };
    let Ok(mut w) = wires.get_mut(j.wire) else {
        job.jobs.pop_front();
        job.t = 0.0;
        return;
    };
    let (t0, dt) = (job.t, time.delta_secs());
    // hurry up when more work is waiting
    job.t += dt * if job.jobs.len() > 1 { 1.8 } else { 1.0 };
    let t = job.t;
    let hit = |at: f32| t0 < at && t >= at;
    let ramp = |a: f32, b: f32| ((t - a) / (b - a)).clamp(0.0, 1.0);

    let strip = ramp(T_BITE, T_STRIP);
    let drop = ramp(T_DROP, T_END).powi(2);
    let lift = HOVER * (1.0 - drop);
    let end = if j.second { w.b } else { w.a };
    if j.second {
        (w.strip_b, w.lift_b) = (strip, lift);
    } else {
        (w.strip_a, w.lift_a) = (strip, lift);
    }

    let come = 1.0 - (1.0 - ramp(0.0, T_IN)).powi(3);
    let go = ramp(T_STRIP, T_END).powi(2);
    let away = (1.0 - come) * 46.0 + go * 70.0;
    let yaw = Quat::from_rotation_y(0.62);
    // jaws start at the top of the bare part and pull the skin off downwards
    let y = TOP + HOVER + 0.2 - strip * (DEPTH + 0.6) + go * 9.0;
    at.rotation = yaw * Quat::from_rotation_x(-0.42);
    at.scale = Vec3::splat(TOOL);
    at.translation = vec3(end.x, y, end.y) + at.rotation * vec3(0.0, 0.0, 22.5 * TOOL + away);
    vis.set_if_neq(Visibility::Inherited);
    let open = 0.17 * (1.0 - ramp(T_IN, T_BITE)) + 0.2 * ramp(T_STRIP, T_DROP);
    for (h, s) in tool.halves.into_iter().zip([1.0, -1.0]) {
        if let Ok(mut h) = halves.get_mut(h) {
            h.rotation = Quat::from_rotation_y((open + 0.012) * s);
        }
    }

    if hit(T_BITE - 0.02) {
        sfx.write(Sfx::Snip);
    }
    if hit(T_BITE + 0.03) {
        sfx.write(Sfx::Strip);
    }
    if hit(T_STRIP) {
        let paint = kit.paint(w.color.wire_rgb());
        let g = Geo::tube(&[Vec3::NEG_Y * 1.7, Vec3::Y * 1.7], R, 14);
        c.spawn((
            kit.solid(g, &paint),
            Transform::from_xyz(end.x, TOP + 1.8, end.y),
            Scrap { v: vec3(38.0, 40.0, 52.0), age: 0.0 },
        ));
    }
    if t >= T_END {
        sfx.write(Sfx::Plug);
        job.jobs.pop_front();
        job.t = 0.0;
    }
}

pub fn scraps(time: Res<Time>, mut c: Commands, mut q: Query<(Entity, &mut Scrap, &mut Transform)>) {
    let dt = time.delta_secs();
    for (e, mut s, mut t) in &mut q {
        s.age += dt;
        s.v.y -= 900.0 * dt;
        t.translation += s.v * dt;
        let floor = TOP + R;
        if t.translation.y < floor {
            t.translation.y = floor;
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

pub const LIFTED: f32 = HOVER;

#[cfg(test)]
mod tests {
    use super::*;

    fn wire(a: Vec2, b: Vec2, route: Route) -> WireShape {
        WireShape { a, b, route, ..WireShape::new(Tint::Red) }
    }

    #[test]
    fn ends_go_straight_down_into_the_holes() {
        let w = wire(vec2(0.0, 0.0), vec2(20.0, 10.0), Route::XFirst);
        let p = w.path();
        assert_eq!(p[0], vec3(0.0, -DEPTH, 0.0));
        assert_eq!(*p.last().unwrap(), vec3(20.0, -DEPTH, 10.0));
        assert!(p.iter().all(|p| p.y <= R + 1e-3));
    }

    #[test]
    fn crossing_wires_stack() {
        let a = wire(vec2(0.0, 0.0), vec2(20.0, 0.0), Route::Straight);
        let b = wire(vec2(10.0, -10.0), vec2(10.0, 10.0), Route::Straight);
        let c = wire(vec2(0.0, 5.0), vec2(8.0, 5.0), Route::Straight);
        assert_eq!(b.free_layer([a].iter()), 1);
        assert_eq!(c.free_layer([a].iter()), 0);
    }
}
