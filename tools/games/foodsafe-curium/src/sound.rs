//! every sound is synthesised at startup, no audio files

use bevy::audio::Volume;
use bevy::prelude::*;
use std::f32::consts::TAU;

const RATE: f32 = 44100.0;

#[derive(Message, Clone, Copy, PartialEq, Debug)]
pub enum Sfx {
    Pick,
    Plug,
    Snip,
    Strip,
    Bin,
    Back,
    Tray,
    Detent,
    ButtonDown,
    ButtonUp,
    Mode,
    Pop,
    Nope,
    Drill,
    Saw,
    Spray,
    Sizzle,
    Ting,
    Flip,
    Beep,
}

const ALL: [Sfx; 20] = [
    Sfx::Pick,
    Sfx::Plug,
    Sfx::Snip,
    Sfx::Strip,
    Sfx::Bin,
    Sfx::Back,
    Sfx::Tray,
    Sfx::Detent,
    Sfx::ButtonDown,
    Sfx::ButtonUp,
    Sfx::Mode,
    Sfx::Pop,
    Sfx::Nope,
    Sfx::Drill,
    Sfx::Saw,
    Sfx::Spray,
    Sfx::Sizzle,
    Sfx::Ting,
    Sfx::Flip,
    Sfx::Beep,
];

#[derive(Resource)]
pub struct Sounds {
    clips: Vec<Handle<AudioSource>>,
    buzz: Handle<AudioSource>,
    reed: Handle<AudioSource>,
}

/// pitch of the passive buzzer clip at normal speed
pub const REED_HZ: f32 = 1000.0;

impl Sounds {
    /// looping buzzer tone
    pub fn buzz(&self, loud: f32) -> impl Bundle + use<> {
        (AudioPlayer::new(self.buzz.clone()), PlaybackSettings::LOOP.with_volume(Volume::Linear(loud)))
    }

    /// passive buzzer at any pitch
    pub fn reed(&self, hz: f32, loud: f32) -> impl Bundle + use<> {
        (AudioPlayer::new(self.reed.clone()), PlaybackSettings::LOOP.with_speed(hz / REED_HZ).with_volume(Volume::Linear(loud)))
    }
}

struct Synth {
    buf: Vec<f32>,
    seed: u32,
}

impl Synth {
    fn new(secs: f32) -> Self {
        Self { buf: vec![0.0; (secs * RATE) as usize], seed: 0x1234_5678 }
    }

    /// something hard got hit: a stack of decaying resonances (hz, amp, decay seconds)
    fn hit(mut self, at: f32, modes: &[(f32, f32, f32)]) -> Self {
        let start = (at * RATE) as usize;
        for (i, s) in self.buf.iter_mut().enumerate().skip(start) {
            let t = (i - start) as f32 / RATE;
            for &(f, a, d) in modes {
                *s += (t * f * TAU).sin() * a * (-t / d).exp() * (t * 6000.0).min(1.0);
            }
        }
        self
    }

    /// filtered noise burst
    fn noise(mut self, at: f32, hz: f32, q: f32, amp: f32, attack: f32, decay: f32) -> Self {
        let f = 2.0 * (std::f32::consts::PI * hz / RATE).sin();
        let (mut low, mut band) = (0.0, 0.0);
        let start = (at * RATE) as usize;
        for i in start..self.buf.len() {
            self.seed ^= self.seed << 13;
            self.seed ^= self.seed >> 17;
            self.seed ^= self.seed << 5;
            let n = self.seed as f32 / u32::MAX as f32 * 2.0 - 1.0;
            low += f * band;
            band += f * (n - low - band / q);
            let t = (i - start) as f32 / RATE;
            let env = if t < attack { t / attack } else { (-(t - attack) / decay).exp() };
            self.buf[i] += band * amp * env;
        }
        self
    }

    /// electric motor: pitch goes from one to the other and back down, amps up in between
    fn motor(mut self, idle: f32, load: f32, amp: f32) -> Self {
        let secs = self.buf.len() as f32 / RATE;
        let mut p = 0.0;
        for (i, s) in self.buf.iter_mut().enumerate() {
            let u = i as f32 / RATE / secs;
            // bites into the board in the middle
            let bite = (1.0 - ((u - 0.45) / 0.3).powi(2)).max(0.0);
            let spin = (u * 9.0).min(1.0) * ((1.0 - u) * 5.0).min(1.0);
            let hz = (idle + (load - idle) * bite) * (0.55 + 0.45 * spin);
            p += hz / RATE;
            let saw = (p.fract() - 0.5) * 2.0;
            let buzz = saw * 0.6 + (p * TAU * 2.0).sin() * 0.35 + (p * TAU * 7.0).sin() * 0.16;
            *s += buzz * amp * spin * (0.45 + 0.55 * bite);
        }
        self
    }

    fn wav(self, peak: f32) -> AudioSource {
        self.encode(peak, 400.0)
    }

