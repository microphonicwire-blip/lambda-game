//! a spare hand to wave at sensors, and how much light gets where

use crate::Mode;
use crate::board::{TOP, over_board};
use crate::edit::{Hover, Pick, Placed, Ptr, Target, ray_box};
use crate::models::{Gadget, SONAR_EYE};
use crate::parts::{Kind, Kit, LedState, RgbState};
use crate::play::Bridge;
use crate::shapes::Geo;
use crate::sound::Sfx;
use bevy::platform::collections::HashMap;
use bevy::prelude::*;
use sim::runner::Cmd;

/// it would cover the whole board at full size
const SIZE: f32 = 0.62;
pub const REST: Vec3 = vec3(112.0, 14.5, 66.0);
/// how far away the wall is
const WALL: f32 = 2400.0;

#[derive(Component)]
pub struct Glove;

#[derive(Resource)]
pub struct Room {
    pub lit: bool,
    level: f32,
    pub held: bool,
    /// where the held hand is
    at: Vec3,
    sway: Vec2,
    /// what every photoresistor is right now
    ohms: HashMap<Entity, f64>,
}

impl Default for Room {
    fn default() -> Self {
        Self { lit: true, level: 1.0, held: false, at: REST, sway: Vec2::ZERO, ohms: default() }
    }
}

impl Room {
    pub fn ohms(&self, e: Entity) -> f64 {
        self.ohms.get(&e).copied().unwrap_or(1000.0)
    }
}

/// smooth union of tapered capsules, meshed with surface nets
fn blob(parts: &[(Vec3, Vec3, f32, f32)], soft: f32, cell: f32) -> Geo {
    let dist = |p: Vec3| -> f32 {
        let mut d = f32::MAX;
        for &(a, b, ra, rb) in parts {
            let ab = b - a;
            let t = ((p - a).dot(ab) / ab.length_squared()).clamp(0.0, 1.0);
            let e = (p - a - ab * t).length() - ra - (rb - ra) * t;
            let h = (0.5 + 0.5 * (d - e) / soft).clamp(0.0, 1.0);
            d = if d == f32::MAX { e } else { d + (e - d) * h - soft * h * (1.0 - h) };
        }
        d
    };
    let grow = |p: Vec3, r: f32| (p - r, p + r);
    let (mut lo, mut hi) = (Vec3::MAX, Vec3::MIN);
    for &(a, b, ra, rb) in parts {
        for (l, h) in [grow(a, ra), grow(b, rb)] {
            (lo, hi) = (lo.min(l), hi.max(h));
        }
    }
    let lo = lo - cell * 2.0;
    let n = ((hi - lo) / cell).ceil().as_ivec3() + 3;
    let id = |p: IVec3| (p.x + n.x * (p.y + n.y * p.z)) as usize;
    let mut field = vec![0.0f32; (n.x * n.y * n.z) as usize];
    for z in 0..n.z {
        for y in 0..n.y {
            for x in 0..n.x {
                field[id(ivec3(x, y, z))] = dist(lo + vec3(x as f32, y as f32, z as f32) * cell);
            }
        }
    }
    let mut g = Geo::default();
    let mut verts = vec![u32::MAX; field.len()];
    let corners: Vec<IVec3> = (0..8).map(|i| ivec3(i & 1, i >> 1 & 1, i >> 2)).collect();
    for z in 0..n.z - 1 {
        for y in 0..n.y - 1 {
            for x in 0..n.x - 1 {
                let c = ivec3(x, y, z);
                let v: Vec<f32> = corners.iter().map(|k| field[id(c + *k)]).collect();
                let inside = v.iter().filter(|v| **v < 0.0).count();
                if inside == 0 || inside == 8 {
                    continue;
                }
                // average of where the edges cross zero
                let (mut sum, mut count) = (Vec3::ZERO, 0.0);
                for i in 0..8usize {
                    for axis in [1, 2, 4] {
                        let j = i | axis;
                        if i & axis == 0 && (v[i] < 0.0) != (v[j] < 0.0) {
                            let t = v[i] / (v[i] - v[j]);
                            sum += corners[i].as_vec3().lerp(corners[j].as_vec3(), t);
                            count += 1.0;
                        }
                    }
                }
                let p = lo + (c.as_vec3() + sum / count) * cell;
                let e = cell * 0.5;
                let slope = |a: Vec3| dist(p + a * e) - dist(p - a * e);
                let normal = vec3(slope(Vec3::X), slope(Vec3::Y), slope(Vec3::Z)).normalize_or_zero();
                verts[id(c)] = g.vert(p, normal, Vec2::ZERO);
            }
        }
    }
    // a quad across every edge that changes sign
    for z in 1..n.z - 1 {
        for y in 1..n.y - 1 {
            for x in 1..n.x - 1 {
                let c = ivec3(x, y, z);
                for (d, u, w) in [(IVec3::X, IVec3::Y, IVec3::Z), (IVec3::Y, IVec3::Z, IVec3::X), (IVec3::Z, IVec3::X, IVec3::Y)] {
                    let (a, b) = (field[id(c)] < 0.0, field[id(c + d)] < 0.0);
                    if a == b {
                        continue;
                    }
                    let q = [c, c - u, c - u - w, c - w].map(|p| verts[id(p)]);
                    let order = if a { [0, 1, 2, 0, 2, 3] } else { [0, 2, 1, 0, 3, 2] };
                    g.idx.extend(order.map(|i| q[i]));
                }
            }
        }
    }
    g
}

