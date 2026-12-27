//! the desk: camera, light, power supply, part conveyor and garbage bin

use crate::job::Desk;
use crate::slab::{CENTER, MAT, Pose};
use crate::edit::{Grip, Hand, Pick, Placed, Ptr, Target};
use crate::grain::Grain;
use crate::look::{Canvas, plastic, studio, wood};
use crate::parts::{Kind, Kit, P, SPAN, contact, dress, knob, seg_pose};
use crate::shapes::{Geo, fillet};
use crate::sound::Sfx;
use crate::Mode;
use bevy::camera::Hdr;
use bevy::core_pipeline::tonemapping::Tonemapping;
use bevy::light::{CascadeShadowConfigBuilder, DirectionalLightShadowMap, GeneratedEnvironmentMapLight};
use bevy::math::Affine2;
use bevy::post_process::bloom::Bloom;
use bevy::post_process::effect_stack::Vignette;
use bevy::prelude::*;
use std::f32::consts::{PI, TAU};

const FOV: f32 = 0.5;
const HOME_PITCH: f32 = 1.04;
const HOME_DIST: f32 = 432.0;
const HOME_FOCUS: Vec2 = vec2(2.0, -9.0);

#[derive(Clone, Copy, PartialEq)]
pub struct View {
    pub focus: Vec2,
    pub dist: f32,
    pub yaw: f32,
    pub pitch: f32,
}

impl View {
    /// everything visible, `aspect` backs off on narrow windows
    fn home(aspect: f32, mode: Mode) -> Self {
        let zoom = if mode == Mode::Play { 0.82 } else { 1.0 };
        let focus = HOME_FOCUS + if mode == Mode::Play { vec2(-26.0, -8.0) } else { Vec2::ZERO };
        Self { focus, dist: HOME_DIST * (1.72 / aspect).max(1.0) * zoom, yaw: 0.0, pitch: HOME_PITCH }
    }

    pub fn transform(&self) -> Transform {
        let (sp, cp) = self.pitch.sin_cos();
        let (sy, cy) = self.yaw.sin_cos();
        let target = vec3(self.focus.x, 0.0, self.focus.y);
        Transform::from_translation(target + vec3(sy * cp, sp, cy * cp) * self.dist).looking_at(target, Vec3::Y)
    }
}

#[derive(Resource)]
pub struct Eye {
    now: View,
    pub goal: View,
    aspect: f32,
    mode: Mode,
}

impl Default for Eye {
    fn default() -> Self {
        let v = View::home(1.78, Mode::Edit);
        Self { now: v, goal: v, aspect: 1.78, mode: Mode::Edit }
    }
}

impl Eye {
    pub fn reset(&mut self) {
        self.goal = View::home(self.aspect, self.mode);
    }

    /// close enough to work on something this big
    pub fn close_up(&mut self, at: Vec2, half: Vec2) {
        let room = (half + 9.0) / vec2(self.aspect * 0.86, 0.80);
        let dist = (room.max_element() / (FOV * 0.5).tan()).max(80.0);
        self.goal = View { focus: at, dist, yaw: 0.0, pitch: 1.36 };
    }

    /// start right on top of the board and pull back
    pub fn fly_in(&mut self) {
        self.mode = Mode::Edit;
        self.goal = View::home(self.aspect, Mode::Edit);
        self.now = View { focus: CENTER, dist: 45.0, ..self.goal };
    }
}

/// holds the tray and bin
#[derive(Component)]
pub struct Rig;

#[derive(Component)]
pub struct Tray {
    /// 0 out, 1 tucked away
    hide: f32,
}

#[derive(Component)]
pub struct Bin {
    hide: f32,
    pub bump: f32,
}

#[derive(Component)]
pub struct Slot(pub usize);

/// the swappable bits of a slot: the part and its printed label
#[derive(Component)]
pub struct Goods(usize);

/// what the tray hands out, typed values stick
#[derive(Resource)]
pub struct Stock(pub Vec<Kind>);

impl Default for Stock {
    fn default() -> Self {
        Self(Kind::TRAY.to_vec())
    }
}

#[derive(Component)]
pub struct Cleat(usize);

#[derive(Resource, Default)]
pub struct Conveyor {
    pub offset: f32,
    pub speed: f32,
    pub goal: Option<f32>,
}

pub const SLOT_PITCH: f32 = 33.0;
const BELT_LEN: f32 = SLOT_PITCH * Kind::TRAY.len() as f32;
const TRAY_Z: f32 = 8.0;
const BELT_Y: f32 = 6.0;
pub const TRAY_SCALE: f32 = 1.5;

#[derive(Resource)]
pub struct Psu {
    pub volts: f32,
    pub amps: f32,
    /// measured, None shows the set values
    pub live: Option<(f32, f32)>,
    /// seconds left showing the set values after touching a knob
    pub touched: f32,
}

impl Default for Psu {
    fn default() -> Self {
        Self { volts: 5.0, amps: 0.5, live: None, touched: 0.0 }
    }
}

