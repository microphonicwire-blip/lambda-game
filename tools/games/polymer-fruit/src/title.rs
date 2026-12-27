//! the first thing you see: a circuit drifting on a pool of molten solder, like in a wave soldering machine

use crate::board::P;
use crate::edit::Ptr;
use crate::look::{Canvas, solder};
use crate::parts::{Kind, Kit, LedState, OledState, Tint, dress, leg_offsets, oled_picture, turn_quat};
use crate::shapes::Geo;
use crate::sound::Sfx;
use crate::{Fade, Screen, Ui, settings, theme};
use bevy::asset::RenderAssetUsages;
use bevy::light::{EnvironmentMapLight, GeneratedEnvironmentMapLight};
use bevy::math::Affine2;
use bevy::mesh::{Indices, PrimitiveTopology};
use bevy::prelude::*;
use bevy::text::FontSize;

/// far off the edge of the desk
const AT: Vec3 = vec3(6000.0, 0.0, 0.0);
const BOARD: Vec2 = vec2(172.0, 104.0);
const THICK: f32 = 1.6;
/// size of the pool and how finely its cut up
const POOL: Vec2 = vec2(2200.0, 1700.0);
const GRID: UVec2 = uvec2(150, 120);

#[derive(Component)]
pub struct Set;

/// the big one, or one of the plain ones further away
#[derive(Component)]
pub struct Raft {
    at: Vec2,
    turn: f32,
    big: bool,
}

#[derive(Component)]
pub struct Blade;

#[derive(Component)]
pub struct Items;

#[derive(Component)]
pub struct Item(usize);

#[derive(Resource)]
pub struct Pool {
    mesh: Handle<Mesh>,
    mat: Handle<StandardMaterial>,
    t: f32,
    drawn: f32,
    pick: usize,
}

const ITEMS: [&str; 3] = ["start", "settings and keys", "quit"];
const LOGO: Vec2 = vec2(1200.0, 420.0);

fn logo_size(h: f32) -> Vec2 {
    LOGO * (h * 0.235 / LOGO.y)
}

pub fn rect(i: usize, h: f32) -> Rect {
    let row = (h * 0.062).clamp(32.0, 54.0);
    let top = h * 0.12 + logo_size(h).y + h * 0.06;
    Rect::from_corners(vec2(h * 0.09, top + i as f32 * row), vec2(h * 0.09 + 280.0, top + (i as f32 + 1.0) * row))
}

/// height of the solder, slow and heavy
fn swell(p: Vec2, t: f32) -> f32 {
    let w = |dir: Vec2, len: f32, speed: f32, high: f32| (p.dot(dir) * std::f32::consts::TAU / len + t * speed).sin() * high;
    w(vec2(0.8, 0.6), 330.0, 0.62, 4.4) + w(vec2(-0.45, 0.89), 210.0, 0.8, 2.6) + w(vec2(0.97, -0.25), 126.0, 1.15, 1.1) + w(vec2(0.2, 0.98), 74.0, 1.6, 0.5)
}

/// where a board sits and how it leans
fn float(r: &Raft, t: f32) -> Transform {
    let q = Quat::from_rotation_y(r.turn);
    let arm = |x: f32, z: f32| {
        let o = q * vec3(x, 0.0, z);
        let p = r.at + vec2(o.x, o.z);
        vec3(p.x, swell(p, t), p.y)
    };
    let (l, rt, f, b) = (arm(-60.0, 0.0), arm(60.0, 0.0), arm(0.0, -38.0), arm(0.0, 38.0));
    let up = (b - f).cross(rt - l).normalize();
    let y = (l.y + rt.y + f.y + b.y) * 0.25;
    // only the big one flattens the solder under it
    let up_by = if r.big { 0.9 } else { 3.2 };
    Transform::from_xyz(r.at.x, y + THICK + up_by, r.at.y).with_rotation(Quat::from_rotation_arc(Vec3::Y, up) * q)
}

