//! white print on the board: part outlines, names like R1, and your own text. its all lines,
//! so its sharp at any zoom and can go into manufacturing files as it is

use crate::job::{Fitted, Job, half, local};
use crate::parts::{Kind, P, leg_offsets};
use crate::shapes::Geo;
use bevy::platform::collections::HashMap;
use bevy::prelude::*;
use pcb::{At, BOTTOM, TOP};
use serde::{Deserialize, Serialize};
use std::f32::consts::{PI, TAU};

/// how thick the lines are, millimetres
pub const PEN: f32 = 0.16;
/// ink stays this far away from holes
const AWAY: f32 = 0.18;

pub type Line = Vec<Vec2>;

/// text somebody put on the board
#[derive(Serialize, Deserialize, Clone, PartialEq, Debug)]
pub struct Label {
    pub at: At,
    pub side: u8,
    pub text: String,
    /// letter height in millimetres
    pub size: f32,
    #[serde(default)]
    pub rot: u8,
}

/// strokes on a 4 by 6 grid, y goes down
fn glyph(c: char) -> &'static str {
    match c.to_ascii_uppercase() {
        '0' => "10 30 41 45 36 16 05 01 10,23 23",
        '1' => "11 20 26,16 36",
        '2' => "01 10 30 41 42 06 46",
        '3' => "01 10 30 41 42 33 44 45 36 16 05,13 33",
        '4' => "36 30 04 44",
        '5' => "40 00 02 32 43 45 36 06",
        '6' => "30 10 01 05 16 36 45 44 33 03",
        '7' => "00 40 16",
        '8' => "13 02 01 10 30 41 42 33 13 04 05 16 36 45 44 33",
        '9' => "43 13 02 01 10 30 41 45 36 16",
        'A' => "06 02 20 42 46,04 44",
        'B' => "03 00 30 41 42 33 03 06 36 45 44 33",
        'C' => "41 30 10 01 05 16 36 45",
        'D' => "00 20 42 44 26 06 00",
        'E' => "40 00 06 46,03 33",
        'F' => "40 00 06,03 33",
        'G' => "41 30 10 01 05 16 36 45 43 23",
        'H' => "00 06,40 46,03 43",
        'I' => "10 30,20 26,16 36",
        'J' => "40 45 36 16 05",
        'K' => "00 06,40 03 46",
        'L' => "00 06 46",
        'M' => "06 00 23 40 46",
        'N' => "06 00 46 40",
        'O' => "10 30 41 45 36 16 05 01 10",
        'P' => "06 00 30 41 42 33 03",
        'Q' => "10 30 41 45 36 16 05 01 10,24 46",
        'R' => "06 00 30 41 42 33 03,23 46",
        'S' => "41 30 10 01 02 13 33 44 45 36 16 05",
        'T' => "00 40,20 26",
        'U' => "00 05 16 36 45 40",
        'V' => "00 26 40",
        'W' => "00 16 23 36 40",
        'X' => "00 46,40 06",
        'Y' => "00 23 40,23 26",
        'Z' => "00 40 06 46",
        '+' => "21 25,03 43",
        '-' => "03 43",
        '.' => "26 26",
        ',' => "25 16",
        ':' => "22 22,25 25",
        '/' => "06 40",
        '_' => "06 46",
        '!' => "20 24,26 26",
        '?' => "01 10 30 41 42 23 24,26 26",
        '(' => "30 11 15 36",
        ')' => "10 31 35 16",
        '=' => "02 42,04 44",
        '#' => "10 16,30 36,02 42,04 44",
        '*' => "21 25,02 44,42 04",
        '<' => "41 03 45",
        '>' => "01 43 05",
        '\'' => "20 22",
        '"' => "10 12,30 32",
        '~' => "04 13 33 42",
        '%' => "06 40,00 11,35 46",
        '&' => "46 11 20 31 04 05 16 26 44",
        'Ω' => "06 16 03 01 10 30 41 43 36 46",
        _ => "",
    }
}