#[derive(Component)]
pub struct PowerSwitch;

pub fn switch(time: Res<Time>, mode: Res<Mode>, mut t: Single<&mut Transform, With<PowerSwitch>>) {
    let goal = if *mode == Mode::Play { -0.17 } else { 0.17 };
    let now = t.rotation.to_euler(EulerRot::YXZ).0;
    if now != goal {
        t.rotation = Quat::from_rotation_y(now.move_towards(goal, time.delta_secs() * 5.0));
    }
}

#[derive(Component)]
pub struct PsuKnob(usize);

#[derive(Component)]
pub struct Segment {
    digit: usize,
    seg: usize,
}

#[derive(Component)]
pub struct Lamp {
    cc: bool,
}

#[derive(Resource)]
pub struct Segments {
    on: [Handle<StandardMaterial>; 2],
    off: Handle<StandardMaterial>,
}

pub const PSU: Transform = Transform {
    translation: vec3(-121.0, 26.0, -52.0),
    rotation: Quat::from_xyzw(-0.258819, 0.0, 0.0, 0.965926),
    scale: Vec3::splat(0.8),
};
pub const PSU_SIZE: Vec3 = vec3(84.0, 62.0, 58.0);

#[derive(Component)]
pub struct Lead {
    pub idx: usize,
    pub goal: Vec3,
    /// which way the metal pin points
    pub aim: Vec3,
    cable: Entity,
    drawn: (Vec3, Vec3),
    aim_now: Vec3,
}

pub fn lead_rest(idx: usize) -> (Vec3, Vec3) {
    (vec3(-108.0, 3.0, 10.0 + idx as f32 * 13.0), vec3(0.97, 0.0, 0.22).normalize())
}

/// where the pin goes in a terminal, and which way its pointing
pub fn port(terminal: &GlobalTransform, side: usize) -> (Vec3, Vec3) {
    let at = terminal.transform_point(vec3(if side == 0 { -P } else { P }, 4.0, 4.4));
    (at, terminal.rotation() * Vec3::NEG_Z)
}

/// leads stay in their terminals wherever the board goes, or lie on the desk
pub fn aim_leads(desk: Res<Desk>, hand: Res<Hand>, parts: Query<(&Placed, &GlobalTransform)>, mut q: Query<&mut Lead>) {
    for mut l in &mut q {
        if matches!(hand.grip, Grip::Lead { idx, .. } if idx == l.idx) {
            continue;
        }
        let at = desk.job.leads[l.idx].and_then(|(id, side)| parts.iter().find(|p| p.0.id == id).map(|p| port(p.1, side)));
        let (goal, aim) = at.unwrap_or_else(|| lead_rest(l.idx));
        if l.goal != goal || l.aim != aim {
            (l.goal, l.aim) = (goal, aim);
        }
    }
}

fn post(idx: usize) -> Vec3 {
    PSU.transform_point(vec3(if idx == 0 { 10.0 } else { -10.0 }, -22.5, PSU_SIZE.z * 0.5 + 7.0))
}

pub fn setup(mut c: Commands, mut kit: Kit) {
    // for weak gpus
    let fast = std::env::args().any(|a| a == "--fast");
    c.insert_resource(DirectionalLightShadowMap { size: 4096 });
    let sky = kit.images.add(studio());
    c.spawn((
        Camera3d::default(),
        Hdr,
        if fast { Msaa::Off } else { Msaa::Sample4 },
        Projection::Perspective(PerspectiveProjection { fov: FOV, near: 5.0, far: 3000.0, ..default() }),
        Tonemapping::TonyMcMapface,
        // for led lenses and glass
        bevy::pbr::ScreenSpaceTransmission::default(),
        bevy::render::view::ColorGrading {
            global: bevy::render::view::ColorGradingGlobal { exposure: 0.12, post_saturation: 1.12, ..default() },
            ..default()
        },
        Bloom { intensity: 0.09, ..Bloom::NATURAL },
        Vignette { intensity: 0.34, radius: 0.95, smoothness: 3.0, ..default() },
        GeneratedEnvironmentMapLight { environment_map: sky, intensity: 350.0, ..default() },
        Transform::default(),
    ));
    c.spawn((
        DirectionalLight {
            illuminance: 7600.0,
            color: Color::srgb(1.0, 0.965, 0.91),
            shadow_maps_enabled: !fast,
            shadow_depth_bias: 0.03,
            shadow_normal_bias: 1.0,
            ..default()
        },
        CascadeShadowConfigBuilder {
            num_cascades: 2,
            minimum_distance: 20.0,
            first_cascade_far_bound: 330.0,
            maximum_distance: 620.0,
            overlap_proportion: 0.15,
        }
        .build(),
        Transform::from_xyz(-0.36, 1.0, -0.3).looking_at(Vec3::ZERO, Vec3::Y),
    ));

    desk(&mut c, &mut kit);
    power_supply(&mut c, &mut kit);
    let rig = c.spawn((Rig, Transform::default(), Visibility::default())).id();
    tray(&mut c, &mut kit, rig);
    bin(&mut c, &mut kit, rig);
}