/// green board with traces, pads and silkscreen, its top is at 0
fn pcb(c: &mut Commands, kit: &mut Kit, root: Entity, parts: &[(Kind, Vec2, u8)], full: bool) {
    let mask = kit.board([12, 72, 44]);
    c.spawn((kit.solid(Geo::rbox(vec3(BOARD.x, THICK, BOARD.y), 0.5).at(0.0, -THICK * 0.5, 0.0), &mask), ChildOf(root)));
    let ppm = if full { 11.0 } else { 3.0 };
    let mut art = Canvas::new(BOARD.x, BOARD.y, ppm);
    let mid = BOARD * 0.5;
    let trace = [34, 116, 70];
    let mut feet: Vec<Vec2> = vec![];
    for (kind, at, rot) in parts {
        feet.extend(leg_offsets(*kind, 4, *rot).iter().map(|l| *l + *at));
    }
    // every leg gets a track to some other leg, out on 45 degrees like people draw them
    let mut run = |a: Vec2, b: Vec2, w: f32| {
        let n = (a.distance(b) * 3.0) as i32;
        for i in 0..=n {
            let p = a.lerp(b, i as f32 / n.max(1) as f32) + mid;
            art.rect(p.x - w * 0.5, p.y - w * 0.5, w, w, trace);
        }
    };
    for (i, a) in feet.iter().enumerate() {
        let b = feet[(i * 7 + 11) % feet.len()];
        let d = b - *a;
        let diag = d.abs().min_element().min(14.0) * d.signum();
        let turn = *a + diag;
        let corner = if i % 2 == 0 { vec2(b.x, turn.y) } else { vec2(turn.x, b.y) };
        let w = if i % 5 == 0 { 1.3 } else { 0.6 };
        run(*a, turn, w);
        run(turn, corner, w);
        run(corner, b, w);
    }
    let silk = [226, 232, 226];
    for (a, b) in [(vec2(2.0, 2.0), vec2(BOARD.x - 4.0, 0.35)), (vec2(2.0, BOARD.y - 2.4), vec2(BOARD.x - 4.0, 0.35)), (vec2(2.0, 2.0), vec2(0.35, BOARD.y - 4.0)), (vec2(BOARD.x - 2.4, 2.0), vec2(0.35, BOARD.y - 4.0))] {
        art.rect(a.x, a.y, b.x, b.y, silk);
    }
    if full {
        for (i, (kind, at, rot)) in parts.iter().enumerate() {
            let (m, h) = kind.bounds(4);
            let q = turn_quat(*rot);
            let (m, h) = (q * m, (q * h).abs());
            let p = *at + vec2(m.x, m.z) + mid;
            let name = match kind {
                Kind::Led(_) => "D",
                Kind::Resistor(_) => "R",
                Kind::Electro(_) | Kind::Ceramic(_) => "C",
                Kind::Button => "SW",
                _ => "U",
            };
            art.text(&format!("{name}{}", i + 1), p.x, p.y + h.z + 1.6, 1.3, silk, false);
        }
        art.text("POLYMER FRUIT REV C", 27.0, BOARD.y - 5.4, 1.9, silk, false);
    }
    let art = kit.print(art);
    c.spawn((art, Transform::from_xyz(0.0, 0.02, 0.0), ChildOf(root)));

    let gold = kit.mats.add(StandardMaterial { base_color: Color::linear_rgb(0.95, 0.68, 0.3), metallic: 1.0, perceptual_roughness: 0.3, ..default() });
    let mut pads = Geo::default();
    for f in &feet {
        pads.add(Geo::lathe(&[(1.0, 0.0), (1.0, 0.09), (0.0, 0.09)], 14).at(f.x, 0.0, f.y));
    }
    for (x, z) in [(-1.0, -1.0), (1.0, -1.0), (-1.0, 1.0), (1.0, 1.0)] {
        pads.add(Geo::lathe(&[(3.2, 0.0), (3.2, 0.12), (1.7, 0.12), (1.7, 0.02)], 28).at(x * (mid.x - 6.5), 0.0, z * (mid.y - 6.5)));
    }
    c.spawn((kit.solid(pads, &gold), ChildOf(root)));
    let black = kit.paint([6, 7, 8]);
    let mut holes = Geo::default();
    for (x, z) in [(-1.0, -1.0), (1.0, -1.0), (-1.0, 1.0), (1.0, 1.0)] {
        holes.add(Geo::lathe(&[(1.75, 0.05), (0.0, 0.05)], 20).at(x * (mid.x - 6.5), 0.0, z * (mid.y - 6.5)));
    }
    c.spawn((kit.solid(holes, &black), ChildOf(root)));
}

