//! surfaces: every one is a height map in millimetres, bumps, roughness and dents come out of that

use crate::look::{metal, plastic, texture};
use bevy::image::{ImageAddressMode, ImageSampler};
use bevy::math::Affine2;
use bevy::mesh::UvChannel;
use bevy::pbr::ParallaxMappingMethod;
use bevy::prelude::*;

const N: usize = 512;

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Grain {
    /// spark eroded mould, the matte top of a chip
    Epoxy,
    /// pebbled plastic, instrument cases
    Pebble,
    /// brushed or turned metal, streaks follow u
    Brushed,
    /// glass weave under solder mask
    Weave,
    /// dipped or sprayed, slightly wavy
    Peel,
    /// conveyor belt
    Belt,
    Foam,
    /// fingerprints and wipe marks on glass
    Smudge,
    /// silicone mat that got cut on a lot
    Scuffed,
}

const ALL: [Grain; 9] =
    [Grain::Epoxy, Grain::Pebble, Grain::Brushed, Grain::Weave, Grain::Peel, Grain::Belt, Grain::Foam, Grain::Smudge, Grain::Scuffed];

impl Grain {
    /// how many millimetres one repeat covers
    fn tile(self) -> f32 {
        match self {
            Grain::Epoxy => 8.0,
            Grain::Pebble => 26.0,
            Grain::Brushed => 24.0,
            Grain::Weave => 14.0,
            Grain::Peel => 9.0,
            Grain::Belt => 9.6,
            Grain::Foam => 18.0,
            Grain::Smudge => 70.0,
            Grain::Scuffed => 60.0,
        }
    }

    /// height in mm and a factor on the roughness, `p` goes from 0 to 1
    fn sample(self, p: Vec2) -> (f32, f32) {
        match self {
            Grain::Epoxy => {
                let h = fbm(p, 84, 2, 1);
                let wide = fbm(p, 5, 2, 9);
                ((h - 0.5) * 0.016, 0.9 + (0.5 - h) * 0.3 + wide * 0.08)
            }
            Grain::Pebble => {
                let (a, b) = cells(p + (vec2(fbm(p, 12, 2, 3), fbm(p, 12, 2, 4)) - 0.5) * 0.03, 30, 5);
                let edge = ((b - a) * 2.6).clamp(0.0, 1.0);
                let h = edge * (2.0 - edge);
                (h * 0.06 + fbm(p, 90, 2, 6) * 0.012, 1.02 - h * 0.2)
            }
            Grain::Brushed => {
                let line = |per: i32, along: i32, seed: u32| noise(p, ivec2(along, per), seed);
                let h = line(256, 5, 1) * 0.5 + line(120, 3, 2) * 0.3 + line(40, 2, 3) * 0.2;
                let deep = (line(200, 2, 7) - 0.86).max(0.0) * 4.0;
                (h * 0.022 - deep * 0.012, 0.72 + h * 0.5 + deep * 0.2)
            }
            Grain::Weave => {
                let k = 28.0;
                let q = p * k;
                let odd = (q.x.floor() + q.y.floor()).rem_euclid(2.0) > 0.5;
                let f = q - q.floor() - 0.5;
                let round = |x: f32| (1.0 - x * x * 4.0).max(0.0).sqrt();
                let h = if odd { round(f.y) * (0.6 + 0.4 * round(f.x)) } else { round(f.x) * (0.6 + 0.4 * round(f.y)) };
                (h * 0.006 + fbm(p, 9, 2, 4) * 0.03, 0.85 + fbm(p, 14, 3, 5) * 0.3)
            }
            Grain::Peel => {
                let h = fbm(p, 9, 2, 1);
                (h * 0.022, 0.86 + fbm(p, 24, 3, 2) * 0.28)
            }
            Grain::Belt => {
                // cloth pressed into rubber
                let q = p * 12.0 * std::f32::consts::TAU;
                let weave = (q.x + q.y).sin() * 0.5 + 0.5;
                let cross = (q.x - q.y).sin() * 0.5 + 0.5;
                let h = weave.powf(0.7) * 0.7 + cross.powi(2) * 0.3;
                (h * 0.11 + fbm(p, 60, 2, 3) * 0.03, 1.05 - h * 0.25 + fbm(p, 6, 3, 8) * 0.2)
            }
            Grain::Foam => {
                let (a, _) = cells(p, 22, 1);
                let (b, _) = cells(p, 50, 2);
                let pit = |d: f32, r: f32| ((r - d) / r).clamp(0.0, 1.0).sqrt();
                let deep = pit(a, 0.42).max(pit(b, 0.36) * 0.5);
                (-deep * 0.28 + fbm(p, 80, 2, 3) * 0.03, 1.0)
            }
            Grain::Smudge => {
                let wipe = noise(p + vec2(p.y, 0.0), ivec2(3, 46), 2) * fbm(p, 4, 2, 6);
                let mut print = 0.0f32;
                for i in 0..5 {
                    let c = vec2(hash(ivec2(i, 1), 20), hash(ivec2(i, 2), 20));
                    let d = (p - c + 0.5).rem_euclid(Vec2::ONE) - 0.5;
                    let d = Vec2::from_angle(i as f32 * 1.3).rotate(d) * vec2(1.35, 1.0);
                    let r = d.length();
                    let ridge = ((r * 900.0 + (d.y * 30.0).sin() * 2.2 + fbm(p, 20, 2, 3) * 5.0).sin() * 0.5 + 0.5).powi(2);
                    print = print.max(ridge * ((0.1 - r) / 0.03).clamp(0.0, 1.0) * (0.35 + 0.65 * fbm(p, 16, 2, 30 + i as u32)));
                }
                (0.0, 0.3 + wipe * 0.5 + print * 0.22)
            }
            Grain::Scuffed => {
                let mut cut = 0.0f32;
                for i in 0..46 {
                    let r = |k: i32| hash(ivec2(i, k), 77);
                    let d = (p - vec2(r(1), r(2)) + 0.5).rem_euclid(Vec2::ONE) - 0.5;
                    let along = Vec2::from_angle(r(3) * std::f32::consts::PI);
                    let len = 0.04 + r(4) * r(5) * 0.36;
                    let fade = (1.0 - d.dot(along).abs() / len).clamp(0.0, 1.0).sqrt();
                    let off = (d.perp_dot(along) + (d.dot(along) * 9.0 + r(6) * 9.0).sin() * 0.002).abs();
                    cut = cut.max((1.0 - off * N as f32 / 1.6).clamp(0.0, 1.0) * fade * (0.3 + r(7) * 0.7));
                }
                let g = fbm(p, 120, 2, 1);
                (g * 0.05 - cut * 0.09, 0.9 + (0.5 - g) * 0.2 + fbm(p, 5, 3, 2) * 0.16 - cut * 0.25)
            }
        }
    }
}