fn desk(c: &mut Commands, kit: &mut Kit) {
    let [col, rough, bumps] = wood();
    let mat = kit.mats.add(StandardMaterial {
        base_color_texture: Some(kit.images.add(col)),
        metallic_roughness_texture: Some(kit.images.add(rough)),
        normal_map_texture: Some(kit.images.add(bumps)),
        perceptual_roughness: 1.0,
        reflectance: 0.4,
        // plane is 2400mm, texture is 320mm
        uv_transform: Affine2::from_scale(Vec2::splat(7.5)),
        ..default()
    });
    c.spawn((Mesh3d(kit.meshes.add(Plane3d::default().mesh().size(2400.0, 2400.0).build().with_generated_tangents().unwrap())), MeshMaterial3d(mat)));

    // silicone work mat with a printed grid
    let (w, d) = (190.0, 108.0);
    c.spawn((kit.shade(vec2(w, d) * 0.5, 1.0, 5.0, 0.45), Transform::from_xyz(CENTER.x, 0.03, CENTER.y)));
    let mat = kit.rough(Grain::Rubber, 34.0, StandardMaterial { reflectance: 0.28, ..plastic([30, 47, 56], 0.76) });
    c.spawn((
        kit.solid(Geo::rbox(vec3(w, MAT, d), 0.55), &mat),
        Transform::from_xyz(CENTER.x, MAT * 0.5, CENTER.y),
    ));
    let mut grid = Canvas::new(w, d, 8.0);
    let ink = [96, 120, 132];
    for i in 0..=18 {
        grid.rect(5.0 + i as f32 * 10.0, 9.0, 0.14, 90.0, ink);
    }
    for i in 0..=9 {
        grid.rect(5.0, 9.0 + i as f32 * 10.0, w - 10.0, 0.14, ink);
    }
    c.spawn((
        kit.print(grid),
        Transform::from_xyz(CENTER.x, MAT + 0.02, CENTER.y),
    ));
}