/// text around the origin, `size` is letter height
pub fn text(s: &str, size: f32) -> Vec<Line> {
    let k = size / 6.0;
    let n = s.chars().count() as f32;
    let left = -(n * 5.6 - 1.6) * 0.5;
    let mut out = vec![];
    for (i, c) in s.chars().enumerate() {
        for stroke in glyph(c).split(',').filter(|s| !s.is_empty()) {
            let at = |p: &str| {
                let b = p.as_bytes();
                (vec2(left + i as f32 * 5.6 + (b[0] - b'0') as f32, (b[1] - b'0') as f32 - 3.0)) * k
            };
            out.push(stroke.split(' ').map(at).collect());
        }
    }
    out
}

fn width(s: &str, size: f32) -> f32 {
    (s.chars().count() as f32 * 5.6 - 1.6) * size / 6.0
}

fn ring(c: Vec2, r: f32, from: f32, to: f32) -> Line {
    let n = ((to - from).abs() / TAU * 48.0).ceil() as i32;
    (0..=n).map(|i| from + (to - from) * i as f32 / n as f32).map(|a| c + vec2(a.cos(), a.sin()) * r).collect()
}

fn rect(c: Vec2, h: Vec2) -> Line {
    [vec2(-1., -1.), vec2(1., -1.), vec2(1., 1.), vec2(-1., 1.), vec2(-1., -1.)].map(|k| c + k * h).to_vec()
}

fn plus(c: Vec2) -> [Line; 2] {
    [vec![c - Vec2::X * 0.55, c + Vec2::X * 0.55], vec![c - Vec2::Y * 0.55, c + Vec2::Y * 0.55]]
}

