//! looks of the newer parts, same rules as `parts::dress`

use crate::gadgets::Link;
use crate::look::{Canvas, plastic};
use crate::parts::{Fuse, Kind, Kit, P, RgbState, leg_offsets, sphere};
use crate::shapes::{Geo, fillet, round_rect};
use bevy::prelude::*;
use std::f32::consts::FRAC_PI_2;

/// anything from gadgets.rs
#[derive(Component, Default)]
pub struct Gadget {
    pub link: Link,
    pub dead: bool,
}

/// green and red led of an overvoltage protector
#[derive(Component)]
pub struct GuardLamps {
    pub mats: [Handle<StandardMaterial>; 2],
    pub shown: [bool; 2],
}

/// flat print standing up, facing +Z
fn upright() -> Quat {
    Quat::from_rotation_x(FRAC_PI_2)
}

pub fn dress(c: &mut Commands, kit: &mut Kit, root: Entity, kind: Kind, span: f32) {
    let (tin, black, steel) =
        (kit.look.tin.clone(), kit.look.black.clone(), kit.look.steel.clone());
    let epoxy = kit.look.epoxy.clone();
    let legs = leg_offsets(kind, span, 0);
    let put = |c: &mut Commands, kit: &mut Kit, g: Geo, m: &Handle<StandardMaterial>| {
        c.spawn((kit.solid(g, m), Transform::default(), ChildOf(root))).id()
    };
    match kind {
        Kind::Npn | Kind::Pnp | Kind::Fet => {
            let mut wires = Geo::default();
            for l in &legs {
                let path = [vec3(l.x, -1.5, 0.0), vec3(l.x, 1.6, 0.0), vec3(l.x * 0.5, 3.6, 0.0), vec3(l.x * 0.5, 5.0, 0.0)];
                wires.add(Geo::tube(&fillet(&path, 0.6), 0.24, 8));
            }
            put(c, kit, wires, &tin);
            let mut body = Geo::lathe(&[(0.0, 0.0), (2.2, 0.0), (2.35, 0.15), (2.35, 4.5), (2.2, 4.65), (0.0, 4.65)], 40);
            // flat side is the front
            for (p, n) in body.pos.iter_mut().zip(&mut body.nor) {
                if p[2] > 1.2 {
                    p[2] = 1.2;
                    if n[1].abs() < 0.5 {
                        *n = [0.0, 0.0, 1.0];
                    }
                }
            }
            let e = put(c, kit, body.at(0.0, 4.6, 0.0), &epoxy);
            c.entity(root).insert(Fuse { body: Some(e), ..default() });
            let mut ink = Canvas::new(3.8, 4.0, 60.0);
            let (a, b) = match kind {
                Kind::Npn => ("2N", "3904"),
                Kind::Pnp => ("2N", "3906"),
                _ => ("2N", "7000"),
            };
            ink.text(a, 1.9, 1.3, 0.95, [196, 198, 202], false);
            ink.text(b, 1.9, 2.5, 0.95, [196, 198, 202], false);
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, 7.0, 1.23).with_rotation(upright()), ChildOf(root)));
        }
        Kind::Rgb => {
            let mut wires = Geo::default();
            for l in &legs {
                let path = [vec3(l.x, -1.5, 0.0), vec3(l.x, 1.0, 0.0), vec3(l.x * 0.42, 2.6, 0.0), vec3(l.x * 0.42, 5.8, 0.0)];
                wires.add(Geo::tube(&fillet(&path, 0.6), 0.25, 8));
            }
            put(c, kit, wires, &tin);
            let base = 3.0;
            let mut outline = vec![(0.0, 0.0), (2.85, 0.0), (2.95, 0.12), (2.95, 0.9), (2.82, 1.02), (2.5, 1.04), (2.5, 6.1)];
            outline.extend((1..=12).map(|i| (i as f32 / 12.0 * FRAC_PI_2).sin_cos()).map(|(s, k)| (2.5 * k, 6.1 + 2.5 * s)));
            // milky so the three colours mix
            let lens = kit.mats.add(crate::look::clear(vec3(0.9, 0.92, 0.94), 0.42, 0.7));
            let e = put(c, kit, Geo::lathe(&outline, 40).at(0.0, base, 0.0), &lens);
            c.entity(e).insert(bevy::light::NotShadowCaster);
            let light = PointLight { intensity: 0.0, range: 160.0, radius: 2.0, ..default() };
            let light = c.spawn((light, Transform::from_xyz(0.0, base + 8.8, 0.0), ChildOf(root))).id();
            c.entity(root).insert(RgbState { lens, light, shown: Vec3::ZERO, burnt: [false; 3] });
        }
        Kind::Fuse(amps) => {
            let (x, y) = (span * 0.5, 1.7);
            let mut wires = Geo::default();
            for s in [-1.0, 1.0] {
                let path = [vec3(x * s, -1.5, 0.0), vec3(x * s, y, 0.0), vec3(3.1 * s, y, 0.0)];
                wires.add(Geo::tube(&fillet(&path, 0.4), 0.28, 10));
            }
            // the thin one inside
            wires.add(Geo::tube(&[vec3(-2.4, y, 0.0), vec3(2.4, y, 0.0)], 0.1, 6));
            put(c, kit, wires, &tin);
            let lay = Transform::from_xyz(0.0, y, 0.0).with_rotation(Quat::from_rotation_z(-FRAC_PI_2));
            let glass = kit.mats.add(crate::look::clear(vec3(0.93, 0.97, 0.98), 0.05, 0.95));
            let e = put(c, kit, Geo::lathe(&[(1.25, -2.3), (1.25, 2.3)], 28).xf(lay), &glass);
            c.entity(e).insert(bevy::light::NotShadowCaster);
            for s in [-1.0, 1.0] {
                let cap = [(0.0, -0.7), (1.25, -0.7), (1.35, -0.6), (1.35, 0.6), (1.25, 0.7), (0.0, 0.7)];
                put(c, kit, Geo::lathe(&cap, 28).xf(lay).at(2.55 * s, 0.0, 0.0), &steel);
            }
            let mut ink = Canvas::new(3.4, 1.0, 60.0);
            ink.text(&crate::parts::si(amps, "A"), 1.7, 0.5, 0.75, [24, 26, 30], false);
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, y + 1.28, 0.0), ChildOf(root)));
            c.entity(root).insert((Fuse { body: Some(e), ..default() }, Gadget::default()));
        }
        Kind::Guard(volts, secs) => {
            let mut pins = Geo::default();
            for l in &legs {
                pins.add(Geo::rbox(vec3(0.62, 6.4, 0.62), 0.08).at(l.x, 1.8, 0.0));
            }
            put(c, kit, pins, &tin);
            put(c, kit, Geo::rbox(vec3(3.0 * P, 2.5, 2.4), 0.15).at(0.0, 1.4, 0.0), &black);
            let board = kit.mats.add(crate::slab::mask(crate::slab::Paint::Red));
            // smd bits
            let (mut ends, mut bits) = (Geo::default(), Geo::default());
            for (x, y) in [(-0.6, 12.4), (-0.6, 11.0), (-0.6, 7.0), (-0.6, 5.6), (1.6, 12.4)] {
                bits.add(Geo::rbox(vec3(0.8, 0.8, 0.5), 0.08).at(x, y, 0.82));
                for s in [-1.0, 1.0] {
                    ends.add(Geo::rbox(vec3(0.3, 0.84, 0.54), 0.08).at(x + 0.5 * s, y, 0.82));
                }
            }
            put(c, kit, bits, &black);
            put(c, kit, ends, &tin);
            put(c, kit, Geo::rbox(vec3(15.4, 12.0, 1.2), 0.2).at(0.0, 8.4, 0.0), &board);
            // transistor with its metal tab, and the chip
            put(c, kit, Geo::mold(vec3(5.0, 1.8, 4.0), 0.2, 0.08).xf(Transform::from_xyz(-4.2, 10.2, 1.4).with_rotation(upright())), &epoxy);
            put(c, kit, Geo::rbox(vec3(5.0, 1.2, 0.6), 0.1).at(-4.2, 12.8, 0.8), &tin);
            put(c, kit, Geo::mold(vec3(3.0, 1.1, 2.4), 0.12, 0.06).xf(Transform::from_xyz(-4.2, 6.2, 1.0).with_rotation(upright())), &epoxy);
            let mats = [6.0, 4.0].map(|x| {
                let m = kit.mats.add(plastic([206, 206, 196], 0.4));
                put(c, kit, Geo::rbox(vec3(1.2, 1.2, 0.7), 0.15).at(x, 12.6, 0.9), &m);
                m
            });
            let mut ink = Canvas::new(15.0, 11.6, 40.0);
            let silk = [236, 232, 228];
            for (l, n) in legs.iter().zip(["IN", "GND", "OUT"]) {
                ink.text(n, 7.5 + l.x, 10.9, 0.75, silk, false);
            }
            ink.text(&crate::parts::si(volts, "V"), 11.4, 4.6, 2.1, silk, false);
            ink.text(&format!("{}s", crate::parts::si(secs, "")), 11.4, 7.2, 1.7, silk, false);
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, 8.4, 0.63).with_rotation(upright()), ChildOf(root)));
            c.entity(root).insert((GuardLamps { mats, shown: [false; 2] }, Gadget::default()));
        }
        Kind::Oled => {
            let top = 8.6;
            let mut legs = Geo::default();
            for i in 0..4 {
                let x = (i as f32 - 1.5) * P;
                legs.add(Geo::rbox(vec3(0.62, 10.6, 0.62), 0.08).at(x, 4.0, 0.0));
                legs.add(Geo::lathe(&[(0.85, 0.0), (0.7, 0.35), (0.35, 0.7), (0.0, 0.75)], 14).at(x, top, 0.0));
            }
            put(c, kit, legs, &tin);
            put(c, kit, Geo::rbox(vec3(4.0 * P, 2.5, 2.4), 0.15).at(0.0, 6.3, 0.0), &black);
            let blue = kit.mats.add(crate::slab::mask(crate::slab::Paint::Blue));
            put(c, kit, Geo::rbox(vec3(27.3, 1.1, 27.8), 0.12).at(0.0, top - 0.55, crate::parts::OLED_Z), &blue);
            // two sheets of glass, the top one is a bit shorter
            let glass = kit.rough(crate::grain::Grain::Smudge, 30.0, StandardMaterial { reflectance: 0.62, ..plastic([5, 5, 8], 0.07) });
            put(c, kit, Geo::rbox(vec3(26.7, 0.7, 19.2), 0.05).at(0.0, top + 0.35, crate::parts::OLED_Z + 1.4), &glass);
            put(c, kit, Geo::rbox(vec3(26.7, 0.7, 15.4), 0.05).at(0.0, top + 1.05, crate::parts::OLED_Z - 0.5), &glass);
            // flex cable under the glass, folded round the front
            let brown = kit.paint([92, 58, 26]);
            put(c, kit, Geo::rbox(vec3(11.5, 0.5, 2.6), 0.2).at(0.0, top + 0.2, crate::parts::OLED_Z + 12.2), &brown);
            let mut holes = Geo::default();
            for (x, z) in [(-1.0, -1.0), (1.0, -1.0), (-1.0, 1.0), (1.0, 1.0)] {
                holes.add(Geo::lathe(&[(1.9, 0.0), (1.9, 0.08), (1.1, 0.08), (1.1, 0.0)], 24).at(x * 11.6, top, crate::parts::OLED_Z + z * 11.8));
            }
            let gold = kit.look.gold.clone();
            put(c, kit, holes, &gold);
            let mut ink = Canvas::new(27.3, 27.8, 24.0);
            let line = [150, 164, 200];
            // frame around the glass
            for (x, y, w, h) in [(0.5, 4.9, 26.3, 0.12), (0.5, 25.4, 26.3, 0.12), (0.5, 4.9, 0.12, 20.5), (26.68, 4.9, 0.12, 20.5)] {
                ink.rect(x, y, w, h, line);
            }
            for (i, n) in kind.leg_names().iter().enumerate() {
                ink.text(n, 13.65 + (i as f32 - 1.5) * P, 3.7, 0.78, [226, 230, 236], false);
            }
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, top + 0.03, crate::parts::OLED_Z), ChildOf(root)));

            let tex = kit.images.add(crate::parts::oled_picture(&[0; crate::oled::H]));
            let mat = kit.mats.add(StandardMaterial {
                emissive_texture: Some(tex),
                emissive: LinearRgba::BLACK,
                depth_bias: 200.0,
                reflectance: 0.62,
                ..plastic([4, 4, 7], 0.07)
            });
            let screen = Plane3d::new(Vec3::Y, vec2(21.74, 10.86) * 0.5);
            c.spawn((
                Mesh3d(kit.meshes.add(screen)),
                MeshMaterial3d(mat.clone()),
                Transform::from_xyz(0.0, top + 1.45, crate::parts::OLED_Z + 0.2),
                bevy::light::NotShadowCaster,
                ChildOf(root),
            ));
            c.entity(root).insert(crate::parts::OledState { link: default(), mat, shown: 0, dead: false });
        }
        Kind::Esp32 => {
            // a square chip with five legs on every side
            let mut metal = Geo::default();
            for l in &legs {
                let out = if l.x.abs() > l.y.abs() { vec3(l.x.signum(), 0.0, 0.0) } else { vec3(0.0, 0.0, l.y.signum()) };
                let turn = Quat::from_rotation_y(if out.x != 0.0 { FRAC_PI_2 } else { 0.0 });
                let at = vec3(l.x, 0.0, l.y);
                metal.add(Geo::rbox(vec3(0.7, 3.0, 0.3), 0.08).xf(Transform::from_translation(at).with_rotation(turn)));
                metal.add(Geo::rbox(vec3(0.7, 0.3, 1.9), 0.08).xf(Transform::from_translation(at - out * 0.8 + Vec3::Y * 1.45).with_rotation(turn)));
            }
            put(c, kit, metal, &tin);
            let e = put(c, kit, Geo::mold(vec3(12.6, 2.2, 12.6), 0.22, 0.12).at(0.0, 1.7, 0.0), &epoxy);
            let mut ink = Canvas::new(12.4, 12.4, 48.0);
            let grey = [186, 188, 192];
            ink.text("ESP32-C3", 6.2, 5.5, 1.1, grey, false);
            ink.text("RISC-V 160MHz", 6.2, 7.2, 0.55, [150, 152, 156], false);
            for (l, n) in legs.iter().zip(kind.leg_names()) {
                let side = l.x.abs() > l.y.abs();
                // the corners would print over each other
                let in_by = if l.y.abs() > 4.0 { 3.8 } else { 5.0 };
                let at = if side { vec2(in_by * l.x.signum(), l.y) } else { vec2(l.x, 5.0 * l.y.signum()) };
                ink.text(n, 6.2 + at.x, 6.2 + at.y, 0.54, [150, 152, 156], !side);
            }
            // pin 1 dimple
            put(c, kit, Geo::lathe(&[(0.5, 0.0), (0.5, 0.012), (0.0, 0.012)], 24).at(-3.4, 2.8, -3.4), &black);
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, 2.83, 0.0), ChildOf(root)));
            c.entity(root).insert((Fuse { body: Some(e), ..default() }, crate::laptop::Esp::default()));
        }
        Kind::Usb => {
            let mut pins = Geo::default();
            for l in &legs {
                pins.add(Geo::rbox(vec3(0.5, 2.0, 0.3), 0.06).at(l.x, -0.4, l.y));
            }
            put(c, kit, pins, &tin);
            let mid = crate::parts::USB_PORT + vec3(0.0, 0.0, 3.65);
            // round metal shell, open at the front
            let lay = Transform::from_xyz(mid.x, mid.y, mid.z - 3.65).with_rotation(Quat::from_rotation_x(FRAC_PI_2));
            let (out, hole) = (round_rect(vec2(4.45, 1.62), 1.6), round_rect(vec2(4.17, 1.34), 1.32));
            let mut shell = Geo::pull(&out, Some(&hole), 7.3).xf(lay);
            shell.add(Geo::pull(&round_rect(vec2(4.3, 1.5), 1.45), None, 0.3).xf(lay).at(0.0, 0.0, 6.9));
            // feet that hold it on the board
            for (x, z) in [(-1.0, -1.6), (1.0, -1.6), (-1.0, 2.4), (1.0, 2.4)] {
                shell.add(Geo::rbox(vec3(0.3, 1.7, 1.3), 0.1).at(mid.x + 4.4 * x, 0.75, mid.z + z));
            }
            put(c, kit, shell, &tin);
            // seam and the two springs stamped into the top
            let mut lines = Geo::rbox(vec3(0.06, 0.04, 7.0), 0.01).at(mid.x, mid.y + 1.62, mid.z);
            for x in [-2.1, 2.1] {
                for (dx, dz, w, d) in [(-0.6, 0.0, 0.08, 2.4), (0.6, 0.0, 0.08, 2.4), (0.0, 1.2, 1.28, 0.08)] {
                    lines.add(Geo::rbox(vec3(w, 0.04, d), 0.01).at(mid.x + x + dx, mid.y + 1.62, mid.z - 0.6 + dz));
                }
            }
            put(c, kit, lines, &black);
            put(c, kit, Geo::rbox(vec3(6.7, 0.7, 5.6), 0.2).at(mid.x, mid.y, mid.z + 0.7), &black);
            put(c, kit, Geo::rbox(vec3(8.2, 2.5, 0.6), 0.2).at(mid.x, mid.y, mid.z + 2.4), &black);
            let gold = kit.look.gold.clone();
            let mut pads = Geo::default();
            for i in 0..12 {
                for s in [-1.0, 1.0] {
                    pads.add(Geo::rbox(vec3(0.27, 0.06, 3.4), 0.02).at(mid.x + (i as f32 - 5.5) * 0.5, mid.y + 0.35 * s, mid.z - 0.2));
                }
            }
            put(c, kit, pads, &gold);
            c.entity(root).insert(Gadget::default());
        }
        Kind::Reg => {
            let mut metal = Geo::default();
            for l in &legs {
                metal.add(Geo::rbox(vec3(0.75, 6.0, 0.45), 0.08).at(l.x, 1.5, 0.0));
                metal.add(Geo::rbox(vec3(1.3, 1.8, 0.5), 0.1).at(l.x, 3.4, 0.0));
            }
            put(c, kit, metal, &tin);
            let e = put(c, kit, Geo::mold(vec3(10.0, 4.0, 9.0), 0.25, 0.12).xf(Transform::from_xyz(0.0, 8.6, 0.2).with_rotation(upright())), &epoxy);
            // the tab, with a ring where the screw goes
            let stand = Transform::from_xyz(0.0, 15.8, -2.0).with_rotation(upright());
            let mut tab = Geo::pull(&round_rect(vec2(5.0, 3.1), 0.5), Some(&round_rect(Vec2::splat(1.8), 1.8)), 1.2).xf(stand);
            tab.add(Geo::rbox(vec3(9.6, 9.0, 0.5), 0.1).at(0.0, 8.8, -1.9));
            put(c, kit, tab, &tin);
            let mut ink = Canvas::new(9.6, 8.0, 48.0);
            let grey = [196, 198, 202];
            ink.text("LD1117", 4.8, 2.0, 1.2, grey, false);
            ink.text("V33", 4.8, 3.8, 1.2, grey, false);
            for (l, n) in legs.iter().zip(kind.leg_names()) {
                ink.text(n, 4.8 + l.x, 7.0, 0.6, grey, false);
            }
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, 8.8, 2.22).with_rotation(upright()), ChildOf(root)));
            c.entity(root).insert((Fuse { body: Some(e), ..default() }, Gadget::default()));
        }
        Kind::Zener(_) => {
            let (x, y) = (span * 0.5, 1.4);
            let mut wires = Geo::default();
            for s in [-1.0, 1.0] {
                let path = [vec3(x * s, -1.5, 0.0), vec3(x * s, y, 0.0), vec3(1.5 * s, y, 0.0)];
                wires.add(Geo::tube(&fillet(&path, 0.9), 0.25, 10));
            }
            put(c, kit, wires, &tin);
            let lay = Transform::from_xyz(0.0, y, 0.0).with_rotation(Quat::from_rotation_z(-FRAC_PI_2));
            let glass = kit.mats.add(StandardMaterial { reflectance: 0.7, ..plastic([186, 74, 30], 0.12) });
            let body = [(0.0, -2.0), (0.7, -2.0), (0.95, -1.7), (0.95, 1.7), (0.7, 2.0), (0.0, 2.0)];
            let e = put(c, kit, Geo::lathe(&body, 28).xf(lay), &glass);
            put(c, kit, Geo::lathe(&[(0.97, 0.95), (0.97, 1.5)], 28).xf(lay), &black);
            c.entity(root).insert(Fuse { body: Some(e), ..default() });
        }
        Kind::Timer | Kind::Logic(_) => {
            let half = legs.len() / 2;
            let w = half as f32 * P;
            let mut metal = Geo::default();
            for l in &legs {
                let s = l.y.signum();
                metal.add(Geo::rbox(vec3(1.4, 2.6, 0.3), 0.08).at(l.x, 1.5, l.y));
                metal.add(Geo::rbox(vec3(0.5, 1.8, 0.3), 0.08).at(l.x, -0.6, l.y));
                metal.add(Geo::rbox(vec3(1.4, 0.3, 1.0), 0.08).at(l.x, 2.65, l.y - 0.4 * s));
            }
            put(c, kit, metal, &tin);
            let e = put(c, kit, Geo::mold(vec3(w - 0.3, 3.4, 6.5), 0.28, 0.12).at(0.0, 2.5, 0.0), &epoxy);
            c.entity(root).insert((Fuse { body: Some(e), ..default() }, Gadget::default()));
            let mut ink = Canvas::new(w - 0.6, 6.0, 40.0);
            let label = match kind {
                Kind::Logic(n) => format!("74HC{n:02}N"),
                _ => "NE555P".into(),
            };
            let grey = [188, 190, 194];
            ink.text(&label, (w - 0.6) * 0.5 + 0.5, 3.0, if half == 4 { 1.4 } else { 1.8 }, grey, false);
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, 4.23, 0.0), ChildOf(root)));
            // notch on the left end
            let notch: Vec<Vec2> = (0..=16).map(|i| Vec2::from_angle((i as f32 / 16.0 - 0.5) * std::f32::consts::PI) * 0.95).collect();
            let mut marks = Geo::pull(&notch, None, 0.015).at(0.43 - w * 0.5, 4.2, 0.0);
            marks.add(Geo::lathe(&[(0.4, 0.0), (0.4, 0.015), (0.0, 0.015)], 20).at(1.2 - w * 0.5, 4.2, 2.1));
            put(c, kit, marks, &black);
        }
        _ => {
            // something without a model yet, a grey blob beats a crash
            put(c, kit, Geo::lathe(&sphere(3.0), 20).at(0.0, 3.0, 0.0), &steel);
        }
    }
}