fn hash(p: IVec2, seed: u32) -> f32 {
    let mut h = (p.x as u32).wrapping_mul(0x9e3779b1) ^ (p.y as u32).wrapping_mul(0x85ebca77) ^ seed.wrapping_mul(0xc2b2ae3d);
    h = (h ^ (h >> 15)).wrapping_mul(0x2c1b3c6d);
    h = (h ^ (h >> 12)).wrapping_mul(0x297a2d39);
    (h ^ (h >> 15)) as f32 / u32::MAX as f32
}

/// value noise that repeats after 1, `per` cells across
fn noise(p: Vec2, per: IVec2, seed: u32) -> f32 {
    let q = p * per.as_vec2();
    let (i, f) = (q.floor(), q - q.floor());
    let f = f * f * (3.0 - 2.0 * f);
    let i = i.as_ivec2();
    let at = |x: i32, y: i32| hash((i + ivec2(x, y)).rem_euclid(per), seed);
    at(0, 0).lerp(at(1, 0), f.x).lerp(at(0, 1).lerp(at(1, 1), f.x), f.y)
}

fn fbm(p: Vec2, per: i32, octaves: u32, seed: u32) -> f32 {
    let (mut sum, mut amp, mut all) = (0.0, 0.5, 0.0);
    for o in 0..octaves {
        sum += noise(p, IVec2::splat(per << o), seed + o * 101) * amp;
        all += amp;
        amp *= 0.5;
    }
    sum / all
}

/// distance to the closest and second closest point, in cells
fn cells(p: Vec2, per: i32, seed: u32) -> (f32, f32) {
    let q = p * per as f32;
    let i = q.floor().as_ivec2();
    let (mut a, mut b) = (9.0f32, 9.0f32);
    for y in -1..=1 {
        for x in -1..=1 {
            let c = i + ivec2(x, y);
            let k = c.rem_euclid(IVec2::splat(per));
            let d = (c.as_vec2() + vec2(hash(k, seed), hash(k, seed + 50)) - q).length();
            if d < a {
                (a, b) = (d, a);
            } else {
                b = b.min(d);
            }
        }
    }
    (a, b)
}

struct Maps {
    bumps: Image,
    /// shade in red, roughness in green, metal in blue
    orm: Image,
    depth: Option<Image>,
}

/// deepest dent foam gets, for the parallax
const PIT: f32 = 0.3;

