//! what a component is, where its legs go, and what it looks like

use crate::board::P;
use crate::gadgets::{LOGIC, logic_legs};
use crate::texture::Grain;
use crate::look::{Canvas, Look, metal, plastic, print};
use crate::models::Gadget;
use crate::shapes::{Geo, fillet};
use crate::wires;
use bevy::ecs::system::SystemParam;
use bevy::prelude::*;
use std::f32::consts::{FRAC_PI_2, PI};

#[derive(Clone, Copy, PartialEq, Debug, serde::Serialize, serde::Deserialize)]
pub enum Tint {
    Red,
    Black,
    Yellow,
    Green,
    Blue,
    White,
}

impl Tint {
    pub fn name(self) -> &'static str {
        ["red", "black", "yellow", "green", "blue", "white"][self as usize]
    }

    pub fn wire_rgb(self) -> [u8; 3] {
        [[168, 12, 14], [22, 22, 24], [226, 172, 18], [24, 128, 62], [24, 78, 180], [225, 225, 222]]
            [self as usize]
    }

    /// linear light colour of an led
    fn light(self) -> Vec3 {
        match self {
            Tint::Red => vec3(1.0, 0.035, 0.015),
            Tint::Yellow => vec3(1.0, 0.45, 0.02),
            Tint::Green => vec3(0.06, 1.0, 0.12),
            Tint::Blue => vec3(0.04, 0.16, 1.0),
            _ => vec3(0.85, 0.92, 1.0),
        }
    }

    /// forward voltage at 20 mA
    fn vf(self) -> f64 {
        match self {
            Tint::Red => 2.0,
            Tint::Yellow => 2.1,
            Tint::Green => 2.9,
            _ => 3.1,
        }
    }
}

#[derive(Clone, Copy, PartialEq, Debug, serde::Serialize, serde::Deserialize)]
pub enum Kind {
    Wire(Tint),
    Resistor(f64),
    Led(Tint),
    Button,
    Pot(f64),
    /// farads
    Ceramic(f64),
    Electro(f64),
    /// common cathode 7 segment, 1 to 4 digits
    Display(u8),
    /// middle pin goes to one side or the other
    Slide,
    Diode,
    /// active, makes its own tone
    Buzzer,
    /// passive buzzer, only a coil and a plate
    Passive,
    /// glass fuse, amps
    Fuse(f64),
    /// overvoltage protector: volts it cuts off at, seconds until it tries again
    Guard(f64, f64),
    /// c3 supermini board
    Esp32,
    Nano,
    /// 0.96" i2c screen
    Oled,
    /// 2n3904, 2n3906 and 2n7000
    Npn,
    Pnp,
    Fet,
    /// photoresistor
    Photo,
    /// common cathode, 3 leds in one
    Rgb,
    /// volts
    Zener(f64),
    /// hc-sr04
    Sonar,
    Servo,
    Motor,
    /// 555
    Timer,
    /// 74hc and this number
    Logic(u16),
}

pub fn si(v: f64, unit: &str) -> String {
    let a = v.abs();
    let (m, p) = match a {
        _ if a >= 1e6 => (1e-6, "M"),
        _ if a >= 1e3 => (1e-3, "k"),
        _ if a >= 1.0 || a == 0.0 => (1.0, ""),
        _ if a >= 0.9995e-3 => (1e3, "m"),
        _ if a >= 0.9995e-6 => (1e6, "u"),
        _ if a >= 0.9995e-9 => (1e9, "n"),
        _ => (1e12, "p"),
    };
    let s = format!("{:.2}", v * m);
    format!("{}{p}{unit}", s.trim_end_matches('0').trim_end_matches('.'))
}

impl Kind {
    pub const TRAY: [Kind; 35] = [
        Kind::Led(Tint::Red),
        Kind::Led(Tint::Yellow),
        Kind::Led(Tint::Green),
        Kind::Led(Tint::Blue),
        Kind::Led(Tint::White),
        Kind::Button,
        Kind::Resistor(220.0),
        Kind::Display(1),
        Kind::Slide,
        Kind::Pot(10_000.0),
        Kind::Wire(Tint::Red),
        Kind::Wire(Tint::Black),
        Kind::Wire(Tint::Yellow),
        Kind::Wire(Tint::Green),
        Kind::Wire(Tint::Blue),
        Kind::Ceramic(100e-9),
        Kind::Electro(10e-6),
        Kind::Npn,
        Kind::Pnp,
        Kind::Fet,
        Kind::Diode,
        Kind::Zener(5.1),
        Kind::Fuse(0.5),
        Kind::Guard(5.5, 3.0),
        Kind::Rgb,
        Kind::Photo,
        Kind::Buzzer,
        Kind::Motor,
        Kind::Servo,
        Kind::Sonar,
        Kind::Esp32,
        Kind::Nano,
        Kind::Oled,
        Kind::Timer,
        Kind::Logic(0),
    ];

    pub fn name(self) -> String {
        match self {
            Kind::Wire(t) => format!("{} wire", t.name()),
            Kind::Resistor(r) => format!("{} resistor", si(r, "Ω")),
            Kind::Led(t) => format!("{} led", t.name()),
            Kind::Button => "button".into(),
            Kind::Pot(r) => format!("{} pot", si(r, "Ω")),
            Kind::Ceramic(f) => format!("{} ceramic", si(f, "F")),
            Kind::Electro(f) => format!("{} electrolytic", si(f, "F")),
            Kind::Display(n) => format!("{n} digit display"),
            Kind::Slide => "slide switch".into(),
            Kind::Diode => "diode".into(),
            Kind::Buzzer => "active buzzer".into(),
            Kind::Passive => "passive buzzer".into(),
            Kind::Fuse(a) => format!("{} fuse", si(a, "A")),
            Kind::Guard(v, s) => format!("{} guard {}s", si(v, "V"), si(s, "")),
            Kind::Esp32 => "esp32-c3".into(),
            Kind::Nano => "arduino nano".into(),
            Kind::Oled => "oled screen".into(),
            Kind::Npn => "npn 2n3904".into(),
            Kind::Pnp => "pnp 2n3906".into(),
            Kind::Fet => "mosfet 2n7000".into(),
            Kind::Photo => "photoresistor".into(),
            Kind::Rgb => "rgb led".into(),
            Kind::Zener(v) => format!("{} zener", si(v, "V")),
            Kind::Sonar => "ultrasonic sensor".into(),
            Kind::Servo => "servo".into(),
            Kind::Motor => "motor".into(),
            Kind::Timer => "555 timer".into(),
            Kind::Logic(n) => {
                let what = match n {
                    0 => "nand",
                    2 => "nor",
                    4 => "not",
                    8 => "and",
                    14 => "schmitt not",
                    32 => "or",
                    86 => "xor",
                    _ => "shift register",
                };
                format!("74hc{n:02} {what}")
            }
        }
    }