/// outline around a part as it sits at rotation 0, and which way is which
pub fn outline(kind: Kind, span: f32) -> Vec<Line> {
    let (mid, h) = kind.bounds(span);
    let (mid, h) = (vec2(mid.x, mid.z), vec2(h.x, h.z) + 0.3);
    let legs = leg_offsets(kind, span, 0);
    let wires = |r: f32| [-1.0, 1.0].map(|s| vec![vec2(r * s, 0.0), vec2(span * 0.5 * s, 0.0)]);
    let mut out = vec![];
    match kind {
        Kind::Blank => {}
        Kind::Led(_) | Kind::Rgb => {
            // flat on the minus side
            let r = 3.2;
            let a = if kind == Kind::Rgb { 0.0 } else { 0.62 };
            out.push(ring(Vec2::ZERO, r, a, TAU - a));
            if a > 0.0 {
                out.push(vec![vec2(a.cos(), a.sin()) * r, vec2(a.cos(), -a.sin()) * r]);
                out.extend(plus(vec2(-4.3, 0.0)));
            }
        }
        Kind::Electro(f) => {
            let r = if f > 50e-6 { 3.4 } else { 2.8 };
            out.push(ring(Vec2::ZERO, r, 0.0, TAU));
            // the stripe is minus
            out.extend((-2..=2).map(|i| i as f32 * 0.42).map(|y| vec![vec2((r * r - y * y).sqrt() - 0.5, y), vec2((r * r - y * y).sqrt(), y)]));
            out.extend(plus(vec2(-r - 1.1, 0.0)));
        }
        Kind::Buzzer | Kind::Passive => {
            out.push(ring(Vec2::ZERO, 6.35, 0.0, TAU));
            out.extend(plus(vec2(-legs[1].x - 1.6, 0.0)));
        }
        Kind::Resistor(_) | Kind::Fuse(_) | Kind::Zener(_) | Kind::Diode => {
            let half = match kind {
                Kind::Resistor(_) => vec2(3.5, 1.5),
                Kind::Fuse(_) => vec2(3.6, 1.6),
                Kind::Zener(_) => vec2(2.3, 1.2),
                _ => vec2(2.9, 1.6),
            };
            out.push(rect(Vec2::ZERO, half));
            out.extend(wires(half.x));
            if matches!(kind, Kind::Zener(_) | Kind::Diode) {
                out.push(vec![vec2(half.x - 0.8, -half.y), vec2(half.x - 0.8, half.y)]);
                out.push(vec![vec2(half.x - 0.55, -half.y), vec2(half.x - 0.55, half.y)]);
            }
        }
        Kind::Ceramic(_) => out.push([ring(vec2(2.1, 0.0), 1.5, -PI * 0.5, PI * 0.5), ring(vec2(-2.1, 0.0), 1.5, PI * 0.5, PI * 1.5), vec![vec2(2.1, -1.5)]].concat()),
        Kind::Npn | Kind::Pnp | Kind::Fet => {
            // flat toward you
            let (r, a) = (2.7, 0.55);
            let mut l = ring(Vec2::ZERO, r, PI - a, TAU + a);
            l.push(l[0]);
            out.push(l);
        }
        Kind::Timer | Kind::Logic(_) => {
            let w = legs.len() as f32 * 0.25 * P;
            out.push(rect(Vec2::ZERO, vec2(w - 0.1, 2.5)));
            out.push(ring(vec2(-w + 0.1, 0.0), 0.9, -PI * 0.5, PI * 0.5));
            out.push(ring(legs[0] + vec2(-1.5, 0.0), 0.2, 0.0, TAU));
        }
        Kind::Esp32 => {
            // only corners, the legs are everywhere else
            let r = 6.6;
            for k in [vec2(-1., -1.), vec2(1., -1.), vec2(1., 1.), vec2(-1., 1.)] {
                out.push(vec![k * vec2(r, r - 1.0), k * r, k * vec2(r - 1.0, r)]);
            }
            out.push(ring(legs[0] + vec2(-1.6, 0.0), 0.2, 0.0, TAU));
            for (l, n) in legs.iter().zip(kind.leg_names()) {
                let side = l.x.abs() > l.y.abs();
                let at = if side { vec2(l.x + l.x.signum() * (1.35 + width(n, 0.8) * 0.5), l.y) } else { *l + vec2(0.0, l.y.signum() * (1.35 + width(n, 0.8) * 0.5)) };
                out.extend(text(n, 0.8).into_iter().map(|s| s.into_iter().map(|p| at + if side { p } else { vec2(p.y, -p.x) }).collect()));
            }
        }
        Kind::Reg => {
            out.push(rect(mid, h));
            // metal tab at the back
            out.push(vec![mid + vec2(-h.x, -h.y + 1.0), mid + vec2(h.x, -h.y + 1.0)]);
        }
        Kind::Terminal => {
            out.push(rect(mid, h));
            out.push(vec![mid + vec2(-h.x, h.y - 1.2), mid + vec2(h.x, h.y - 1.2)]);
        }
        _ => out.push(rect(mid, h)),
    }
    out
}

/// letter a part starts with on a real board
fn letter(k: Kind) -> &'static str {
    match k {
        Kind::Blank => "",
        Kind::Resistor(_) => "R",
        Kind::Ceramic(_) | Kind::Electro(_) => "C",
        Kind::Led(_) | Kind::Rgb | Kind::Diode | Kind::Zener(_) => "D",
        Kind::Npn | Kind::Pnp | Kind::Fet => "Q",
        Kind::Fuse(_) => "F",
        Kind::Button | Kind::Slide => "SW",
        Kind::Pot(_) => "RV",
        Kind::Terminal | Kind::Usb => "J",
        Kind::Buzzer | Kind::Passive => "BZ",
        Kind::Display(_) | Kind::Oled => "DS",
        _ => "U",
    }
}

/// R1, R2, C1 and so on, in the order they were put in
pub fn names(parts: &[Fitted]) -> HashMap<u32, String> {
    let mut order: Vec<&Fitted> = parts.iter().collect();
    order.sort_by_key(|p| p.id);
    let mut n: HashMap<&str, u32> = default();
    let mut out = HashMap::default();
    for p in order {
        let l = letter(p.kind);
        let i = n.entry(l).or_default();
        *i += 1;
        out.insert(p.id, format!("{l}{i}"));
    }
    out
}

