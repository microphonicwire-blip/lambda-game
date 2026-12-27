//! the board you are working on: fibreglass, copper, solder, the thing that holds it, and flipping

use crate::Mode;
use crate::edit::{Pick, Placed, Ptr, Seat, Target};
use crate::grain::Grain;
use crate::job::{BLOB, Desk, Fitted, GOOD, Job, half, local};
use crate::laptop::Esp;
use crate::parts::{OledState, BuzzerState, DisplayState, Fuse, Kit, LedState, Morgue, Kind, PotState, RgbState, SlideState, THICK, Tail, dress_cut, sphere, tail_mesh};
use crate::shapes::Geo;
use crate::sound::Sfx;
use bevy::asset::{RenderAssetUsages, embedded_asset};
use bevy::light::NotShadowCaster;
use bevy::mesh::MeshVertexBufferLayoutRef;
use bevy::pbr::{ExtendedMaterial, MaterialExtension, MaterialExtensionKey, MaterialExtensionPipeline, MaterialPlugin};
use bevy::platform::collections::HashMap;
use bevy::prelude::*;
use bevy::render::render_resource::{AsBindGroup, CompareFunction, Extent3d, RenderPipelineDescriptor, SpecializedMeshPipelineError, TextureDimension, TextureFormat};
use bevy::shader::ShaderRef;
use pcb::{At, BOTTOM, Board, G, HOLE, PAD, Step, TOP, Trace, VIA, VIA_HOLE};
use serde::{Deserialize, Serialize};
use std::f32::consts::PI;

/// a bit under the back of the board
pub const BOTTOM_Y: f32 = -THICK - 0.2;
/// work mat height
pub const MAT: f32 = 1.2;
/// where the board sits on the bench
pub const CENTER: Vec2 = vec2(0.0, 20.0);

pub type BoardMat = ExtendedMaterial<StandardMaterial, BoardLook>;
pub type CopperMat = ExtendedMaterial<StandardMaterial, CopperLook>;

#[derive(Asset, AsBindGroup, TypePath, Clone, Debug)]
pub struct BoardLook {
    /// width, height, grid visibility
    #[uniform(100)]
    pub size: Vec4,
    #[texture(101)]
    pub holes: Handle<Image>,
    #[texture(102)]
    pub fill: Handle<Image>,
}

impl MaterialExtension for BoardLook {
    fn fragment_shader() -> ShaderRef {
        "embedded://foodsafe_curium/shaders/board.wesl".into()
    }
    fn enable_prepass() -> bool {
        false
    }
}

#[derive(Asset, AsBindGroup, TypePath, Clone, Debug)]
pub struct CopperLook {
    /// sprayed millimetres, wetness, heat, highlight
    #[uniform(100)]
    pub state: Vec4,
}

impl MaterialExtension for CopperLook {
    fn fragment_shader() -> ShaderRef {
        "embedded://foodsafe_curium/shaders/copper.wesl".into()
    }
    fn enable_prepass() -> bool {
        false
    }
    fn enable_shadows() -> bool {
        false
    }
}

/// previews and rings, drawn over whatever is in front of them
pub type TopMat = ExtendedMaterial<StandardMaterial, OnTop>;

#[derive(Asset, AsBindGroup, TypePath, Clone, Debug, Default)]
pub struct OnTop {}

impl MaterialExtension for OnTop {
    fn enable_prepass() -> bool {
        false
    }
    fn enable_shadows() -> bool {
        false
    }
    fn specialize(
        _: &MaterialExtensionPipeline,
        d: &mut RenderPipelineDescriptor,
        _: &MeshVertexBufferLayoutRef,
        _: MaterialExtensionKey<Self>,
    ) -> Result<(), SpecializedMeshPipelineError> {
        if let Some(z) = &mut d.depth_stencil {
            z.depth_compare = Some(CompareFunction::Always);
        }
        Ok(())
    }
}

pub fn on_top(base: StandardMaterial) -> TopMat {
    TopMat { base, extension: OnTop {} }
}

pub fn plugin(app: &mut App) {
    embedded_asset!(app, "shaders/board.wesl");
    embedded_asset!(app, "shaders/copper.wesl");
    app.add_plugins((MaterialPlugin::<BoardMat>::default(), MaterialPlugin::<CopperMat>::default(), MaterialPlugin::<TopMat>::default()))
        .init_resource::<Pose>()
        .init_resource::<Hot>()
        .init_resource::<Marks>();
}

#[derive(Component)]
pub struct Slab;

/// one of the two clamps
#[derive(Component)]
pub struct Clamp {
    side: f32,
    /// the post stretches, the jaw doesnt
    post: bool,
}

/// where the board is right now
#[derive(Resource)]
pub struct Pose {
    /// 0 is top up, 1 is flipped
    pub turn: f32,
    y: f32,
    /// flying in from here, 1 to 0
    pub from: Option<(Vec3, f32)>,
    /// being carried by the mouse
    pub hold: Option<Vec3>,
    at: Vec3,
}

impl Default for Pose {
    fn default() -> Self {
        Self { turn: 0.0, y: 0.0, from: None, hold: None, at: vec3(CENTER.x, MAT + 14.0, CENTER.y) }
    }
}

impl Pose {
    pub fn moving(&self, d: &Desk) -> bool {
        self.turn != d.flipped as u8 as f32 || self.from.is_some() || self.hold.is_some()
    }

    /// height of the side you can see
    pub fn surface(&self) -> f32 {
        self.at.y + THICK * 0.5
    }
}

/// the joint under the iron
#[derive(Resource, Default)]
pub struct Hot {
    pub joint: Option<(u32, usize)>,
    /// 1 while the iron is on it, then it cools
    pub heat: f32,
}

/// white circles and friends, on the side youre looking at. filled in every frame
#[derive(Resource, Default)]
pub struct Marks(pub Vec<(Vec2, f32, Ink)>);

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Ink {
    White,
    Grey,
    Green,
    Red,
    Blue,
}

#[derive(Component)]
pub struct Mark(usize);

#[derive(Resource)]
pub struct Stuff {
    copper: StandardMaterial,
    pad: Handle<StandardMaterial>,
    edge: Handle<StandardMaterial>,
    solder: Handle<StandardMaterial>,
    molten: Handle<StandardMaterial>,
    cold: Handle<StandardMaterial>,
    inks: [Handle<TopMat>; 5],
    joint: Handle<Mesh>,
    lump: Handle<Mesh>,
    blob: Handle<Mesh>,
}

