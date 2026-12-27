//! stuff lying around on the desk, just for looks

use crate::look::{Canvas, plastic};
use crate::parts::Kit;
use crate::shapes::Geo;
use crate::texture::Grain;
use bevy::prelude::*;
use std::f32::consts::{FRAC_PI_2, TAU};

pub fn setup(mut c: Commands, mut kit: Kit) {
    solder(&mut c, &mut kit, Transform::from_xyz(-66.0, 0.0, 80.0).with_rotation(Quat::from_rotation_y(0.5)));
    screwdriver(&mut c, &mut kit, Transform::from_xyz(8.0, 0.0, 76.0).with_rotation(Quat::from_rotation_y(0.1)));
}

/// half used spool with a loose end
fn solder(c: &mut Commands, kit: &mut Kit, at: Transform) {
    let root = c.spawn((at, Visibility::default())).id();
    let reel = kit.grain(Grain::Epoxy, 1.5, plastic([22, 23, 25], 0.45));
    let tin = kit.mats.add(StandardMaterial { base_color: Color::linear_rgb(0.78, 0.78, 0.8), metallic: 1.0, perceptual_roughness: 0.32, ..default() });
    let shell = [
        (4.0, 0.0), (15.0, 0.0), (15.5, 0.5), (15.5, 1.3), (15.0, 1.8), (7.0, 1.8), (7.0, 16.2), (15.0, 16.2),
        (15.5, 16.7), (15.5, 17.5), (15.0, 18.0), (4.6, 18.0), (4.0, 17.4), (4.0, 0.0),
    ];
    c.spawn((kit.solid(Geo::lathe(&shell, 56), &reel), ChildOf(root)));
    // each turn is a bump
    let mut turns = vec![(6.9, 1.8)];
    for i in 0..16 {
        let y = 2.25 + i as f32 * 0.9;
        let r = 11.6 + if i % 5 == 3 { 0.35 } else { 0.0 };
        for k in 0..7 {
            let a = (k as f32 / 6.0 - 0.5) * std::f32::consts::PI;
            turns.push((r + a.cos() * 0.45, y + a.sin() * 0.45));
        }
    }
    turns.push((6.9, 16.2));
    c.spawn((kit.solid(Geo::lathe(&turns, 56), &tin), ChildOf(root)));
    let end: Vec<Vec3> = (0..=30)
        .map(|i| {
            let u = i as f32 / 30.0;
            let a = 1.2 - u * 1.9;
            let r = 12.4 + u * u * 15.0;
            vec3(a.cos() * r, (9.0 * (1.0 - u * 1.25)).max(0.45), a.sin() * r)
        })
        .collect();
    c.spawn((kit.solid(Geo::tube(&end, 0.42, 10), &tin), ChildOf(root)));
    let mut label = Canvas::new(31.0, 31.0, 14.0);
    label.text("Sn63 Pb37", 15.5, 4.9, 2.1, [226, 228, 230], false);
    label.text("0.8mm 100g", 15.5, 26.2, 1.7, [170, 172, 176], false);
    c.spawn((kit.print(label), Transform::from_xyz(0.0, 18.05, 0.0), ChildOf(root)));
}

/// little flat head, lies along x
fn screwdriver(c: &mut Commands, kit: &mut Kit, at: Transform) {
    let root = c.spawn((at.with_translation(at.translation + Vec3::Y * 5.0), Visibility::default())).id();
    let lie = Transform::from_rotation(Quat::from_rotation_z(-FRAC_PI_2));
    let grip = kit.grain(Grain::Epoxy, 1.4, plastic([28, 29, 32], 0.5));
    let cap = kit.mats.add(plastic([214, 216, 218], 0.35));
    let steel = kit.look.steel.clone();
    let handle = [
        (0.0, -34.0), (3.2, -33.8), (4.6, -32.6), (5.0, -30.0), (5.0, -12.0), (4.5, -8.0), (3.4, -4.5),
        (3.4, -2.0), (4.2, -0.6), (4.2, 0.6), (3.2, 1.6), (0.0, 1.8),
    ];
    let mut g = Geo::lathe(&handle, 40);
    // ribs to hold on to
    for i in 0..8 {
        let a = i as f32 / 8.0 * TAU + 0.2;
        g.add(Geo::rbox(vec3(1.5, 19.0, 1.1), 0.5).at(a.cos() * 4.75, -21.0, a.sin() * 4.75).xf(Transform::IDENTITY));
    }
    c.spawn((kit.solid(g.xf(lie), &grip), ChildOf(root)));
    c.spawn((kit.solid(Geo::lathe(&[(5.05, -30.4), (5.12, -30.2), (5.12, -31.6), (5.0, -31.8)], 40).xf(lie), &cap), ChildOf(root)));
    let mut rod = Geo::lathe(&[(0.0, 0.0), (1.5, 0.0), (1.5, 44.0), (1.2, 47.0), (0.0, 47.0)], 24);
    rod.add(Geo::rbox(vec3(3.0, 8.0, 0.7), 0.15).at(0.0, 49.0, 0.0));
    c.spawn((kit.solid(rod.xf(lie), &steel), ChildOf(root)));
}
