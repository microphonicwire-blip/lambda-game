//! newer parts doing their thing in play mode: spinning, glowing, smoking

use crate::Mode;
use crate::board::Hole;
use crate::edit::{Placed, puff};
use crate::models::{Gadget, GuardLamps};
use crate::parts::{Fuse, Kind, Kit, RgbState};
use crate::play::Bridge;
use crate::sound::Sfx;
use bevy::prelude::*;
use sim::runner::Cmd;

/// a fan turns no faster than this on screen, past it you just see a smear
const BLURRY: f32 = 32.0;

pub fn gadgets(
    time: Res<Time>,
    bridge: Res<Bridge>,
    mode: Res<Mode>,
    mut q: Query<(&mut Gadget, &Placed, &GlobalTransform)>,
    mut at: Query<&mut Transform>,
    mut vis: Query<&mut Visibility>,
    mut c: Commands,
    mut kit: Kit,
    mut sfx: MessageWriter<Sfx>,
) {
    for (mut g, p, pos) in &mut q {
        let now = g.link.lock().unwrap().clone();
        if now.dead && !g.dead {
            g.dead = true;
            sfx.write(Sfx::Pop);
            let top = p.kind.bounds(p.span);
            puff(&mut c, &mut kit, pos.transform_point(top.0 + Vec3::Y * top.1.y * 0.7));
        }
        let Some(arm) = g.mover else { continue };
        let Ok(mut t) = at.get_mut(arm) else { continue };
        if p.kind == Kind::Servo {
            // a stopped sim leaves the arm where it is
            g.angle = now.angle;
            t.rotation = Quat::from_rotation_y((g.angle - 90.0).to_radians());
            continue;
        }
        let speed = if *mode == Mode::Play && !g.dead { now.speed * bridge.speed() as f32 } else { 0.0 };
        if speed != 0.0 {
            g.angle = (g.angle + speed.clamp(-BLURRY, BLURRY) * time.delta_secs()) % std::f32::consts::TAU;
            t.rotation = Quat::from_rotation_y(g.angle);
        }
        if let Some((disc, mat)) = &g.blur {
            let a = ((speed.abs() - BLURRY) / 250.0).clamp(0.0, 1.0) * 0.45;
            if let Ok(mut v) = vis.get_mut(*disc) {
                v.set_if_neq(if a > 0.0 { Visibility::Inherited } else { Visibility::Hidden });
            }
            if a > 0.0
                && let Some(mut m) = kit.mats.get_mut(mat)
            {
                m.base_color = m.base_color.with_alpha(a);
            }
        }
    }
}

pub fn rgbs(
    time: Res<Time>,
    bridge: Res<Bridge>,
    mut q: Query<(Entity, &mut RgbState, &GlobalTransform)>,
    mut lights: Query<&mut PointLight>,
    mut c: Commands,
    mut kit: Kit,
    mut sfx: MessageWriter<Sfx>,
) {
    for (e, mut s, at) in &mut q {
        let mut now = Vec3::ZERO;
        for k in 0..3 {
            let (amps, burnt) = bridge.amps_of(e, k).unwrap_or_default();
            now[k] = (amps / 0.02).clamp(0.0, 4.0).powf(0.6);
            if burnt && !s.burnt[k] {
                s.burnt[k] = true;
                sfx.write(Sfx::Pop);
                puff(&mut c, &mut kit, at.translation() + Vec3::Y * 9.0);
            }
        }
        let new = s.shown.lerp(now, 1.0 - (-time.delta_secs() * 60.0).exp());
        let new = if (new - now).abs().max_element() < 0.003 { now } else { new };
        if new == s.shown {
            continue;
        }
        s.shown = new;
        let mix = vec3(1.0, 0.03, 0.015) * new.x + vec3(0.05, 1.0, 0.1) * new.y + vec3(0.03, 0.12, 1.0) * new.z;
        let level = mix.max_element();
        if let Some(mut m) = kit.mats.get_mut(&s.lens) {
            m.emissive = LinearRgba::rgb(mix.x, mix.y, mix.z) * 420.0;
            let off = 0.92 * (1.0 - level * 4.0).max(0.05);
            m.base_color = Color::linear_rgb(off, off, off);
        }
        if let Ok(mut l) = lights.get_mut(s.light) {
            l.intensity = level * 9.0e6;
            let hue = mix / level.max(1e-3);
            l.color = Color::linear_rgb(hue.x, hue.y, hue.z);
        }
    }
}

