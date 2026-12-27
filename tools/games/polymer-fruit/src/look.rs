//! materials, baked textures, printed text, studio lighting

use crate::shapes::Geo;
use crate::texture::{Grain, Surfaces};
use ab_glyph::{Font as _, FontRef, PxScale, ScaleFont};
use bevy::asset::RenderAssetUsages;
use bevy::image::{ImageAddressMode, ImageFilterMode, ImageSampler, ImageSamplerDescriptor};
use bevy::light::NotShadowCaster;
use bevy::platform::collections::HashMap;
use bevy::prelude::*;
use bevy::render::render_resource::{
    Extent3d, TextureDimension, TextureFormat, TextureViewDescriptor, TextureViewDimension,
};

pub const FONT: &[u8] = include_bytes!("../assets/fonts/Inter-SemiBold.otf");

#[derive(Resource)]
pub struct Look {
    pub abs_white: Handle<StandardMaterial>,
    pub tin: Handle<StandardMaterial>,
    pub copper: Handle<StandardMaterial>,
    pub steel: Handle<StandardMaterial>,
    pub alu: Handle<StandardMaterial>,
    pub black: Handle<StandardMaterial>,
    pub rubber: Handle<StandardMaterial>,
    pub foam: Handle<StandardMaterial>,
    pub beige: Handle<StandardMaterial>,
    pub grip: Handle<StandardMaterial>,
    pub case: Handle<StandardMaterial>,
    pub panel: Handle<StandardMaterial>,
    pub glass: Handle<StandardMaterial>,
    pub bin: Handle<StandardMaterial>,
    pub good: Handle<StandardMaterial>,
    pub bad: Handle<StandardMaterial>,
    pub smoke: Handle<StandardMaterial>,
    pub surfaces: Surfaces,
    paints: HashMap<([u8; 3], bool), Handle<StandardMaterial>>,
}

pub fn plastic(rgb: [u8; 3], rough: f32) -> StandardMaterial {
    StandardMaterial {
        base_color: Color::srgb_u8(rgb[0], rgb[1], rgb[2]),
        perceptual_roughness: rough,
        reflectance: 0.45,
        ..default()
    }
}

pub fn metal(rgb: [f32; 3], rough: f32) -> StandardMaterial {
    StandardMaterial {
        base_color: Color::linear_rgb(rgb[0], rgb[1], rgb[2]),
        metallic: 1.0,
        perceptual_roughness: rough,
        ..default()
    }
}

fn glow(rgb: [f32; 3]) -> StandardMaterial {
    StandardMaterial {
        base_color: Color::srgba(0.0, 0.0, 0.0, 0.9),
        emissive: LinearRgba::rgb(rgb[0], rgb[1], rgb[2]),
        alpha_mode: AlphaMode::Blend,
        ..default()
    }
}

impl Look {
    pub fn new(m: &mut Assets<StandardMaterial>, images: &mut Assets<Image>) -> Self {
        let s = Surfaces::new(images);
        Self {
            abs_white: m.add(s.on(Grain::Epoxy, 1.3, plastic([226, 225, 219], 0.5))),
            tin: m.add(s.on(Grain::Peel, 0.5, metal([0.80, 0.80, 0.78], 0.3))),
            copper: m.add(metal([0.93, 0.50, 0.32], 0.28)),
            steel: m.add(s.brushed([0.46, 0.46, 0.48], 0.34)),
            alu: m.add(s.brushed([0.78, 0.79, 0.81], 0.42)),
            black: m.add(s.on(Grain::Epoxy, 1.0, plastic([22, 22, 24], 0.5))),
            rubber: m.add(s.on(Grain::Belt, 1.0, StandardMaterial { reflectance: 0.3, ..plastic([27, 28, 31], 0.7) })),
            foam: m.add(s.on(Grain::Foam, 1.0, StandardMaterial { reflectance: 0.12, ..plastic([50, 52, 58], 0.98) })),
            // lacquered
            beige: m.add(s.on(Grain::Peel, 0.35, StandardMaterial { clearcoat: 0.6, clearcoat_perceptual_roughness: 0.12, ..plastic([206, 166, 112], 0.5) })),
            grip: m.add(s.on(Grain::Peel, 1.0, plastic([168, 18, 18], 0.42))),
            case: m.add(s.on(Grain::Pebble, 1.0, plastic([58, 62, 68], 0.55))),
            panel: m.add(s.on(Grain::Epoxy, 1.8, plastic([28, 30, 33], 0.6))),
            glass: m.add(s.screen()),
            bin: m.add(s.on(Grain::Pebble, 1.4, plastic([48, 66, 74], 0.5))),
            good: m.add(glow([0.4, 5.0, 1.2])),
            bad: m.add(glow([6.0, 0.4, 0.25])),
            smoke: m.add(StandardMaterial {
                base_color: Color::srgba(0.55, 0.55, 0.57, 0.16),
                alpha_mode: AlphaMode::Blend,
                perceptual_roughness: 1.0,
                reflectance: 0.0,
                ..default()
            }),
            paints: default(),
            surfaces: s,
        }
    }