impl Stuff {
    fn ink(&self, i: Ink) -> &Handle<TopMat> {
        &self.inks[i as usize]
    }
}

/// soldermask colours you can get made
#[derive(Serialize, Deserialize, Clone, Copy, PartialEq, Debug, Default)]
pub enum Paint {
    #[default]
    Green,
    Red,
    Blue,
    Purple,
    Yellow,
    Black,
    White,
}

impl Paint {
    pub const ALL: [Paint; 7] = [Paint::Green, Paint::Red, Paint::Blue, Paint::Purple, Paint::Yellow, Paint::Black, Paint::White];

    pub fn rgb(self) -> [u8; 3] {
        match self {
            Paint::Green => [2, 56, 28],
            Paint::Red => [104, 8, 12],
            Paint::Blue => [8, 28, 98],
            Paint::Purple => [52, 14, 92],
            Paint::Yellow => [186, 138, 10],
            Paint::Black => [15, 16, 18],
            Paint::White => [206, 208, 206],
        }
    }

    /// the print has to stay readable
    pub fn ink(self) -> [u8; 3] {
        if matches!(self, Paint::White | Paint::Yellow) { [18, 18, 20] } else { [232, 234, 230] }
    }

    /// how bright the drill grid gets, black dots on the pale ones
    fn dots(self) -> f32 {
        if matches!(self, Paint::White | Paint::Yellow) { 0.0 } else { 1.0 }
    }
}

pub fn mask(p: Paint) -> StandardMaterial {
    let [r, g, b] = p.rgb();
    StandardMaterial { reflectance: 0.3, perceptual_roughness: 0.32, base_color: Color::srgb_u8(r, g, b), ..default() }
}

fn shiny(rgb: [f32; 3], rough: f32) -> StandardMaterial {
    StandardMaterial { base_color: Color::linear_rgb(rgb[0], rgb[1], rgb[2]), metallic: 1.0, perceptual_roughness: rough, ..default() }
}

/// how tall sprayed copper is. real is 0.035, you would never see that
const LIFT: f32 = 0.09;

pub fn setup(mut c: Commands, mut kit: Kit, mut top: ResMut<Assets<TopMat>>) {
    let glow = |rgb: [f32; 3], a: f32| StandardMaterial {
        base_color: Color::srgba(0.0, 0.0, 0.0, a),
        emissive: LinearRgba::rgb(rgb[0], rgb[1], rgb[2]) * 420.0,
        alpha_mode: AlphaMode::Blend,
        depth_bias: 80.0,
        ..default()
    };
    // a shiny volcano around the leg
    let cone = [(0.0, 1.32), (0.27, 1.3), (0.34, 1.05), (0.42, 0.72), (0.56, 0.4), (0.74, 0.16), (0.87, 0.0)];
    let cone: Vec<_> = cone.into_iter().rev().collect();
    let mut lump = Geo::lathe(&[(0.62, 0.0), (0.8, 0.3), (0.66, 0.75), (0.42, 1.0), (0.0, 1.1)], 20);
    // lumpy because it never flowed
    for (i, p) in lump.pos.iter_mut().enumerate() {
        let k = 1.0 + ((i * 7919 % 13) as f32 / 13.0 - 0.5) * 0.12;
        (p[0], p[2]) = (p[0] * k, p[2] * k);
    }
    let stuff = Stuff {
        copper: shiny([0.93, 0.46, 0.27], 0.3),
        pad: kit.rough(Grain::Coat, 3.0, shiny([0.95, 0.78, 0.48], 0.24)),
        edge: kit.mats.add(crate::look::plastic([188, 172, 112], 0.7)),
        solder: kit.rough(Grain::Coat, 4.0, StandardMaterial { metallic: 0.72, ..shiny([0.9, 0.91, 0.93], 0.3) }),
        molten: kit.mats.add(StandardMaterial { emissive: LinearRgba::rgb(1.0, 0.45, 0.16) * 26.0, ..shiny([0.93, 0.93, 0.95], 0.04) }),
        cold: kit.rough(Grain::Foam, 9.0, StandardMaterial { metallic: 0.3, ..shiny([0.3, 0.3, 0.31], 0.85) }),
        inks: [glow([1.0, 1.0, 1.0], 0.9), glow([0.16, 0.18, 0.2], 0.6), glow([0.08, 1.0, 0.25], 0.9), glow([1.0, 0.08, 0.05], 0.9), glow([0.0, 0.0014, 0.016], 0.95)].map(|m| top.add(on_top(m))),
        joint: kit.meshes.add(Geo::lathe(&cone, 24).skin()),
        lump: kit.meshes.add(lump.skin()),
        blob: kit.meshes.add(Geo::lathe(&sphere(1.0), 24).skin()),
    };
    let slab = c.spawn((Slab, Transform::default(), Visibility::Hidden)).id();
    let ring = kit.meshes.add(Geo::lathe(&[(0.92, 0.0), (1.14, 0.0), (1.14, 0.04), (0.92, 0.04), (0.92, 0.0)], 40).mesh());
    for i in 0..160 {
        c.spawn((
            Mark(i),
            Mesh3d(ring.clone()),
            MeshMaterial3d(stuff.inks[0].clone()),
            Transform::default(),
            Visibility::Hidden,
            NotShadowCaster,
            ChildOf(slab),
        ));
    }

    // two spring clamps on posts
    let (alu, black, steel) = (kit.look.alu.clone(), kit.look.rubber.clone(), kit.look.steel.clone());
    for side in [-1.0, 1.0] {
        let mut foot = Geo::rbox(vec3(9.0, 3.0, 26.0), 0.8).at(5.0 * side, 1.5, 0.0);
        foot.add(Geo::rbox(vec3(4.0, 1.0, 11.0), 0.3).at(5.0 * side, 0.5, 0.0));
        // one unit tall, gets stretched
        let post = Geo::rbox(vec3(3.4, 1.0, 9.0), 0.01).at(5.4 * side, 0.5, 0.0);
        let e = c.spawn((Clamp { side, post: false }, Transform::default(), Visibility::Hidden)).id();
        c.spawn((kit.solid(Geo::rbox(vec3(5.4, 1.3, 13.0), 0.4).at(2.2 * side, 1.5, 0.0), &black), ChildOf(e)));
        c.spawn((kit.solid(Geo::rbox(vec3(5.4, 1.3, 13.0), 0.4).at(2.2 * side, -1.5, 0.0), &black), ChildOf(e)));
        let mut back = Geo::rbox(vec3(3.0, 5.2, 14.0), 0.6).at(5.4 * side, 0.0, 0.0);
        back.add(Geo::lathe(&[(1.9, 2.0), (1.9, 4.0), (1.6, 4.4), (0.0, 4.4)], 20).at(5.4 * side, 0.0, 0.0));
        c.spawn((kit.solid(back, &steel), ChildOf(e)));
        let e = c.spawn((Clamp { side, post: true }, Transform::default(), Visibility::Hidden)).id();
        c.spawn((kit.solid(post, &alu), ChildOf(e)));
        let e = c.spawn((Clamp { side, post: true }, Transform::default(), Visibility::Hidden)).id();
        c.spawn((kit.solid(foot, &alu), Foot, ChildOf(e)));
    }
    c.insert_resource(stuff);
}

