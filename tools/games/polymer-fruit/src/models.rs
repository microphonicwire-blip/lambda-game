//! looks of the newer parts, same rules as `parts::dress`

use crate::board::P;
use crate::gadgets::Link;
use crate::texture::Grain;
use crate::look::{Canvas, plastic};
use crate::parts::{EspLamps, NANO_PORT, Fuse, Kind, Kit, RgbState, leg_offsets, sphere};
use crate::shapes::{Geo, fillet};
use bevy::prelude::*;
use std::f32::consts::{FRAC_PI_2, TAU};

/// anything from gadgets.rs
#[derive(Component, Default)]
pub struct Gadget {
    pub link: Link,
    pub dead: bool,
    /// servo arm or fan
    pub mover: Option<Entity>,
    /// smear when a fan is too fast to see
    pub blur: Option<(Entity, Handle<StandardMaterial>)>,
    pub angle: f32,
}

/// green and red led of an overvoltage protector
#[derive(Component)]
pub struct GuardLamps {
    pub mats: [Handle<StandardMaterial>; 2],
    pub shown: [bool; 2],
}

/// middle of the two cans of the ultrasonic sensor, it looks along +Z
pub const SONAR_EYE: Vec3 = vec3(0.0, 15.0, 13.0);

/// flat print standing up, facing +Z
fn upright() -> Quat {
    Quat::from_rotation_x(FRAC_PI_2)
}