    /// shared semi gloss plastic in any colour
    pub fn paint(
        &mut self,
        rgb: [u8; 3],
        m: &mut Assets<StandardMaterial>,
    ) -> Handle<StandardMaterial> {
        self.paints.entry((rgb, false)).or_insert_with(|| m.add(self.surfaces.on(Grain::Peel, 0.7, plastic(rgb, 0.34)))).clone()
    }

    /// circuit board, solder mask over glass weave
    pub fn board(&mut self, rgb: [u8; 3], m: &mut Assets<StandardMaterial>) -> Handle<StandardMaterial> {
        let mask = StandardMaterial { clearcoat: 0.5, clearcoat_perceptual_roughness: 0.18, ..plastic(rgb, 0.42) };
        self.paints.entry((rgb, true)).or_insert_with(|| m.add(self.surfaces.on(Grain::Weave, 1.0, mask))).clone()
    }
}

/// 8 bit canvas for baked prints
pub struct Canvas {
    pub w: usize,
    pub h: usize,
    /// pixels per millimetre
    pub ppm: f32,
    pub px: Vec<[u8; 4]>,
}

impl Canvas {
    pub fn new(w_mm: f32, h_mm: f32, ppm: f32) -> Self {
        let (w, h) = ((w_mm * ppm).ceil() as usize, (h_mm * ppm).ceil() as usize);
        Self { w, h, ppm, px: vec![[0; 4]; w * h] }
    }

    fn blend(&mut self, x: i32, y: i32, c: [u8; 3], a: f32) {
        if x >= 0 && y >= 0 && (x as usize) < self.w && (y as usize) < self.h {
            let p = &mut self.px[y as usize * self.w + x as usize];
            *p = [c[0], c[1], c[2], p[3].max((a.clamp(0.0, 1.0) * 255.0) as u8)];
        }
    }

    /// filled rect in millimetres
    pub fn rect(&mut self, x: f32, y: f32, w: f32, h: f32, c: [u8; 3]) {
        let s = self.ppm;
        for py in (y * s).round() as i32..((y + h) * s).round() as i32 {
            for px in (x * s).round() as i32..((x + w) * s).round() as i32 {
                self.blend(px, py, c, 1.0);
            }
        }
    }