/// keeps its shape while the post stretches
#[derive(Component)]
pub struct Foot;

/// radius of every hole, one texel per grid point
fn hole_map(b: Option<&Board>, w: i32, h: i32) -> Image {
    let (w, h) = (w as usize + 1, h as usize + 1);
    let mut px = vec![0u8; w * h];
    for o in b.iter().flat_map(|b| &b.holes) {
        px[o.at.1 as usize * w + o.at.0 as usize] = if o.via { 30 } else { 66 };
    }
    let size = Extent3d { width: w as u32, height: h as u32, depth_or_array_layers: 1 };
    Image::new(size, TextureDimension::D2, px, TextureFormat::R8Unorm, RenderAssetUsages::RENDER_WORLD)
}

/// bare board, uv in grid steps. `y` 0 is the top
pub fn faces(w: i32, h: i32) -> Geo {
    let s = vec2(w as f32, h as f32) * G * 0.5;
    let mut g = Geo::default();
    let n = vec2(w as f32, h as f32);
    let k = [vec2(-1., 1.), vec2(1., 1.), vec2(1., -1.), vec2(-1., -1.)];
    for (y, up) in [(0.0, true), (-THICK, false)] {
        let i = g.pos.len() as u32;
        for k in k {
            // far away uv means its the back, see board.wesl
            let uv = (k + 1.0) * 0.5 * n + if up { Vec2::ZERO } else { Vec2::X * 10000.0 };
            g.vert(vec3(k.x * s.x, y, k.y * s.y), if up { Vec3::Y } else { Vec3::NEG_Y }, uv);
        }
        g.idx.extend(if up { [i, i + 1, i + 2, i, i + 2, i + 3] } else { [i, i + 2, i + 1, i, i + 3, i + 2] });
    }
    g
}

pub fn sides(w: i32, h: i32) -> Geo {
    let s = vec2(w as f32, h as f32) * G * 0.5;
    let k = [vec2(-1., 1.), vec2(1., 1.), vec2(1., -1.), vec2(-1., -1.)];
    let mut g = Geo::default();
    for i in 0..4 {
        let (a, b) = (k[i] * s, k[(i + 1) % 4] * s);
        // laminated, so there are layers in it
        for l in 0..8 {
            let (y0, y1) = (-THICK + l as f32 * THICK / 8.0, -THICK + (l + 1) as f32 * THICK / 8.0);
            let v = |p: Vec2, y: f32| vec3(p.x, y, p.y);
            g.quad_shaded([v(a, y0), v(b, y0), v(b, y1), v(a, y1)], [if l % 2 == 0 { 0.72 } else { 1.0 }; 4]);
        }
    }
    g
}

/// copper fill of both sides
fn fill_map(b: Option<&Board>) -> Image {
    let pours = b.map_or([None, None], |b| [b.pour(TOP), b.pour(BOTTOM)]);
    let Some(any) = pours.iter().flatten().next() else {
        let one = Extent3d { width: 1, height: 1, depth_or_array_layers: 1 };
        return Image::new(one, TextureDimension::D2, vec![0; 2], TextureFormat::Rg8Unorm, RenderAssetUsages::RENDER_WORLD);
    };
    let size = Extent3d { width: any.w as u32, height: any.h as u32, depth_or_array_layers: 1 };
    let on = |p: &Option<pcb::Pour>, i: usize| p.as_ref().is_some_and(|p| p.on[i]) as u8 * 255;
    let px = (0..any.w * any.h).flat_map(|i| [on(&pours[0], i), on(&pours[1], i)]).collect();
    Image::new(size, TextureDimension::D2, px, TextureFormat::Rg8Unorm, RenderAssetUsages::RENDER_WORLD)
}

pub fn board_mat(b: Option<&Board>, w: i32, h: i32, paint: Paint, images: &mut Assets<Image>) -> BoardMat {
    let look = BoardLook { size: vec4(w as f32, h as f32, 0.0, paint.dots()), holes: images.add(hole_map(b, w, h)), fill: images.add(fill_map(b)) };
    BoardMat { base: mask(paint), extension: look }
}

fn rings(b: &Board) -> Geo {
    let mut g = Geo::default();
    for h in &b.holes {
        let p = local(b, h.at);
        let (pad, hole) = if h.via { (VIA, VIA_HOLE) } else { (PAD, HOLE) };
        let (lo, hi) = (-THICK - 0.1, 0.1);
        // copper on both sides and down the wall, like a plated hole
        let outline = [(hole, lo), (pad - 0.06, lo), (pad, lo + 0.06), (pad, lo + 0.1)];
        g.add(Geo::lathe(&outline, 28).at(p.x, 0.0, p.y));
        let outline = [(pad, hi - 0.1), (pad, hi - 0.06), (pad - 0.06, hi), (hole, hi), (hole, lo)];
        g.add(Geo::lathe(&outline, 28).at(p.x, 0.0, p.y));
    }
    g
}

