//! dots running along the copper while the power is on, the way the current goes.
//! faster is more current, blue is ground and red is the most volts on the board

use crate::Mode;
use crate::job::{Desk, local};
use crate::parts::{Kit, THICK};
use crate::play::Bridge;
use crate::shapes::Geo;
use crate::slab::{Slab, Xray};
use bevy::light::NotShadowCaster;
use bevy::prelude::*;
use std::f32::consts::TAU;

#[derive(Resource)]
pub struct Flow(pub bool);

impl Default for Flow {
    fn default() -> Self {
        Self(true)
    }
}

/// millimetres between dots
const GAP: f32 = 3.2;
/// amps you can still see
const LEAST: f64 = 2e-5;

fn speed(amps: f64) -> f32 {
    (amps.abs() / LEAST).log10() as f32 * 5.5 + 2.0
}

fn colour(volts: f64, most: f64) -> Vec3 {
    let t = (volts / most.max(0.5)).clamp(0.0, 1.0) as f32;
    let stops = [vec3(0.1, 0.35, 1.0), vec3(0.1, 0.9, 0.75), vec3(1.0, 0.85, 0.12), vec3(1.0, 0.16, 0.06)];
    let i = ((t * 3.0) as usize).min(2);
    stops[i].lerp(stops[i + 1], t * 3.0 - i as f32)
}

#[derive(Component)]
pub struct Dots;

pub fn show(
    time: Res<Time>,
    (mode, on, xray, desk, bridge): (Res<Mode>, Res<Flow>, Res<Xray>, Res<Desk>, Res<Bridge>),
    slab: Single<Entity, With<Slab>>,
    mut old: Query<(&mut Mesh3d, &mut Visibility), With<Dots>>,
    mut moved: Local<Vec<f32>>,
    mut c: Commands,
    mut kit: Kit,
) {
    let board = desk.job.board.as_ref().filter(|_| *mode == Mode::Play && on.0 && bridge.running());
    let Ok((mut mesh, mut vis)) = old.single_mut() else {
        let m = kit.mats.add(StandardMaterial { unlit: true, ..default() });
        c.spawn((Dots, kit.solid(Geo::default(), &m), Visibility::Hidden, NotShadowCaster, bevy::camera::visibility::NoFrustumCulling, ChildOf(*slab)));
        return;
    };
    let mut g = Geo::default();
    if let Some(b) = board {
        let runs = bridge.flows();
        let most = runs.iter().map(|r| r.2).fold(0.0, f64::max);
        moved.resize(runs.len(), 0.0);
        let side = desk.side();
        let (y, up) = if desk.flipped { (-THICK - 0.17, -1.0) } else { (0.17, 1.0) };
        for ((path, amps, volts), off) in runs.iter().zip(moved.iter_mut()) {
            if amps.abs() < LEAST || path.len() < 2 {
                continue;
            }
            *off = (*off + speed(*amps) * time.delta_secs() * amps.signum() as f32).rem_euclid(GAP);
            let rgb = colour(*volts, most);
            let mut at = *off;
            let mut from = 0.0;
            for w in path.windows(2) {
                let (p, q) = (local(b, w[0].1), local(b, w[1].1));
                let len = p.distance(q);
                while at < from + len {
                    if w[1].0 == side || xray.0 {
                        let r = if w[1].0 == side { 0.3 } else { 0.17 };
                        dot(&mut g, p.lerp(q, (at - from) / len), r, y, up, rgb);
                    }
                    at += GAP;
                }
                from += len;
            }
        }
    }
    let some = !g.pos.is_empty();
    vis.set_if_neq(if some { Visibility::Inherited } else { Visibility::Hidden });
    if some {
        let g = g.mesh();
        if let Some(mut m) = kit.meshes.get_mut(&mesh.0) {
            *m = g;
        } else {
            mesh.0 = kit.meshes.add(g);
        }
    }
}

fn dot(g: &mut Geo, p: Vec2, r: f32, y: f32, up: f32, rgb: Vec3) {
    const N: u32 = 10;
    let first = g.pos.len() as u32;
    for i in 0..=N {
        let o = if i == N { Vec2::ZERO } else { Vec2::from_angle(i as f32 / N as f32 * TAU) * r };
        g.vert(vec3(p.x + o.x, y, p.y + o.y), Vec3::Y * up, Vec2::ZERO);
        *g.col.last_mut().unwrap() = [rgb.x, rgb.y, rgb.z, 1.0];
    }
    for i in 0..N {
        let (a, b, m) = (first + i, first + (i + 1) % N, first + N);
        g.idx.extend(if up > 0.0 { [m, b, a] } else { [m, a, b] });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn more_current_is_faster_and_volts_go_blue_to_red() {
        assert!(speed(1e-3) < speed(-20e-3) && speed(LEAST) > 0.0);
        let (lo, hi) = (colour(0.0, 5.0), colour(5.0, 5.0));
        assert!(lo.z > lo.x && hi.x > hi.z);
    }
}