    /// what to type for parts that come in any size
    pub fn typed_hint(self) -> Option<&'static str> {
        match self {
            Kind::Resistor(_) => Some("type ohms, like 220 or 4.7k"),
            Kind::Ceramic(_) => Some("type nF, or like 22p or 1u"),
            Kind::Electro(_) => Some("type uF, up to 4700"),
            Kind::Display(_) => Some("type 1 to 4 for digits"),
            Kind::Zener(_) => Some("type volts, 2.4 to 33"),
            Kind::Buzzer | Kind::Passive => Some("a for active, p for passive"),
            Kind::Fuse(_) => Some("type amps, like 2 or 500m"),
            Kind::Guard(..) => Some("type volts like 5.5, or seconds like 3s"),
            Kind::Logic(_) => Some("type 00 02 04 08 14 32 86 or 595"),
            _ => None,
        }
    }

    pub fn buzzes(self) -> bool {
        matches!(self, Kind::Buzzer | Kind::Passive)
    }

    /// the same thing, maybe with another value
    pub fn same(self, k: Kind) -> bool {
        std::mem::discriminant(&self) == std::mem::discriminant(&k) || self.buzzes() && k.buzzes()
    }

    /// characters its value can have
    pub fn takes(self, ch: char) -> bool {
        match self {
            Kind::Buzzer | Kind::Passive => matches!(ch, 'a' | 'p'),
            Kind::Guard(..) => matches!(ch, '0'..='9' | '.' | 'v' | 's'),
            _ => matches!(ch, '0'..='9' | '.' | 'k' | 'm' | 'u' | 'n' | 'p'),
        }
    }

    /// same part with the typed value, None if it doesnt make sense yet
    pub fn typed(self, s: &str) -> Option<Kind> {
        if self.buzzes() {
            return s.chars().last().map(|c| if c == 'p' { Kind::Passive } else { Kind::Buzzer });
        }
        if let Kind::Display(_) = self {
            return s.chars().last()?.to_digit(10).filter(|n| (1..=4).contains(n)).map(|n| Kind::Display(n as u8));
        }
        if let Kind::Logic(_) = self {
            return s.parse().ok().filter(|n| LOGIC.contains(n)).map(Kind::Logic);
        }
        let unit = s.chars().last()?;
        let num: f64 = s.trim_end_matches(|c: char| c.is_ascii_alphabetic()).parse().ok().filter(|n| *n > 0.0)?;
        let scale = match (self, unit) {
            (Kind::Resistor(_), 'k') => 1e3,
            (Kind::Resistor(_), 'm') => 1e6,
            (Kind::Fuse(_), 'm') => 1e-3,
            (Kind::Guard(v, _), 's') => return Some(Kind::Guard(v, num.clamp(0.1, 60.0))),
            (Kind::Guard(..), 'v') => 1.0,
            (Kind::Resistor(_) | Kind::Zener(_) | Kind::Fuse(_) | Kind::Guard(..), '0'..='9' | '.') => 1.0,
            (Kind::Ceramic(_) | Kind::Electro(_), 'p') => 1e-12,
            (Kind::Ceramic(_) | Kind::Electro(_), 'n') => 1e-9,
            (Kind::Ceramic(_) | Kind::Electro(_), 'u') => 1e-6,
            (Kind::Ceramic(_), '0'..='9' | '.') => 1e-9,
            (Kind::Electro(_), '0'..='9' | '.') => 1e-6,
            _ => return None,
        };
        Some(self.with(num * scale))
    }

    /// changing the value gives it different legs
    pub fn refits(self) -> bool {
        matches!(self, Kind::Display(_) | Kind::Logic(_))
    }

    /// only goes across the trench
    pub fn straddles(self) -> bool {
        matches!(self, Kind::Esp32 | Kind::Nano | Kind::Timer | Kind::Logic(_))
    }

    /// ohms, farads, volts, digits or chip number
    pub fn value(self) -> Option<f64> {
        match self {
            Kind::Resistor(v) | Kind::Ceramic(v) | Kind::Electro(v) | Kind::Zener(v) | Kind::Fuse(v) | Kind::Guard(v, _) => Some(v),
            Kind::Display(n) => Some(n as f64),
            Kind::Logic(n) => Some(n as f64),
            _ => None,
        }
    }

    pub fn with(self, v: f64) -> Kind {
        match self {
            Kind::Resistor(_) => Kind::Resistor(v.clamp(0.1, 10e6)),
            Kind::Ceramic(_) => Kind::Ceramic(v.clamp(1e-12, 10e-6)),
            Kind::Electro(_) => Kind::Electro(v.clamp(100e-9, 4700e-6)),
            Kind::Display(_) => Kind::Display(v.clamp(1.0, 4.0) as u8),
            Kind::Zener(_) => Kind::Zener(v.clamp(2.4, 33.0)),
            Kind::Fuse(_) => Kind::Fuse(v.clamp(0.05, 10.0)),
            Kind::Guard(_, s) => Kind::Guard(v.clamp(3.0, 60.0), s),
            Kind::Logic(_) => Kind::Logic(LOGIC.into_iter().rfind(|n| *n as f64 <= v).unwrap_or(0)),
            k => k,
        }
    }

    /// leg offsets in hole pitches from leg 1
    pub fn pins(self, span: i32) -> Vec<IVec2> {
        match self {
            Kind::Wire(_) => vec![],
            Kind::Resistor(_) | Kind::Diode | Kind::Zener(_) | Kind::Fuse(_) => vec![ivec2(0, 0), ivec2(span, 0)],
            Kind::Buzzer | Kind::Passive | Kind::Motor => vec![ivec2(0, 0), ivec2(3, 0)],
            Kind::Timer => dip(4),
            Kind::Logic(_) => dip(self.leg_names().len() as i32 / 2),
            // numbered like a chip: along the bottom, then back along the top
            Kind::Display(n) => {
                let half = if n <= 2 { 5 } else { 6 };
                (0..half).map(|x| ivec2(x, 0)).chain((0..half).rev().map(|x| ivec2(x, -6))).collect()
            }
            // same numbering, usb on the left
            Kind::Nano => (0..15).map(|x| ivec2(x, 0)).chain((0..15).rev().map(|x| ivec2(x, -6))).collect(),
            Kind::Esp32 => (0..8).map(|x| ivec2(x, 0)).chain((0..8).rev().map(|x| ivec2(x, -6))).collect(),
            Kind::Led(_) | Kind::Electro(_) | Kind::Photo => vec![ivec2(0, 0), ivec2(1, 0)],
            Kind::Ceramic(_) => vec![ivec2(0, 0), ivec2(2, 0)],
            // 1 and 2 are one contact, 3 and 4 the other
            Kind::Button => vec![ivec2(0, 0), ivec2(0, 3), ivec2(2, 0), ivec2(2, 3)],
            Kind::Pot(_) | Kind::Slide | Kind::Npn | Kind::Pnp | Kind::Fet | Kind::Servo | Kind::Guard(..) => vec![ivec2(0, 0), ivec2(1, 0), ivec2(2, 0)],
            Kind::Oled | Kind::Rgb | Kind::Sonar => (0..4).map(|x| ivec2(x, 0)).collect(),
        }
    }

    pub fn leg_names(self) -> &'static [&'static str] {
        match self {
            Kind::Led(_) | Kind::Electro(_) | Kind::Diode | Kind::Zener(_) | Kind::Buzzer | Kind::Passive | Kind::Motor => &["+", "-"],
            Kind::Slide => &["left", "middle", "right"],
            Kind::Display(1) => &["e", "d", "com", "c", "dp", "b", "a", "com", "f", "g"],
            Kind::Display(2) => &["e", "d", "dp", "c", "g", "b", "digit 2", "digit 1", "f", "a"],
            Kind::Display(3) => {
                &["e", "d", "dp", "c", "g", "unused", "b", "digit 3", "digit 2", "f", "a", "digit 1"]
            }
            Kind::Display(_) => {
                &["e", "d", "dp", "c", "g", "digit 4", "b", "digit 3", "digit 2", "f", "a", "digit 1"]
            }
            Kind::Nano => &crate::nano::LEGS,
            Kind::Esp32 => &["5", "6", "7", "8", "9", "10", "20", "21", "0", "1", "2", "3", "4", "3V3", "GND", "5V"],
            Kind::Oled => &["GND", "VCC", "SCL", "SDA"],
            Kind::Button => &["leg 1", "leg 2", "leg 3", "leg 4"],
            Kind::Pot(_) => &["end 1", "wiper", "end 2"],
            // flat side toward you
            Kind::Npn | Kind::Pnp => &["emitter", "base", "collector"],
            Kind::Guard(..) => &["in", "gnd", "out"],
            Kind::Fet => &["source", "gate", "drain"],
            Kind::Rgb => &["red", "-", "green", "blue"],
            Kind::Sonar => &["VCC", "Trig", "Echo", "GND"],
            // brown, red, orange
            Kind::Servo => &["-", "+", "signal"],
            Kind::Timer => &["GND", "TRIG", "OUT", "RESET", "CV", "THR", "DIS", "VCC"],
            Kind::Logic(n) => logic_legs(n),
            _ => &["1", "2"],
        }
    }

    /// pick box: center and half size, origin between the legs on the board surface
    pub fn bounds(self, span: i32) -> (Vec3, Vec3) {
        if self == Kind::Oled {
            // hangs off its pins toward you
            return (vec3(0.0, 5.0, OLED_Z), vec3(13.7, 5.0, 14.0));
        }
        if self == Kind::Sonar {
            return (vec3(0.0, 12.5, 5.8), vec3(22.8, 12.5, 7.4));
        }
        let (h, half) = match self {
            Kind::Wire(_) => (1.6, vec2(8.0, 1.2)),
            Kind::Resistor(_) | Kind::Diode | Kind::Zener(_) | Kind::Fuse(_) => (2.8, vec2(span as f32 * P * 0.5 + 0.4, 1.4)),
            Kind::Display(n) => (8.4, vec2(display_width(n) * 0.5, 9.5)),
            Kind::Esp32 => (7.0, vec2(11.6, 9.0)),
            Kind::Guard(..) => (15.0, vec2(8.0, 2.2)),
            Kind::Nano => (7.4, vec2(22.4, 9.0)),
            Kind::Oled | Kind::Sonar => unreachable!(),
            Kind::Slide => (8.0, vec2(4.4, 2.3)),
            Kind::Buzzer | Kind::Passive => (9.6, vec2(6.0, 6.0)),
            Kind::Led(_) => (10.6, vec2(2.9, 2.9)),
            Kind::Button => (5.6, vec2(3.6, 4.0)),
            Kind::Pot(_) => (14.0, vec2(5.2, 5.2)),
            Kind::Ceramic(_) => (6.5, vec2(3.0, 1.4)),
            Kind::Npn | Kind::Pnp | Kind::Fet => (9.4, vec2(2.9, 2.4)),
            Kind::Photo => (5.6, vec2(2.7, 2.7)),
            Kind::Rgb => (11.8, vec2(4.2, 2.9)),
            Kind::Timer | Kind::Logic(_) => (4.4, vec2(self.leg_names().len() as f32 * P * 0.25, 4.4)),
            Kind::Servo => (34.0, vec2(16.2, 6.4)),
            Kind::Motor => (32.0, vec2(10.0, 10.0)),
            Kind::Electro(f) if f > 50e-6 => (12.5, vec2(3.2, 3.2)),
            Kind::Electro(_) => (8.5, vec2(2.6, 2.6)),
        };
        (vec3(0.0, h * 0.5, 0.0), vec3(half.x, h * 0.5, half.y))
    }

    pub fn diode(self) -> Option<sim::Diode> {
        match self {
            Kind::Led(t) => Some(sim::Diode::from_vf(t.vf(), 0.02, 2.2, 6.0)),
            Kind::Display(_) => Some(sim::Diode::from_vf(1.9, 0.02, 2.2, 6.0)),
            // 1N4007
            Kind::Diode => Some(sim::Diode { i_max: 3.0, bv: 1000.0, ..sim::Diode::from_vf(0.75, 0.05, 1.9, 0.1) }),
            // half a watt
            Kind::Zener(v) => Some(sim::Diode { i_max: (1.0 / v).min(0.35), bv: v, ..sim::Diode::from_vf(0.75, 0.05, 1.6, 1.0) }),
            // about 25 mA at 5 V
            Kind::Buzzer => Some(sim::Diode::from_vf(5.0, 0.025, 2.0, 140.0)),
            _ => None,
        }
    }
}

