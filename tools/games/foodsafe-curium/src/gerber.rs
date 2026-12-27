//! files a board house can make the board from, all in one zip

use crate::job::{Job, half};
use crate::silk::{PEN, print};
use bevy::prelude::*;
use pcb::{BOTTOM, FINE, G, TOP, mm};
use std::fmt::Write;
use std::path::PathBuf;

/// drilled radius
fn bore(h: &pcb::Hole) -> f32 {
    if h.via { pcb::VIA_HOLE } else { pcb::HOLE }
}
/// mask stays this far off the pads
const OPEN: f32 = 0.05;

struct Layer {
    s: String,
    tools: Vec<f32>,
    now: usize,
    h: f32,
}

impl Layer {
    fn new(what: &str, dark: bool, h: f32) -> Self {
        let pol = if dark { "Positive" } else { "Negative" };
        let s = format!("%TF.GenerationSoftware,foodsafe curium*%\n%TF.FileFunction,{what}*%\n%TF.FilePolarity,{pol}*%\n%FSLAX46Y46*%\n%MOMM*%\n%LPD*%\nG01*\n");
        Self { s, tools: vec![], now: 0, h }
    }

    /// round pen of this size
    fn pen(&mut self, d: f32) {
        let i = self.tools.iter().position(|t| (t - d).abs() < 1e-4).unwrap_or_else(|| {
            self.tools.push(d);
            writeln!(self.s, "%ADD{}C,{d:.4}*%", self.tools.len() + 9).unwrap();
            self.tools.len() - 1
        });
        if self.now != i + 10 {
            self.now = i + 10;
            writeln!(self.s, "D{}*", self.now).unwrap();
        }
    }

    /// from the top left corner, gerber counts from the bottom
    fn go(&mut self, x: f32, y: f32, d: u8) {
        let n = |v: f32| (v as f64 * 1e6).round() as i64;
        writeln!(self.s, "X{}Y{}D0{d}*", n(x), n(self.h - y)).unwrap();
    }

    fn line(&mut self, pts: &[(f32, f32)]) {
        self.go(pts[0].0, pts[0].1, 2);
        pts[1..].iter().for_each(|p| self.go(p.0, p.1, 1));
    }

    fn end(mut self) -> Vec<u8> {
        self.s += "M02*\n";
        self.s.into_bytes()
    }
}

