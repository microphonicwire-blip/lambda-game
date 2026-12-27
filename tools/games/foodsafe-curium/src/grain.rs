//! surface textures. each one is a tiling height map, baked into bumps, roughness and shade

use crate::look::{hash, levels};
use bevy::image::ImageAddressMode;
use bevy::math::Affine2;
use bevy::prelude::*;

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Grain {
    /// spark eroded mould, what chips have on top
    Epoxy,
    /// lines from a brush
    Brushed,
    /// sand blasted
    Blasted,
    /// moulded plastic
    Plastic,
    Rubber,
    Foam,
    /// lumpy but shiny, paint and solder
    Coat,
    /// finger marks and hairline scratches, no bumps
    Smudge,
}

pub const ALL: [Grain; 8] = [Grain::Epoxy, Grain::Brushed, Grain::Blasted, Grain::Plastic, Grain::Rubber, Grain::Foam, Grain::Coat, Grain::Smudge];
const N: usize = 512;

/// smooth noise that repeats after `n` cells
fn noise(p: Vec2, n: IVec2, seed: i32) -> f32 {
    let q = p * n.as_vec2();
    let (i, f) = (q.floor().as_ivec2(), q.fract_gl());
    let f = f * f * (3.0 - 2.0 * f);
    let at = |x: i32, y: i32| hash((i.x + x).rem_euclid(n.x) + seed * 1031, (i.y + y).rem_euclid(n.y) + seed * 577);
    at(0, 0).lerp(at(1, 0), f.x).lerp(at(0, 1).lerp(at(1, 1), f.x), f.y)
}

/// distance to the closest and second closest random point
fn cells(p: Vec2, n: i32, seed: i32) -> Vec2 {
    let q = p * n as f32;
    let i = q.floor().as_ivec2();
    let mut best = vec2(9.0, 9.0);
    for k in 0..9 {
        let c = i + ivec2(k % 3 - 1, k / 3 - 1);
        let (x, y) = (c.x.rem_euclid(n), c.y.rem_euclid(n));
        let d = q.distance(c.as_vec2() + vec2(hash(x + seed, y), hash(x, y + seed + 71)));
        if d < best.x {
            best = vec2(d, best.x);
        } else if d < best.y {
            best.y = d;
        }
    }
    best
}

impl Grain {
    /// height in texels, roughness (1 is as rough as the material can get), shade
    fn at(self, p: Vec2) -> (f32, f32, f32) {
        let n = |x: i32, y: i32, seed: i32| noise(p, ivec2(x, y), seed) - 0.5;
        match self {
            Grain::Epoxy => {
                let h = n(56, 56, 1) * 0.8 + n(110, 110, 2) * 0.8 + n(210, 210, 3) * 0.5;
                // bits of glass filler near the surface
                let fleck = ((hash((p.x * 256.0) as i32, (p.y * 256.0) as i32) - 0.985) * 60.0).max(0.0);
                (h, 0.86 + n(5, 5, 4) * 0.14 - fleck * 0.3, 0.85 + h * 0.18)
            }
            Grain::Brushed => {
                let line = n(3, 256, 1) * 0.55 + n(7, 170, 2) * 0.45 + n(2, 90, 3) * 0.4;
                let deep = (n(4, 220, 5) - 0.36).max(0.0) * 3.0;
                (line * 0.55 - deep, 0.78 + line * 0.4 + n(3, 4, 6) * 0.12, 1.0 - deep * 0.3)
            }
            Grain::Blasted => {
                let h = n(128, 128, 1) * 0.35 + n(230, 230, 2) * 0.35;
                (h, 0.86 + n(4, 4, 4) * 0.12 + h * 0.1, 1.0)
            }
            Grain::Plastic => {
                // little islands with soft valleys between them
                let c = cells(p, 52, 3);
                let top = ((c.y - c.x) * 3.2).clamp(0.0, 1.0);
                let h = top * top * (3.0 - 2.0 * top) * 0.22 + n(90, 90, 2) * 0.4 + n(180, 180, 5) * 0.3;
                (h, 0.9 - top * 0.05 + n(4, 4, 4) * 0.1, 0.93 + top * 0.07)
            }
            Grain::Rubber => {
                let h = n(120, 120, 1) * 0.8 + n(220, 220, 2) * 0.5 + n(34, 34, 5) * 0.4;
                (h, 0.9 + n(5, 5, 3) * 0.16, 0.92 + h * 0.08)
            }
            Grain::Foam => {
                let (a, b) = (cells(p, 40, 9), cells(p, 74, 21));
                let pit = |c: Vec2| (1.0 - c.x * 1.9).clamp(0.0, 1.0);
                let h = -(pit(a) * 5.0 + pit(b) * 2.4) + n(180, 180, 2) * 0.6;
                (h, 1.0, (1.0 + h * 0.13).clamp(0.2, 1.0))
            }
            Grain::Coat => (n(9, 9, 1) * 1.3 + n(23, 23, 2) * 0.2, 0.84 + n(8, 8, 3) * 0.24, 1.0),
            Grain::Smudge => {
                let blot = (n(5, 5, 1) + n(11, 11, 2) * 0.5 - 0.06).max(0.0);
                let hair = (n(2, 250, 4) - 0.42).max(0.0) * 3.0;
                (0.0, 0.3 + blot * 0.35 + hair, 1.0)
            }
        }
    }