fn power_supply(c: &mut Commands, kit: &mut Kit) {
    let (case, panel, glass, steel) =
        (kit.look.case.clone(), kit.look.panel.clone(), kit.look.glass.clone(), kit.look.steel.clone());
    let root = c.spawn((PSU, Visibility::default())).id();
    // it leans back, so the front edge is close to the desk and the rest isnt
    c.spawn((kit.shade(vec2(36.0, 27.0), 4.0, 26.0, 0.6), Transform::from_xyz(PSU.translation.x, 0.04, PSU.translation.z + 2.0)));
    let front = PSU_SIZE.z * 0.5;
    let put = |c: &mut Commands, b: (Mesh3d, MeshMaterial3d<StandardMaterial>), t: Transform| {
        c.spawn((b, t, ChildOf(root))).id()
    };
    let solid = |kit: &mut Kit, g: Geo, m: &Handle<StandardMaterial>| {
        (Mesh3d(kit.meshes.add(g.skin())), MeshMaterial3d(m.clone()))
    };
    let b = solid(kit, Geo::rbox(PSU_SIZE, 3.0), &case);
    put(c, b, default());
    let b = solid(kit, Geo::rbox(vec3(PSU_SIZE.x - 5.0, PSU_SIZE.y - 5.0, 2.0), 0.9), &panel);
    put(c, b, Transform::from_xyz(0.0, 0.0, front + 0.3));
    // vents on top
    let mut vents = Geo::default();
    for i in 0..13 {
        vents.add(Geo::rbox(vec3(2.0, 0.3, 34.0), 0.14).at((i - 6) as f32 * 5.0, PSU_SIZE.y * 0.5, -4.0));
    }
    let black = kit.look.black.clone();
    let b = solid(kit, vents, &black);
    put(c, b, default());

    let face = front + 1.3;
    let b = solid(kit, Geo::rbox(vec3(72.0, 19.0, 1.4), 0.6), &glass);
    put(c, b, Transform::from_xyz(0.0, 15.5, face));

    let lit = |rgb: [f32; 3]| StandardMaterial {
        base_color: Color::BLACK,
        emissive: LinearRgba::rgb(rgb[0], rgb[1], rgb[2]) * 750.0,
        ..default()
    };
    let segs = Segments {
        on: [kit.mats.add(lit([1.0, 0.07, 0.03])), kit.mats.add(lit([0.06, 0.85, 0.22]))],
        off: kit.mats.add(StandardMaterial { reflectance: 0.2, ..plastic([20, 19, 20], 0.4) }),
    };
    let (dw, dh) = (4.6, 10.0);
    let bar = |len: f32| Geo::rbox(vec3(len, 1.15, 0.12), 0.05);
    let (flat, tall) = (kit.meshes.add(bar(dw - 0.5).mesh()), kit.meshes.add(bar(dh * 0.5 - 0.5).mesh()));
    let dot = kit.meshes.add(Geo::rbox(vec3(1.2, 1.2, 0.12), 0.05).mesh());
    let z = face + 0.72;
    for digit in 0..8 {
        let side = digit / 4;
        let k = digit % 4;
        let x = side as f32 * 36.0 - 31.0 + k as f32 * 6.9 + if k > 1 { 1.4 } else { 0.0 };
        for seg in 0..7 {
            let (p, upright) = seg_pose(seg, dw, dh);
            let mut t = Transform::from_xyz(x + p.x, 15.5 + p.y, z);
            if upright {
                t.rotation = Quat::from_rotation_z(PI * 0.5 - 0.08);
            }
            let m = if upright { &tall } else { &flat };
            c.spawn((
                Mesh3d(m.clone()),
                MeshMaterial3d(segs.off.clone()),
                t,
                Segment { digit, seg },
                bevy::light::NotShadowCaster,
                ChildOf(root),
            ));
        }
        if k == 1 {
            put(c, (Mesh3d(dot.clone()), MeshMaterial3d(segs.on[side].clone())), Transform::from_xyz(x + 4.0, 10.4, z));
        }
    }
    for (cc, x) in [(false, 10.0), (true, 22.0)] {
        let g = Geo::lathe(&crate::parts::sphere(1.1), 16);
        let b = solid(kit, g, &segs.off);
        let e = put(c, b, Transform::from_xyz(x - 16.0, 1.6, face));
        c.entity(e).insert(Lamp { cc });
    }

    let mut text = Canvas::new(PSU_SIZE.x, PSU_SIZE.y, 14.0);
    let (tx, ty) = (PSU_SIZE.x * 0.5, PSU_SIZE.y * 0.5);
    let ink = [205, 208, 212];
    for (s, x, y, size) in [
        ("VOLTAGE", -26.0, 2.2, 1.9),
        ("CURRENT", 26.0, 2.2, 1.9),
        ("CV", -6.0, -1.6, 1.4),
        ("CC", 6.0, -1.6, 1.4),
        ("0-60V  0-10A", 0.0, 27.0, 1.4),
        ("−", -10.0, -15.0, 2.6),
        ("+", 10.0, -15.0, 2.6),
    ] {
        text.text(s, tx + x, ty - y, size, ink, false);
    }
    for (s, x) in [("V", -1.4), ("A", 34.0)] {
        text.text(s, tx + x, ty - 12.0, 3.4, ink, false);
    }
    let t = kit.print(text);
    c.spawn((
        t,
        Transform::from_xyz(0.0, 0.0, face + 0.76).with_rotation(Quat::from_rotation_x(PI * 0.5)),
        ChildOf(root),
    ));

    for (i, x) in [-26.0, 26.0].into_iter().enumerate() {
        let k = knob(c, kit, 9.0, 9.5, 30);
        c.entity(k).insert((
            PsuKnob(i),
            Target::Knob(i),
            Pick { c: vec3(0.0, 5.0, 0.0), h: vec3(9.5, 5.5, 9.5) },
            Transform::from_xyz(x, -12.0, face).with_rotation(Quat::from_rotation_x(PI * 0.5)),
            ChildOf(root),
        ));
        let b = solid(kit, Geo::lathe(&[(10.6, 0.0), (10.6, 0.5), (9.9, 0.8), (8.0, 0.8)], 40), &steel);
        put(c, b, Transform::from_xyz(x, -12.0, face - 0.3).with_rotation(Quat::from_rotation_x(PI * 0.5)));
    }

    // power switch, same as tab
    let b = solid(kit, Geo::rbox(vec3(13.4, 9.4, 1.2), 0.4), &black);
    put(c, b, Transform::from_xyz(0.0, -8.6, face - 0.2));
    let mut lever = Geo::rbox(vec3(11.6, 7.6, 3.4), 0.7);
    lever.add(Geo::rbox(vec3(0.5, 2.6, 0.1), 0.03).at(-3.2, 0.0, 1.72));
    let red = kit.paint([150, 16, 16]);
    let b = solid(kit, lever, &red);
    let e = put(c, b, Transform::from_xyz(0.0, -8.6, face));
    c.entity(e).insert((PowerSwitch, Target::Switch, Pick { c: Vec3::Z, h: vec3(6.7, 4.7, 2.5) }));
    let mut marks = Canvas::new(11.0, 7.0, 40.0);
    marks.text("I", 2.6, 3.5, 2.4, [235, 235, 235], false);
    marks.text("O", 8.4, 3.5, 2.4, [235, 235, 235], false);
    let marks = kit.print(marks);
    c.spawn((marks, Transform::from_xyz(0.0, 0.0, 1.74).with_rotation(Quat::from_rotation_x(PI * 0.5)), ChildOf(e)));
    // screws in the corners, no two turned the same
    let (mut heads, mut slots) = (Geo::default(), Geo::default());
    for (i, (x, y)) in [(-1.0, -1.0), (1.0, -1.0), (-1.0, 1.0), (1.0, 1.0)].into_iter().enumerate() {
        let t = Transform::from_xyz(x * 36.4, y * 25.4, front + 1.2).with_rotation(Quat::from_rotation_x(PI * 0.5) * Quat::from_rotation_y(0.4 + i as f32 * 1.1));
        heads.add(Geo::lathe(&[(1.7, 0.0), (1.6, 0.5), (1.0, 0.85), (0.0, 0.95)], 24).xf(t));
        for turn in [0.0, PI * 0.5] {
            slots.add(Geo::rbox(vec3(1.9, 0.1, 0.4), 0.04).at(0.0, 0.94, 0.0).xf(Transform::from_rotation(Quat::from_rotation_y(turn))).xf(t));
        }
    }
    let b = solid(kit, heads, &steel);
    put(c, b, default());
    let b = solid(kit, slots, &black);
    put(c, b, default());

    for idx in 0..2 {
        let paint = kit.paint(if idx == 0 { [160, 12, 14] } else { [24, 24, 26] });
        let x = if idx == 0 { 10.0 } else { -10.0 };
        let out = Quat::from_rotation_x(PI * 0.5);
        let g = Geo::lathe(&[(4.4, 0.0), (4.4, 2.0), (3.4, 2.6), (3.4, 6.4), (3.0, 7.0), (0.0, 7.0)], 28);
        let b = solid(kit, g, &paint);
        put(c, b, Transform::from_xyz(x, -22.5, face - 0.4).with_rotation(out));

        // probe end: moulded grip and a steel pin, pin points down
        let (at, aim) = lead_rest(idx);
        let end = c
            .spawn((
                Transform::from_translation(at),
                Visibility::default(),
                Target::Lead(idx),
                Pick { c: vec3(0.0, 8.0, 0.0), h: vec3(2.6, 9.0, 2.6) },
            ))
            .id();
        let grip = [(0.0, 0.0), (1.05, 0.0), (1.2, 0.3), (1.25, 5.0), (1.9, 6.4), (1.9, 13.0), (1.5, 15.0), (1.35, 17.5), (0.0, 17.5)];
        c.spawn((kit.solid(Geo::lathe(&grip, 24), &paint), ChildOf(end)));
        let mut ribs = Geo::default();
        for i in 0..5 {
            ribs.add(Geo::lathe(&[(1.88, -0.3), (2.12, -0.12), (2.12, 0.12), (1.88, 0.3)], 24).at(0.0, 7.6 + i as f32 * 1.15, 0.0));
        }
        c.spawn((kit.solid(ribs, &paint), ChildOf(end)));
        let tin = kit.look.tin.clone();
        c.spawn((kit.solid(Geo::lathe(&[(0.0, -5.0), (0.25, -4.7), (0.36, -4.3), (0.36, 0.2)], 14), &tin), ChildOf(end)));
        let cable = c.spawn(kit.solid(Geo::default(), &paint)).id();
        c.entity(end).insert(Lead {
            idx,
            goal: at,
            aim,
            cable,
            drawn: (Vec3::ZERO, Vec3::ZERO),
            aim_now: aim,
        });
    }
    c.insert_resource(segs);
}