/// chip legs, along the bottom then back along the top
fn dip(half: i32) -> Vec<IVec2> {
    (0..half).map(|x| ivec2(x, 0)).chain((0..half).rev().map(|x| ivec2(x, -3))).collect()
}

/// quarter turns around the vertical axis
pub fn turn(v: Vec2, rot: u8) -> Vec2 {
    (0..rot % 4).fold(v, |v, _| vec2(-v.y, v.x))
}

pub fn turn_quat(rot: u8) -> Quat {
    Quat::from_rotation_y(-(rot as f32) * FRAC_PI_2)
}

/// leg offsets from the middle of the part, in millimetres
pub fn leg_offsets(kind: Kind, span: i32, rot: u8) -> Vec<Vec2> {
    let pins: Vec<Vec2> = kind.pins(span).iter().map(|p| p.as_vec2() * P).collect();
    let mid = pins.iter().sum::<Vec2>() / pins.len().max(1) as f32;
    pins.iter().map(|p| turn(*p - mid, rot)).collect()
}

/// 4 bands, or 5 when the value needs a third digit. exactly what the real one would have
pub fn bands(ohms: f64) -> Vec<[u8; 3]> {
    const CODE: [[u8; 3]; 10] = [
        [18, 16, 16], [98, 50, 22], [190, 22, 22], [226, 104, 14], [232, 196, 24],
        [36, 128, 52], [28, 68, 176], [120, 52, 160], [120, 120, 124], [238, 238, 234],
    ];
    const GOLD: [u8; 3] = [168, 122, 40];
    const SILVER: [u8; 3] = [178, 180, 184];
    let mut exp = ohms.log10().floor() as i32 - 2;
    let mut n = (ohms / 10f64.powi(exp)).round() as usize;
    if n >= 1000 {
        (n, exp) = (n / 10, exp + 1);
    }
    let mut out = vec![CODE[n / 100 % 10], CODE[n / 10 % 10]];
    if n % 10 != 0 || exp + 1 < -2 {
        out.push(CODE[n % 10]);
    } else {
        exp += 1;
    }
    out.push(match exp {
        0..=9 => CODE[exp as usize],
        -1 => GOLD,
        _ => SILVER,
    });
    out.push(GOLD);
    out
}

fn display_width(n: u8) -> f32 {
    n as f32 * 12.6
}

/// where bar `seg` (a to g) goes in a digit, and if its upright
pub fn seg_pose(seg: usize, w: f32, h: f32) -> (Vec2, bool) {
    let (x, y, up) = [
        (0., 1., false), (1., 0.5, true), (1., -0.5, true), (0., -1., false),
        (-1., -0.5, true), (-1., 0.5, true), (0., 0., false),
    ][seg];
    // slight slant like the real ones
    (vec2(x * w * 0.5 + y * h * 0.04, y * h * 0.5), up)
}

/// circuit pieces per display: 8 leds per digit, a to g then dp
pub const SEGS: [&str; 8] = ["a", "b", "c", "d", "e", "f", "g", "dp"];

#[derive(Component)]
pub struct DisplayState {
    pub segs: Vec<Handle<StandardMaterial>>,
    pub shown: Vec<f32>,
    pub burnt: Vec<bool>,
}

#[derive(Component)]
pub struct SlideState {
    pub right: bool,
    pub lever: Entity,
}

#[derive(Component, Default)]
pub struct BuzzerState {
    pub burnt: bool,
    /// the playing sound
    pub tone: Option<Entity>,
}

#[derive(SystemParam)]
pub struct Kit<'w> {
    pub look: ResMut<'w, Look>,
    pub meshes: ResMut<'w, Assets<Mesh>>,
    pub mats: ResMut<'w, Assets<StandardMaterial>>,
    pub images: ResMut<'w, Assets<Image>>,
}

impl Kit<'_> {
    pub fn solid(&mut self, g: Geo, m: &Handle<StandardMaterial>) -> impl Bundle + use<> {
        (Mesh3d(self.meshes.add(g.mesh())), MeshMaterial3d(m.clone()))
    }

    pub fn paint(&mut self, rgb: [u8; 3]) -> Handle<StandardMaterial> {
        self.look.paint(rgb, &mut self.mats)
    }

    pub fn board(&mut self, rgb: [u8; 3]) -> Handle<StandardMaterial> {
        self.look.board(rgb, &mut self.mats)
    }

    /// one off material with a surface
    pub fn grain(&mut self, g: Grain, size: f32, m: StandardMaterial) -> Handle<StandardMaterial> {
        self.mats.add(self.look.surfaces.on(g, size, m))
    }

    pub fn wrap(&mut self, c: Canvas, r: f32) -> impl Bundle + use<> {
        crate::look::wrap(c, r, &mut self.meshes, &mut self.mats, &mut self.images)
    }

    pub fn print(&mut self, c: Canvas) -> impl Bundle + use<> {
        print(c, &mut self.meshes, &mut self.mats, &mut self.images)
    }
}