    /// text centered on a point, `size` is cap height in millimetres
    pub fn text(&mut self, s: &str, cx: f32, cy: f32, size: f32, c: [u8; 3], quarter_turn: bool) {
        let font = FontRef::try_from_slice(FONT).unwrap();
        let cap = size * self.ppm;
        let f = font.as_scaled(PxScale::from(cap / 0.6));
        let width: f32 = s.chars().map(|ch| f.h_advance(f.glyph_id(ch))).sum();
        let (ox, oy) = (cx * self.ppm, cy * self.ppm);
        let mut pen = -width * 0.5;
        for ch in s.chars() {
            let id = f.glyph_id(ch);
            let g = id.with_scale_and_position(f.scale(), ab_glyph::point(pen, cap * 0.5));
            pen += f.h_advance(id);
            if let Some(o) = font.outline_glyph(g) {
                let b = o.px_bounds();
                o.draw(|x, y, a| {
                    let (x, y) = (b.min.x + x as f32, b.min.y + y as f32);
                    let (x, y) = if quarter_turn { (y, -x) } else { (x, y) };
                    self.blend((ox + x).round() as i32, (oy + y).round() as i32, c, a);
                });
            }
        }
    }

    pub fn image(self) -> Image {
        // spread colour into empty pixels so mips dont get dark edges
        let tint = self.px.iter().find(|p| p[3] > 200).copied().unwrap_or([255; 4]);
        let px = self.px.iter().map(|p| if p[3] == 0 { [tint[0], tint[1], tint[2], 0] } else { *p });
        texture(self.w, self.h, px.collect(), true)
    }
}

/// srgb or linear texture with a full mip chain
pub fn texture(w: usize, h: usize, px: Vec<[u8; 4]>, srgb: bool) -> Image {
    let mut data: Vec<u8> = px.as_flattened().to_vec();
    let (mut level, mut lw, mut lh, mut mips) = (px, w, h, 1);
    while lw > 1 || lh > 1 {
        let (nw, nh) = ((lw / 2).max(1), (lh / 2).max(1));
        let mut next = Vec::with_capacity(nw * nh);
        for y in 0..nh {
            for x in 0..nw {
                let mut sum = [0u32; 4];
                for (dx, dy) in [(0, 0), (1, 0), (0, 1), (1, 1)] {
                    let p = level[(y * 2 + dy).min(lh - 1) * lw + (x * 2 + dx).min(lw - 1)];
                    (0..4).for_each(|c| sum[c] += p[c] as u32);
                }
                next.push(sum.map(|s| (s / 4) as u8));
            }
        }
        data.extend(next.as_flattened());
        (level, lw, lh) = (next, nw, nh);
        mips += 1;
    }
    let size = Extent3d { width: w as u32, height: h as u32, depth_or_array_layers: 1 };
    let format = if srgb { TextureFormat::Rgba8UnormSrgb } else { TextureFormat::Rgba8Unorm };
    let mut img = Image::new_uninit(size, TextureDimension::D2, format, RenderAssetUsages::RENDER_WORLD);
    img.texture_descriptor.mip_level_count = mips;
    img.data = Some(data);
    img.sampler = ImageSampler::Descriptor(ImageSamplerDescriptor {
        address_mode_u: ImageAddressMode::MirrorRepeat,
        address_mode_v: ImageAddressMode::MirrorRepeat,
        mag_filter: ImageFilterMode::Linear,
        min_filter: ImageFilterMode::Linear,
        mipmap_filter: ImageFilterMode::Linear,
        anisotropy_clamp: 16,
        ..default()
    });
    img
}

/// resin or glass you can see through, bends whats behind it
pub fn clear(rgb: Vec3, rough: f32, through: f32) -> StandardMaterial {
    StandardMaterial {
        base_color: Color::linear_rgb(rgb.x, rgb.y, rgb.z),
        perceptual_roughness: rough,
        reflectance: 0.55,
        specular_transmission: through,
        thickness: 1.6,
        ior: 1.35,
        ..default()
    }
}