/// ribbon with soft edges along a path of corners. `flat` puts every layer on the top, for previews
pub fn ribbon(b: &Board, path: &[(u8, At)], width: f32, skip: &[Step], flat: Option<u8>) -> Geo {
    let mut g = Geo::default();
    let mut along = 0.0f32;
    let mut start = 0;
    while start < path.len() {
        let layer = path[start].0;
        let mut end = start;
        while end + 1 < path.len() && path[end + 1].0 == layer {
            end += 1;
        }
        // cut it up where it burnt through
        let mut runs: Vec<(f32, Vec<Vec2>)> = vec![(along, vec![local(b, path[start].1)])];
        for w in path[start..=end].windows(2) {
            let (a, z) = (w[0].1, w[1].1);
            let d = ((z.0 - a.0).signum(), (z.1 - a.1).signum());
            let n = (z.0 - a.0).abs().max((z.1 - a.1).abs());
            let mut p = a;
            for i in 1..=n {
                let q = (p.0 + d.0, p.1 + d.1);
                let len = pcb::apart(p, q);
                along += len;
                if skip.contains(&pcb::step(layer, p, q)) {
                    runs.push((along, vec![local(b, q)]));
                } else if i == n || skip.contains(&pcb::step(layer, q, (q.0 + d.0, q.1 + d.1))) {
                    runs.last_mut().unwrap().1.push(local(b, q));
                }
                p = q;
            }
        }
        for (from, pts) in runs {
            strip(&mut g, &pts, width, flat.unwrap_or(layer), from);
        }
        start = end + 1;
    }
    g
}

fn strip(g: &mut Geo, pts: &[Vec2], width: f32, layer: u8, from: f32) {
    if pts.len() < 2 {
        return;
    }
    let r = width * 0.5;
    let edge = (r * 0.45).min(0.12);
    let (y, up) = if layer == TOP { (0.0, 1.0) } else { (-THICK, -1.0) };
    // across: position, height, how much the normal leans out
    let cross = [(-r, 0.0, -0.8f32), (-r + edge, LIFT, -0.3), (r - edge, LIFT, 0.3), (r, 0.0, 0.8)];
    let mut rows: Vec<(Vec2, Vec2, f32)> = vec![];
    let dir = |i: usize| (pts[i + 1] - pts[i]).normalize_or_zero();
    let mut at = from;
    for i in 0..pts.len() {
        let (a, b) = (dir(i.saturating_sub(1).min(pts.len() - 2)), dir(i.min(pts.len() - 2)));
        let side = (a.perp() + b.perp()).normalize_or(a.perp());
        // miter so the width stays the same around a bend
        let side = side / side.dot(a.perp()).max(0.5);
        if i > 0 {
            at += pts[i].distance(pts[i - 1]);
        }
        rows.push((pts[i], side, at));
    }
    let base = g.pos.len() as u32;
    for (p, side, at) in &rows {
        for (x, h, lean) in cross {
            let q = *p + *side * x;
            let n = vec3(side.x * lean, up * (1.0 - lean.abs()).max(0.2), side.y * lean).normalize();
            g.vert(vec3(q.x, y + up * h, q.y), n, vec2(*at, x / r));
        }
    }
    let mut tri = |a: u32, b: u32, c: u32| g.idx.extend(if up > 0.0 { [a, b, c] } else { [a, c, b] });
    for i in 0..rows.len() as u32 - 1 {
        for k in 0..3 {
            let a = base + i * 4 + k;
            tri(a, a + 5, a + 4);
            tri(a, a + 1, a + 5);
        }
    }
    // round ends
    for (i, s) in [(0, -1.0), (rows.len() - 1, 1.0)] {
        let (p, _, at) = rows[i];
        let d = if i == 0 { dir(0) } else { dir(pts.len() - 2) };
        let (out, side) = (d * s, d.perp());
        let mid = g.vert(vec3(p.x, y + up * LIFT, p.y), Vec3::Y * up, vec2(at, 0.0));
        const N: u32 = 10;
        for k in 0..=N {
            let (sin, cos) = (k as f32 / N as f32 * PI).sin_cos();
            let o = side * cos * s + out * sin;
            for (rr, h, lean) in [(r - edge, LIFT, 0.3), (r, 0.0, 0.8)] {
                let q = p + o * rr;
                g.vert(vec3(q.x, y + up * h, q.y), vec3(o.x * lean, up * 0.6, o.y * lean).normalize(), vec2(at, cos));
            }
        }
        let mut tri = |a: u32, b: u32, c: u32| g.idx.extend(if up > 0.0 { [a, b, c] } else { [a, c, b] });
        for k in 0..N {
            let a = mid + 1 + k * 2;
            tri(mid, a, a + 2);
            tri(a, a + 1, a + 3);
            tri(a, a + 3, a + 2);
        }
    }
}

#[derive(Component)]
pub struct TraceOf {
    pub id: u32,
    pub mat: Handle<CopperMat>,
    pub length: f32,
}

/// still being sprayed
#[derive(Component)]
pub struct Fresh {
    pub t: f32,
    /// millimetres per second
    pub speed: f32,
}

/// what the scene shows right now
#[derive(Resource, Default)]
pub struct Shown {
    size: Option<(i32, i32, Paint)>,
    holes: usize,
    /// what the fill was made for
    fill: Option<Board>,
    print: [Vec<crate::silk::Line>; 2],
    printed: Vec<Entity>,
    shell: Vec<Entity>,
    pub mat: Option<Handle<BoardMat>>,
    rings: Option<Entity>,
    traces: HashMap<u32, (Trace, Entity)>,
    parts: HashMap<u32, (Fitted, Entity)>,
    joints: HashMap<(u32, usize), (f32, Entity)>,
    bridges: Vec<((At, At), Entity)>,
}