pub fn setup(mut c: Commands, mut kit: Kit, mut fonts: ResMut<Assets<Font>>) {
    let set = c.spawn((Set, Transform::from_translation(AT), Visibility::Hidden)).id();

    // the pool
    let (bumps, rough) = solder();
    let mat = kit.mats.add(StandardMaterial {
        base_color: Color::linear_rgb(0.9, 0.9, 0.92),
        metallic: 1.0,
        perceptual_roughness: 1.0,
        metallic_roughness_texture: Some(kit.images.add(rough)),
        normal_map_texture: Some(kit.images.add(bumps)),
        ..default()
    });
    let mut m = Mesh::new(PrimitiveTopology::TriangleList, RenderAssetUsages::default());
    let n = ((GRID.x + 1) * (GRID.y + 1)) as usize;
    let uv: Vec<[f32; 2]> = (0..n as u32).map(|i| (spot(i) / 520.0).into()).collect();
    let mut idx = vec![];
    for y in 0..GRID.y {
        for x in 0..GRID.x {
            let a = y * (GRID.x + 1) + x;
            let b = a + GRID.x + 1;
            idx.extend([a, b, b + 1, a, b + 1, a + 1]);
        }
    }
    m.insert_attribute(Mesh::ATTRIBUTE_POSITION, vec![[0.0f32; 3]; n]);
    m.insert_attribute(Mesh::ATTRIBUTE_NORMAL, vec![[0.0f32, 1.0, 0.0]; n]);
    m.insert_attribute(Mesh::ATTRIBUTE_TANGENT, vec![[1.0f32, 0.0, 0.0, -1.0]; n]);
    m.insert_attribute(Mesh::ATTRIBUTE_UV_0, uv);
    m.insert_indices(Indices::U32(idx));
    let mesh = kit.meshes.add(m);
    c.spawn((Mesh3d(mesh.clone()), MeshMaterial3d(mat.clone()), Transform::default(), bevy::camera::visibility::NoFrustumCulling, bevy::light::NotShadowCaster, ChildOf(set)));
    c.insert_resource(Pool { mesh, mat, t: 20.0, drawn: -1.0, pick: 0 });

    // the big board
    let g = |x: f32, z: f32| vec2(x, z) * P;
    let mut parts = vec![
        (Kind::Nano, g(-18.0, 9.5), 0),
        (Kind::Esp32, g(-22.0, -9.0), 0),
        (Kind::Oled, g(-6.0, -15.0), 0),
        (Kind::Motor, g(24.0, 8.0), 0),
        (Kind::Sonar, g(18.0, -13.5), 0),
        (Kind::Display(4), g(5.0, 11.0), 0),
        (Kind::Logic(595), g(6.0, 1.5), 0),
        (Kind::Timer, g(-4.0, 1.5), 0),
        (Kind::Pot(10e3), g(-29.0, 1.0), 0),
        (Kind::Buzzer, g(16.0, -3.0), 0),
        (Kind::Electro(470e-6), g(-9.0, 2.0), 0),
        (Kind::Electro(100e-6), g(-12.0, 2.0), 0),
        (Kind::Electro(10e-6), g(12.0, -3.0), 1),
        (Kind::Fuse(0.5), g(-30.0, -5.0), 1),
        (Kind::Button, g(-29.5, -11.0), 0),
        (Kind::Fet, g(17.0, 3.0), 0),
    ];
    for i in 0..5 {
        parts.push((Kind::Resistor([220.0, 1e3, 4.7e3, 10e3, 330.0][i]), g(-22.0 + i as f32 * 1.6, 1.0), 1));
        let tint = [Tint::Red, Tint::Yellow, Tint::Green, Tint::Blue, Tint::White][i];
        parts.push((Kind::Led(tint), g(1.0 + i as f32 * 2.8, -5.0), 0));
        parts.push((Kind::Ceramic(100e-9), g(2.0 + i as f32 * 2.6, -9.0), 0));
    }
    let big = c.spawn((Raft { at: vec2(52.0, 0.0), turn: -0.42, big: true }, Transform::default(), Visibility::default(), ChildOf(set))).id();
    pcb(&mut c, &mut kit, big, &parts, true);
    for (kind, at, rot) in &parts {
        let e = c.spawn((Transform::from_xyz(at.x, 0.0, at.y).with_rotation(turn_quat(*rot)), Visibility::default(), ChildOf(big))).id();
        dress(&mut c, &mut kit, e, *kind, 4);
        if *kind == Kind::Motor {
            c.entity(e).insert(Blade);
        }
    }
    // the rest of the batch
    for (x, z, turn) in [(200.0, -215.0, 0.35), (-190.0, -250.0, 0.9), (10.0, -390.0, -0.7), (380.0, -380.0, 1.2), (-260.0, 90.0, -0.5)] {
        let e = c.spawn((Raft { at: vec2(x, z), turn, big: false }, Transform::default(), Visibility::default(), ChildOf(set))).id();
        pcb(&mut c, &mut kit, e, &parts, false);
    }

    // logo and what you can do
    let font = fonts.add(Font::from_bytes(theme::FONT.to_vec()));
    let logo = Image::from_buffer(
        include_bytes!("../assets/logo.png"),
        bevy::image::ImageType::Extension("png"),
        default(),
        true,
        bevy::image::ImageSampler::linear(),
        RenderAssetUsages::RENDER_WORLD,
    )
    .expect("logo");
    c.spawn((
        Items,
        Visibility::Hidden,
        Node { position_type: PositionType::Absolute, width: percent(100), height: percent(100), ..default() },
        // the solder is bright, text needs something dark behind it
        BackgroundGradient::from(LinearGradient::to_right(vec![
            ColorStop::percent(Color::BLACK.with_alpha(0.9), 0.0),
            ColorStop::percent(Color::BLACK.with_alpha(0.74), 34.0),
            ColorStop::percent(Color::BLACK.with_alpha(0.0), 66.0),
        ])),
    ))
    .with_children(|c| {
        c.spawn((Item(usize::MAX), ImageNode::new(kit.images.add(logo)), Node { position_type: PositionType::Absolute, ..default() }));
        for (i, name) in ITEMS.into_iter().enumerate() {
            c.spawn((
                Item(i),
                Text::new(name),
                TextFont { font: font.clone().into(), font_size: FontSize::Px(26.0), ..default() },
                TextColor(theme::DIM),
                Node { position_type: PositionType::Absolute, ..default() },
            ));
        }
    });
}