    /// (bumps, shade + roughness + metal)
    pub fn bake(self) -> [Image; 2] {
        let px: Vec<_> = (0..N * N).map(|i| self.at((vec2((i % N) as f32, (i / N) as f32) + 0.5) / N as f32)).collect();
        let h = |x: usize, y: usize| px[(y % N) * N + x % N].0;
        let bump = |i: usize| {
            let (x, y) = (i % N, i / N);
            vec3(h(x + N - 1, y) - h(x + 1, y), h(x, y + 1) - h(x, y + N - 1), 2.0).normalize()
        };
        let mut n: Vec<Vec3> = (0..N * N).map(bump).collect();
        let mut s: Vec<Vec2> = px.iter().map(|p| vec2(p.2, p.1).clamp(Vec2::ZERO, Vec2::ONE)).collect();
        let b = |v: f32| (v.clamp(0.0, 1.0) * 255.0).round() as u8;
        let (mut bumps, mut rest) = (vec![], vec![]);
        let mut size = N;
        loop {
            bumps.push(n.iter().map(|n| { let n = n.normalize_or(Vec3::Z) * 0.5 + 0.5; [b(n.x), b(n.y), b(n.z), 255] }).collect());
            // bumps too small to see from far away still make it look duller
            rest.push(n.iter().zip(&s).map(|(n, s)| {
                let lost = 1.0 - n.length().min(1.0);
                [b(s.x), b((s.y.powi(4) + lost * 0.8).powf(0.25)), 255, 255]
            }).collect());
            if size == 1 {
                break;
            }
            let half = size / 2;
            let four = |i: usize| { let k = (i / half * 2) * size + i % half * 2; [k, k + 1, k + size, k + size + 1] };
            n = (0..half * half).map(|i| four(i).iter().map(|&k| n[k]).sum::<Vec3>() * 0.25).collect();
            s = (0..half * half).map(|i| four(i).iter().map(|&k| s[k]).sum::<Vec2>() * 0.25).collect();
            size = half;
        }
        [bumps, rest].map(|l| levels(N, N, l, false, ImageAddressMode::Repeat))
    }
}

/// every texture, ready to put on something
pub struct Grains(Vec<[Handle<Image>; 2]>);

impl Grains {
    pub fn new(images: &mut Assets<Image>) -> Self {
        let made: Vec<_> = std::thread::scope(|s| {
            let jobs = ALL.map(|g| s.spawn(move || g.bake()));
            jobs.into_iter().map(|j| j.join().unwrap()).collect()
        });
        Self(made.into_iter().map(|two| two.map(|i| images.add(i))).collect())
    }

    /// `mm` is how big one tile is
    pub fn on(&self, g: Grain, mm: f32, m: StandardMaterial) -> StandardMaterial {
        let [bumps, rest] = &self.0[g as usize];
        StandardMaterial {
            normal_map_texture: (g != Grain::Smudge).then(|| bumps.clone()),
            metallic_roughness_texture: Some(rest.clone()),
            occlusion_texture: Some(rest.clone()),
            // the map only ever makes it smoother
            perceptual_roughness: (m.perceptual_roughness * if g == Grain::Smudge { 3.0 } else { 1.16 }).min(1.0),
            uv_transform: Affine2::from_scale(Vec2::splat(1.0 / mm)),
            ..m
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// the left edge has to carry on from the right edge
    #[test]
    fn grain_tiles() {
        for g in ALL {
            let step = 1.0 / N as f32;
            let jump = |x: f32, flip: bool| {
                (0..N).map(|i| {
                    let t = (i as f32 + 0.5) * step;
                    let at = |x: f32| g.at(if flip { vec2(t, x) } else { vec2(x, t) });
                    let (a, b) = (at(x), at((x + step).rem_euclid(1.0)));
                    (a.0 - b.0).abs() + (a.1 - b.1).abs()
                }).sum::<f32>() / N as f32
            };
            for flip in [false, true] {
                let inside = (1..8).map(|k| jump((k * 61) as f32 * step + step * 0.5, flip)).fold(0.0, f32::max);
                let seam = jump(1.0 - step * 0.5, flip);
                assert!(seam <= inside * 1.6 + 0.01, "{g:?} has a seam, {seam} against {inside}");
            }
        }
    }
}