/// right hand, palm down, fingers pointing at -Z, origin in the middle of the palm
fn glove() -> Geo {
    let mut p = vec![];
    // palm: a fan of fat capsules from the wrist to the knuckles
    for (x, r) in [(-31.0, 12.5), (-11.0, 13.5), (9.0, 13.0), (28.0, 11.5)] {
        p.push((vec3(x * 0.55, 1.0, 46.0), vec3(x, 2.0, -34.0 + (x + 11.0f32).abs() * 0.1), 14.0, r));
    }
    // heel of the thumb
    p.push((vec3(-20.0, -4.0, 38.0), vec3(-37.0, -4.0, 6.0), 14.0, 12.0));
    let mut finger = |base: Vec3, spread: f32, len: f32, r: f32, curl: f32| {
        let mut at = base;
        let mut angle = 0.05f32;
        for (k, part) in [0.44, 0.31, 0.25].into_iter().enumerate() {
            let dir = vec3(spread * angle.cos(), -angle.sin(), -angle.cos()).normalize();
            let next = at + dir * len * part;
            let thin = |k: usize| r * (1.0 - 0.07 * k as f32);
            p.push((at, next, thin(k), thin(k + 1)));
            at = next;
            angle += curl;
        }
    };
    finger(vec3(-32.0, 3.0, -36.0), -0.17, 68.0, 8.6, 0.14);
    finger(vec3(-11.0, 4.0, -40.0), -0.04, 78.0, 8.9, 0.11);
    finger(vec3(10.0, 3.5, -38.0), 0.09, 72.0, 8.5, 0.14);
    finger(vec3(30.0, 2.0, -32.0), 0.24, 56.0, 7.4, 0.18);
    p.push((vec3(-38.0, -5.0, 4.0), vec3(-58.0, -7.0, -20.0), 11.5, 10.2));
    p.push((vec3(-58.0, -7.0, -20.0), vec3(-66.0, -8.0, -46.0), 10.0, 8.6));
    // wrist
    p.push((vec3(0.0, 1.0, 44.0), vec3(0.0, 1.0, 84.0), 20.0, 22.0));
    blob(&p, 5.0, 2.4)
}

pub fn setup(mut c: Commands, mut kit: Kit) {
    let blue = kit.mats.add(StandardMaterial { reflectance: 0.45, ..crate::look::plastic([54, 96, 196], 0.42) });
    let coat = kit.paint([232, 233, 230]);
    let e = c
        .spawn((
            Glove,
            Target::Hand,
            Pick { c: vec3(-6.0, 0.0, -8.0), h: vec3(48.0, 14.0, 92.0) },
            kit.solid(glove(), &blue),
            Transform::from_translation(REST).with_scale(Vec3::splat(SIZE)),
            Visibility::Hidden,
        ))
        .id();
    // rolled edge of the glove, then a lab coat
    let lay = Transform::from_xyz(0.0, 1.0, 74.0).with_rotation(Quat::from_rotation_x(std::f32::consts::FRAC_PI_2));
    let cuff = Geo::lathe(&[(22.6, 0.0), (24.0, 0.8), (24.4, 2.2), (24.0, 3.6), (22.6, 4.4)], 40).xf(lay);
    c.spawn((kit.solid(cuff, &blue), ChildOf(e)));
    let sleeve = Geo::lathe(&[(23.0, 9.0), (28.0, 7.0), (29.6, 8.0), (31.0, 30.0), (32.0, 62.0), (30.0, 62.5), (0.0, 62.5)], 40).xf(lay);
    c.spawn((kit.solid(sleeve, &coat), ChildOf(e)));
}