pub fn dress(c: &mut Commands, kit: &mut Kit, root: Entity, kind: Kind, span: i32) {
    let (tin, black, steel, alu) =
        (kit.look.tin.clone(), kit.look.black.clone(), kit.look.steel.clone(), kit.look.alu.clone());
    let legs = leg_offsets(kind, span, 0);
    let put = |c: &mut Commands, kit: &mut Kit, g: Geo, m: &Handle<StandardMaterial>| {
        c.spawn((kit.solid(g, m), Transform::default(), ChildOf(root))).id()
    };
    let gadget = |mover, blur| Gadget { link: Link::default(), dead: false, mover, blur, angle: 0.0 };
    match kind {
        Kind::Npn | Kind::Pnp | Kind::Fet => {
            let mut wires = Geo::default();
            for l in &legs {
                let path = [vec3(l.x, -4.0, 0.0), vec3(l.x, 1.6, 0.0), vec3(l.x * 0.5, 3.6, 0.0), vec3(l.x * 0.5, 5.0, 0.0)];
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
            let e = put(c, kit, body.at(0.0, 4.6, 0.0), &black);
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
        Kind::Photo => {
            let mut wires = Geo::default();
            for l in &legs {
                wires.add(Geo::tube(&[vec3(l.x, -4.0, 0.0), vec3(l.x, 3.6, 0.0)], 0.24, 8));
            }
            put(c, kit, wires, &tin);
            let cream = kit.paint([214, 196, 160]);
            put(c, kit, Geo::lathe(&[(0.0, 3.4), (2.45, 3.4), (2.55, 3.5), (2.55, 5.2), (2.4, 5.35), (0.0, 5.35)], 36), &cream);
            // the squiggle
            let mut top = Canvas::new(4.6, 4.6, 40.0);
            let track = [176, 62, 28];
            for i in 0..5 {
                let y = 0.75 + i as f32 * 0.72;
                let half = (2.1f32.powi(2) - (y - 2.3).powi(2)).max(0.0).sqrt() - 0.2;
                top.rect(2.3 - half, y, half * 2.0, 0.24, track);
                if i < 4 {
                    let side = if i % 2 == 0 { half - 0.24 } else { -half };
                    top.rect(2.3 + side, y, 0.24, 0.96, track);
                }
            }
            let top = kit.print(top);
            c.spawn((top, Transform::from_xyz(0.0, 5.38, 0.0), ChildOf(root)));
        }
        Kind::Rgb => {
            let mut wires = Geo::default();
            for l in &legs {
                let path = [vec3(l.x, -4.0, 0.0), vec3(l.x, 1.0, 0.0), vec3(l.x * 0.42, 2.6, 0.0), vec3(l.x * 0.42, 5.8, 0.0)];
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
            let (x, y) = (span as f32 * P * 0.5, 1.7);
            let mut wires = Geo::default();
            for s in [-1.0, 1.0] {
                let path = [vec3(x * s, -4.0, 0.0), vec3(x * s, y, 0.0), vec3(3.1 * s, y, 0.0)];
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
            c.entity(root).insert((Fuse { body: Some(e), ..default() }, gadget(None, None)));
        }
        Kind::Guard(volts, secs) => {
            let mut pins = Geo::default();
            for l in &legs {
                pins.add(Geo::rbox(vec3(0.62, 9.0, 0.62), 0.08).at(l.x, 0.5, 0.0));
            }
            put(c, kit, pins, &tin);
            put(c, kit, Geo::rbox(vec3(3.0 * P, 2.5, 2.4), 0.15).at(0.0, 1.4, 0.0), &black);
            let board = kit.board([96, 24, 30]);
            put(c, kit, Geo::rbox(vec3(15.4, 12.0, 1.2), 0.2).at(0.0, 8.4, 0.0), &board);
            // transistor with its metal tab, and the chip
            put(c, kit, Geo::rbox(vec3(5.0, 4.0, 1.6), 0.15).at(-4.2, 10.2, 1.3), &black);
            put(c, kit, Geo::rbox(vec3(5.0, 1.2, 0.6), 0.1).at(-4.2, 12.8, 0.8), &steel);
            put(c, kit, Geo::rbox(vec3(3.0, 2.4, 1.1), 0.1).at(-4.2, 6.2, 1.0), &black);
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
            c.entity(root).insert((GuardLamps { mats, shown: [false; 2] }, gadget(None, None)));
        }
        Kind::Zener(_) => {
            let (x, y) = (span as f32 * P * 0.5, 1.4);
            let mut wires = Geo::default();
            for s in [-1.0, 1.0] {
                let path = [vec3(x * s, -4.0, 0.0), vec3(x * s, y, 0.0), vec3(1.5 * s, y, 0.0)];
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
                metal.add(Geo::rbox(vec3(0.5, 4.6, 0.3), 0.08).at(l.x, -2.0, l.y));
                metal.add(Geo::rbox(vec3(1.4, 0.3, 1.0), 0.08).at(l.x, 2.65, l.y - 0.4 * s));
            }
            put(c, kit, metal, &tin);
            let shell = kit.grain(Grain::Epoxy, 1.0, plastic([26, 26, 28], 0.52));
            let e = put(c, kit, Geo::rbox(vec3(w - 0.3, 3.4, 6.7), 0.12).at(0.0, 2.5, 0.0).draft(2.6, 0.12), &shell);
            c.entity(root).insert((Fuse { body: Some(e), ..default() }, gadget(None, None)));
            let mut ink = Canvas::new(w - 0.6, 6.0, 40.0);
            let label = match kind {
                Kind::Logic(n) => format!("74HC{n:02}N"),
                _ => "NE555P".into(),
            };
            let grey = [188, 190, 194];
            ink.text(&label, (w - 0.6) * 0.5 + 0.5, 3.0, if half == 4 { 1.4 } else { 1.8 }, grey, false);
            // pin 1 dot
            ink.rect(0.75, 4.7, 0.6, 0.6, [80, 82, 86]);
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, 4.23, 0.0), ChildOf(root)));
            // notch on the left end, half a circle
            let mut notch = Geo::lathe(&[(1.0, 0.03), (0.92, 0.03), (0.0, 0.01)], 32);
            notch.idx = notch.idx.chunks(3).filter(|t| t.iter().all(|&i| notch.pos[i as usize][0] > -0.01)).flatten().copied().collect();
            let dark = kit.paint([8, 8, 9]);
            put(c, kit, notch.at(0.36 - w * 0.5, 4.2, 0.0), &dark);
        }
        Kind::Nano => {
            let top = 3.6;
            let (mut pins, mut spacer) = (Geo::default(), Geo::default());
            for z in [-3.0, 3.0] {
                spacer.add(Geo::rbox(vec3(15.0 * P, 2.5, 2.4), 0.15).at(0.0, 1.3, z * P));
            }
            for l in &legs {
                pins.add(Geo::rbox(vec3(0.62, 8.4, 0.62), 0.08).at(l.x, 0.2, l.y));
                pins.add(Geo::lathe(&[(0.85, 0.0), (0.7, 0.35), (0.35, 0.7), (0.0, 0.75)], 14).at(l.x, top, l.y));
            }
            put(c, kit, spacer, &black);
            put(c, kit, pins, &tin);
            let teal = kit.board([0, 92, 104]);
            put(c, kit, Geo::rbox(vec3(43.2, 1.0, 18.0), 0.3).at(0.0, top - 0.5, 0.0), &teal);
            // usb c, with the hole you plug into
            let port = NANO_PORT.x;
            let mut shell = Geo::default();
            for y in [0.18, 3.02] {
                shell.add(Geo::rbox(vec3(7.3, 0.36, 7.6), 0.15).at(0.0, y, 0.0));
            }
            for z in [-4.1, 4.1] {
                shell.add(Geo::rbox(vec3(7.3, 2.6, 0.7), 0.34).at(0.0, 1.6, z));
            }
            shell.add(Geo::rbox(vec3(0.4, 2.8, 8.4), 0.1).at(3.4, 1.6, 0.0));
            put(c, kit, shell.at(port + 3.65, top, 0.0), &steel);
            put(c, kit, Geo::rbox(vec3(5.4, 0.7, 6.6), 0.2).at(port + 3.9, top + 1.6, 0.0), &black);
            // the chip sits at 45 degrees
            let turn = Transform::from_xyz(-3.0, top + 0.6, 0.0).with_rotation(Quat::from_rotation_y(TAU / 8.0));
            put(c, kit, Geo::rbox(vec3(7.0, 1.0, 7.0), 0.12).xf(turn), &black);
            let mut feet = Geo::default();
            for side in 0..4 {
                for i in 0..8 {
                    let q = Quat::from_rotation_y(TAU * 0.25 * side as f32);
                    let at = Transform::from_translation(q * vec3((i as f32 - 3.5) * 0.8, -0.35, 4.0)).with_rotation(q);
                    feet.add(Geo::rbox(vec3(0.35, 0.16, 1.1), 0.04).xf(at).xf(turn));
                }
            }
            put(c, kit, feet, &tin);
            // crystal, reset button, regulator and small stuff
            let mut shiny = Geo::rbox(vec3(3.2, 1.0, 1.6), 0.3).at(4.6, top + 0.5, -3.4);
            shiny.add(Geo::rbox(vec3(3.4, 1.4, 3.0), 0.2).at(6.8, top + 0.7, 0.0));
            put(c, kit, shiny, &steel);
            let white = kit.paint([225, 224, 218]);
            put(c, kit, Geo::lathe(&[(0.0, 0.8), (0.75, 0.8), (0.8, 0.7), (0.8, 0.0)], 20).at(6.8, top + 1.4, 0.0), &white);
            let mut small = Geo::rbox(vec3(3.6, 1.2, 2.2), 0.12).at(-12.3, top + 0.6, -3.6);
            for (x, z) in [(-11.0, 3.9), (-13.4, 3.9), (3.9, 3.8), (6.2, 3.8), (8.6, 3.8), (15.0, 3.6)] {
                small.add(Geo::rbox(vec3(1.6, 0.6, 0.8), 0.1).at(x, top + 0.3, z));
            }
            put(c, kit, small, &black);
            // programming header
            let mut isp = Geo::default();
            for (x, z) in (0..6).map(|i| ((i % 2) as f32, (i / 2) as f32 - 1.0)) {
                isp.add(Geo::rbox(vec3(0.62, 6.5, 0.62), 0.08).at(16.2 + x * P, top + 3.0, z * P));
            }
            put(c, kit, isp, &tin);
            put(c, kit, Geo::rbox(vec3(5.0, 2.5, 7.5), 0.15).at(16.2 + P * 0.5, top + 1.25, 0.0), &black);
            let mut ink = Canvas::new(43.2, 18.0, 28.0);
            let silk = [226, 232, 232];
            for (l, n) in legs.iter().zip(kind.leg_names()) {
                ink.text(n, 21.6 + l.x, 9.0 + l.y.signum() * 6.0, 0.8, silk, false);
            }
            ink.text("NANO", 9.6, 9.0, 1.1, silk, true);
            let lamps = [("PWR", LinearRgba::rgb(0.1, 1.0, 0.15)), ("L", LinearRgba::rgb(1.0, 0.45, 0.04)), ("TX", LinearRgba::rgb(1.0, 0.06, 0.03)), ("RX", LinearRgba::rgb(1.0, 0.06, 0.03))];
            let mut mats = vec![];
            for (i, (name, rgb)) in lamps.into_iter().enumerate() {
                let z = (i as f32 - 1.5) * 2.0;
                ink.text(name, 34.3, 9.0 + z, 0.7, silk, false);
                let m = kit.mats.add(plastic([206, 206, 196], 0.4));
                put(c, kit, Geo::rbox(vec3(1.6, 0.6, 0.9), 0.15).at(10.4, top + 0.3, z), &m);
                mats.push((m, rgb));
            }
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, top + 0.03, 0.0), ChildOf(root)));
            let mut ink = Canvas::new(6.6, 6.6, 40.0);
            ink.text("ATMEGA", 3.3, 2.3, 0.6, [150, 152, 156], false);
            ink.text("328P", 3.3, 3.4, 0.6, [150, 152, 156], false);
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(-3.0, top + 1.13, 0.0).with_rotation(turn.rotation), ChildOf(root)));
            c.entity(root).insert((EspLamps { mats, shown: [0.0; 4] }, crate::laptop::Esp { nano: true, ..default() }));
        }
        Kind::Sonar => {
            let mut metal = Geo::default();
            for l in &legs {
                metal.add(Geo::rbox(vec3(0.62, 9.0, 0.62), 0.08).at(l.x, 0.5, 0.0));
            }
            put(c, kit, metal, &tin);
            put(c, kit, Geo::rbox(vec3(4.0 * P, 2.5, 2.4), 0.15).at(0.0, 1.4, 0.0), &black);
            let blue = kit.board([20, 58, 128]);
            put(c, kit, Geo::rbox(vec3(45.4, 20.4, 1.3), 0.3).at(0.0, SONAR_EYE.y - 1.0, 0.0), &blue);
            let along = |x: f32| Transform::from_xyz(x, SONAR_EYE.y, 0.6).with_rotation(upright());
            let mut cans = Geo::default();
            let mut dark = Geo::default();
            for x in [-13.0, 13.0] {
                cans.add(Geo::lathe(&[(8.0, 0.0), (8.0, 11.9), (7.8, 12.2), (6.9, 12.2), (6.7, 11.9), (6.7, 10.4)], 48).xf(along(x)));
                dark.add(Geo::lathe(&[(6.7, 10.4), (0.0, 10.4)], 48).xf(along(x)));
            }
            put(c, kit, cans, &alu);
            put(c, kit, dark, &black);
            // woven screen inside the cans
            for x in [-13.0, 13.0] {
                let mut net = Canvas::new(12.0, 12.0, 20.0);
                for i in 0..16 {
                    let at = 0.6 + i as f32 * 0.72;
                    let half = (5.9f32.powi(2) - (at - 6.0).powi(2)).max(0.0).sqrt();
                    net.rect(6.0 - half, at, half * 2.0, 0.2, [142, 146, 150]);
                    net.rect(at, 6.0 - half, 0.2, half * 2.0, [142, 146, 150]);
                }
                let net = kit.print(net);
                c.spawn((net, Transform::from_xyz(x, SONAR_EYE.y, 11.6).with_rotation(upright()), ChildOf(root)));
            }
            let crystal = Geo::rbox(vec3(9.0, 3.4, 3.0), 1.4).at(0.0, SONAR_EYE.y + 6.0, 2.0);
            put(c, kit, crystal, &steel);
            let mut ink = Canvas::new(45.4, 20.4, 24.0);
            let white = [222, 226, 232];
            ink.text("HC-SR04", 22.7, 9.6, 1.5, white, false);
            ink.text("T", 2.2, 3.0, 1.8, white, false);
            ink.text("R", 43.2, 3.0, 1.8, white, false);
            for (l, n) in legs.iter().zip(kind.leg_names()) {
                ink.text(n, 22.7 + l.x, 17.4, 0.95, white, true);
            }
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, SONAR_EYE.y - 1.0, 0.68).with_rotation(upright()), ChildOf(root)));
            c.entity(root).insert(gadget(None, None));
        }
        Kind::Servo => {
            let mut metal = Geo::default();
            for l in &legs {
                metal.add(Geo::rbox(vec3(0.62, 7.0, 0.62), 0.08).at(l.x, -0.7, 0.0));
            }
            put(c, kit, metal, &tin);
            put(c, kit, Geo::rbox(vec3(3.0 * P, 3.4, 2.6), 0.2).at(0.0, 1.8, 0.0), &black);
            let blue = kit.mats.add(StandardMaterial { reflectance: 0.6, ..plastic([22, 78, 168], 0.22) });
            let mut body = Geo::rbox(vec3(22.8, 22.6, 12.0), 0.5).at(0.0, 15.3, 0.0);
            body.add(Geo::rbox(vec3(32.2, 2.4, 11.8), 0.4).at(0.0, 21.2, 0.0));
            body.add(Geo::lathe(&[(5.9, 26.0), (5.9, 30.4), (5.6, 30.7), (0.0, 30.7)], 40).at(-5.4, 0.0, 0.0));
            body.add(Geo::lathe(&[(2.7, 26.0), (2.7, 30.4), (2.4, 30.7), (0.0, 30.7)], 28).at(1.6, 0.0, 0.0));
            put(c, kit, body, &blue);
            let paper = kit.paint([226, 226, 220]);
            put(c, kit, Geo::rbox(vec3(20.0, 10.0, 0.2), 0.05).at(0.0, 13.0, 6.0), &paper);
            let mut ink = Canvas::new(20.0, 10.0, 24.0);
            ink.text("SG90", 10.0, 3.8, 3.2, [24, 30, 48], false);
            ink.text("9g micro servo", 10.0, 7.4, 1.5, [24, 30, 48], false);
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, 13.0, 6.13).with_rotation(upright()), ChildOf(root)));
            // brown, red and orange, out the side and back under
            for (i, rgb) in [[84, 46, 24], [186, 24, 20], [232, 122, 20]].into_iter().enumerate() {
                let z = (i as f32 - 1.0) * 1.15;
                let path = [vec3(11.0, 7.2, z), vec3(14.6, 7.2, z), vec3(14.6, 2.2, z), vec3(3.2, 2.2, z)];
                let paint = kit.paint(rgb);
                put(c, kit, Geo::tube(&fillet(&path, 2.3), 0.58, 10), &paint);
            }
            let white = kit.paint([232, 232, 228]);
            let mut horn = Geo::lathe(&[(0.0, 0.0), (3.6, 0.0), (3.6, 2.8), (3.3, 3.1), (0.0, 3.1)], 32);
            horn.add(Geo::rbox(vec3(4.6, 1.7, 16.0), 0.7).at(0.0, 2.1, -8.5));
            horn.add(Geo::lathe(&[(2.2, 1.25), (2.2, 2.8), (2.0, 2.95), (0.0, 2.95)], 24).at(0.0, 0.0, -16.0));
            let mut screw = Geo::lathe(&[(1.5, 3.1), (1.5, 3.7), (1.2, 4.0), (0.0, 4.0)], 20);
            for i in 0..4 {
                screw.add(Geo::lathe(&[(0.45, 2.97), (0.0, 2.97)], 12).at(0.0, 0.02, -6.0 - i as f32 * 3.0));
            }
            let arm = c.spawn((kit.solid(horn, &white), Transform::from_xyz(-5.4, 30.7, 0.0), ChildOf(root))).id();
            c.spawn((kit.solid(screw, &steel), ChildOf(arm)));
            c.entity(root).insert(gadget(Some(arm), None));
        }
        Kind::Motor => {
            let mut metal = Geo::default();
            for l in &legs {
                metal.add(Geo::rbox(vec3(0.62, 7.0, 0.62), 0.08).at(l.x, -0.7, 0.0));
            }
            put(c, kit, metal, &tin);
            let cap = kit.paint([222, 222, 216]);
            put(c, kit, Geo::lathe(&[(0.0, 1.0), (9.4, 1.0), (9.7, 1.3), (9.7, 5.6), (0.0, 5.6)], 48), &cap);
            let mut can = Geo::lathe(&[(9.9, 5.4), (10.0, 5.6), (10.0, 24.4), (9.4, 25.0), (3.2, 25.0), (3.2, 26.6), (0.0, 26.6)], 48);
            can.add(Geo::tube(&[vec3(0.0, 26.0, 0.0), vec3(0.0, 35.0, 0.0)], 1.0, 14));
            put(c, kit, can, &steel);
            let orange = kit.mats.add(StandardMaterial { double_sided: true, cull_mode: None, ..plastic([236, 96, 24], 0.3) });
            let mut fan = Geo::lathe(&[(0.0, -2.0), (3.4, -2.0), (3.4, 2.2), (2.6, 3.4), (0.0, 3.8)], 32);
            for i in 0..4 {
                let tilt = Transform::from_xyz(11.5, 0.0, 0.0).with_rotation(Quat::from_rotation_x(0.5));
                let turn = Transform::from_rotation(Quat::from_rotation_y(i as f32 * TAU / 4.0));
                fan.add(Geo::rbox(vec3(18.0, 0.9, 9.0), 0.4).xf(tilt).xf(turn));
            }
            let fan = c.spawn((kit.solid(fan, &orange), Transform::from_xyz(0.0, 32.0, 0.0), ChildOf(root))).id();
            let smear = kit.mats.add(StandardMaterial {
                base_color: Color::srgba_u8(236, 96, 24, 0),
                alpha_mode: AlphaMode::Blend,
                double_sided: true,
                cull_mode: None,
                ..default()
            });
            let disc = c
                .spawn((
                    kit.solid(Geo::lathe(&[(20.6, 0.0), (3.4, 0.4)], 64), &smear),
                    Transform::from_xyz(0.0, 32.0, 0.0),
                    Visibility::Hidden,
                    bevy::light::NotShadowCaster,
                    ChildOf(root),
                ))
                .id();
            c.entity(root).insert(gadget(Some(fan), Some((disc, smear))));
        }
        _ => {
            // something without a model yet, a grey blob beats a crash
            put(c, kit, Geo::lathe(&sphere(3.0), 20).at(0.0, 3.0, 0.0), &steel);
        }
    }
}