fn tray(c: &mut Commands, kit: &mut Kit, rig: Entity) {
    let root = c
        .spawn((
            Tray { hide: 0.0 },
            Target::Belt,
            Pick { c: vec3(0.0, 4.0, 0.0), h: vec3(30.0, 4.0, 400.0) },
            Transform::default(),
            Visibility::default(),
            ChildOf(rig),
        ))
        .id();
    let (alu, rubber, foam, black) =
        (kit.look.alu.clone(), kit.look.rubber.clone(), kit.look.foam.clone(), kit.look.black.clone());
    c.spawn((kit.solid(Geo::rbox(vec3(50.0, 1.0, 900.0), 0.3).at(0.0, BELT_Y - 0.5, 0.0), &rubber), ChildOf(root)));
    let mut rails = Geo::default();
    for s in [-1.0, 1.0] {
        rails.add(Geo::rbox(vec3(4.0, 10.5, 900.0), 0.9).at(27.0 * s, 5.25, 0.0));
    }
    c.spawn((kit.solid(rails, &alu), ChildOf(root)));
    c.spawn((kit.shade(vec2(29.0, 450.0), 1.0, 12.0, 0.55), Transform::from_xyz(0.0, 0.05, 0.0), ChildOf(root)));
    let mut bolts = Geo::default();
    for i in -6..=6 {
        for s in [-1.0, 1.0] {
            bolts.add(Geo::lathe(&[(1.3, 0.0), (1.3, 0.35), (1.0, 0.7), (0.0, 0.8)], 18).at(27.0 * s, 10.5, i as f32 * 48.0));
        }
    }
    c.spawn((kit.solid(bolts, &black), ChildOf(root)));

    let cleat = kit.meshes.add(Geo::rbox(vec3(49.0, 1.6, 2.2), 0.7).skin());
    for i in 0..Kind::TRAY.len() {
        c.spawn((Cleat(i), Mesh3d(cleat.clone()), MeshMaterial3d(rubber.clone()), Transform::default(), ChildOf(root)));
        let slot = c
            .spawn((
                Slot(i),
                Target::Slot(i),
                Pick { c: vec3(0.0, 9.0, 1.0), h: vec3(22.0, 9.0, 14.0) },
                Transform::default(),
                Visibility::default(),
                ChildOf(root),
            ))
            .id();
        c.spawn((kit.solid(Geo::rbox(vec3(38.0, 5.0, 15.0), 1.0).at(0.0, 2.5, -5.0), &foam), ChildOf(slot)));
    }
}