/// print wrapped around a cylinder standing on Y, its middle faces +Z
pub fn wrap(
    canvas: Canvas,
    r: f32,
    meshes: &mut Assets<Mesh>,
    mats: &mut Assets<StandardMaterial>,
    images: &mut Assets<Image>,
) -> impl Bundle + use<> {
    const N: u32 = 24;
    let (w, h) = (canvas.w as f32 / canvas.ppm, canvas.h as f32 / canvas.ppm / 2.0);
    let mut g = Geo::default();
    for i in 0..=N {
        let u = i as f32 / N as f32;
        let (s, c) = ((u - 0.5) * w / r).sin_cos();
        for (y, v) in [(-h, 1.0), (h, 0.0)] {
            g.vert(vec3(s * r, y, c * r), vec3(s, 0.0, c), vec2(u, v));
        }
    }
    for i in 0..N {
        let a = i * 2;
        g.idx.extend([a, a + 2, a + 3, a, a + 3, a + 1]);
    }
    (Mesh3d(meshes.add(g.mesh())), MeshMaterial3d(mats.add(ink(images.add(canvas.image())))), NotShadowCaster)
}

fn ink(tex: Handle<Image>) -> StandardMaterial {
    StandardMaterial { base_color_texture: Some(tex), alpha_mode: AlphaMode::Blend, perceptual_roughness: 0.6, depth_bias: 40.0, ..default() }
}

/// flat print facing up, centered on the origin
pub fn print(
    canvas: Canvas,
    meshes: &mut Assets<Mesh>,
    mats: &mut Assets<StandardMaterial>,
    images: &mut Assets<Image>,
) -> impl Bundle + use<> {
    let (w, h) = (canvas.w as f32 / canvas.ppm / 2.0, canvas.h as f32 / canvas.ppm / 2.0);
    let mut g = Geo::default();
    let uv = [vec2(0.0, 1.0), vec2(1.0, 1.0), vec2(1.0, 0.0), vec2(0.0, 0.0)];
    let p = [vec3(-w, 0.0, h), vec3(w, 0.0, h), vec3(w, 0.0, -h), vec3(-w, 0.0, -h)];
    for k in 0..4 {
        g.vert(p[k], Vec3::Y, uv[k]);
    }
    g.idx = vec![0, 1, 2, 0, 2, 3];
    (
        Mesh3d(meshes.add(g.mesh())),
        MeshMaterial3d(mats.add(ink(images.add(canvas.image())))),
        NotShadowCaster,
    )
}

fn hash(x: i32, y: i32) -> f32 {
    let mut h = (x as u32).wrapping_mul(0x9e3779b1) ^ (y as u32).wrapping_mul(0x85ebca77);
    h = (h ^ (h >> 15)).wrapping_mul(0x2c1b3c6d);
    h = (h ^ (h >> 12)).wrapping_mul(0x297a2d39);
    (h ^ (h >> 15)) as f32 / u32::MAX as f32
}

fn noise(p: Vec2) -> f32 {
    let (i, f) = (p.floor(), p.fract_gl());
    let f = f * f * (3.0 - 2.0 * f);
    let (x, y) = (i.x as i32, i.y as i32);
    let a = hash(x, y).lerp(hash(x + 1, y), f.x);
    let b = hash(x, y + 1).lerp(hash(x + 1, y + 1), f.x);
    a.lerp(b, f.y)
}

fn fbm(mut p: Vec2, octaves: u32) -> f32 {
    let (mut sum, mut amp) = (0.0, 0.5);
    for _ in 0..octaves {
        sum += noise(p) * amp;
        p = p * 2.03 + 17.0;
        amp *= 0.5;
    }
    sum
}