/// parts that can cook but have nothing else to show for it
#[derive(Component, Default)]
pub struct Fuse {
    pub burnt: bool,
    /// how close a resistor is to giving up, or for how long a capacitor has been abused
    pub heat: f32,
    pub smoke: f32,
    /// the bit that goes black
    pub body: Option<Entity>,
    pub charred: bool,
}

#[derive(Component)]
pub struct RgbState {
    pub lens: Handle<StandardMaterial>,
    pub light: Entity,
    /// red, green, blue, 1 is 20 mA
    pub shown: Vec3,
    pub burnt: [bool; 3],
}

/// what died, for every kind of part
#[derive(SystemParam)]
pub struct Morgue<'w, 's> {
    leds: Query<'w, 's, &'static LedState>,
    displays: Query<'w, 's, &'static DisplayState>,
    buzzers: Query<'w, 's, &'static BuzzerState>,
    oleds: Query<'w, 's, &'static OledState>,
    rgbs: Query<'w, 's, &'static RgbState>,
    gadgets: Query<'w, 's, &'static Gadget>,
    fuses: Query<'w, 's, &'static Fuse>,
}

impl Morgue<'_, '_> {
    /// one per diode inside, empty for parts that cant die
    pub fn list(&self, e: Entity) -> Vec<bool> {
        if let Ok(d) = self.displays.get(e) {
            return d.burnt.clone();
        }
        if let Ok(r) = self.rgbs.get(e) {
            return r.burnt.to_vec();
        }
        let one = [
            self.leds.get(e).map(|l| l.burnt),
            self.buzzers.get(e).map(|b| b.burnt),
            self.oleds.get(e).map(|o| o.dead),
            self.gadgets.get(e).map(|g| g.dead),
            self.fuses.get(e).map(|f| f.burnt),
        ];
        one.into_iter().flatten().next().into_iter().collect()
    }

    pub fn dead(&self, e: Entity) -> bool {
        self.list(e).contains(&true)
    }
}

#[derive(Component)]
pub struct ButtonState {
    pub down: bool,
    pub cap: Entity,
}

#[derive(Component)]
pub struct PotState {
    pub pos: f32,
    pub knob: Entity,
}

#[derive(Component)]
pub struct LedState {
    pub color: Vec3,
    pub lens: Handle<StandardMaterial>,
    /// lens colour when its off
    pub tint: LinearRgba,
    pub core: Handle<StandardMaterial>,
    pub light: Entity,
    /// 0 dark, 1 is 20 mA
    pub level: f32,
    pub shown: f32,
    pub burnt: bool,
}

/// where the usb port opens, relative to the board
pub const ESP_PORT: Vec3 = vec3(-12.2, 5.2, 0.0);

pub const NANO_PORT: Vec3 = vec3(-22.6, 5.2, 0.0);

/// power, the one on a pin, and tx and rx on an arduino
#[derive(Component)]
pub struct EspLamps {
    /// material, colour when its on, and how bright it is
    pub mats: Vec<(Handle<StandardMaterial>, LinearRgba)>,
    pub shown: [f32; 4],
}

/// middle of the screen module, its pins are near the back edge
pub const OLED_Z: f32 = 12.3;
/// texels per oled pixel
pub const DOT: usize = 4;

#[derive(Component)]
pub struct OledState {
    pub link: crate::oled::Link,
    pub mat: Handle<StandardMaterial>,
    pub shown: u32,
    pub dead: bool,
}

pub const BUTTON_CAP_Y: f32 = 4.6;
/// how far the slide lever sits from the middle
pub const SLIDE_X: f32 = 1.25;
pub const SEG_OFF: [u8; 3] = [92, 88, 86];

fn lead(pts: &[Vec3], r: f32) -> Geo {
    Geo::tube(&fillet(pts, 0.9), r, 10)
}