fn bin(c: &mut Commands, kit: &mut Kit, rig: Entity) {
    let root = c
        .spawn((
            Bin { hide: 0.0, bump: 0.0 },
            Target::Bin,
            Pick { c: vec3(0.0, 20.0, 0.0), h: vec3(26.0, 20.0, 26.0) },
            Transform::default(),
            Visibility::default(),
            ChildOf(rig),
        ))
        .id();
    let mat = kit.look.bin.clone();
    let shell = [
        (0.0, 0.0), (17.5, 0.0), (18.5, 1.0), (22.6, 35.0), (24.6, 35.6), (25.0, 36.6), (24.6, 37.6),
        (22.6, 38.0), (21.6, 37.0), (17.2, 2.0), (0.0, 2.0),
    ];
    let mut g = Geo::lathe(&shell, 56);
    for y in [9.0, 14.0, 19.0] {
        let r = 18.5 + (y - 1.0) / 34.0 * 4.1;
        g.add(Geo::lathe(&[(r, y - 0.9), (r + 0.55, y - 0.4), (r + 0.55, y + 0.4), (r + 0.2, y + 0.9)], 56));
    }
    c.spawn((kit.solid(g, &mat), ChildOf(root)));
    c.spawn((kit.shade(Vec2::splat(17.5), 17.5, 14.0, 0.6), Transform::from_xyz(0.0, 0.06, 0.0), ChildOf(root)));
    // darker towards the bottom
    c.spawn((kit.shade(Vec2::splat(12.0), 12.0, 6.0, 0.5), Transform::from_xyz(0.0, 2.05, 0.0), ChildOf(root)));
}

/// put the right part and label in every slot whose stock changed
pub fn restock(
    stock: Res<Stock>,
    mut shown: Local<Vec<Option<Kind>>>,
    slots: Query<(Entity, &Slot)>,
    goods: Query<(Entity, &Goods)>,
    mut c: Commands,
    mut kit: Kit,
) {
    shown.resize(stock.0.len(), None);
    for (slot, &Slot(i)) in &slots {
        let kind = stock.0[i];
        if shown[i] == Some(kind) {
            continue;
        }
        shown[i] = Some(kind);
        for (e, _) in goods.iter().filter(|g| g.1.0 == i) {
            c.entity(e).despawn();
        }
        // long displays have to shrink to fit the foam
        let (mid, half) = kind.bounds(SPAN);
        let scale = TRAY_SCALE.min(19.0 / half.x).min(13.0 / half.z).min(16.0 / half.y);
        let part = c
            .spawn((
                Goods(i),
                Transform::from_xyz(-mid.x * scale, 5.0, -5.0 - mid.z * scale).with_scale(Vec3::splat(scale)),
                Visibility::default(),
                ChildOf(slot),
            ))
            .id();
        dress(&mut c, &mut kit, part, kind, SPAN);
        contact(&mut c, &mut kit, part, kind, SPAN, 0.02);
        let mut label = Canvas::new(46.0, 6.0, 14.0);
        label.text(&kind.name(), 23.0, 3.0, 2.6, [226, 228, 230], false);
        c.spawn((Goods(i), kit.print(label), Transform::from_xyz(0.0, 0.08, 7.0), ChildOf(slot)));
    }
}

pub fn camera(
    time: Res<Time>,
    ptr: Res<Ptr>,
    mode: Res<Mode>,
    keys: Res<ButtonInput<KeyCode>>,
    mut eye: ResMut<Eye>,
    window: Single<&Window>,
    cam: Single<&mut Transform, With<Camera3d>>,
) {
    let aspect = window.width() / window.height().max(1.0);
    if aspect != eye.aspect || *mode != eye.mode {
        // only move the view if it hasnt been touched
        if *mode != eye.mode || eye.goal == View::home(eye.aspect, eye.mode) {
            eye.goal = View::home(aspect, *mode);
        }
        (eye.aspect, eye.mode) = (aspect, *mode);
    }
    if keys.just_pressed(KeyCode::Home) || keys.just_pressed(KeyCode::KeyH) {
        eye.goal = View::home(aspect, *mode);
    }
    let g = &mut eye.goal;
    if ptr.zoom != 0.0 {
        let before = g.dist;
        g.dist = (g.dist * (-ptr.zoom * 0.13).exp()).clamp(45.0, HOME_DIST * (1.72 / aspect).max(1.0) * 1.1);
        // keep whatever is under the cursor where it is
        if let Some(p) = ptr.on_plane(0.0) {
            let f = g.focus;
            g.focus += (p - f) * (1.0 - g.dist / before);
        }
    }
    let pan = ptr.pan * g.dist * 2.0 * (FOV * 0.5).tan() / window.height();
    let (s, co) = g.yaw.sin_cos();
    g.focus -= vec2(pan.x * co + pan.y * s, pan.y * co - pan.x * s);
    g.focus = g.focus.clamp(vec2(-130.0, -130.0), vec2(120.0, 85.0));

    let k = 1.0 - (-time.delta_secs() * 11.0).exp();
    let goal = eye.goal;
    let n = &mut eye.now;
    n.focus = n.focus.lerp(goal.focus, k);
    n.dist = n.dist.lerp(goal.dist, k);
    n.yaw = n.yaw.lerp(goal.yaw, k);
    n.pitch = n.pitch.lerp(goal.pitch, k);
    cam.into_inner().set_if_neq(n.transform());
}