/// where a corner of the grid is, seen from above. finer close to the camera
fn spot(i: u32) -> Vec2 {
    let w = GRID.x + 1;
    let u = vec2((i % w) as f32 / GRID.x as f32, (i / w) as f32 / GRID.y as f32);
    vec2((u.x - 0.5) * POOL.x, u.y * POOL.y - POOL.y * 0.8)
}

pub fn run(
    time: Res<Time>,
    keys: Res<ButtonInput<KeyCode>>,
    ptr: Res<Ptr>,
    window: Single<&Window>,
    mut typing: ResMut<crate::edit::Typing>,
    mut pool: ResMut<Pool>,
    mut panel: ResMut<settings::Panel>,
    mut screen: ResMut<Screen>,
    mut fade: ResMut<Fade>,
    mut ui: ResMut<Ui>,
    mut sfx: MessageWriter<Sfx>,
    mut exit: MessageWriter<AppExit>,
    mut cam: Single<&mut Transform, With<Camera3d>>,
) {
    pool.t += time.delta_secs();
    let t = pool.t;
    let h = window.height();
    let inbox = std::mem::take(&mut typing.inbox);
    let over = (0..ITEMS.len()).find(|i| rect(*i, h).contains(ptr.pos)).filter(|_| !panel.open);
    let mut pick = if ptr.delta != Vec2::ZERO { over.unwrap_or(pool.pick) } else { pool.pick };
    let step = keys.just_pressed(KeyCode::ArrowDown) as usize + (ITEMS.len() - 1) * keys.just_pressed(KeyCode::ArrowUp) as usize;
    pick = (pick + step) % ITEMS.len();
    if pick != pool.pick {
        pool.pick = pick;
        sfx.write(Sfx::Detent);
    }
    let go = if ptr.pressed { over } else { inbox.contains(&'\n').then_some(pick) };
    match go {
        Some(0) => {
            fade.a = 1.0;
            *screen = Screen::Menu;
            sfx.write(Sfx::Mode);
        }
        Some(1) => {
            panel.open = true;
            sfx.write(Sfx::Mode);
        }
        Some(_) => {
            exit.write(AppExit::Success);
        }
        None => {}
    }
    // drifts around a little by itself
    let yaw = -0.16 + (t * 0.05).sin() * 0.1;
    let pitch = 0.56 + (t * 0.037).cos() * 0.04;
    let wide = (1.6 / (window.width() / h.max(1.0))).max(1.0);
    let look = AT + vec3(2.0, 10.0, 6.0);
    let dir = vec3(yaw.sin() * pitch.cos(), pitch.sin(), yaw.cos() * pitch.cos());
    cam.set_if_neq(Transform::from_translation(look + dir * 350.0 * wide).looking_at(look, Vec3::Y));
    ui.set_if_neq(Ui::default());
}