/// build the visuals under `root`, origin between the legs at the board surface
pub fn dress(c: &mut Commands, kit: &mut Kit, root: Entity, kind: Kind, span: i32) {
    let (tin, black, steel, alu) =
        (kit.look.tin.clone(), kit.look.black.clone(), kit.look.steel.clone(), kit.look.alu.clone());
    let put = |c: &mut Commands, b: (Mesh3d, MeshMaterial3d<StandardMaterial>), y: f32| {
        c.spawn((b, Transform::from_xyz(0.0, y, 0.0), ChildOf(root))).id()
    };
    let mesh = |kit: &mut Kit, g: Geo, m: &Handle<StandardMaterial>| {
        (Mesh3d(kit.meshes.add(g.mesh())), MeshMaterial3d(m.clone()))
    };

    match kind {
        Kind::Wire(t) => {
            let shape = wires::WireShape {
                a: vec2(-8.0, 0.0),
                b: vec2(8.0, 0.0),
                strip_a: 1.0,
                strip_b: 1.0,
                ..wires::WireShape::new(t)
            };
            let (skin, copper) = wires::geometry(&shape);
            let paint = kit.paint(t.wire_rgb());
            let copper_mat = kit.look.copper.clone();
            let b = mesh(kit, skin, &paint);
            put(c, b, 0.0);
            let b = mesh(kit, copper, &copper_mat);
            put(c, b, 0.0);
        }
        Kind::Resistor(ohms) => {
            let (x, y) = (span as f32 * P * 0.5, 1.5);
            let mut legs = Geo::default();
            for s in [-1.0, 1.0] {
                legs.add(lead(&[vec3(x * s, -4.0, 0.0), vec3(x * s, y, 0.0), vec3(1.8 * s, y, 0.0)], 0.28));
            }
            let b = mesh(kit, legs, &tin);
            put(c, b, 0.0);

            let r = |x: f32| {
                let x = x.abs();
                let bulge = 1.0 - ((x - 2.25).abs() / 0.95).min(1.0).powi(2);
                let end = if x > 2.6 { (1.0 - ((x - 2.6) / 0.6).powi(2)).max(0.0).sqrt() } else { 1.0 };
                (0.98 + 0.27 * bulge.max(0.0)) * end
            };
            let outline: Vec<(f32, f32)> = (-32..=32).map(|i| (r(i as f32 * 0.1), i as f32 * 0.1)).collect();
            let lay = Transform::from_rotation(Quat::from_rotation_z(-FRAC_PI_2));
            let body = Geo::lathe(&outline, 28).xf(lay);
            let beige = kit.look.beige.clone();
            let b = mesh(kit, body, &beige);
            let body = put(c, b, y);
            c.entity(root).insert(Fuse { body: Some(body), ..default() });

            let bands = bands(ohms);
            let at: &[f32] = if bands.len() == 4 { &[-2.2, -1.05, -0.1, 2.2] } else { &[-2.3, -1.35, -0.55, 0.25, 2.2] };
            for (x, rgb) in at.iter().copied().zip(bands) {
                let band: Vec<(f32, f32)> =
                    (0..=4).map(|i| x - 0.24 + i as f32 * 0.12).map(|x| (r(x) + 0.018, x)).collect();
                let paint = kit.paint(rgb);
                let b = mesh(kit, Geo::lathe(&band, 28).xf(lay), &paint);
                put(c, b, y);
            }
        }
        Kind::Led(t) => {
            let col = t.light();
            let base = 1.4;
            let mut metal = Geo::default();
            for x in [-P * 0.5, P * 0.5] {
                metal.add(Geo::rbox(vec3(0.5, 9.4, 0.5), 0.08).at(x, 0.7, 0.0));
            }
            // what you can see inside: the post, the anvil with its little cup, and the bond wire
            metal.add(Geo::rbox(vec3(0.75, 1.9, 0.5), 0.12).at(-1.1, 5.9, 0.0));
            metal.add(Geo::rbox(vec3(1.7, 1.2, 0.5), 0.15).at(0.62, 5.5, 0.0));
            metal.add(Geo::lathe(&[(0.45, 5.9), (0.95, 6.95), (0.85, 6.98), (0.5, 6.3), (0.0, 6.25)], 24).at(0.25, 0.0, 0.0));
            metal.add(Geo::tube(&fillet(&[vec3(-1.0, 6.8, 0.0), vec3(-0.6, 7.7, 0.0), vec3(0.25, 6.6, 0.0)], 0.5), 0.05, 6));
            let b = mesh(kit, metal, &tin);
            put(c, b, 0.0);

            let mut outline = vec![(0.0, 0.0), (2.85, 0.0), (2.95, 0.12), (2.95, 0.9), (2.82, 1.02), (2.5, 1.04)];
            outline.push((2.5, 6.1));
            for i in 1..=12 {
                let (s, k) = (i as f32 / 12.0 * FRAC_PI_2).sin_cos();
                outline.push((2.5 * k, 6.1 + 2.5 * s));
            }
            let mut lens = Geo::lathe(&outline, 40);
            // flat edge marks the negative side
            for (p, n) in lens.pos.iter_mut().zip(&mut lens.nor) {
                if p[1] < 1.03 && p[0] > 2.45 {
                    p[0] = 2.45;
                    *n = if n[1].abs() < 0.5 { [1.0, 0.0, 0.0] } else { *n };
                }
            }
            let c3 = col.map(|v| v.powf(0.62) * 0.8 + 0.01);
            let c3 = if t == Tint::White { Vec3::splat(0.93) } else { c3 };
            let lens_mat = kit.mats.add(crate::look::clear(c3, 0.1, 0.88));
            let core_mat = kit.mats.add(plastic([222, 206, 120], 0.5));
            let b = mesh(kit, lens, &lens_mat);
            let e = put(c, b, base);
            c.entity(e).insert(bevy::light::NotShadowCaster);
            // the chip itself
            let ball = Geo::lathe(&sphere(0.42), 16).at(0.25, 6.45 - base - 5.2, 0.0);
            let b = mesh(kit, ball, &core_mat);
            let e = put(c, b, base + 5.2);
            c.entity(e).insert(bevy::light::NotShadowCaster);
            let light = c
                .spawn((
                    PointLight {
                        color: Color::linear_rgb(col.x, col.y, col.z),
                        intensity: 0.0,
                        range: 160.0,
                        radius: 2.0,
                        ..default()
                    },
                    Transform::from_xyz(0.0, base + 8.8, 0.0),
                    ChildOf(root),
                ))
                .id();
            c.entity(root).insert(LedState {
                color: col,
                lens: lens_mat,
                tint: LinearRgba::new(c3.x, c3.y, c3.z, 1.0),
                core: core_mat,
                light,
                level: 0.0,
                shown: 0.0,
                burnt: false,
            });
        }
        Kind::Button => {
            let mut plastic = Geo::rbox(vec3(6.0, 3.3, 6.0), 0.3).at(0.0, 1.95, 0.0);
            for (x, z) in [(-1.0, -1.0), (1.0, -1.0), (-1.0, 1.0), (1.0, 1.0)] {
                plastic.add(Geo::lathe(&[(0.42, 0.0), (0.42, 0.15), (0.3, 0.26), (0.0, 0.28)], 14).at(x * 2.3, 3.85, z * 2.3));
            }
            let b = mesh(kit, plastic, &black);
            put(c, b, 0.0);
            let mut metal = Geo::rbox(vec3(5.9, 0.3, 5.9), 0.12).at(0.0, 3.72, 0.0);
            metal.add(Geo::lathe(&[(2.15, 0.0), (2.15, 0.22), (1.95, 0.3), (1.8, 0.3)], 32).at(0.0, 3.8, 0.0));
            for x in [-1.0, 1.0] {
                for z in [-1.0, 1.0] {
                    let (px, pz) = (x * P, z * 1.5 * P);
                    let path = [vec3(px, -3.6, pz), vec3(px, 1.0, pz), vec3(px, 1.2, z * 2.6)];
                    metal.add(Geo::tube(&fillet(&path, 0.5), 0.33, 8));
                }
            }
            let b = mesh(kit, metal, &steel);
            put(c, b, 0.0);
            let cap = Geo::lathe(&[(1.75, -2.0), (1.75, 1.05), (1.62, 1.2), (0.0, 1.22)], 32);
            let b = mesh(kit, cap, &black);
            let cap = put(c, b, BUTTON_CAP_Y);
            c.entity(root).insert(ButtonState { down: false, cap });
        }
        Kind::Pot(ohms) => {
            let mut legs = Geo::default();
            for x in [-P, 0.0, P] {
                legs.add(Geo::rbox(vec3(0.6, 5.5, 0.3), 0.08).at(x, -1.2, 0.0));
            }
            legs.add(Geo::rbox(vec3(9.7, 0.8, 9.7), 0.25).at(0.0, 5.9, 0.0));
            legs.add(Geo::lathe(&[(3.4, 6.2), (3.4, 7.4), (3.1, 7.6), (0.0, 7.6)], 32));
            let b = mesh(kit, legs, &alu);
            put(c, b, 0.0);
            let blue = kit.paint([30, 64, 128]);
            let b = mesh(kit, Geo::rbox(vec3(9.5, 5.2, 9.5), 0.4).at(0.0, 3.1, 0.0), &blue);
            put(c, b, 0.0);
            let mut ink = Canvas::new(8.0, 3.0, 40.0);
            ink.text(&format!("B{}", si(ohms, "").to_uppercase()), 4.0, 1.5, 1.5, [206, 214, 230], false);
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, 3.0, 4.77).with_rotation(Quat::from_rotation_x(FRAC_PI_2)), ChildOf(root)));
            let knob = knob(c, kit, 4.0, 5.8, 24);
            c.entity(knob).insert((Transform::from_xyz(0.0, 7.9, 0.0), ChildOf(root)));
            c.entity(root).insert(PotState { pos: 0.5, knob });
        }
        Kind::Display(n) => {
            let half = if n <= 2 { 5 } else { 6 };
            let mut legs = Geo::default();
            for i in 0..half {
                for z in [-3.0, 3.0] {
                    let x = (i as f32 - (half - 1) as f32 * 0.5) * P;
                    legs.add(Geo::rbox(vec3(0.5, 5.4, 0.3), 0.06).at(x, -1.4, z * P));
                }
            }
            let b = mesh(kit, legs, &tin);
            put(c, b, 0.0);
            let w = display_width(n);
            let shell = kit.grain(Grain::Epoxy, 1.0, plastic([214, 212, 204], 0.45));
            let b = mesh(kit, Geo::rbox(vec3(w - 0.08, 7.4, 19.0), 0.25), &shell);
            put(c, b, 4.1);
            let face = kit.grain(Grain::Smudge, 0.8, plastic([24, 24, 27], 0.3));
            let b = mesh(kit, Geo::rbox(vec3(w - 0.12, 0.5, 18.96), 0.15), &face);
            put(c, b, 7.95);
            let (dw, dh) = (6.9, 13.0);
            let bar = |len: f32| Geo::rbox(vec3(len, 0.14, 1.75), 0.06).mesh();
            let (flat, tall) = (kit.meshes.add(bar(dw - 1.0)), kit.meshes.add(bar(dh * 0.5 - 0.9)));
            let dot = kit.meshes.add(Geo::lathe(&[(0.95, 0.0), (0.95, 0.07), (0.0, 0.07)], 20).mesh());
            let mut segs = vec![];
            for d in 0..n {
                let x = (d as f32 - (n - 1) as f32 * 0.5) * 12.6 - 0.7;
                for seg in 0..8 {
                    let m = kit.mats.add(plastic(SEG_OFF, 0.5));
                    segs.push(m.clone());
                    let (shape, t) = if seg == 7 {
                        (dot.clone(), Transform::from_xyz(x + 5.4, 8.2, dh * 0.5))
                    } else {
                        let (p, up) = seg_pose(seg, dw, dh);
                        let turn = Quat::from_rotation_y(if up { FRAC_PI_2 - 0.08 } else { 0.0 });
                        (if up { tall.clone() } else { flat.clone() }, Transform::from_xyz(x + p.x, 8.22, -p.y).with_rotation(turn))
                    };
                    c.spawn((Mesh3d(shape), MeshMaterial3d(m), t, bevy::light::NotShadowCaster, ChildOf(root)));
                }
            }
            c.entity(root).insert(DisplayState { shown: vec![0.0; segs.len()], burnt: vec![false; segs.len()], segs });
        }
        Kind::Esp32 => {
            let top = 3.6;
            let mut legs = Geo::default();
            let mut spacer = Geo::default();
            for z in [-3.0, 3.0] {
                spacer.add(Geo::rbox(vec3(8.0 * P, 2.5, 2.4), 0.15).at(0.0, 1.3, z * P));
                for i in 0..8 {
                    let x = (i as f32 - 3.5) * P;
                    legs.add(Geo::rbox(vec3(0.62, 8.4, 0.62), 0.08).at(x, 0.2, z * P));
                    legs.add(Geo::lathe(&[(0.85, 0.0), (0.7, 0.35), (0.35, 0.7), (0.0, 0.75)], 14).at(x, top, z * P));
                }
            }
            let b = mesh(kit, spacer, &black);
            put(c, b, 0.0);
            let b = mesh(kit, legs, &tin);
            put(c, b, 0.0);
            let green = kit.board([14, 17, 22]);
            let b = mesh(kit, Geo::rbox(vec3(22.5, 1.0, 18.0), 0.3).at(0.0, top - 0.5, 0.0), &green);
            put(c, b, 0.0);
            // usb c, with the hole you plug into
            let mut shell = Geo::default();
            for (y, h) in [(0.18, 0.36), (3.02, 0.36)] {
                shell.add(Geo::rbox(vec3(7.3, h, 7.6), 0.15).at(0.0, y, 0.0));
            }
            for z in [-4.1, 4.1] {
                shell.add(Geo::rbox(vec3(7.3, 2.6, 0.7), 0.34).at(0.0, 1.6, z));
            }
            shell.add(Geo::rbox(vec3(0.4, 2.8, 8.4), 0.1).at(3.4, 1.6, 0.0));
            let b = mesh(kit, shell.at(ESP_PORT.x + 3.65, top, 0.0), &steel);
            put(c, b, 0.0);
            let b = mesh(kit, Geo::rbox(vec3(5.4, 0.7, 6.6), 0.2).at(ESP_PORT.x + 3.9, top + 1.6, 0.0), &black);
            put(c, b, 0.0);
            // the chip, regulator, crystal and two buttons
            let b = mesh(kit, Geo::rbox(vec3(5.0, 0.85, 5.0), 0.12).at(1.4, top + 0.42, 0.0), &black);
            put(c, b, 0.0);
            let mut small = Geo::rbox(vec3(1.5, 1.0, 2.9), 0.12).at(-3.4, top + 0.5, 3.0);
            for (x, z) in [(-2.2, -4.6), (0.6, -4.4), (3.4, -4.3), (4.9, 3.9), (1.0, 4.5)] {
                small.add(Geo::rbox(vec3(1.6, 0.5, 0.8), 0.1).at(x, top + 0.25, z));
            }
            let b = mesh(kit, small, &black);
            put(c, b, 0.0);
            let mut shiny = Geo::rbox(vec3(2.0, 0.6, 1.6), 0.15).at(5.6, top + 0.3, 1.8);
            for z in [-3.6, 3.6] {
                shiny.add(Geo::rbox(vec3(2.6, 1.0, 2.6), 0.25).at(ESP_PORT.x + 9.3, top + 0.5, z * 0.85));
            }
            let b = mesh(kit, shiny, &steel);
            put(c, b, 0.0);
            // ceramic antenna
            let red = kit.paint([176, 58, 40]);
            let b = mesh(kit, Geo::rbox(vec3(1.7, 1.1, 5.4), 0.15).at(9.7, top + 0.55, 0.0), &red);
            put(c, b, 0.0);
            let mut lamps = vec![];
            for z in [-4.4, 4.4] {
                let m = kit.mats.add(plastic([206, 206, 196], 0.4));
                let b = mesh(kit, Geo::rbox(vec3(0.9, 0.6, 1.6), 0.15).at(8.2, top + 0.3, z), &m);
                put(c, b, 0.0);
                lamps.push(m);
            }
            let mut ink = Canvas::new(22.5, 18.0, 28.0);
            let white = [214, 218, 222];
            for (i, n) in kind.leg_names().iter().enumerate() {
                let (x, z) = if i < 8 { (i as f32, 6.1) } else { (15.0 - i as f32, -6.1) };
                ink.text(n, 11.25 + (x - 3.5) * P, 9.0 + z, 0.8, white, false);
            }
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, top + 0.03, 0.0), ChildOf(root)));
            let mut ink = Canvas::new(5.0, 5.0, 40.0);
            ink.text("ESP32-C3", 2.5, 2.0, 0.55, [150, 152, 156], false);
            ink.text("FH4", 2.5, 3.1, 0.55, [150, 152, 156], false);
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(1.4, top + 0.87, 0.0), ChildOf(root)));
            let mats = lamps.into_iter().zip([LinearRgba::rgb(1.0, 0.06, 0.03), LinearRgba::rgb(0.05, 0.25, 1.0)]).collect();
            c.entity(root).insert((EspLamps { mats, shown: [0.0; 4] }, crate::laptop::Esp::default()));
        }
        Kind::Oled => {
            let top = 8.6;
            let mut legs = Geo::default();
            for i in 0..4 {
                let x = (i as f32 - 1.5) * P;
                legs.add(Geo::rbox(vec3(0.62, 13.2, 0.62), 0.08).at(x, 2.8, 0.0));
                legs.add(Geo::lathe(&[(0.85, 0.0), (0.7, 0.35), (0.35, 0.7), (0.0, 0.75)], 14).at(x, top, 0.0));
            }
            let b = mesh(kit, legs, &tin);
            put(c, b, 0.0);
            let b = mesh(kit, Geo::rbox(vec3(4.0 * P, 2.5, 2.4), 0.15).at(0.0, 6.3, 0.0), &black);
            put(c, b, 0.0);
            let blue = kit.board([18, 40, 92]);
            let b = mesh(kit, Geo::rbox(vec3(27.3, 1.1, 27.8), 0.3).at(0.0, top - 0.55, OLED_Z), &blue);
            put(c, b, 0.0);
            let glass = kit.mats.add(kit.look.surfaces.screen());
            let b = mesh(kit, Geo::rbox(vec3(26.7, 1.4, 19.2), 0.12).at(0.0, top + 0.7, OLED_Z + 1.4), &glass);
            put(c, b, 0.0);
            // flex cable under the glass, folded round the front
            let brown = kit.paint([92, 58, 26]);
            let b = mesh(kit, Geo::rbox(vec3(11.5, 0.5, 2.6), 0.2).at(0.0, top + 0.2, OLED_Z + 12.2), &brown);
            put(c, b, 0.0);
            let mut holes = Geo::default();
            for (x, z) in [(-1.0, -1.0), (1.0, -1.0), (-1.0, 1.0), (1.0, 1.0)] {
                holes.add(Geo::lathe(&[(1.9, 0.0), (1.9, 0.08), (1.1, 0.08), (1.1, 0.0)], 24).at(x * 11.6, top, OLED_Z + z * 11.8));
            }
            let gold = kit.mats.add(metal([0.86, 0.6, 0.27], 0.3));
            let b = mesh(kit, holes, &gold);
            put(c, b, 0.0);
            let mut ink = Canvas::new(27.3, 27.8, 24.0);
            for (i, n) in kind.leg_names().iter().enumerate() {
                ink.text(n, 13.65 + (i as f32 - 1.5) * P, 3.9, 0.85, [226, 230, 236], false);
            }
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, top + 0.03, OLED_Z), ChildOf(root)));

            let tex = kit.images.add(oled_picture(&[0; crate::oled::H]));
            let mat = kit.mats.add(StandardMaterial {
                emissive_texture: Some(tex),
                emissive: LinearRgba::BLACK,
                depth_bias: 200.0,
                reflectance: 0.62,
                ..plastic([3, 3, 5], 0.07)
            });
            let screen = Plane3d::new(Vec3::Y, vec2(21.74, 10.86) * 0.5);
            c.spawn((
                Mesh3d(kit.meshes.add(screen)),
                MeshMaterial3d(mat.clone()),
                Transform::from_xyz(0.0, top + 1.45, OLED_Z + 0.2),
                bevy::light::NotShadowCaster,
                ChildOf(root),
            ));
            c.entity(root).insert(OledState { link: default(), mat, shown: 0, dead: false });
        }
        Kind::Slide => {
            let mut metal = Geo::rbox(vec3(8.6, 3.6, 4.4), 0.35).at(0.0, 2.6, 0.0);
            for x in [-P, 0.0, P] {
                metal.add(Geo::rbox(vec3(0.5, 5.0, 0.4), 0.06).at(x, -1.4, 0.0));
            }
            let b = mesh(kit, metal, &steel);
            put(c, b, 0.0);
            let b = mesh(kit, Geo::rbox(vec3(5.0, 0.2, 2.2), 0.08), &black);
            put(c, b, 4.42);
            let mut lever = Geo::rbox(vec3(2.0, 3.8, 1.9), 0.25);
            for x in [-0.5, 0.0, 0.5] {
                lever.add(Geo::rbox(vec3(0.2, 0.3, 1.8), 0.05).at(x, 1.9, 0.0));
            }
            let b = mesh(kit, lever, &black);
            let lever = put(c, b, 6.0);
            c.entity(lever).insert(Transform::from_xyz(-SLIDE_X, 6.0, 0.0));
            c.entity(root).insert(SlideState { right: false, lever });
        }
        Kind::Diode => {
            let (x, y) = (span as f32 * P * 0.5, 1.6);
            let mut legs = Geo::default();
            for s in [-1.0, 1.0] {
                legs.add(lead(&[vec3(x * s, -4.0, 0.0), vec3(x * s, y, 0.0), vec3(1.8 * s, y, 0.0)], 0.36));
            }
            let b = mesh(kit, legs, &tin);
            put(c, b, 0.0);
            let lay = Transform::from_rotation(Quat::from_rotation_z(-FRAC_PI_2));
            let body = [(0.0, -2.6), (1.2, -2.6), (1.35, -2.45), (1.35, 2.45), (1.2, 2.6), (0.0, 2.6)];
            let b = mesh(kit, Geo::lathe(&body, 28).xf(lay), &black);
            put(c, b, y);
            c.entity(root).insert(Fuse::default());
            // stripe is the negative side
            let silver = kit.paint([190, 192, 196]);
            let b = mesh(kit, Geo::lathe(&[(1.37, 1.35), (1.37, 2.15)], 28).xf(lay), &silver);
            put(c, b, y);
            let mut ink = Canvas::new(1.2, 3.4, 60.0);
            ink.text("1N4007", 0.6, 1.7, 0.6, [170, 172, 176], true);
            let ink = kit.wrap(ink, 1.365);
            let up = Quat::from_rotation_z(-FRAC_PI_2) * Quat::from_rotation_y(-FRAC_PI_2 - 0.35);
            c.spawn((ink, Transform::from_xyz(-0.6, y, 0.0).with_rotation(up), ChildOf(root)));
        }
        Kind::Buzzer | Kind::Passive => {
            let mut legs = Geo::default();
            for s in [-1.5, 1.5] {
                legs.add(Geo::tube(&[vec3(P * s, -4.0, 0.0), vec3(P * s, 1.0, 0.0)], 0.3, 10));
            }
            let b = mesh(kit, legs, &tin);
            put(c, b, 0.0);
            let can = [(0.0, 0.3), (5.8, 0.3), (6.0, 0.5), (6.0, 9.1), (5.6, 9.5), (1.3, 9.5), (1.2, 9.3), (1.2, 7.0), (0.0, 7.0)];
            let b = mesh(kit, Geo::lathe(&can, 48), &black);
            put(c, b, 0.0);
            let white = kit.paint([225, 225, 222]);
            let mut plus = Geo::rbox(vec3(1.8, 0.06, 0.4), 0.02);
            plus.add(Geo::rbox(vec3(0.4, 0.06, 1.8), 0.02));
            let b = mesh(kit, plus.at(-3.6, 9.52, 0.0), &white);
            put(c, b, 0.0);
            // it can change from one to the other
            c.entity(root).remove::<crate::models::Gadget>().insert(BuzzerState::default());
            if kind == Kind::Passive {
                // the open bottom with its green board is how you tell them apart
                let green = kit.board([30, 120, 62]);
                let b = mesh(kit, Geo::lathe(&[(0.0, 0.0), (6.1, 0.0), (6.1, 0.9), (0.0, 0.9)], 48), &green);
                put(c, b, 0.0);
                c.entity(root).insert(crate::models::Gadget::default());
            }
        }
        Kind::Ceramic(f) => {
            let mut legs = Geo::default();
            for s in [-1.0, 1.0] {
                legs.add(lead(&[vec3(P * s, -4.0, 0.0), vec3(P * s, 1.4, 0.0), vec3(1.2 * s, 3.2, 0.0)], 0.25));
            }
            let b = mesh(kit, legs, &tin);
            put(c, b, 0.0);
            let disc: Vec<(f32, f32)> = sphere(2.5).iter().map(|&(r, y)| (r, y * 0.42)).collect();
            let body = Geo::lathe(&disc, 32).xf(
                Transform::from_xyz(0.0, 4.1, 0.0).with_rotation(Quat::from_rotation_x(FRAC_PI_2)),
            );
            let orange = kit.mats.add(StandardMaterial { clearcoat: 0.7, clearcoat_perceptual_roughness: 0.15, ..plastic([200, 98, 24], 0.5) });
            let b = mesh(kit, body, &orange);
            put(c, b, 0.0);
            let mut ink = Canvas::new(3.0, 1.6, 60.0);
            ink.text(&ceramic_code(f), 1.5, 0.8, 1.0, [58, 24, 10], false);
            let ink = kit.print(ink);
            c.spawn((ink, Transform::from_xyz(0.0, 4.1, 1.07).with_rotation(Quat::from_rotation_x(FRAC_PI_2)), ChildOf(root)));
        }
        Kind::Electro(f) => {
            let (r, h) = if f > 50e-6 { (3.1, 11.0) } else { (2.5, 7.0) };
            let mut legs = Geo::default();
            for s in [-1.0, 1.0] {
                legs.add(lead(&[vec3(P * 0.5 * s, -4.0, 0.0), vec3(P * 0.5 * s, 1.5, 0.0)], 0.25));
            }
            let b = mesh(kit, legs, &tin);
            put(c, b, 0.0);
            let side = |r: f32| vec![(r, 0.35), (r, 1.0), (r - 0.18, 1.25), (r - 0.18, 1.5), (r, 1.75), (r, h - 0.3)];
            let mut outline = vec![(0.0, 0.0), (r - 0.35, 0.0)];
            outline.extend(side(r));
            outline.extend([(r - 0.3, h), (r - 0.55, h)]);
            let sleeve = kit.paint([24, 34, 66]);
            let b = mesh(kit, Geo::lathe(&outline, 40), &sleeve);
            let body = put(c, b, 0.7);
            c.entity(root).insert(Fuse { body: Some(body), ..default() });
            let b = mesh(kit, Geo::lathe(&[(r - 0.55, h - 0.12), (0.0, h - 0.12)], 40), &alu);
            put(c, b, 0.7);
            let mut vent = Geo::rbox(vec3(r * 1.3, 0.05, 0.16), 0.02);
            vent.add(Geo::rbox(vec3(0.16, 0.05, r * 1.3), 0.02));
            let b = mesh(kit, vent, &black);
            put(c, b, 0.7 + h - 0.12);
            // pale stripe on the negative side
            let mut stripe = Geo::lathe(&side(r + 0.015), 60);
            stripe.idx = stripe
                .idx
                .chunks(3)
                .filter(|t| t.iter().all(|&i| stripe.pos[i as usize][0] > r * 0.86))
                .flatten()
                .copied()
                .collect();
            let pale = kit.paint([186, 194, 206]);
            let b = mesh(kit, stripe, &pale);
            put(c, b, 0.7);
            let mut ink = Canvas::new(1.4, h - 3.0, 40.0);
            for i in 0..(h / 2.8) as i32 {
                ink.rect(0.25, 1.1 + i as f32 * 2.5, 0.9, 0.3, [30, 40, 70]);
            }
            let ink = kit.wrap(ink, r + 0.03);
            c.spawn((ink, Transform::from_xyz(0.0, 0.9 + h * 0.5, 0.0).with_rotation(Quat::from_rotation_y(FRAC_PI_2)), ChildOf(root)));
            let mut ink = Canvas::new(r * 2.2, h - 3.0, 40.0);
            let mid = r * 1.1;
            ink.text(&si(f, "F"), mid, h * 0.5 - 2.2, r * 0.42, [206, 214, 228], false);
            ink.text("35V", mid, h * 0.5 - 0.5, r * 0.36, [206, 214, 228], false);
            let ink = kit.wrap(ink, r + 0.02);
            c.spawn((ink, Transform::from_xyz(0.0, 0.9 + h * 0.5, 0.0).with_rotation(Quat::from_rotation_y(-0.35)), ChildOf(root)));
        }
        _ => crate::models::dress(c, kit, root, kind, span),
    }
}