/// grab it and let go of it
pub fn carry(
    mode: Res<Mode>,
    ptr: Res<Ptr>,
    hover: Res<Hover>,
    keys: Res<ButtonInput<KeyCode>>,
    laptop: Res<crate::laptop::Laptop>,
    mut room: ResMut<Room>,
    mut sfx: MessageWriter<Sfx>,
) {
    if keys.just_pressed(KeyCode::KeyL) && !laptop.open {
        room.lit = !room.lit;
        sfx.write(Sfx::ButtonDown);
    }
    if *mode == Mode::Edit {
        room.held = false;
    } else if room.held && (ptr.pressed || ptr.cancel) {
        room.held = false;
        sfx.write(Sfx::Back);
    } else if ptr.pressed && hover.target() == Some(Target::Hand) {
        room.held = true;
        room.at = REST;
        sfx.write(Sfx::Pick);
    }
}

/// where a sensor sits and which way it looks
fn eye(at: &GlobalTransform) -> (Vec3, Vec3) {
    (at.transform_point(SONAR_EYE), at.rotation() * Vec3::Z)
}

pub fn pose(
    time: Res<Time>,
    mode: Res<Mode>,
    ptr: Res<Ptr>,
    mut room: ResMut<Room>,
    hand: Single<(&mut Transform, &mut Visibility), With<Glove>>,
    parts: Query<(&Placed, &GlobalTransform), Without<Glove>>,
) {
    let (mut t, mut vis) = hand.into_inner();
    vis.set_if_neq(if *mode == Mode::Play { Visibility::Inherited } else { Visibility::Hidden });
    let dt = time.delta_secs();
    let k = 1.0 - (-dt * 14.0).exp();
    let mut goal = Transform::from_translation(REST).with_rotation(Quat::from_rotation_y(0.3));
    if room.held {
        // in front of a sensor it stands up with the palm toward it
        let p = ptr.on_plane(TOP + 26.0).unwrap_or(vec2(room.at.x, room.at.z));
        let p = p.clamp(vec2(-170.0, -110.0), vec2(170.0, 230.0));
        let facing = parts.iter().filter(|s| s.0.kind == Kind::Sonar).map(|s| eye(s.1)).find(|(from, dir)| {
            let to = vec3(p.x, from.y, p.y) - *from;
            to.length() < 8.0 || to.normalize().dot(*dir) > 0.75
        });
        let was = room.at;
        match facing {
            Some((from, dir)) => {
                let fingers = (dir.cross(Vec3::Y) * 0.8 + Vec3::Y * 0.6).normalize();
                let turn = Quat::from_mat3(&Mat3::from_cols(-fingers.cross(-dir), dir, -fingers));
                goal = Transform::from_xyz(p.x, from.y + 20.0, p.y).with_rotation(turn);
            }
            None => {
                // palm down, low enough to put a photoresistor in the dark
                let tall = parts
                    .iter()
                    .filter(|s| (vec2(s.1.translation().x, s.1.translation().z) - p + vec2(4.0, 8.0)).abs().cmplt(vec2(42.0, 66.0)).all())
                    .map(|s| s.0.kind.bounds(s.0.span))
                    .fold(0.0f32, |h, (c, half)| h.max(c.y + half.y));
                let up = if over_board(p) { tall.max(8.0) + 14.0 } else { 14.0 };
                goal = Transform::from_xyz(p.x, TOP + up, p.y).with_rotation(Quat::from_rotation_y(0.15));
            }
        }
        // the wrist lags behind a little
        let v = (vec2(p.x, p.y) - vec2(was.x, was.z)) / dt.max(1e-3);
        let sway = room.sway.lerp(v.clamp_length_max(900.0) * 4e-4, 1.0 - (-dt * 8.0).exp());
        room.sway = sway;
        goal.rotation = Quat::from_euler(EulerRot::XYZ, sway.y, 0.0, -sway.x) * goal.rotation;
        room.at = vec3(p.x, goal.translation.y, p.y);
    }
    t.translation = t.translation.lerp(goal.translation, k);
    t.rotation = t.rotation.slerp(goal.rotation, k);
}