/// waves, boards and lights
pub fn show(
    time: Res<Time>,
    screen: Res<Screen>,
    window: Single<&Window>,
    mut pool: ResMut<Pool>,
    cam: Single<(Entity, &mut GeneratedEnvironmentMapLight, Option<&mut EnvironmentMapLight>), With<Camera3d>>,
    mut seen: Query<&mut Visibility, Or<(With<Set>, With<Items>)>>,
    mut items: Query<(&Item, &mut Node, Option<&mut TextColor>, Option<&mut TextFont>)>,
    mut rafts: Query<(&mut Raft, &mut Transform)>,
    mut others: Query<&mut Transform, Without<Raft>>,
    movers: Query<&crate::models::Gadget, With<Blade>>,
    leds: Query<(&LedState, &ChildOf)>,
    mut lights: Query<&mut PointLight>,
    mut oleds: Query<(&OledState, &ChildOf)>,
    mut kit: Kit,
    mut c: Commands,
) {
    let on = *screen == Screen::Title;
    for mut v in &mut seen {
        v.set_if_neq(if on { Visibility::Inherited } else { Visibility::Hidden });
    }
    if screen.is_changed() {
        let (cam, mut sky, baked) = cam.into_inner();
        // the window goes behind the pool, so the solder has something to mirror
        let turn = Quat::from_rotation_y(if on { -1.45 } else { 0.0 });
        sky.rotation = turn;
        if let Some(mut b) = baked {
            b.rotation = turn;
        }
        let mut cam = c.entity(cam);
        if on {
            // hides where the pool ends
            cam.insert(DistanceFog { color: Color::srgb(0.05, 0.045, 0.04), falloff: FogFalloff::Linear { start: 420.0, end: 1150.0 }, ..default() });
        } else {
            cam.remove::<DistanceFog>();
        }
    }
    if !on {
        return;
    }
    let h = window.height();
    for (i, mut node, col, font) in &mut items {
        if i.0 == usize::MAX {
            let s = logo_size(h);
            let new = Node { left: px(h * 0.075), top: px(h * 0.12), width: px(s.x), height: px(s.y), ..node.clone() };
            node.set_if_neq(new);
            continue;
        }
        let (r, hot) = (rect(i.0, h), pool.pick == i.0);
        let new = Node { left: px(r.min.x + if hot { 10.0 } else { 0.0 }), top: px(r.min.y), ..node.clone() };
        node.set_if_neq(new);
        if let Some(mut t) = col {
            t.set_if_neq(TextColor(if hot { Color::WHITE } else { theme::INK.with_alpha(0.62) }));
        }
        if let Some(mut f) = font {
            let size = FontSize::Px((h * 0.036).clamp(19.0, 32.0));
            if f.font_size != size {
                f.font_size = size;
            }
        }
    }

    let t = pool.t;
    let mut big = None;
    for (mut r, mut at) in &mut rafts {
        r.turn += time.delta_secs() * if r.big { 0.012 } else { 0.02 };
        *at = float(&r, t);
        if r.big {
            big = Some((*at, r.at, r.turn));
        }
    }
    let Some((pose, mid, turn)) = big else { return };
    if pool.drawn != t
        && let Some(mut m) = kit.meshes.get_mut(&pool.mesh)
    {
        pool.drawn = t;
        let n = (GRID.x + 1) * (GRID.y + 1);
        let normal = pose.rotation * Vec3::Y;
        // the board is stiff, so the solder under it goes flat and clings to the edge
        let (s, co) = turn.sin_cos();
        let height = |p: Vec2| {
            let d = p - mid;
            let l = vec2(d.x * co - d.y * s, d.x * s + d.y * co);
            let out = (l.abs() - BOARD * 0.5).max(Vec2::ZERO).length();
            let flat = pose.translation.y - THICK - 0.5 - (d.x * normal.x + d.y * normal.z) / normal.y;
            let k = (out / 55.0).clamp(0.0, 1.0);
            let k = k * k * (3.0 - 2.0 * k);
            flat + (swell(p, t) - flat) * k + 0.9 * (-out / 7.0).exp()
        };
        let mut pos = Vec::with_capacity(n as usize);
        let mut nor = Vec::with_capacity(n as usize);
        for i in 0..n {
            let p = spot(i);
            let y = height(p);
            pos.push([p.x, y, p.y]);
            let e = 5.0;
            nor.push(vec3(y - height(p + vec2(e, 0.0)), e, y - height(p + vec2(0.0, e))).normalize().to_array());
        }
        m.insert_attribute(Mesh::ATTRIBUTE_POSITION, pos);
        m.insert_attribute(Mesh::ATTRIBUTE_NORMAL, nor);
    }
    if let Some(mut m) = kit.mats.get_mut(&pool.mat) {
        m.uv_transform = Affine2::from_translation(vec2(t * 0.006, t * 0.009));
    }

    let ours = |e: Entity| rafts.contains(e);
    for (i, (l, _)) in leds.iter().filter(|l| ours(l.1.0)).enumerate() {
        // back and forth
        let k = (t * 3.0).rem_euclid(8.0);
        let k = if k > 4.0 { 8.0 - k } else { k };
        let b = (1.0 - (k - i as f32).abs()).clamp(0.0, 1.0);
        let col = LinearRgba::rgb(l.color.x, l.color.y, l.color.z);
        if let Some(mut m) = kit.mats.get_mut(&l.lens) {
            m.base_color = (l.tint * (1.0 - b * 0.9)).with_alpha(1.0).into();
            m.emissive = col * (b * 700.0);
        }
        if let Ok(mut p) = lights.get_mut(l.light) {
            p.intensity = b * 7.0e6;
        }
    }
    for (o, _) in oleds.iter_mut().filter(|o| ours(o.1.0)) {
        let step = (t * 12.0) as u32;
        if step == (t * 12.0 - time.delta_secs() * 12.0) as u32 {
            continue;
        }
        let mut rows = [0u128; crate::oled::H];
        for x in 0..128 {
            let u = x as f32 * 0.1 + step as f32 * 0.35;
            let y = 32.0 + (u.sin() * 15.0 + (u * 0.37).sin() * 9.0);
            for k in 0..3 {
                rows[(y as usize + k).min(crate::oled::H - 1)] |= 1 << x;
            }
            if x % 4 == 0 {
                rows[32] |= 1 << x;
            }
        }
        let tex = kit.images.add(oled_picture(&rows));
        if let Some(mut m) = kit.mats.get_mut(&o.mat) {
            m.emissive_texture = Some(tex);
            m.emissive = LinearRgba::rgb(0.62, 0.86, 1.0) * 500.0;
        }
    }
    for g in &movers {
        if let Some(mut at) = g.mover.and_then(|e| others.get_mut(e).ok()) {
            at.rotation = Quat::from_rotation_y(t * 2.4);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn boards_float_level_enough() {
        for i in 0..400 {
            let t = float(&Raft { at: vec2(52.0, 0.0), turn: i as f32 * 0.1, big: true }, i as f32 * 0.7);
            assert!((t.rotation * Vec3::Y).y > 0.97 && t.translation.y.abs() < 12.0, "{t:?}");
        }
    }

    #[test]
    fn menu_items_dont_overlap() {
        for h in [450.0, 720.0, 1440.0] {
            assert!(rect(0, h).max.y <= rect(1, h).min.y + 0.01);
            assert!(rect(2, h).max.y < h);
        }
    }
}