/// two digits and how many zeros, in picofarads
fn ceramic_code(farads: f64) -> String {
    let pf = farads * 1e12;
    if pf < 9.95 {
        return format!("{pf:.1}").trim_end_matches(".0").into();
    }
    let zeros = pf.log10().floor() as i32 - 1;
    let two = (pf / 10f64.powi(zeros)).round();
    if two >= 100.0 { format!("10{}", zeros + 1) } else { format!("{two}{zeros}") }
}

/// pixels with the thin gaps between them
pub fn oled_picture(rows: &[u128; crate::oled::H]) -> Image {
    use crate::oled::{H, W};
    let w = W * DOT;
    let px = (0..w * H * DOT).map(|i| {
        let (x, y) = (i % w, i / w);
        let on = rows[y / DOT] >> (x / DOT) & 1 == 1 && x % DOT > 0 && y % DOT > 0;
        if on { [255; 4] } else { [0, 0, 0, 255] }
    });
    // linear, so thin lines keep their brightness when they shrink
    crate::look::texture(w, H * DOT, px.collect(), false)
}

pub fn sphere(r: f32) -> Vec<(f32, f32)> {
    (0..=16)
        .map(|i| i as f32 / 16.0 * PI - FRAC_PI_2)
        .map(|a| ((a.cos() * r).max(0.0), a.sin() * r))
        .collect()
}

