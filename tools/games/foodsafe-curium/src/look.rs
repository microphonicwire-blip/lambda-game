//! materials, baked textures, printed text, studio lighting

use crate::grain::{Grain, Grains};
use crate::shapes::Geo;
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
    pub smoke: Handle<StandardMaterial>,
    /// soft contact shadows
    pub shade: Handle<StandardMaterial>,
    /// what chips are made of
    pub epoxy: Handle<StandardMaterial>,
    pub gold: Handle<StandardMaterial>,
    pub grains: Grains,
    paints: HashMap<[u8; 3], Handle<StandardMaterial>>,
    crumb: Option<Handle<Mesh>>,
}

pub fn plastic(rgb: [u8; 3], rough: f32) -> StandardMaterial {
    StandardMaterial {
        base_color: Color::srgb_u8(rgb[0], rgb[1], rgb[2]),
        perceptual_roughness: rough,
        reflectance: 0.45,
        ..default()
    }
}

fn metal(rgb: [f32; 3], rough: f32) -> StandardMaterial {
    StandardMaterial {
        base_color: Color::linear_rgb(rgb[0], rgb[1], rgb[2]),
        metallic: 1.0,
        perceptual_roughness: rough,
        ..default()
    }
}

impl Look {
    pub fn new(m: &mut Assets<StandardMaterial>, images: &mut Assets<Image>) -> Self {
        let grains = Grains::new(images);
        let brushed = |m: StandardMaterial| grains.on(Grain::Brushed, 14.0, m);
        Self {
            tin: m.add(grains.on(Grain::Coat, 9.0, metal([0.70, 0.70, 0.68], 0.3))),
            copper: m.add(metal([0.93, 0.50, 0.32], 0.28)),
            steel: m.add(brushed(metal([0.46, 0.46, 0.48], 0.32))),
            alu: m.add(grains.on(Grain::Blasted, 12.0, metal([0.55, 0.56, 0.58], 0.52))),
            black: m.add(grains.on(Grain::Plastic, 8.0, StandardMaterial { reflectance: 0.34, ..plastic([17, 17, 19], 0.44) })),
            rubber: m.add(grains.on(Grain::Rubber, 24.0, StandardMaterial { reflectance: 0.22, ..plastic([27, 28, 31], 0.8) })),
            foam: m.add(grains.on(Grain::Foam, 26.0, StandardMaterial { reflectance: 0.1, ..plastic([50, 52, 58], 0.98) })),
            // lacquered
            beige: m.add(StandardMaterial { clearcoat: 0.6, clearcoat_perceptual_roughness: 0.12, ..plastic([206, 166, 112], 0.5) }),
            grip: m.add(grains.on(Grain::Plastic, 16.0, plastic([168, 18, 18], 0.45))),
            case: m.add(grains.on(Grain::Plastic, 20.0, plastic([58, 62, 68], 0.55))),
            panel: m.add(grains.on(Grain::Rubber, 18.0, StandardMaterial { reflectance: 0.3, ..plastic([22, 23, 26], 0.6) })),
            glass: m.add(grains.on(Grain::Smudge, 46.0, StandardMaterial { reflectance: 0.6, ..plastic([5, 5, 7], 0.1) })),
            bin: m.add(grains.on(Grain::Plastic, 18.0, plastic([48, 66, 74], 0.5))),
            smoke: m.add(StandardMaterial {
                base_color: Color::srgba(0.55, 0.55, 0.57, 0.16),
                alpha_mode: AlphaMode::Blend,
                perceptual_roughness: 1.0,
                reflectance: 0.0,
                ..default()
            }),
            epoxy: m.add(grains.on(Grain::Epoxy, 7.0, StandardMaterial { reflectance: 0.32, ..plastic([20, 20, 22], 0.56) })),
            gold: m.add(grains.on(Grain::Coat, 3.0, metal([0.95, 0.68, 0.30], 0.26))),
            shade: m.add(StandardMaterial {
                base_color: Color::BLACK,
                alpha_mode: AlphaMode::Blend,
                unlit: true,
                depth_bias: 30.0,
                ..default()
            }),
            grains,
            paints: default(),
            crumb: None,
        }
    }

    /// speck of sawdust
    pub fn crumb(&mut self, m: &mut Assets<Mesh>) -> Handle<Mesh> {
        self.crumb.get_or_insert_with(|| m.add(Geo::rbox(vec3(0.42, 0.3, 0.5), 0.08).mesh())).clone()
    }