/// make the scene match the project
pub fn sync(
    mut desk: ResMut<Desk>,
    mut s: ResMut<Shown>,
    stuff: Res<Stuff>,
    slab: Single<(Entity, &mut Visibility), With<Slab>>,
    mut tails: Query<(&mut Tail, &mut Mesh3d, &ChildOf)>,
    mut boards: ResMut<Assets<BoardMat>>,
    mut coppers: ResMut<Assets<CopperMat>>,
    mut c: Commands,
    mut kit: Kit,
) {
    if !desk.is_changed() {
        return;
    }
    let quiet = std::mem::take(&mut desk.bypass_change_detection().quiet);
    let (slab, mut vis) = slab.into_inner();
    let s = &mut *s;
    let empty = Board::new(20, 20);
    let job = &desk.job;
    let b = job.board.as_ref();
    vis.set_if_neq(if b.is_some() { Visibility::Inherited } else { Visibility::Hidden });

    // the board itself
    let size = b.map(|b| (b.w, b.h, job.paint));
    if size != s.size {
        s.size = size;
        s.shell.drain(..).for_each(|e| c.entity(e).despawn());
        s.mat = None;
        s.holes = usize::MAX;
        if let Some(b) = b {
            let mat = boards.add(board_mat(Some(b), b.w, b.h, job.paint, &mut kit.images));
            s.fill = Some(b.clone());
            s.shell.push(c.spawn((Mesh3d(kit.meshes.add(faces(b.w, b.h).mesh())), MeshMaterial3d(mat.clone()), ChildOf(slab))).id());
            s.shell.push(c.spawn((kit.solid(sides(b.w, b.h), &stuff.edge), ChildOf(slab))).id());
            s.mat = Some(mat);
        }
        // everything moved, start over
        s.traces.drain().for_each(|t| c.entity(t.1.1).despawn());
        s.printed.drain(..).for_each(|e| c.entity(e).despawn());
        s.print = default();
        s.parts.drain().for_each(|t| c.entity(t.1.1).despawn());
        s.joints.drain().for_each(|t| c.entity(t.1.1).despawn());
        s.bridges.drain(..).for_each(|t| c.entity(t.1).despawn());
    }
    let b = b.unwrap_or(&empty);
    // holes only ever get added or removed, never moved, so a cheap fingerprint will do
    let print = b.holes.iter().fold(b.holes.len(), |n, h| n.wrapping_mul(1_000_003) ^ (h.at.0 as usize * 4096 + h.at.1 as usize * 2 + h.via as usize));
    if print != s.holes {
        s.holes = print;
        if let Some(e) = s.rings.take() {
            c.entity(e).despawn();
        }
        s.rings = Some(c.spawn((kit.solid(rings(b), &stuff.pad), ChildOf(slab))).id());
        if let Some(mut m) = s.mat.as_ref().and_then(|m| boards.get_mut(m)) {
            m.extension.holes = kit.images.add(hole_map(Some(b), b.w, b.h));
        }
    }

    // copper fill moves out of the way of everything else
    if s.fill.as_ref().is_some_and(|old| old != b && (old.fills != b.fills || b.fills.iter().any(|f| !f.is_empty()))) {
        s.fill = Some(b.clone());
        if let Some(mut m) = s.mat.as_ref().and_then(|m| boards.get_mut(m)) {
            m.extension.fill = kit.images.add(fill_map(Some(b)));
        }
    }

    // print
    let print = [TOP, BOTTOM].map(|side| crate::silk::print(job, side));
    if print != s.print {
        s.printed.drain(..).for_each(|e| c.entity(e).despawn());
        let ink = kit.mats.add(StandardMaterial { reflectance: 0.3, depth_bias: 20.0, ..crate::look::plastic(job.paint.ink(), 0.6) });
        for (lines, (y, up)) in print.iter().zip([(0.02, 1.0), (-THICK - 0.02, -1.0)]) {
            if !lines.is_empty() {
                s.printed.push(c.spawn((kit.solid(crate::silk::mesh(lines, y, up), &ink), NotShadowCaster, ChildOf(slab))).id());
            }
        }
        s.print = print;
    }

    // traces
    s.traces.retain(|id, (old, e)| {
        let same = b.traces.iter().any(|t| t.id == *id && t == old);
        if !same {
            c.entity(*e).despawn();
        }
        same
    });
    for t in &b.traces {
        if s.traces.contains_key(&t.id) {
            continue;
        }
        let new = !quiet && t.burnt.is_empty();
        let length = t.length();
        let state = if new { vec4(0.0, 1.0, 0.0, 0.0) } else { vec4(1e6, 0.0, 0.0, 0.0) };
        let mat = coppers.add(CopperMat { base: stuff.copper.clone(), extension: CopperLook { state } });
        let mut geo = ribbon(b, &t.path, t.width, &t.burnt, None);
        // no two the same height, or they flicker where they cross
        let low = 1.0 - (t.id % 16) as f32 * 0.03;
        for p in &mut geo.pos {
            p[1] = if p[1] > 0.0 { p[1] * low } else if p[1] < -THICK { (p[1] + THICK) * low - THICK } else { p[1] };
        }
        let mesh = kit.meshes.add(geo.mesh());
        let mut e = c.spawn((TraceOf { id: t.id, mat: mat.clone(), length }, Mesh3d(mesh), MeshMaterial3d(mat), NotShadowCaster, ChildOf(slab)));
        if new {
            e.insert(Fresh { t: 0.0, speed: (length / 0.55).max(70.0) });
        }
        s.traces.insert(t.id, (t.clone(), e.id()));
    }

    // parts
    let before: Vec<u32> = s.parts.keys().copied().collect();
    let same = |a: &Fitted, b: &Fitted| (a.kind, &a.holes, a.rot) == (b.kind, &b.holes, b.rot);
    s.parts.retain(|id, (old, e)| {
        let keep = job.part(*id).is_some_and(|p| same(p, old));
        if !keep {
            c.entity(*e).despawn();
        }
        keep
    });
    for p in &job.parts {
        if let Some((old, e)) = s.parts.get_mut(&p.id) {
            if old.cut != p.cut {
                for (mut t, mut m, parent) in &mut tails {
                    if parent.0 == *e && t.cut != p.cut[t.leg] {
                        t.cut = p.cut[t.leg];
                        m.0 = kit.meshes.add(tail_mesh(t.kind, t.cut).skin());
                    }
                }
            }
            *old = p.clone();
            continue;
        }
        let e = spawn(&mut c, &mut kit, p, b, slab);
        if !quiet && !before.contains(&p.id) {
            c.entity(e).insert(Seat(0.0));
        }
        s.parts.insert(p.id, (p.clone(), e));
    }

    // solder
    s.joints.retain(|(id, leg), (_, e)| {
        let keep = job.part(*id).is_some_and(|p| p.solder[*leg] > 0.0) && s.parts.contains_key(id);
        if !keep {
            c.entity(*e).despawn();
        }
        keep
    });
    for p in &job.parts {
        for (leg, &amount) in p.solder.iter().enumerate().filter(|s| *s.1 > 0.0) {
            let at = local(b, p.holes[leg]);
            let old = s.joints.get(&(p.id, leg)).copied();
            if old.is_some_and(|o| o.0 == amount) {
                continue;
            }
            let k = amount.min(1.0);
            let fat = 1.0 + ((amount - 1.0) / (BLOB - 1.0)).clamp(0.0, 1.0) * 0.5;
            let t = Transform::from_xyz(at.x, -THICK - 0.08, at.y)
                .with_rotation(Quat::from_rotation_x(PI))
                .with_scale(vec3(fat, 0.25 + 0.75 * k * fat, fat));
            let mesh = if amount >= BLOB { &stuff.blob } else if amount >= GOOD { &stuff.joint } else { &stuff.lump };
            let mat = if amount >= GOOD { &stuff.solder } else { &stuff.cold };
            let e = old.map_or_else(|| c.spawn((JointOf(p.id, leg), ChildOf(slab))).id(), |o| o.1);
            c.entity(e).insert((Mesh3d(mesh.clone()), MeshMaterial3d(mat.clone()), t));
            s.joints.insert((p.id, leg), (amount, e));
        }
    }
    s.bridges.retain(|(at, e)| {
        let keep = job.bridges.contains(at);
        if !keep {
            c.entity(*e).despawn();
        }
        keep
    });
    for at in &job.bridges {
        if s.bridges.iter().any(|b| b.0 == *at) {
            continue;
        }
        let (p, q) = (local(b, at.0), local(b, at.1));
        let (mid, d) = ((p + q) * 0.5, q - p);
        let t = Transform::from_xyz(mid.x, -THICK - 0.2, mid.y)
            .with_rotation(Quat::from_rotation_y(-d.y.atan2(d.x)))
            .with_scale(vec3(d.length() * 0.55, 0.75, 0.8));
        let e = c.spawn((Mesh3d(stuff.blob.clone()), MeshMaterial3d(stuff.solder.clone()), t, ChildOf(slab))).id();
        s.bridges.push((*at, e));
    }
}