/// green while an overvoltage protector lets power through, red after it stopped it
pub fn guards(mode: Res<Mode>, mut q: Query<(&Gadget, &mut GuardLamps)>, mut kit: Kit, mut sfx: MessageWriter<Sfx>) {
    for (g, mut lamps) in &mut q {
        let l = g.link.lock().unwrap();
        let play = *mode == Mode::Play;
        let now = [play && l.on, play && l.tripped];
        drop(l);
        if now == lamps.shown {
            continue;
        }
        if now[1] != lamps.shown[1] {
            sfx.write(Sfx::Detent);
        }
        lamps.shown = now;
        for (k, rgb) in [LinearRgba::rgb(0.1, 1.0, 0.15), LinearRgba::rgb(1.0, 0.06, 0.03)].into_iter().enumerate() {
            if let Some(mut m) = kit.mats.get_mut(&lamps.mats[k]) {
                m.emissive = rgb * if now[k] { 1200.0 } else { 0.0 };
            }
        }
    }
}

/// quarter watt resistors and 35 V capacitors, abuse them and they let you know
pub fn cook(time: Res<Time>, bridge: Res<Bridge>, mut q: Query<(Entity, &mut Fuse, &Placed, &GlobalTransform)>, mut c: Commands, mut kit: Kit, mut sfx: MessageWriter<Sfx>) {
    let dt = time.delta_secs() * bridge.speed() as f32;
    let volts = |h: Hole| bridge.volts(h).map(|v| v as f32);
    for (e, mut f, p, at) in &mut q {
        if f.burnt || !matches!(p.kind, Kind::Resistor(_) | Kind::Electro(_)) {
            continue;
        }
        let across = match (volts(p.holes[0]), volts(p.holes[1])) {
            (Some(a), Some(b)) => a - b,
            // cools down while its off
            _ => 0.0,
        };
        match p.kind {
            Kind::Resistor(ohms) => {
                // degrees above the room, 140 per watt once its settled
                let goal = across * across / ohms as f32 * 140.0;
                let heat = f.heat;
                f.heat += (goal - heat) * (dt / 8.0).min(1.0);
                if f.heat > 170.0 {
                    f.smoke += dt * (f.heat - 100.0) / 130.0;
                    if f.smoke > 1.0 {
                        f.smoke = 0.0;
                        puff(&mut c, &mut kit, at.translation() + Vec3::Y * 2.0);
                    }
                }
                f.burnt = f.heat > 330.0;
            }
            _ => {
                let bad = (-across - 1.0).max((across - 38.0) * 0.5).max(0.0);
                f.heat = if bad > 0.0 { f.heat + dt * bad * 0.5 } else { (f.heat - dt).max(0.0) };
                f.burnt = f.heat > 1.0;
                if f.burnt {
                    // these really go
                    for y in [6.0, 9.0, 13.0] {
                        puff(&mut c, &mut kit, at.translation() + Vec3::Y * y);
                    }
                }
            }
        }
        if f.burnt {
            sfx.write(Sfx::Pop);
            if let Some(i) = bridge.part(e) {
                bridge.send(Cmd::Burn(i));
            }
        }
    }
}

/// blow up when the sim says so, and stay black after
pub fn fuses(
    bridge: Res<Bridge>,
    mut q: Query<(Entity, &mut Fuse, &GlobalTransform)>,
    dead: Query<&Gadget>,
    mut paint: Query<&mut MeshMaterial3d<StandardMaterial>>,
    mut c: Commands,
    mut kit: Kit,
    mut sfx: MessageWriter<Sfx>,
) {
    for (e, mut f, at) in &mut q {
        if !f.burnt && bridge.amps_of(e, 0).is_some_and(|a| a.1) {
            f.burnt = true;
            sfx.write(Sfx::Pop);
            puff(&mut c, &mut kit, at.translation() + Vec3::Y * 5.0);
        }
        if (f.burnt || dead.get(e).is_ok_and(|g| g.dead)) && !f.charred {
            f.charred = true;
            if let Some(mut m) = f.body.and_then(|b| paint.get_mut(b).ok()) {
                m.0 = kit.paint([22, 17, 14]);
            }
        }
    }
}