/// oiled walnut boards, returns (colour, roughness, bumps)
pub fn wood() -> (Image, Image, Image) {
    const N: usize = 2048;
    // texture covers 320mm, boards are 80mm wide
    let texel = |x: usize, y: usize| {
        let p = vec2(x as f32, y as f32) * (320.0 / N as f32);
        let board = (p.y / 80.0).floor();
        let q = p + vec2(board * 731.0, board * 57.0);
        let warp = fbm(q * vec2(0.012, 0.05), 3) * 16.0;
        let ring = ((q.y * 0.55 + warp * 1.7).sin() * 0.5 + 0.5).powf(1.6);
        let fibre = fbm(q * vec2(0.07, 3.2), 4);
        let pore = (fbm(q * vec2(0.16, 5.5) + 91.0, 2) - 0.5).max(0.0) * 1.6;
        let tone = 0.82 + hash(board as i32, 7) * 0.3;
        let v = (0.55 + ring * 0.22 + fibre * 0.5 - pore * 0.75) * tone;
        let gap = ((p.y.rem_euclid(80.0) - 40.0).abs() - 39.6).max(0.0) / 0.4;
        let v = v * (1.0 - gap * 0.85);
        // wiped and leaned on for years
        let worn = fbm(p * 0.018 + 40.0, 3);
        let c = vec3(0.40, 0.255, 0.165) * v;
        let b = |v: f32| (v.clamp(0.0, 1.0) * 255.0) as u8;
        let rough = 0.42 + pore * 0.7 + gap * 0.4 - ring * 0.08 + worn * 0.22;
        ([b(c.x), b(c.y), b(c.z), 255], [255, b(rough), 0, 255], fibre * 0.05 - pore * 0.22 - gap * 0.6)
    };
    let rows = N / 8;
    let parts: Vec<Vec<_>> = std::thread::scope(|s| {
        let jobs: Vec<_> =
            (0..8).map(|k| s.spawn(move || (k * rows..(k + 1) * rows).flat_map(|y| (0..N).map(move |x| texel(x, y))).collect())).collect();
        jobs.into_iter().map(|j| j.join().unwrap()).collect()
    });
    let all = parts.concat();
    let h = |x: usize, y: usize| all[y.min(N - 1) * N + x.min(N - 1)].2;
    let bumps = (0..N * N).map(|i| {
        let (x, y) = (i % N, i / N);
        let step = 320.0 / N as f32;
        let n = vec3((h(x, y) - h(x + 1, y)) / step, (h(x, y + 1) - h(x, y)) / step, 1.0).normalize();
        let b = |v: f32| ((v * 0.5 + 0.5) * 255.0).round() as u8;
        [b(n.x), b(n.y), b(n.z), 255]
    });
    let bumps = texture(N, N, bumps.collect(), false);
    (texture(N, N, all.iter().map(|t| t.0).collect(), true), texture(N, N, all.iter().map(|t| t.1).collect(), false), bumps)
}

/// molten solder: ripples and patches of dull oxide, returns (bumps, roughness)
pub fn solder() -> (Image, Image) {
    const N: usize = 768;
    let h = |x: usize, y: usize| {
        let p = vec2(x as f32, y as f32) / N as f32;
        let bend = vec2(fbm(p * 5.0, 3), fbm(p * 5.0 + 31.0, 3)) * 2.2;
        fbm(p * 7.0 + bend, 4)
    };
    let all: Vec<f32> = (0..N * N).map(|i| h(i % N, i / N)).collect();
    let at = |x: usize, y: usize| all[y.min(N - 1) * N + x.min(N - 1)];
    let bumps = (0..N * N).map(|i| {
        let (x, y) = (i % N, i / N);
        let n = vec3((at(x, y) - at(x + 1, y)) * 9.0, (at(x, y) - at(x, y + 1)) * 9.0, 1.0).normalize();
        let b = |v: f32| ((v * 0.5 + 0.5) * 255.0).round() as u8;
        [b(n.x), b(n.y), b(n.z), 255]
    });
    let bumps = texture(N, N, bumps.collect(), false);
    let rough = (0..N * N).map(|i| {
        let p = vec2((i % N) as f32, (i / N) as f32) / N as f32;
        let skin = ((fbm(p * 6.0 + 90.0 + at(i % N, i / N) * 1.5, 4) - 0.5) * 5.0).clamp(0.0, 1.0);
        [255, (16.0 + skin * 70.0) as u8, 255, 255]
    });
    (bumps, texture(N, N, rough.collect(), false))
}