#[derive(Component)]
pub struct JointOf(u32, usize);

/// hot solder looks wet
pub fn joints(time: Res<Time>, mut hot: ResMut<Hot>, desk: Res<Desk>, stuff: Res<Stuff>, mut q: Query<(&JointOf, &mut MeshMaterial3d<StandardMaterial>)>, mut mats: ResMut<Assets<StandardMaterial>>) {
    if hot.joint.is_none() {
        return;
    }
    for (j, mut m) in &mut q {
        let amount = desk.job.part(j.0).map_or(0.0, |p| p.solder[j.1]);
        let want = if hot.joint == Some((j.0, j.1)) && hot.heat > 0.0 {
            &stuff.molten
        } else if amount >= GOOD {
            &stuff.solder
        } else {
            &stuff.cold
        };
        if m.0 != *want {
            m.0 = want.clone();
        }
    }
    if let Some(mut m) = mats.get_mut(&stuff.molten) {
        m.emissive = LinearRgba::rgb(1.0, 0.45, 0.16) * (26.0 * hot.heat);
        m.perceptual_roughness = 0.34 - 0.28 * hot.heat;
    }
    if hot.heat <= 0.0 {
        hot.joint = None;
    }
    hot.heat -= time.delta_secs() * 1.6;
}

fn spawn(c: &mut Commands, kit: &mut Kit, p: &Fitted, b: &Board, slab: Entity) -> Entity {
    let (pc, ph) = p.kind.bounds(p.span());
    let placed = Placed { id: p.id, kind: p.kind, span: p.span() };
    let e = c.spawn((placed, Target::Part, Pick { c: pc, h: ph }, p.pose(b), Visibility::default(), ChildOf(slab))).id();
    dress_cut(c, kit, e, p.kind, p.span(), &p.cut);
    crate::parts::contact(c, kit, e, p.kind, p.span(), 0.14);
    let mut e = c.entity(e);
    if let Some(pos) = p.pot {
        e.entry::<PotState>().and_modify(move |mut s| s.pos = pos.clamp(0.0, 1.0));
    }
    if p.kind == Kind::Esp32 {
        let (flash, dead) = (p.flash.clone(), p.burnt.clone());
        e.entry::<Esp>().and_modify(move |mut b| (b.flash, b.dead) = (flash, dead));
    }
    if p.right {
        e.entry::<SlideState>().and_modify(|mut s| s.right = true);
    }
    if p.burnt.contains(&true) {
        let burnt = p.burnt.clone();
        e.entry::<LedState>().and_modify(|mut s| s.burnt = true);
        e.entry::<BuzzerState>().and_modify(|mut s| s.burnt = true);
        // a chip can lose a pin and live
        if p.kind != Kind::Esp32 || p.burnt.last() == Some(&true) {
            e.entry::<Fuse>().and_modify(|mut s| s.burnt = true);
        }
        e.entry::<OledState>().and_modify(|mut s| s.dead = true);
        e.entry::<crate::models::Gadget>().and_modify(|mut s| s.dead = true);
        if let Ok(three) = burnt.clone().try_into() {
            e.entry::<RgbState>().and_modify(move |mut s| s.burnt = three);
        }
        e.entry::<DisplayState>().and_modify(move |mut s| {
            if s.burnt.len() == burnt.len() {
                s.burnt = burnt;
            }
        });
    }
    e.id()
}

/// knobs, switches and burnt parts go back into the project
pub fn remember(mut desk: ResMut<Desk>, q: Query<(Entity, &Placed)>, pots: Query<&PotState>, slides: Query<&SlideState>, chips: Query<&Esp>, morgue: Morgue) {
    let desk = desk.bypass_change_detection();
    for (e, p) in &q {
        let Some(f) = desk.job.part_mut(p.id) else { continue };
        if let Ok(p) = pots.get(e) {
            f.pot = Some(p.pos);
        }
        if let Ok(s) = slides.get(e) {
            f.right = s.right;
        }
        if let Ok(b) = chips.get(e)
            && !std::sync::Arc::ptr_eq(&f.flash, &b.flash)
        {
            f.flash = b.flash.clone();
        }
        let burnt = morgue.list(e);
        if burnt.contains(&true) && f.burnt != burnt {
            f.burnt = burnt;
        }
    }
}

/// f turns the board over
pub fn flip(keys: Res<ButtonInput<KeyCode>>, mut desk: ResMut<Desk>, mut ask: ResMut<crate::tools::Ask>, hand: Res<crate::edit::Hand>, mut sfx: MessageWriter<Sfx>) {
    let asked = std::mem::take(&mut ask.flip);
    if !(keys.just_pressed(KeyCode::KeyF) || asked) || desk.job.board.is_none() || !matches!(hand.grip, crate::edit::Grip::Empty) {
        return;
    }
    desk.flipped = !desk.flipped;
    sfx.write(Sfx::Flip);
}