/// what the sensors get: the closest thing in front of every ultrasonic one, light on every photoresistor
pub fn sense(
    mode: Res<Mode>,
    bridge: Res<Bridge>,
    mut room: ResMut<Room>,
    parts: Query<(Entity, &Placed, &GlobalTransform, Option<&Gadget>)>,
    things: Query<(Entity, &Target, &Pick, &GlobalTransform)>,
    glove: Single<&GlobalTransform, With<Glove>>,
    leds: Query<(&LedState, &GlobalTransform)>,
    rgbs: Query<(&RgbState, &GlobalTransform)>,
) {
    for (e, p, at, gadget) in &parts {
        if let (Kind::Sonar, Some(g)) = (p.kind, gadget) {
            let (from, dir) = eye(at);
            let side = dir.any_orthonormal_pair();
            // rays through a 15 degree cone
            let mut near = WALL;
            for i in 0..37 {
                let (ring, k) = if i == 0 { (0.0, 0.0) } else { (((i - 1) / 12 + 1) as f32, (i - 1) as f32) };
                let (r, a) = (ring * 0.085, k * std::f32::consts::TAU / 12.0);
                let d = dir + (side.0 * a.cos() + side.1 * a.sin()) * r;
                let ray = Ray3d::new(from, Dir3::new(d).unwrap());
                for (o, target, pick, at) in &things {
                    let solid = match target {
                        Target::Part => o != e,
                        Target::Hand => *mode == Mode::Play,
                        Target::Laptop | Target::Knob(_) => true,
                        _ => false,
                    };
                    if solid && let Some(t) = ray_box(&ray, at, pick) {
                        near = near.min(t.max(0.0));
                    }
                }
            }
            // it measures from the board, not from the front of the cans
            g.link.lock().unwrap().dist = Some(near + 10.0);
        }
        if p.kind == Kind::Photo {
            let here = at.translation() + Vec3::Y * 5.0;
            let mut lux = 0.3 + 380.0 * room.level;
            if *mode == Mode::Play {
                // how much of the ceiling the hand hides
                let h = glove.transform_point(vec3(-4.0, 0.0, -10.0)) - here;
                let flat = vec2(h.x, h.z).length();
                let cover = (1.0 - (flat - 22.0) / 34.0).clamp(0.0, 1.0) * (1.0 - (h.y - 12.0) / 90.0).clamp(0.0, 1.0);
                lux *= 1.0 - 0.985 * cover;
                let mut glow = |level: f32, from: Vec3| {
                    let d = (from + Vec3::Y * 7.0).distance(here).max(3.0) * 1e-3;
                    lux += level * 0.12 / (d * d);
                };
                leds.iter().for_each(|(l, at)| glow(l.level, at.translation()));
                rgbs.iter().for_each(|(l, at)| glow(l.shown.element_sum(), at.translation()));
            }
            // gl5528
            let ohms = (14e3 * (lux as f64 / 10.0).powf(-0.7)).clamp(120.0, 2e6);
            let old = room.ohms(e);
            if (ohms / old - 1.0).abs() > 0.01 {
                room.ohms.insert(e, ohms);
                if let Some(i) = bridge.part(e) {
                    bridge.send(Cmd::Ohms(i, ohms));
                }
            }
        }
    }
}

pub fn lights(
    time: Res<Time>,
    mut room: ResMut<Room>,
    mut sun: Query<&mut DirectionalLight>,
    mut sky: Query<(&mut bevy::light::GeneratedEnvironmentMapLight, Option<&mut bevy::light::EnvironmentMapLight>)>,
    mut full: Local<Option<(f32, f32)>>,
) {
    let (Ok(mut sun), Ok((mut sky, baked))) = (sun.single_mut(), sky.single_mut()) else { return };
    let full = *full.get_or_insert((sun.illuminance, sky.intensity));
    let goal = room.lit as u8 as f32;
    if room.level == goal {
        return;
    }
    room.level = room.level.move_towards(goal, time.delta_secs() * 5.0);
    sun.illuminance = full.0 * room.level.powi(2) * 0.99 + full.0 * 0.01;
    sky.intensity = full.1 * (0.045 + 0.955 * room.level.powi(2));
    if let Some(mut b) = baked {
        b.intensity = sky.intensity;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn glove_is_closed() {
        let g = glove();
        assert!(g.pos.len() > 3000 && g.pos.len() < 60_000, "{}", g.pos.len());
        // every edge is shared by exactly two triangles, one each way
        let mut edges = std::collections::HashMap::new();
        for t in g.idx.chunks(3) {
            for (a, b) in [(t[0], t[1]), (t[1], t[2]), (t[2], t[0])] {
                *edges.entry((a, b)).or_insert(0) += 1;
            }
        }
        let odd = edges.iter().filter(|((a, b), n)| edges.get(&(*b, *a)) != Some(n)).count();
        assert_eq!(odd, 0);
        // and they face out
        let out = g.idx.chunks(3).filter(|t| {
            let p = |i: usize| Vec3::from(g.pos[t[i] as usize]);
            (p(1) - p(0)).cross(p(2) - p(0)).dot(Vec3::from(g.nor[t[0] as usize])) >= 0.0
        });
        assert!(out.count() * 100 > g.idx.len() / 3 * 98);
    }
}