fn copper(b: &pcb::Board, side: u8, h: f32) -> Vec<u8> {
    let mut l = Layer::new(if side == TOP { "Copper,L1,Top" } else { "Copper,L2,Bot" }, true, h);
    if let Some(p) = b.pour(side) {
        // rows of the fill, joined up where they are the same
        let cell = G / FINE as f32;
        let mut open: Vec<(usize, usize, usize)> = vec![];
        let mut done = vec![];
        for y in 0..=p.h {
            let mut runs = vec![];
            let mut x = 0;
            while y < p.h && x < p.w {
                let from = x;
                while x < p.w && p.on[y * p.w + x] {
                    x += 1;
                }
                if x > from {
                    runs.push((from, x - 1));
                }
                x += 1;
            }
            open.retain(|o| {
                let same = runs.contains(&(o.0, o.1));
                if !same {
                    done.push((*o, y - 1));
                }
                same
            });
            for r in runs {
                if !open.iter().any(|o| (o.0, o.1) == r) {
                    open.push((r.0, r.1, y));
                }
            }
        }
        for ((a, b, top), bottom) in done {
            let e = cell * 0.52;
            let (x0, x1, y0, y1) = (a as f32 * cell - e, b as f32 * cell + e, top as f32 * cell - e, bottom as f32 * cell + e);
            l.s += "G36*\n";
            l.line(&[(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]);
            l.s += "G37*\n";
        }
    }
    for t in &b.traces {
        l.pen(t.width);
        for w in t.path.windows(2).filter(|w| w[0].0 == side && w[1].0 == side) {
            l.line(&[mm(w[0].1), mm(w[1].1)]);
        }
    }
    for o in &b.holes {
        l.pen(o.pad() * 2.0);
        let p = mm(o.at);
        l.go(p.0, p.1, 3);
    }
    l.end()
}

pub fn files(job: &Job) -> Vec<(&'static str, Vec<u8>)> {
    let Some(b) = &job.board else { return vec![] };
    let (w, h) = mm((b.w, b.h));
    let mask = |side: u8| {
        let mut l = Layer::new(if side == TOP { "Soldermask,Top" } else { "Soldermask,Bot" }, false, h);
        for o in b.holes.iter().filter(|o| !o.via) {
            l.pen((o.pad() + OPEN) * 2.0);
            let p = mm(o.at);
            l.go(p.0, p.1, 3);
        }
        l.end()
    };
    let silk = |side: u8| {
        let mut l = Layer::new(if side == TOP { "Legend,Top" } else { "Legend,Bot" }, true, h);
        let c = half(b);
        l.pen(PEN);
        for line in print(job, side) {
            l.line(&line.iter().map(|p| (p.x + c.x, p.y + c.y)).collect::<Vec<_>>());
        }
        l.end()
    };
    let mut edge = Layer::new("Profile,NP", true, h);
    edge.pen(0.1);
    edge.line(&[(0.0, 0.0), (w, 0.0), (w, h), (0.0, h), (0.0, 0.0)]);

    let mut drill = String::from("M48\nFMAT,2\nMETRIC,TZ\nG90\n");
    let mut sizes: Vec<f32> = b.holes.iter().map(bore).collect();
    sizes.sort_by(f32::total_cmp);
    sizes.dedup();
    for (i, r) in sizes.iter().enumerate() {
        writeln!(drill, "T{}C{:.3}", i + 1, r * 2.0).unwrap();
    }
    drill += "%\nG05\n";
    for (i, r) in sizes.iter().enumerate() {
        writeln!(drill, "T{}", i + 1).unwrap();
        for o in b.holes.iter().filter(|o| bore(o) == *r) {
            let p = mm(o.at);
            writeln!(drill, "X{:.3}Y{:.3}", p.0, h - p.1).unwrap();
        }
    }
    drill += "T0\nM30\n";
    vec![
        ("board-F_Cu.gtl", copper(b, TOP, h)),
        ("board-B_Cu.gbl", copper(b, BOTTOM, h)),
        ("board-F_Mask.gts", mask(TOP)),
        ("board-B_Mask.gbs", mask(BOTTOM)),
        ("board-F_Silkscreen.gto", silk(TOP)),
        ("board-B_Silkscreen.gbo", silk(BOTTOM)),
        ("board-Edge_Cuts.gm1", edge.end()),
        ("board.drl", drill.into_bytes()),
    ]
}

fn crc(data: &[u8]) -> u32 {
    !data.iter().fold(!0u32, |c, b| (0..8).fold(c ^ *b as u32, |c, _| if c & 1 == 1 { c >> 1 ^ 0xedb8_8320 } else { c >> 1 }))
}

/// zip without squeezing anything
fn zip(files: &[(&str, Vec<u8>)]) -> Vec<u8> {
    let (mut out, mut list) = (vec![], vec![]);
    for (name, data) in files {
        let at = out.len() as u32;
        let mut head = vec![];
        head.extend([20u16, 0, 0, 0, 0x21].iter().flat_map(|v| v.to_le_bytes()));
        head.extend([crc(data), data.len() as u32, data.len() as u32].iter().flat_map(|v| v.to_le_bytes()));
        head.extend([name.len() as u16, 0].iter().flat_map(|v| v.to_le_bytes()));
        out.extend(b"PK\x03\x04");
        out.extend(&head);
        out.extend(name.as_bytes());
        out.extend(data);
        list.extend(b"PK\x01\x02\x14\x00");
        list.extend(&head);
        list.extend([0u8; 10]);
        list.extend(at.to_le_bytes());
        list.extend(name.as_bytes());
    }
    let (at, n) = (out.len() as u32, files.len() as u16);
    out.extend(&list);
    out.extend(b"PK\x05\x06\x00\x00\x00\x00");
    out.extend([n, n].iter().flat_map(|v| v.to_le_bytes()));
    out.extend([list.len() as u32, at].iter().flat_map(|v| v.to_le_bytes()));
    out.extend([0, 0]);
    out
}

/// next to the saves folder
pub fn export(job: &Job, name: &str) -> std::io::Result<PathBuf> {
    let dir = crate::saves::folder().parent().map(|p| p.join("gerbers")).unwrap_or_default();
    std::fs::create_dir_all(&dir)?;
    let safe: String = name.chars().map(|c| if c.is_alphanumeric() || " -_".contains(c) { c } else { '_' }).collect();
    let path = dir.join(format!("{}.zip", if safe.trim().is_empty() { "board" } else { safe.trim() }));
    std::fs::write(&path, zip(&files(job)))?;
    Ok(path)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn crc_matches_the_known_one() {
        assert_eq!(crc(b"123456789"), 0xcbf4_3926);
    }

    #[test]
    fn writes_every_layer() {
        let mut job = crate::play::tests::computer(true);
        let b = job.board.as_mut().unwrap();
        let at = b.holes[0].at;
        b.fill(TOP, at);
        let f = files(&job);
        assert_eq!(f.len(), 8);
        let text = |n: usize| String::from_utf8(f[n].1.clone()).unwrap();
        let b = job.board.as_ref().unwrap();
        assert_eq!(text(0).matches("D03*").count(), b.holes.len());
        assert!(text(0).contains("G36*"));
        assert_eq!(text(7).matches("\nX").count(), b.holes.len());
        assert!((0..7).all(|i| text(i).ends_with("M02*\n")));
        // for looking at it with other tools
        if let Ok(p) = std::env::var("GERBER") {
            std::fs::write(p, zip(&f)).unwrap();
        }
    }
}