pub fn pose(time: Res<Time>, desk: Res<Desk>, mut p: ResMut<Pose>, slab: Single<&mut Transform, With<Slab>>, clamps: Query<(&Clamp, &mut Transform, &mut Visibility), Without<Slab>>, mut feet: Query<(&ChildOf, &mut Transform), (With<Foot>, Without<Slab>, Without<Clamp>)>) {
    let dt = time.delta_secs();
    let p = &mut *p;
    let goal = desk.flipped as u8 as f32;
    p.turn = p.turn.move_towards(goal, dt / 0.5);
    let up = p.turn * p.turn * (3.0 - 2.0 * p.turn);
    let b = desk.job.board.as_ref();
    let half = b.map_or(Vec2::splat(20.0), half);
    // legs need room under it, and so do parts once its flipped
    let low = MAT + 14.0;
    let high = low.max(MAT + desk.job.tallest() + 4.0);
    let y = low.lerp(high, up);
    p.y = if p.y == 0.0 { y } else { p.y.lerp(y, 1.0 - (-dt * 14.0).exp()) };
    let mut at = vec3(CENTER.x, p.y, CENTER.y);
    // swing over its own edge
    at.y += (up * PI).sin() * (half.x * 0.9 + 6.0);
    let mut loose = 0.0;
    if let Some((from, t)) = &mut p.from {
        *t = (*t - dt / 0.6).max(0.0);
        let k = *t * *t * (3.0 - 2.0 * *t);
        at = at.lerp(*from, k) + Vec3::Y * (k * (1.0 - k) * 90.0);
        loose = k;
        if *t <= 0.0 {
            p.from = None;
        }
    }
    if let Some(h) = p.hold {
        at = p.at.lerp(h, 1.0 - (-dt * 26.0).exp());
        loose = 1.0;
    } else if p.at.distance(at) > 0.02 && p.from.is_none() && p.turn == goal {
        // let go of, so ease back
        at = p.at.lerp(at, 1.0 - (-dt * 16.0).exp());
    }
    p.at = at;
    let turn = Quat::from_rotation_z(up * PI);
    slab.into_inner().set_if_neq(Transform::from_translation(at + turn * Vec3::Y * THICK * 0.5).with_rotation(turn));

    let open = ((up * PI).sin().max(loose) * 5.0).min(1.0) * 9.0;
    let reach = if b.is_some() { 0.0 } else { 6.0 };
    for (k, mut t, mut v) in clamps {
        let x = CENTER.x + k.side * (half.x - 1.0 + open + reach);
        let mut want = Transform::from_xyz(x, p.y, CENTER.y);
        if k.post {
            want.translation.y = MAT;
            want.scale.y = (p.y - MAT - 2.0).max(1.0);
        }
        t.set_if_neq(want);
        v.set_if_neq(if b.is_some() { Visibility::Inherited } else { Visibility::Hidden });
    }
    let squash = 1.0 / (p.y - MAT - 2.0).max(1.0);
    for (_, mut t) in &mut feet {
        t.set_if_neq(Transform::from_scale(vec3(1.0, squash, 1.0)));
    }
}

/// spray catching up, drying, and heat from too much current
pub fn copper(
    time: Res<Time>,
    mut q: Query<(Entity, &TraceOf, Option<&mut Fresh>)>,
    mut mats: ResMut<Assets<CopperMat>>,
    heat: Res<crate::play::Heat>,
    glow: Res<crate::tools::Lit>,
    mut c: Commands,
) {
    for (e, t, fresh) in &mut q {
        let mut want = vec4(1e6, 0.0, heat.of(t.id), if glow.0 == Some(t.id) { 0.22 } else { 0.0 });
        if let Some(mut f) = fresh {
            f.t += time.delta_secs();
            let done = f.t * f.speed;
            let dry = ((done - t.length) / f.speed / 1.4).clamp(0.0, 1.0);
            want.x = if dry > 0.0 { 1e6 } else { done };
            want.y = 1.0 - dry;
            if dry >= 1.0 {
                c.entity(e).remove::<Fresh>();
            }
        }
        if mats.get(&t.mat).is_some_and(|m| m.extension.state.distance(want) > 0.002)
            && let Some(mut m) = mats.get_mut(&t.mat)
        {
            m.extension.state = want;
        }
    }
}

/// drill grid shows up when you need it
pub fn grid(time: Res<Time>, mode: Res<Mode>, tool: Res<crate::tools::Tool>, hand: Res<crate::edit::Hand>, shown: Res<Shown>, mut mats: ResMut<Assets<BoardMat>>) {
    use crate::tools::Tool;
    let on = *mode == Mode::Edit && (matches!(*tool, Tool::Drill | Tool::Spray) || matches!(hand.grip, crate::edit::Grip::Part(_)));
    let goal = on as u8 as f32;
    if let Some(id) = &shown.mat
        && mats.get(id).is_some_and(|m| m.extension.size.z != goal)
        && let Some(mut m) = mats.get_mut(id)
    {
        m.extension.size.z = m.extension.size.z.move_towards(goal, time.delta_secs() * 5.0);
    }
}

pub fn marks(mut marks: ResMut<Marks>, desk: Res<Desk>, stuff: Res<Stuff>, mut q: Query<(&Mark, &mut Transform, &mut Visibility, &mut MeshMaterial3d<TopMat>)>) {
    let y = if desk.flipped { -THICK - 0.16 } else { 0.13 };
    for (m, mut t, mut v, mut mat) in &mut q {
        let want = marks.0.get(m.0);
        v.set_if_neq(if want.is_some() { Visibility::Inherited } else { Visibility::Hidden });
        if let Some((p, r, ink)) = want {
            let turn = if desk.flipped { Quat::from_rotation_x(PI) } else { Quat::IDENTITY };
            t.set_if_neq(Transform::from_xyz(p.x, y, p.y).with_rotation(turn).with_scale(vec3(*r, 1.0, *r)));
            if mat.0 != *stuff.ink(*ink) {
                mat.0 = stuff.ink(*ink).clone();
            }
        }
    }
    marks.0.clear();
}

/// where the mouse is on the side you can see, millimetres from the middle
pub fn on_board(ptr: &Ptr, slab: &Transform, flipped: bool) -> Option<Vec2> {
    let r = ptr.ray?;
    let inv = slab.to_matrix().inverse();
    let (o, d) = (inv.transform_point3(r.origin), inv.transform_vector3(*r.direction));
    let y = if flipped { -THICK } else { 0.0 };
    let t = (y - o.y) / d.y;
    (t > 0.0).then(|| o + d * t).map(|p| vec2(p.x, p.z))
}