fn bounds(lines: &[Line]) -> Rect {
    let mut r = Rect { min: Vec2::MAX, max: Vec2::MIN };
    for p in lines.iter().flatten() {
        (r.min, r.max) = (r.min.min(*p), r.max.max(*p));
    }
    r
}

/// everything printed on one side, millimetres from the middle, as seen from the top
pub fn print(job: &Job, side: u8) -> Vec<Line> {
    let Some(b) = &job.board else { return vec![] };
    let edge = half(b) - 0.35;
    let mut out: Vec<Line> = vec![];
    if side == TOP && !job.plain {
        let names = names(&job.parts);
        let mut taken: Vec<Rect> = vec![];
        let mut texts = vec![];
        for p in &job.parts {
            let pose = p.pose(b);
            let lines: Vec<Line> = outline(p.kind, p.span())
                .into_iter()
                .map(|l| l.into_iter().map(|v| pose.transform_point(vec3(v.x, 0.0, v.y))).map(|v| vec2(v.x, v.z)).collect())
                .collect();
            if !lines.is_empty() {
                taken.push(bounds(&lines));
                texts.push((bounds(&lines), &names[&p.id]));
            }
            out.extend(lines);
        }
        let pads: Vec<Rect> = b.holes.iter().map(|h| Rect::from_center_half_size(local(b, h.at), Vec2::splat(h.pad() + AWAY))).collect();
        for (r, name) in texts {
            let size = vec2(width(name, 1.2), 1.2) * 0.5;
            let (c, h) = (r.center(), r.half_size());
            // wherever theres room, above it if possible
            let spots = [vec2(0.0, -1.0), vec2(0.0, 1.0), vec2(1.0, 0.0), vec2(-1.0, 0.0), vec2(-1.0, -1.0), vec2(1.0, -1.0), vec2(1.0, 1.0), vec2(-1.0, 1.0)]
                .map(|k| c + k * (h + size + 0.45) - vec2(0.0, if k.x != 0.0 && k.y != 0.0 { k.y * (size.y * 2.0 + 0.45) } else { 0.0 }));
            let free = |at: &Vec2| {
                let me = Rect::from_center_half_size(*at, size + 0.15);
                me.min.cmpge(-edge).all() && me.max.cmple(edge).all() && !taken.iter().chain(&pads).any(|t| !t.intersect(me).is_empty())
            };
            let at = spots.iter().copied().find(free).unwrap_or(c);
            taken.push(Rect::from_center_half_size(at, size));
            out.extend(text(name, 1.2).into_iter().map(|l| l.into_iter().map(|p| p + at).collect()));
        }
    }
    for l in job.labels.iter().filter(|l| l.side == side) {
        out.extend(place(b, l));
    }
    clip(out, &|p| p.abs().cmple(edge).all() && b.holes.iter().all(|h| local(b, h.at).distance(p) > h.pad() + AWAY))
}

/// lines of one text on the board
pub fn place(b: &pcb::Board, l: &Label) -> Vec<Line> {
    let at = local(b, l.at);
    let turn = Vec2::from_angle(l.rot as f32 * -PI * 0.5);
    // reads right once the board is turned over
    let flip = if l.side == BOTTOM { vec2(-1.0, 1.0) } else { Vec2::ONE };
    text(&l.text, l.size).into_iter().map(|s| s.into_iter().map(|p| at + turn.rotate(p) * flip).collect()).collect()
}