    fn encode(mut self, peak: f32, fade: f32) -> AudioSource {
        let top = self.buf.iter().fold(1e-6f32, |m, s| m.max(s.abs()));
        let n = self.buf.len();
        for (i, s) in self.buf.iter_mut().enumerate() {
            // fade the tail so it never ends in a click
            *s *= peak / top * ((n - i) as f32 / fade).min(1.0);
        }
        let bytes = n as u32 * 2;
        let mut w = Vec::with_capacity(44 + n * 2);
        w.extend(b"RIFF");
        w.extend((36 + bytes).to_le_bytes());
        w.extend(b"WAVEfmt ");
        w.extend(16u32.to_le_bytes());
        w.extend(1u16.to_le_bytes());
        w.extend(1u16.to_le_bytes());
        w.extend((RATE as u32).to_le_bytes());
        w.extend((RATE as u32 * 2).to_le_bytes());
        w.extend(2u16.to_le_bytes());
        w.extend(16u16.to_le_bytes());
        w.extend(b"data");
        w.extend(bytes.to_le_bytes());
        for s in self.buf {
            w.extend(((s * 32767.0) as i16).to_le_bytes());
        }
        AudioSource { bytes: w.into() }
    }
}

fn synth(s: Sfx) -> AudioSource {
    let new = Synth::new;
    match s {
        Sfx::Pick => new(0.09)
            .noise(0.0, 3200.0, 1.5, 0.5, 0.001, 0.008)
            .hit(0.002, &[(1900.0, 0.3, 0.012), (3100.0, 0.2, 0.008)])
            .wav(0.3),
        // spring contacts grabbing the leg, then the body bottoming out
        Sfx::Plug => new(0.16)
            .noise(0.0, 4200.0, 2.0, 0.6, 0.002, 0.007)
            .noise(0.016, 1500.0, 1.2, 0.9, 0.001, 0.012)
            .hit(0.016, &[(310.0, 0.9, 0.028), (820.0, 0.5, 0.016), (2350.0, 0.25, 0.008)])
            .wav(0.7),
        Sfx::Snip => new(0.16)
            .noise(0.0, 5200.0, 3.0, 0.5, 0.012, 0.006)
            .hit(0.014, &[(2750.0, 0.8, 0.022), (4380.0, 0.5, 0.03), (6900.0, 0.3, 0.02), (640.0, 0.5, 0.014)])
            .noise(0.014, 3000.0, 1.0, 1.0, 0.0005, 0.007)
            .wav(0.6),
        Sfx::Strip => new(0.2)
            .noise(0.0, 2600.0, 3.5, 0.7, 0.07, 0.03)
            .noise(0.02, 5200.0, 4.0, 0.4, 0.06, 0.02)
            .hit(0.12, &[(980.0, 0.35, 0.012)])
            .wav(0.32),
        Sfx::Bin => new(0.4)
            .hit(0.0, &[(165.0, 1.0, 0.07), (390.0, 0.6, 0.05), (905.0, 0.3, 0.03)])
            .noise(0.0, 1200.0, 0.9, 0.8, 0.001, 0.02)
            .hit(0.11, &[(520.0, 0.3, 0.03), (1310.0, 0.2, 0.02)])
            .noise(0.17, 2400.0, 1.5, 0.2, 0.001, 0.015)
            .wav(0.65),
        Sfx::Back => new(0.1)
            .noise(0.0, 1100.0, 1.0, 0.8, 0.002, 0.016)
            .hit(0.0, &[(240.0, 0.6, 0.02)])
            .wav(0.35),
        Sfx::Tray => new(0.05)
            .hit(0.0, &[(1250.0, 0.7, 0.007), (2900.0, 0.4, 0.004), (420.0, 0.5, 0.01)])
            .noise(0.0, 3500.0, 1.2, 0.5, 0.0005, 0.003)
            .wav(0.26),
        Sfx::Beep => new(0.3).hit(0.0, &[(2050.0, 0.5, 0.08), (4100.0, 0.1, 0.05)]).wav(0.2),
        Sfx::Detent => new(0.04)
            .hit(0.0, &[(2100.0, 0.7, 0.005), (3900.0, 0.4, 0.003)])
            .noise(0.0, 4800.0, 1.5, 0.4, 0.0003, 0.002)
            .wav(0.2),
        // tactile dome snapping over, lower and rounder on the way back
        Sfx::ButtonDown => new(0.12)
            .noise(0.0, 3400.0, 1.4, 1.0, 0.0004, 0.004)
            .hit(0.0, &[(2480.0, 0.9, 0.007), (4150.0, 0.5, 0.005), (690.0, 0.7, 0.014), (230.0, 0.5, 0.022)])
            .wav(0.8),
        Sfx::ButtonUp => new(0.1)
            .noise(0.0, 4300.0, 1.4, 0.8, 0.0004, 0.003)
            .hit(0.0, &[(3050.0, 0.8, 0.006), (5200.0, 0.4, 0.004), (910.0, 0.5, 0.01)])
            .wav(0.5),
        Sfx::Mode => new(0.45)
            .noise(0.0, 700.0, 1.2, 0.5, 0.12, 0.08)
            .hit(0.2, &[(140.0, 0.9, 0.05), (310.0, 0.5, 0.035), (1150.0, 0.2, 0.012)])
            .noise(0.2, 1900.0, 1.0, 0.5, 0.0005, 0.008)
            .wav(0.45),
        Sfx::Pop => new(0.3)
            .noise(0.0, 1700.0, 0.7, 1.5, 0.0003, 0.02)
            .hit(0.0, &[(190.0, 0.9, 0.04), (75.0, 0.8, 0.06)])
            .noise(0.02, 6000.0, 0.8, 0.12, 0.02, 0.09)
            .wav(0.9),
        Sfx::Nope => new(0.12)
            .hit(0.0, &[(185.0, 0.8, 0.03), (277.0, 0.5, 0.025)])
            .noise(0.0, 900.0, 1.0, 0.4, 0.001, 0.012)
            .wav(0.35),
        // zzz
        Sfx::Drill => new(0.44).motor(330.0, 245.0, 0.6).noise(0.12, 3600.0, 1.2, 0.5, 0.05, 0.07).wav(0.34),
        Sfx::Saw => new(1.0).motor(190.0, 150.0, 0.6).noise(0.12, 2900.0, 0.9, 0.9, 0.12, 0.35).wav(0.42),
        Sfx::Spray => new(0.6).noise(0.0, 6200.0, 0.7, 0.8, 0.03, 0.22).noise(0.0, 2600.0, 0.8, 0.3, 0.02, 0.2).wav(0.22),
        Sfx::Sizzle => {
            let mut s = new(0.7).noise(0.0, 7600.0, 1.0, 0.5, 0.02, 0.3);
            for i in 0..14 {
                let at = 0.02 + i as f32 * 0.043 + (i * 7 % 5) as f32 * 0.006;
                s = s.noise(at, 5000.0 + (i * 13 % 7) as f32 * 500.0, 1.4, 0.5, 0.0005, 0.006);
            }
            s.wav(0.24)
        }
        Sfx::Ting => new(0.3).hit(0.0, &[(2640.0, 0.6, 0.07), (3960.0, 0.35, 0.05), (5280.0, 0.2, 0.03)]).wav(0.2),
        Sfx::Flip => new(0.6)
            .noise(0.0, 650.0, 1.1, 0.6, 0.18, 0.1)
            .hit(0.5, &[(410.0, 0.6, 0.03), (1240.0, 0.4, 0.016)])
            .noise(0.5, 2600.0, 1.2, 0.5, 0.0005, 0.007)
            .wav(0.4),
    }
}