pub fn inside(j: &Job, p: Vec2) -> bool {
    j.board.as_ref().is_some_and(|b| p.abs().cmple(half(b)).all())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// every triangle faces away from the board, or it would be invisible
    #[test]
    fn copper_faces_out() {
        let b = Board::new(60, 60);
        for layer in [TOP, BOTTOM] {
            let path = [(layer, (10, 10)), (layer, (20, 10)), (layer, (30, 20)), (layer, (30, 40))];
            let g = ribbon(&b, &path, 0.5, &[], None);
            let up = if layer == TOP { 1.0 } else { -1.0 };
            for t in g.idx.chunks(3) {
                let p = |i: usize| Vec3::from(g.pos[t[i] as usize]);
                let n = (p(1) - p(0)).cross(p(2) - p(0));
                assert!(n.y * up > -1e-6, "layer {layer} {:?}", n);
            }
        }
        let g = faces(40, 40);
        for t in g.idx.chunks(3) {
            let p = |i: usize| Vec3::from(g.pos[t[i] as usize]);
            let n = (p(1) - p(0)).cross(p(2) - p(0));
            assert!(n.y * Vec3::from(g.nor[t[0] as usize]).y > 0.0);
        }
    }

    #[test]
    fn burnt_spots_leave_a_gap() {
        let b = Board::new(60, 60);
        let path = [(TOP, (10, 10)), (TOP, (30, 10))];
        let whole = ribbon(&b, &path, 0.5, &[], None);
        let gap = pcb::step(TOP, (20, 10), (21, 10));
        let cut = ribbon(&b, &path, 0.5, &[gap], None);
        assert_eq!(cut.pos.len(), whole.pos.len() * 2);
        let (a, z) = (local(&b, (20, 10)).x + 0.26, local(&b, (21, 10)).x - 0.26);
        assert!(cut.pos.iter().all(|p| p[0] <= a || p[0] >= z));
    }
}

/// shows the copper on the far side
#[derive(Resource, Default)]
pub struct Xray(pub bool);

pub fn see(keys: Res<ButtonInput<KeyCode>>, hand: Res<crate::edit::Hand>, mut x: ResMut<Xray>, mode: Res<Mode>, mut flow: ResMut<crate::flow::Flow>, mut sfx: MessageWriter<crate::sound::Sfx>) {
    if keys.just_pressed(KeyCode::KeyV) && *mode == Mode::Play {
        flow.0 = !flow.0;
        sfx.write(crate::sound::Sfx::Detent);
    }
    if keys.just_pressed(KeyCode::KeyX) && !keys.any_pressed([KeyCode::ControlLeft, KeyCode::ControlRight]) && hand.empty() {
        x.0 = !x.0;
        sfx.write(crate::sound::Sfx::Detent);
    }
}

/// far side of the board in blue, on top of the side youre looking at. always there while making traces
pub fn xray(
    on: Res<Xray>,
    tool: Res<crate::tools::Tool>,
    mode: Res<Mode>,
    desk: Res<Desk>,
    slab: Single<Entity, With<Slab>>,
    mut last: Local<(Vec<Entity>, Vec<Trace>, u8)>,
    mut mat: Local<Option<Handle<StandardMaterial>>>,
    mut c: Commands,
    mut kit: Kit,
) {
    let side = desk.side();
    let show = on.0 || *mode == Mode::Edit && matches!(*tool, crate::tools::Tool::Spray | crate::tools::Tool::Fill);
    let far = |t: &&Trace| t.path.windows(2).any(|w| w[0].0 != side && w[1].0 != side);
    let want: Vec<Trace> = desk.job.board.iter().filter(|_| show).flat_map(|b| b.traces.iter().filter(far).cloned()).collect();
    if want == last.1 && side == last.2 {
        return;
    }
    last.0.drain(..).for_each(|e| c.entity(e).try_despawn());
    if let Some(b) = desk.job.board.as_ref().filter(|_| !want.is_empty()) {
        let mut g = Geo::default();
        for t in &want {
            let mut skip = t.burnt.clone();
            skip.extend(t.steps().into_iter().filter(|s| s.0 == side));
            // same place on this side
            g.add(ribbon(b, &t.path, t.width, &skip, Some(side)));
        }
        let m = mat.get_or_insert_with(|| {
            kit.mats.add(StandardMaterial { base_color: Color::srgba(0.13, 0.42, 1.0, 0.78), alpha_mode: AlphaMode::Blend, unlit: true, depth_bias: 25.0, ..default() })
        });
        let m = m.clone();
        // just under the copper thats really here
        last.0.push(c.spawn((kit.solid(g, &m), NotShadowCaster, Transform::from_xyz(0.0, if side == TOP { -0.04 } else { 0.04 }, 0.0), ChildOf(*slab))).id());
        // and a ring everywhere it dives through
        let mut rings = Geo::default();
        for v in want.iter().flat_map(|t| t.path.windows(2)).filter(|w| w[0].0 != w[1].0) {
            let p = local(b, v[0].1);
            rings.add(Geo::lathe(&[(0.5, 0.0), (0.72, 0.0), (0.72, 0.03), (0.5, 0.03), (0.5, 0.0)], 28).at(p.x, 0.0, p.y));
        }
        if !rings.pos.is_empty() {
            let white = kit.mats.add(StandardMaterial { unlit: true, base_color: Color::srgb(0.95, 0.95, 0.95), ..default() });
            last.0.push(c.spawn((kit.solid(rings, &white), NotShadowCaster, Transform::from_xyz(0.0, if side == TOP { 0.13 } else { -THICK - 0.16 }, 0.0), ChildOf(*slab))).id());
        }
    }
    (last.1, last.2) = (want, side);
}

/// bits of a path that arent on this side, cut into dashes and drawn on it anyway
pub fn dashed(b: &Board, path: &[(u8, At)], width: f32, side: u8) -> Geo {
    let mut g = Geo::default();
    let (dash, gap) = (width.max(0.4) * 2.0 + 0.5, width.max(0.4) + 0.35);
    let mut along = 0.0f32;
    for w in path.windows(2) {
        if w[0].0 == side || w[1].0 == side {
            along = 0.0;
            continue;
        }
        let (a, z) = (local(b, w[0].1), local(b, w[1].1));
        let (len, dir) = (a.distance(z), (z - a).normalize_or_zero());
        // starts of the dashes, the first one can be left over from before the corner
        let mut at = -along.rem_euclid(dash + gap);
        while at < len {
            let (s, e) = (at.max(0.0), (at + dash).min(len));
            if e - s > 0.02 {
                strip(&mut g, &[a + dir * s, a + dir * e], width, side, 0.0);
            }
            at += dash + gap;
        }
        along += len;
    }
    g
}