/// photo studio cubemap: big softbox overhead, a window on the left, dark warm room
pub fn studio() -> Image {
    const N: usize = 256;
    let radiance = |d: Vec3| -> Vec3 {
        let up = d.y * 0.5 + 0.5;
        let mut c = vec3(0.10, 0.085, 0.075).lerp(vec3(0.34, 0.35, 0.38), up * up);
        // rectangular light with a soft falloff
        let lamp = |c: &mut Vec3, n: Vec3, half: Vec2, col: Vec3, soft: f32| {
            let t = d.dot(n);
            if t > 0.0 {
                let right = n.cross(if n.y.abs() > 0.9 { Vec3::Z } else { Vec3::Y }).normalize();
                let up = right.cross(n);
                let e = (vec2(d.dot(right), d.dot(up)).abs() / t - half).max(Vec2::ZERO).length();
                *c += col * (1.0 - e / soft).clamp(0.0, 1.0).powi(2);
            }
        };
        let card = |c: &mut Vec3, n: Vec3, half: Vec2, col: Vec3| lamp(c, n, half, col, 0.12);
        card(&mut c, vec3(-0.25, 1.0, -0.45).normalize(), vec2(0.42, 0.26), vec3(7.0, 6.9, 6.6));
        // window, two panes wide and three tall. shiny things show it
        let n = vec3(-1.0, 0.5, 0.25).normalize();
        let right = n.cross(Vec3::Y).normalize();
        let up = right.cross(n);
        for i in 0..2 {
            for j in 0..3 {
                let at = n + right * (i as f32 - 0.5) * 0.36 + up * (j as f32 - 1.0) * 0.36;
                let e = (vec2(d.dot(right), d.dot(up)) / d.dot(n).max(1e-3) - vec2(at.dot(right), at.dot(up))).abs() - 0.155;
                if d.dot(n) > 0.0 {
                    let sky = vec3(3.6, 4.2, 5.2) * (0.8 + 0.25 * j as f32);
                    c += sky * (1.0 - e.max(Vec2::ZERO).length() / 0.02).clamp(0.0, 1.0);
                }
            }
        }
        // cubemaps are mirrored, +z in here is away from you.
        // a few tubes on the far side of the ceiling, thats what screens lying flat mirror
        for x in [-0.05, 0.17] {
            lamp(&mut c, vec3(0.02, 0.70 + x, 0.72).normalize(), vec2(0.42, 0.016), vec3(11.0, 11.6, 12.4), 0.014);
        }
        // and a dim doorway behind you for the ones standing up
        card(&mut c, vec3(0.55, 0.32, -0.9).normalize(), vec2(0.16, 0.34), vec3(1.5, 1.35, 1.15));
        card(&mut c, vec3(1.0, 0.5, -0.5).normalize(), vec2(0.12, 0.4), vec3(3.2, 2.6, 1.9));
        c
    };
    let mut data = Vec::with_capacity(N * N * 6 * 8);
    for face in 0..6 {
        for y in 0..N {
            for x in 0..N {
                let u = (x as f32 + 0.5) / N as f32 * 2.0 - 1.0;
                let v = 1.0 - (y as f32 + 0.5) / N as f32 * 2.0;
                let d = match face {
                    0 => vec3(1.0, v, -u),
                    1 => vec3(-1.0, v, u),
                    2 => vec3(u, 1.0, -v),
                    3 => vec3(u, -1.0, v),
                    4 => vec3(u, v, 1.0),
                    _ => vec3(-u, v, -1.0),
                };
                let c = radiance(d.normalize());
                for v in [c.x, c.y, c.z, 1.0] {
                    data.extend(half::f16::from_f32(v).to_le_bytes());
                }
            }
        }
    }
    let size = Extent3d { width: N as u32, height: N as u32, depth_or_array_layers: 6 };
    let mut img = Image::new(
        size,
        TextureDimension::D2,
        data,
        TextureFormat::Rgba16Float,
        RenderAssetUsages::RENDER_WORLD,
    );
    img.texture_view_descriptor =
        Some(TextureViewDescriptor { dimension: Some(TextureViewDimension::Cube), ..default() });
    img
}