    /// shared semi gloss plastic in any colour
    pub fn paint(
        &mut self,
        rgb: [u8; 3],
        m: &mut Assets<StandardMaterial>,
    ) -> Handle<StandardMaterial> {
        let grains = &self.grains;
        self.paints.entry(rgb).or_insert_with(|| m.add(grains.on(Grain::Plastic, 7.0, plastic(rgb, 0.4)))).clone()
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
    let mut all = vec![px];
    let (mut lw, mut lh) = (w, h);
    while lw > 1 || lh > 1 {
        let (nw, nh) = ((lw / 2).max(1), (lh / 2).max(1));
        let level = all.last().unwrap();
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
        all.push(next);
        (lw, lh) = (nw, nh);
    }
    levels(w, h, all, srgb, ImageAddressMode::MirrorRepeat)
}

/// texture from every size of itself, biggest first
pub fn levels(w: usize, h: usize, all: Vec<Vec<[u8; 4]>>, srgb: bool, edge: ImageAddressMode) -> Image {
    let size = Extent3d { width: w as u32, height: h as u32, depth_or_array_layers: 1 };
    let format = if srgb { TextureFormat::Rgba8UnormSrgb } else { TextureFormat::Rgba8Unorm };
    let mut img = Image::new_uninit(size, TextureDimension::D2, format, RenderAssetUsages::RENDER_WORLD);
    img.texture_descriptor.mip_level_count = all.len() as u32;
    img.data = Some(all.concat().into_flattened());
    img.sampler = ImageSampler::Descriptor(ImageSamplerDescriptor {
        address_mode_u: edge,
        address_mode_v: edge,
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
    print_on(g, canvas, meshes, mats, images)
}

/// print on any shape with uvs
pub fn print_on(
    g: Geo,
    canvas: Canvas,
    meshes: &mut Assets<Mesh>,
    mats: &mut Assets<StandardMaterial>,
    images: &mut Assets<Image>,
) -> impl Bundle + use<> {
    (
        Mesh3d(meshes.add(g.mesh())),
        MeshMaterial3d(mats.add(StandardMaterial {
            base_color_texture: Some(images.add(canvas.image())),
            alpha_mode: AlphaMode::Blend,
            perceptual_roughness: 0.7,
            depth_bias: 40.0,
            ..default()
        })),
        NotShadowCaster,
    )
}

pub fn hash(x: i32, y: i32) -> f32 {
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
pub fn wood() -> [Image; 3] {
    const N: usize = 2048;
    // texture covers 320mm, boards are 80mm wide
    const PX: f32 = 320.0 / N as f32;
    let row = |y: usize| -> Vec<([u8; 4], u8, f32)> {
        let shade = |x: usize| {
            let p = vec2(x as f32, y as f32) * PX;
            let board = (p.y / 80.0).floor();
            let q = p + vec2(board * 731.0, board * 57.0);
            let warp = fbm(q * vec2(0.012, 0.05), 3) * 16.0;
            let ring = ((q.y * 0.55 + warp * 1.7).sin() * 0.5 + 0.5).powf(1.6);
            let fibre = fbm(q * vec2(0.07, 3.2), 4);
            // short dark slits along the grain
            let pore = (fbm(q * vec2(0.22, 6.5) + 91.0, 3) - 0.52).max(0.0) * 2.0;
            // shimmer across the grain
            let flame = fbm(q * vec2(0.05, 0.02) + 40.0, 2) - 0.35;
            let tone = 0.82 + hash(board as i32, 7) * 0.3;
            let v = (0.55 + ring * 0.22 + fibre * 0.5 - pore * 0.8 + flame * 0.2) * tone;
            let gap = ((p.y.rem_euclid(80.0) - 40.0).abs() - 39.6).max(0.0) / 0.4;
            let v = v * (1.0 - gap * 0.85);
            let c = vec3(0.40, 0.255, 0.165).lerp(vec3(0.43, 0.25, 0.14), ring) * v * 0.92;
            let b = |v: f32| (v.clamp(0.0, 1.0) * 255.0) as u8;
            ([b(c.x), b(c.y), b(c.z), 255], b(0.5 + pore * 0.6 + gap * 0.4 - ring * 0.1), fibre * 0.02 - pore * 0.1 - gap * 0.6)
        };
        (0..N).map(shade).collect()
    };
    let px: Vec<_> = std::thread::scope(|s| {
        let cores = std::thread::available_parallelism().map_or(4, |n| n.get());
        let jobs: Vec<_> = (0..cores).map(|k| (N * k / cores, N * (k + 1) / cores)).map(|(a, b)| s.spawn(move || (a..b).flat_map(row).collect::<Vec<_>>())).collect();
        jobs.into_iter().flat_map(|j| j.join().unwrap()).collect()
    });
    let bump = |i: usize| {
        let (x, y) = (i % N, i / N);
        let h = |x: usize, y: usize| px[y.min(N - 1) * N + x.min(N - 1)].2;
        let n = vec3(h(x.saturating_sub(1), y) - h(x + 1, y), h(x, y.saturating_sub(1)) - h(x, y + 1), PX * 2.0).normalize();
        let b = |v: f32| ((v * 0.5 + 0.5) * 255.0).round() as u8;
        [b(n.x), b(-n.y), b(n.z), 255]
    };
    [
        texture(N, N, px.iter().map(|p| p.0).collect(), true),
        texture(N, N, px.iter().map(|p| [255, p.1, 0, 255]).collect(), false),
        texture(N, N, (0..N * N).map(bump).collect(), false),
    ]
}

/// photo studio cubemap: big softbox overhead, a window strip on the left, dark warm room
pub fn studio() -> Image {
    const N: usize = 512;
    let radiance = |d: Vec3| -> Vec3 {
        let up = d.y * 0.5 + 0.5;
        let mut c = vec3(0.10, 0.085, 0.075).lerp(vec3(0.5, 0.51, 0.54), up * up);
        // rectangular light with a soft falloff
        let card = |c: &mut Vec3, n: Vec3, half: Vec2, soft: f32, col: Vec3| {
            let t = d.dot(n);
            if t > 0.0 {
                let right = n.cross(if n.y.abs() > 0.9 { Vec3::Z } else { Vec3::Y }).normalize();
                let up = right.cross(n);
                let e = (vec2(d.dot(right), d.dot(up)).abs() / t - half).max(Vec2::ZERO).length();
                *c += col * (1.0 - e / soft).clamp(0.0, 1.0).powi(2);
            }
        };
        // three tubes over the bench
        for k in [-1.0, 0.0, 1.0] {
            card(&mut c, vec3(-0.25, 1.0, -0.45 + k * 0.2).normalize(), vec2(0.5, 0.022), 0.02, vec3(6.0, 5.9, 5.7));
        }
        // window, two panes wide and three tall. shiny things show it
        // the second one is behind the bench, thats the one glass lying flat shows you
        for (n, size, wide) in [(vec3(-1.0, 0.5, 0.25), 0.36, 2), (vec3(0.06, 0.92, -1.0), 0.1, 4)] {
            let n = n.normalize();
            let right = n.cross(Vec3::Y).normalize();
            let up = right.cross(n);
            for (i, j) in (0..wide * 3).map(|k| (k % wide, k / wide)) {
                let at = n + right * (i as f32 - (wide - 1) as f32 * 0.5) * size + up * (j as f32 - 1.0) * size;
                let e = (vec2(d.dot(right), d.dot(up)) / d.dot(n).max(1e-3) - vec2(at.dot(right), at.dot(up))).abs() - size * 0.43;
                if d.dot(n) > 0.0 {
                    c += vec3(3.6, 4.2, 5.2) * (0.8 + 0.25 * j as f32) * (1.0 - e.max(Vec2::ZERO).length() / (size * 0.055)).clamp(0.0, 1.0);
                }
            }
        }
        // weak light from where you sit, so metal facing you isnt black
        card(&mut c, vec3(0.15, 0.4, 1.0).normalize(), vec2(0.9, 0.35), 0.12, vec3(0.42, 0.44, 0.48));
        card(&mut c, vec3(1.0, 0.5, -0.5).normalize(), vec2(0.12, 0.4), 0.12, vec3(3.2, 2.6, 1.9));
        c
    };
    let side = |face: usize| {
        let mut data = Vec::with_capacity(N * N * 8);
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
                // bevy looks these up with z flipped
                let c = radiance((d * vec3(1.0, 1.0, -1.0)).normalize());
                for v in [c.x, c.y, c.z, 1.0] {
                    data.extend(half::f16::from_f32(v).to_le_bytes());
                }
            }
        }
        data
    };
    let data: Vec<u8> = std::thread::scope(|s| {
        let side = &side;
        let jobs: Vec<_> = (0..6).map(|f| s.spawn(move || side(f))).collect();
        jobs.into_iter().flat_map(|j| j.join().unwrap()).collect()
    });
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