/// ribbed knob with a pointer line, pointing at -Z when unrotated
pub fn knob(c: &mut Commands, kit: &mut Kit, r: f32, h: f32, ribs: u32) -> Entity {
    let mut g = Geo::lathe(&[(r, 0.0), (r * 0.94, h * 0.9), (r * 0.86, h), (0.0, h)], 48);
    for i in 0..ribs {
        let a = i as f32 / ribs as f32 * PI * 2.0;
        g.add(
            Geo::rbox(vec3(r * 0.12, h * 0.86, r * 0.16), r * 0.04)
                .at(r * 0.97, h * 0.44, 0.0)
                .xf(Transform::from_rotation(Quat::from_rotation_y(a))),
        );
    }
    let black = kit.grain(Grain::Epoxy, 1.0, plastic([30, 31, 34], 0.5));
    let white = kit.paint([240, 240, 238]);
    let id = c.spawn((kit.solid(g, &black), Transform::default())).id();
    let line = Geo::rbox(vec3(r * 0.13, 0.1, r * 0.62), 0.03).at(0.0, h, -r * 0.5);
    c.spawn((kit.solid(line, &white), ChildOf(id)));
    id
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::board::Hole;

    #[test]
    fn every_part_fits_the_board() {
        for kind in Kind::TRAY {
            for rot in 0..4 {
                if kind.straddles() && rot % 2 == 1 {
                    continue;
                }
                let legs = leg_offsets(kind, 4, rot);
                let fits = Hole::all().any(|h| {
                    let shift = h.pos() - legs.first().copied().unwrap_or_default();
                    legs.iter().all(|l| Hole::near(*l + shift, 0.2).is_some())
                });
                assert!(fits, "{kind:?} rotated {rot}");
            }
        }
    }

    #[test]
    fn chips_fit_across_the_trench() {
        let logic = LOGIC.map(|n| (Kind::Logic(n), "e20"));
        let displays = [1, 2, 3, 4].map(|n| (Kind::Display(n), "b20"));
        for (kind, at) in logic.into_iter().chain(displays).chain([(Kind::Timer, "e20"), (Kind::Esp32, "b20"), (Kind::Nano, "b10")]) {
            assert_eq!(kind.pins(0).len(), kind.leg_names().len());
            let legs = leg_offsets(kind, 0, 0);
            let shift = Hole::parse(at).unwrap().pos() - legs[0];
            let mut nets: Vec<_> = legs.iter().map(|l| Hole::near(*l + shift, 0.2).unwrap().net()).collect();
            nets.sort();
            nets.dedup();
            assert_eq!(nets.len(), legs.len(), "legs share a strip");
        }
    }

    #[test]
    fn ceramic_codes() {
        for (f, s) in [(100e-9, "104"), (22e-12, "220"), (4.7e-9, "472"), (4.7e-12, "4.7"), (1e-6, "105")] {
            assert_eq!(ceramic_code(f), s);
        }
    }

    #[test]
    fn typed_values() {
        let r = |s| Kind::Resistor(1.0).typed(s);
        assert_eq!(r("4.7k"), Some(Kind::Resistor(4700.0)));
        assert_eq!(r("330"), Some(Kind::Resistor(330.0)));
        assert_eq!(r("1m"), Some(Kind::Resistor(1e6)));
        assert_eq!(r("0"), None);
        assert_eq!(Kind::Fuse(1.0).typed("500m"), Some(Kind::Fuse(0.5)));
        assert_eq!(Kind::Guard(5.5, 3.0).typed("12.6"), Some(Kind::Guard(12.6, 3.0)));
        assert_eq!(Kind::Guard(5.5, 3.0).typed("10s"), Some(Kind::Guard(5.5, 10.0)));
        assert_eq!(Kind::Guard(5.5, 3.0).name(), "5.5V guard 3s");
        assert_eq!(r("k"), None);
        assert_eq!(Kind::Electro(1e-6).typed("9000"), Some(Kind::Electro(4700e-6)));
        assert_eq!(Kind::Ceramic(1e-9).typed("22p").unwrap().name(), "22pF ceramic");
        assert_eq!(Kind::Display(1).typed("4"), Some(Kind::Display(4)));
        assert_eq!(Kind::Display(1).typed("7"), None);
        // every value has a colour code
        for v in [0.1, 0.47, 1.0, 4.7, 99.9, 99.99, 220.0, 4750.0, 999_999.0, 10e6] {
            assert!((4..=5).contains(&bands(v).len()));
        }
        assert_eq!(bands(220.0)[..3], [[190, 22, 22], [190, 22, 22], [98, 50, 22]]);
    }

    #[test]
    fn names() {
        assert_eq!(Kind::Resistor(220.0).name(), "220Ω resistor");
        assert_eq!(Kind::Resistor(10_000.0).name(), "10kΩ resistor");
        assert_eq!(Kind::Ceramic(100e-9).name(), "100nF ceramic");
        assert_eq!(si(0.0139, "A"), "13.9mA");
    }
}