/// 2.3 kHz piezo squeal, a whole number of cycles so the loop has no seam
fn buzz() -> AudioSource {
    let mut s = Synth::new(0.1);
    for (i, v) in s.buf.iter_mut().enumerate() {
        let p = i as f32 / RATE * 2300.0 * TAU;
        *v = p.sin() + (p * 3.0).sin() * 0.3 + (p * 5.0).sin() * 0.12;
    }
    s.encode(0.16, 1.0)
}

/// a plate getting yanked by a square wave, whole cycles again
fn reed() -> AudioSource {
    let mut s = Synth::new(0.1);
    for (i, v) in s.buf.iter_mut().enumerate() {
        let p = i as f32 / RATE * REED_HZ * TAU;
        *v = p.sin() + (p * 2.0).sin() * 0.15 + (p * 3.0).sin() * 0.33 + (p * 5.0).sin() * 0.18 + (p * 7.0).sin() * 0.08;
    }
    s.encode(0.16, 1.0)
}

pub fn setup(mut c: Commands, mut assets: ResMut<Assets<AudioSource>>) {
    let clips = ALL.iter().map(|s| assets.add(synth(*s))).collect();
    c.insert_resource(Sounds { clips, buzz: assets.add(buzz()), reed: assets.add(reed()) });
}

/// tiny pitch wobble so repeats dont sound like a machine gun
pub fn play(mut c: Commands, mut q: MessageReader<Sfx>, sounds: Res<Sounds>, mut n: Local<u32>) {
    for s in q.read() {
        *n = n.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
        let wobble = (*n >> 16) as f32 / 65535.0 - 0.5;
        let i = ALL.iter().position(|a| a == s).unwrap();
        c.spawn((
            AudioPlayer::new(sounds.clips[i].clone()),
            PlaybackSettings::DESPAWN
                .with_speed(1.0 + wobble * 0.09)
                .with_volume(Volume::Linear(0.85 + wobble * 0.2)),
        ));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sounds_are_audible_and_dont_clip() {
        for s in ALL {
            let a = synth(s);
            let peak = a.bytes[44..]
                .chunks(2)
                .map(|b| i16::from_le_bytes([b[0], b[1]]).unsigned_abs())
                .max()
                .unwrap();
            assert!((5000..32000).contains(&peak), "{s:?} peaks at {peak}");
        }
    }
}