/// cut lines where they arent allowed
fn clip(lines: Vec<Line>, ok: &dyn Fn(Vec2) -> bool) -> Vec<Line> {
    let mut out = vec![];
    for l in lines {
        if l.iter().all(|p| *p == l[0]) {
            out.extend(ok(l[0]).then_some(l));
            continue;
        }
        let mut now: Line = vec![];
        for w in l.windows(2) {
            let n = (w[0].distance(w[1]) / 0.12).ceil().max(1.0) as i32;
            let mut last = None;
            for i in 0..=n {
                let p = w[0].lerp(w[1], i as f32 / n as f32);
                if !ok(p) {
                    now.extend(last.take());
                    if now.len() > 1 {
                        out.push(std::mem::take(&mut now));
                    }
                    now.clear();
                } else if now.is_empty() || i == n {
                    if now.last() != Some(&p) {
                        now.push(p);
                    }
                    last = None;
                } else {
                    last = Some(p);
                }
            }
        }
        if now.len() > 1 {
            out.push(now);
        }
    }
    out
}

/// flat lines with round ends
pub fn mesh(lines: &[Line], y: f32, up: f32) -> Geo {
    let mut g = Geo::default();
    let r = PEN * 0.5;
    let n = Vec3::Y * up;
    let tri = |g: &mut Geo, a: u32, b: u32, c: u32| g.idx.extend(if up > 0.0 { [a, b, c] } else { [a, c, b] });
    for l in lines {
        for w in l.windows(2) {
            let d = (w[1] - w[0]).normalize_or_zero();
            let s = d.perp() * r;
            let v = [w[0] - s, w[1] - s, w[1] + s, w[0] + s].map(|p| g.vert(vec3(p.x, y, p.y), n, Vec2::ZERO));
            tri(&mut g, v[0], v[2], v[1]);
            tri(&mut g, v[0], v[3], v[2]);
        }
        for p in l {
            let mid = g.vert(vec3(p.x, y, p.y), n, Vec2::ZERO);
            for i in 0..8 {
                let a = i as f32 / 8.0 * TAU;
                g.vert(vec3(p.x + a.cos() * r, y, p.y + a.sin() * r), n, Vec2::ZERO);
            }
            for i in 0..8 {
                tri(&mut g, mid, mid + 1 + (i + 1) % 8, mid + 1 + i);
            }
        }
    }
    g
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::parts::SPAN;

    #[test]
    fn every_part_has_a_print() {
        for k in Kind::TRAY.into_iter().filter(|k| *k != Kind::Blank) {
            let lines = outline(k, SPAN);
            assert!(!lines.is_empty() && lines.iter().all(|l| l.len() > 1), "{k:?}");
            let b = bounds(&lines);
            assert!(b.size().max_element() < 45.0 && b.size().min_element() > 1.5, "{k:?} {b:?}");
            assert!(!letter(k).is_empty());
        }
    }

    #[test]
    fn ink_stays_off_the_pads_and_faces_you() {
        let mut job = crate::play::tests::computer(true);
        job.labels.push(Label { at: (60, 90), side: TOP, text: "hello 123".into(), size: 2.0, rot: 0 });
        job.labels.push(Label { at: (60, 90), side: BOTTOM, text: "back".into(), size: 2.0, rot: 1 });
        let b = job.board.clone().unwrap();
        for (side, up) in [(TOP, 1.0), (BOTTOM, -1.0)] {
            let lines = print(&job, side);
            assert!(lines.len() > 3);
            for p in lines.iter().flatten() {
                assert!(b.holes.iter().all(|h| local(&b, h.at).distance(*p) > h.pad() + 0.1));
                assert!(p.abs().cmple(half(&b)).all());
            }
            let g = mesh(&lines, 0.0, up);
            for t in g.idx.chunks(3) {
                let p = |i: usize| Vec3::from(g.pos[t[i] as usize]);
                assert!((p(1) - p(0)).cross(p(2) - p(0)).y * up > -1e-5);
            }
        }
        let n = names(&job.parts);
        let mut all: Vec<&String> = n.values().collect();
        all.sort();
        assert_eq!(all, ["C1", "D1", "DS1", "F1", "J1", "R1", "R2", "R3", "R4", "U1", "U2"]);
    }
}