/// tray and bin sit on the desk, they only move to get out of the way in play mode
pub fn rig(
    time: Res<Time>,
    eye: Res<Eye>,
    mode: Res<Mode>,
    tray: Single<(&mut Tray, &mut Transform, &mut Visibility), Without<Bin>>,
    bin: Single<(&mut Bin, &mut Transform), Without<Tray>>,
) {
    let home = View::home(eye.aspect, Mode::Edit);
    let dt = time.delta_secs();
    let hidden = (*mode == Mode::Play) as u8 as f32;
    let ease = |t: f32| t * t * (3.0 - 2.0 * t);
    let half_w = home.dist * (FOV * 0.5).tan() * eye.aspect;
    let (mut tray, mut tt, mut vis) = tray.into_inner();
    tray.hide = tray.hide.move_towards(hidden, dt * 2.4);
    tt.set_if_neq(Transform::from_xyz(HOME_FOCUS.x + half_w - 41.0 + ease(tray.hide) * 110.0, 0.0, TRAY_Z));
    vis.set_if_neq(if tray.hide >= 1.0 { Visibility::Hidden } else { Visibility::Inherited });
    let (mut bin, mut bt) = bin.into_inner();
    bin.hide = bin.hide.move_towards(hidden, dt * 2.4);
    bin.bump = (bin.bump - dt * 5.0).max(0.0);
    let h = ease(bin.hide);
    let squash = (bin.bump * PI).sin() * 0.06;
    bt.set_if_neq(
        Transform::from_xyz(HOME_FOCUS.x - half_w + 39.0, -h * 60.0, 58.0 + h * 70.0)
            .with_scale(vec3(1.0 + squash, 1.0 - squash, 1.0 + squash) * 0.74),
    );
}

/// slide the belt, it loops forever
pub fn conveyor(
    time: Res<Time>,
    ptr: Res<Ptr>,
    mut belt: ResMut<Conveyor>,
    mut slots: Query<(&Slot, &mut Transform), Without<Cleat>>,
    mut cleats: Query<(&Cleat, &mut Transform), Without<Slot>>,
    mut sfx: MessageWriter<Sfx>,
) {
    let dt = time.delta_secs();
    let before = (belt.offset / SLOT_PITCH).floor();
    if let Some(drag) = ptr.belt_drag {
        belt.offset += drag;
        belt.speed = belt.speed.lerp(drag / dt.max(1e-3), 0.4);
        belt.goal = None;
    } else if ptr.tray_scroll != 0.0 {
        let from = belt.goal.unwrap_or(belt.offset);
        belt.goal = Some(from + ptr.tray_scroll * SLOT_PITCH);
        belt.speed = 0.0;
    } else if let Some(g) = belt.goal {
        belt.offset = belt.offset.lerp(g, 1.0 - (-dt * 16.0).exp());
        if (belt.offset - g).abs() < 0.01 {
            belt.offset = g;
            belt.goal = None;
        }
    } else if belt.speed != 0.0 {
        belt.offset += belt.speed * dt;
        belt.speed *= (-dt * 4.0).exp();
        if belt.speed.abs() < 2.0 {
            belt.speed = 0.0;
        }
    }
    if (belt.offset / SLOT_PITCH).floor() != before {
        sfx.write(Sfx::Tray);
    }
    let z = |i: usize, extra: f32| {
        let start = -2.0 * SLOT_PITCH;
        (start + i as f32 * SLOT_PITCH + belt.offset + extra + BELT_LEN * 0.5).rem_euclid(BELT_LEN) - BELT_LEN * 0.5
    };
    for (s, mut t) in &mut slots {
        t.set_if_neq(Transform::from_xyz(0.0, BELT_Y, z(s.0, 0.0)));
    }
    for (s, mut t) in &mut cleats {
        t.set_if_neq(Transform::from_xyz(0.0, BELT_Y + 0.3, z(s.0, 15.8)));
    }
}

/// which way to scroll so slot `i` ends up in the middle of the view
pub fn center_slot(belt: &mut Conveyor, i: usize) {
    belt.offset = (2.0 - i as f32) * SLOT_PITCH;
    belt.speed = 0.0;
    belt.goal = None;
}