fn bake(g: Grain) -> Maps {
    let all: Vec<(f32, f32)> = (0..N * N).map(|i| g.sample((vec2((i % N) as f32, (i / N) as f32) + 0.5) / N as f32)).collect();
    let h = |x: usize, y: usize| all[y % N * N + x % N].0;
    let px = g.tile() / N as f32;
    let byte = |v: f32| (v.clamp(0.0, 1.0) * 255.0).round() as u8;
    let mean = all.iter().map(|a| a.0).sum::<f32>() / all.len() as f32;
    let (mut bumps, mut orm) = (vec![], vec![]);
    for i in 0..N * N {
        let (x, y) = (i % N, i / N);
        // green points up the picture
        let n = vec3(h(x + N - 1, y) - h(x + 1, y), h(x, y + 1) - h(x, y + N - 1), 2.0 * px).normalize();
        bumps.push([byte(n.x * 0.5 + 0.5), byte(n.y * 0.5 + 0.5), byte(n.z * 0.5 + 0.5), 255]);
        // low spots get less light
        let shade = 1.0 + ((all[i].0 - mean) * 2.2).clamp(-0.7, 0.0);
        orm.push([byte(shade), byte(all[i].1 / ROOM), 255, 255]);
    }
    let depth = (g == Grain::Foam).then(|| all.iter().map(|a| { let d = byte(-a.0 / PIT); [d, d, d, 255] }).collect());
    let wrap = |px: Vec<[u8; 4]>| {
        let mut t = texture(N, N, px, false);
        if let ImageSampler::Descriptor(s) = &mut t.sampler {
            (s.address_mode_u, s.address_mode_v) = (ImageAddressMode::Repeat, ImageAddressMode::Repeat);
        }
        t
    };
    Maps { bumps: wrap(bumps), orm: wrap(orm), depth: depth.map(wrap) }
}

/// roughness factors go a bit over 1, a texture cant
const ROOM: f32 = 1.25;

pub struct Surfaces(Vec<(Handle<Image>, Handle<Image>, Option<Handle<Image>>)>);

impl Surfaces {
    pub fn new(images: &mut Assets<Image>) -> Self {
        let maps: Vec<Maps> = std::thread::scope(|s| {
            let jobs = ALL.map(|g| s.spawn(move || bake(g)));
            jobs.into_iter().map(|j| j.join().unwrap()).collect()
        });
        Self(maps.into_iter().map(|m| (images.add(m.bumps), images.add(m.orm), m.depth.map(|d| images.add(d)))).collect())
    }

    /// give a material a surface, `size` stretches it
    pub fn on(&self, g: Grain, size: f32, m: StandardMaterial) -> StandardMaterial {
        let (bumps, orm, depth) = &self.0[ALL.iter().position(|a| *a == g).unwrap()];
        // metal streaks run around things, the rest is laid flat on them
        let channel = if matches!(g, Grain::Brushed | Grain::Foam) { UvChannel::Uv0 } else { UvChannel::Uv1 };
        let tile = g.tile() * size;
        StandardMaterial {
            perceptual_roughness: (m.perceptual_roughness * ROOM).min(1.0),
            normal_map_texture: (g != Grain::Smudge).then(|| bumps.clone()),
            normal_map_channel: channel.clone(),
            metallic_roughness_texture: Some(orm.clone()),
            metallic_roughness_channel: channel.clone(),
            occlusion_texture: (g != Grain::Smudge).then(|| orm.clone()),
            occlusion_channel: channel,
            depth_map: depth.clone(),
            parallax_depth_scale: PIT / g.tile(),
            parallax_mapping_method: ParallaxMappingMethod::Occlusion,
            max_parallax_layer_count: 16.0,
            uv_transform: Affine2::from_scale(Vec2::splat(1.0 / tile)),
            ..m
        }
    }

    pub fn brushed(&self, rgb: [f32; 3], rough: f32) -> StandardMaterial {
        self.on(Grain::Brushed, 1.0, metal(rgb, rough))
    }

    /// a switched off screen: black, shiny, a few fingerprints
    pub fn screen(&self) -> StandardMaterial {
        self.on(Grain::Smudge, 1.0, StandardMaterial { reflectance: 0.62, ..plastic([3, 3, 5], 0.16) })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn surfaces_repeat_without_a_seam() {
        for g in ALL {
            // the step over the edge is no bigger than steps inside
            let step = 1.0 / N as f32;
            let jump = |x: f32| (0..N).map(|i| i as f32 * step).map(|y| (g.sample(vec2(x, y)).0 - g.sample(vec2(x + step, y)).0).abs()).fold(0.0, f32::max);
            let inside = (1..60).map(|i| jump(i as f32 / 61.0)).fold(0.0, f32::max);
            assert!(jump(1.0 - step * 0.5) <= inside * 1.5 + 1e-4, "{g:?}");
        }
    }

    #[test]
    #[ignore = "writes pictures to look at"]
    fn show() {
        for g in ALL {
            let m = bake(g);
            for (name, i) in [("n", m.bumps), ("r", m.orm)] {
                std::fs::write(format!("{}/{g:?}_{name}.raw", std::env::var("OUT").unwrap()), &i.data.unwrap()[..N * N * 4]).unwrap();
            }
        }
    }
}