pub fn psu_display(
    time: Res<Time>,
    mut psu: ResMut<Psu>,
    looks: Res<Segments>,
    mut segs: Query<(&Segment, &mut MeshMaterial3d<StandardMaterial>)>,
    mut lamps: Query<(&Lamp, &mut MeshMaterial3d<StandardMaterial>), Without<Segment>>,
    mut knobs: Query<(&PsuKnob, &mut Transform)>,
) {
    if psu.touched > 0.0 {
        psu.touched -= time.delta_secs();
    }
    let (v, a) = match psu.live {
        Some(l) if psu.touched <= 0.0 => l,
        _ => (psu.volts, psu.amps),
    };
    let digits = |v: f32| {
        let n = (v.max(0.0) * 100.0).round() as usize;
        [n / 1000 % 10, n / 100 % 10, n / 10 % 10, n % 10]
    };
    let shown = [digits(v), digits(a)].concat();
    const SEG: [u8; 10] = [0x3f, 0x06, 0x5b, 0x4f, 0x66, 0x6d, 0x7d, 0x07, 0x7f, 0x6f];
    for (s, mut m) in &mut segs {
        // blank the leading zero
        let blank = s.digit % 4 == 0 && shown[s.digit] == 0;
        let on = !blank && SEG[shown[s.digit]] >> s.seg & 1 == 1;
        let want = if on { &looks.on[s.digit / 4] } else { &looks.off };
        if m.0 != *want {
            m.0 = want.clone();
        }
    }
    let limited = psu.live.is_some_and(|(v, _)| v < psu.volts - 0.02);
    for (l, mut m) in &mut lamps {
        let on = psu.live.is_some() && l.cc == limited;
        let want = if on { &looks.on[!l.cc as usize] } else { &looks.off };
        if m.0 != *want {
            m.0 = want.clone();
        }
    }
    for (k, mut t) in &mut knobs {
        // multi turn like the real ones
        let turn = if k.0 == 0 { psu.volts / 6.0 } else { psu.amps / 1.0 };
        t.set_if_neq(t.with_rotation(Quat::from_rotation_x(PI * 0.5) * Quat::from_rotation_y(-turn * TAU)));
    }
}

/// path of a floppy cable that leaves `start` towards `out` and ends in a plug at `pos`
pub fn hang(start: Vec3, out: Vec3, pos: Vec3, aim: Vec3, plug: f32, r: f32, floor: impl Fn(Vec2) -> f32) -> Vec<Vec3> {
    let tail = pos - aim * plug;
    let reach = (start.distance(tail) * 0.45).clamp(18.0, 60.0);
    let (p1, p2) = (start + out * reach, tail - aim * reach * 0.8);
    const N: usize = 48;
    let mut path: Vec<Vec3> = (0..=N)
        .map(|i| {
            let u = i as f32 / N as f32;
            let v = 1.0 - u;
            let mut p = start * v * v * v + p1 * 3.0 * v * v * u + p2 * 3.0 * v * u * u + tail * u * u * u;
            // let it hang
            p.y -= (u * PI).sin() * 26.0;
            p
        })
        .collect();
    for _ in 0..6 {
        for p in &mut path[1..N] {
            p.y = p.y.max(floor(vec2(p.x, p.z)) + r);
        }
        let old = path.clone();
        for i in 1..N {
            path[i] = (old[i - 1] + old[i] * 2.0 + old[i + 1]) * 0.25;
        }
    }
    path.push(tail + aim * 0.5);
    path
}

/// floppy silicone leads from the supply
pub fn leads(time: Res<Time>, desk: Res<Desk>, pose: Res<Pose>, mut c: Commands, mut meshes: ResMut<Assets<Mesh>>, mut q: Query<(&mut Lead, &mut Transform)>) {
    // keep up with the board when it moves
    let k = 1.0 - (-time.delta_secs() * 24.0).exp();
    for (mut l, mut t) in &mut q {
        let pos = if t.translation.distance(l.goal) < 0.02 { l.goal } else { t.translation.lerp(l.goal, k) };
        let aim = l.aim_now.lerp(l.aim, k).normalize();
        let aim = if aim.distance(l.aim) < 0.002 { l.aim } else { aim };
        if l.drawn == (pos, aim) {
            continue;
        }
        l.drawn = (pos, aim);
        l.aim_now = aim;
        t.translation = pos;
        t.rotation = Quat::from_rotation_arc(Vec3::NEG_Y, aim);

        const R: f32 = 1.45;
        let half = desk.job.board.as_ref().map_or(Vec2::splat(-1.0), crate::job::half);
        let top = pose.surface();
        let floor = |p: Vec2| if (p - CENTER).abs().cmplt(half + 1.0).all() { top } else { MAT };
        let path = hang(post(l.idx), PSU.rotation * Vec3::Z, pos, aim, 17.0, R, floor);
        c.entity(l.cable).insert(Mesh3d(meshes.add(Geo::tube(&fillet(&path, 1.0), R, 12).skin())));
    }
}

