//! the board itself: size, holes, traces, and what is connected to what. no graphics in here.
//! everything sits on a grid of a quarter hole pitch, so chips and headers always line up

use serde::{Deserialize, Serialize};
use std::collections::HashMap;

mod network;
mod pour;
mod route;
pub use network::{MELTS, Network, Run, SQUARE, heat, rated};
pub use pour::{FINE, Pour};
pub use route::{End, NoRoute};

/// millimetres per grid step, 2.54 / 4
pub const G: f32 = 0.635;
/// a fresh board, 120 mm
pub const BLANK: i32 = 189;
/// smallest thing worth cutting, 12.7 mm
pub const SMALLEST: i32 = 20;

/// copper ring around a hole, and around a via
pub const PAD: f32 = 0.85;
pub const VIA: f32 = 0.4;
pub const HOLE: f32 = 0.5;
pub const VIA_HOLE: f32 = 0.2;
/// gap between copper that isnt connected
pub const CLEAR: f32 = 0.2;
/// copper stays this far from the edge
pub const RIM: f32 = 0.4;

pub const WIDTHS: [f32; 12] = [0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.8, 1.0, 1.5, 2.0, 3.0];
/// 10 mil, what most boards use
pub const WIDTH: f32 = 0.25;

/// grid position from the top left corner
pub type At = (i32, i32);

pub const TOP: u8 = 0;
pub const BOTTOM: u8 = 1;

/// one grid step of copper, ends in order
pub type Step = (u8, At, At);

pub fn step(layer: u8, a: At, b: At) -> Step {
    (layer, a.min(b), a.max(b))
}

pub fn apart(a: At, b: At) -> f32 {
    let (x, y) = ((a.0 - b.0) as f32, (a.1 - b.1) as f32);
    (x * x + y * y).sqrt() * G
}

#[derive(Serialize, Deserialize, Clone, Copy, PartialEq, Debug)]
pub struct Hole {
    pub at: At,
    /// small one the router made, no legs fit in it
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub via: bool,
}

impl Hole {
    pub fn pad(&self) -> f32 {
        if self.via { VIA } else { PAD }
    }
}

#[derive(Serialize, Deserialize, Clone, PartialEq, Debug)]
pub struct Trace {
    pub id: u32,
    pub width: f32,
    /// corners. the layer changes without moving at a hole
    pub path: Vec<(u8, At)>,
    /// steps that burnt away
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub burnt: Vec<Step>,
}

impl Trace {
    /// every grid step from start to end
    pub fn steps(&self) -> Vec<Step> {
        let mut out = vec![];
        for w in self.path.windows(2) {
            let ((la, a), (lb, b)) = (w[0], w[1]);
            if la != lb {
                continue;
            }
            let d = ((b.0 - a.0).signum(), (b.1 - a.1).signum());
            let mut p = a;
            while p != b {
                let q = (p.0 + d.0, p.1 + d.1);
                out.push(step(la, p, q));
                p = q;
            }
        }
        out
    }

    /// millimetres
    pub fn length(&self) -> f32 {
        self.steps().iter().map(|s| apart(s.1, s.2)).sum()
    }

    fn sane(&self, w: i32, h: i32) -> bool {
        let inside = |p: At| p.0 >= 0 && p.1 >= 0 && p.0 <= w && p.1 <= h;
        (0.1..=3.0).contains(&self.width)
            && self.path.len() > 1
            && self.path.iter().all(|p| p.0 < 2 && inside(p.1))
            && self.path.windows(2).all(|p| {
                let (x, y) = (p[1].1.0 - p[0].1.0, p[1].1.1 - p[0].1.1);
                if p[0].0 != p[1].0 { x == 0 && y == 0 } else { x == 0 || y == 0 || x.abs() == y.abs() }
            })
    }
}

#[derive(Serialize, Deserialize, Clone, PartialEq, Debug)]
pub struct Board {
    /// grid steps
    pub w: i32,
    pub h: i32,
    #[serde(default)]
    pub holes: Vec<Hole>,
    #[serde(default)]
    pub traces: Vec<Trace>,
    /// holes the copper fill connects to, top and bottom
    #[serde(default, skip_serializing_if = "no_fill")]
    pub fills: [Vec<At>; 2],
}

fn no_fill(f: &[Vec<At>; 2]) -> bool {
    f.iter().all(Vec::is_empty)
}

/// why a hole cant go somewhere
#[derive(Clone, Copy, PartialEq, Debug)]
pub enum NoHole {
    Edge,
    Hole,
    Trace,
}

impl NoHole {
    pub fn why(self) -> &'static str {
        match self {
            NoHole::Edge => "too close to the edge",
            NoHole::Hole => "too close to another hole",
            NoHole::Trace => "theres a trace in the way",
        }
    }
}

impl Board {
    pub fn new(w: i32, h: i32) -> Self {
        Self { w: w.clamp(SMALLEST, BLANK), h: h.clamp(SMALLEST, BLANK), holes: vec![], traces: vec![], fills: Default::default() }
    }

    /// drop anything a broken save file could have in it
    pub fn check(mut self) -> Self {
        (self.w, self.h) = (self.w.clamp(SMALLEST, BLANK), self.h.clamp(SMALLEST, BLANK));
        let (w, h) = (self.w, self.h);
        let mut seen = vec![];
        self.holes.retain(|o| {
            let ok = o.at.0 > 0 && o.at.1 > 0 && o.at.0 < w && o.at.1 < h && !seen.contains(&o.at);
            seen.push(o.at);
            ok
        });
        self.traces.retain(|t| t.sane(w, h));
        for f in &mut self.fills {
            let holes = &self.holes;
            f.retain(|at| holes.iter().any(|h| h.at == *at));
        }
        self
    }

    pub fn hole_at(&self, at: At) -> Option<usize> {
        self.holes.iter().position(|h| h.at == at)
    }

    /// a hole a leg fits in
    pub fn leg_hole(&self, at: At) -> bool {
        self.holes.iter().any(|h| h.at == at && !h.via)
    }

    pub fn can_drill(&self, at: At) -> Result<(), NoHole> {
        let edge = |p: i32, size: i32| (p as f32 * G).min((size - p) as f32 * G) >= PAD + RIM - 1e-3;
        if !edge(at.0, self.w) || !edge(at.1, self.h) {
            return Err(NoHole::Edge);
        }
        if self.holes.iter().any(|h| apart(h.at, at) < PAD + h.pad() + CLEAR - 1e-3) {
            return Err(NoHole::Hole);
        }
        for t in &self.traces {
            if t.steps().iter().any(|s| gap(at, s.1, s.2) < PAD + t.width * 0.5 + CLEAR - 1e-3) {
                return Err(NoHole::Trace);
            }
        }
        Ok(())
    }

    pub fn drill(&mut self, at: At) -> Result<(), NoHole> {
        self.can_drill(at)?;
        self.holes.push(Hole { at, via: false });
        Ok(())
    }

    /// lay down a route, with vias wherever it changes sides away from a hole
    pub fn lay(&mut self, path: Vec<(u8, At)>, width: f32) -> u32 {
        for w in path.windows(2) {
            if w[0].0 != w[1].0 && self.hole_at(w[0].1).is_none() {
                self.holes.push(Hole { at: w[0].1, via: true });
            }
        }
        let id = self.traces.iter().map(|t| t.id + 1).max().unwrap_or(0);
        self.traces.push(Trace { id, width, path, burnt: vec![] });
        id
    }

    /// scrape a trace off, and its vias if nothing else needs them
    pub fn scrape(&mut self, id: u32) {
        self.traces.retain(|t| t.id != id);
        let traces = &self.traces;
        self.holes.retain(|h| !h.via || traces.iter().any(|t| t.steps().iter().any(|s| s.1 == h.at || s.2 == h.at)));
    }

    /// the trace under a point in millimetres
    pub fn trace_near(&self, layer: u8, x: f32, y: f32, slack: f32) -> Option<(&Trace, Step)> {
        let mut best: Option<(f32, &Trace, Step)> = None;
        for t in &self.traces {
            for s in t.steps().into_iter().filter(|s| s.0 == layer) {
                let d = point_gap((x, y), mm(s.1), mm(s.2)) - t.width * 0.5;
                if d < slack && best.as_ref().is_none_or(|b| d < b.0) {
                    best = Some((d, t, s));
                }
            }
        }
        best.map(|b| (b.1, b.2))
    }

    /// a number per piece of connected copper, for every hole and every bit of trace
    pub fn nets(&self) -> Nets {
        let mut ids: HashMap<(u8, At), usize> = HashMap::new();
        let mut up: Vec<usize> = vec![];
        let mut id = |up: &mut Vec<usize>, k: (u8, At)| {
            *ids.entry(k).or_insert_with(|| {
                up.push(up.len());
                up.len() - 1
            })
        };
        for h in &self.holes {
            let (a, b) = (id(&mut up, (TOP, h.at)), id(&mut up, (BOTTOM, h.at)));
            join(&mut up, a, b);
        }
        for t in &self.traces {
            for s in t.steps().into_iter().filter(|s| !t.burnt.contains(s)) {
                let (a, b) = (id(&mut up, (s.0, s.1)), id(&mut up, (s.0, s.2)));
                join(&mut up, a, b);
            }
        }
        Nets { of: ids.into_iter().map(|(k, i)| (k, root(&mut up, i))).collect() }
    }
}

pub struct Nets {
    of: HashMap<(u8, At), usize>,
}

impl Nets {
    pub fn at(&self, layer: u8, at: At) -> Option<usize> {
        self.of.get(&(layer, at)).copied()
    }

    pub fn joined(&self, a: At, b: At) -> bool {
        let n = self.at(TOP, a);
        n.is_some() && n == self.at(TOP, b)
    }
}

fn root(up: &mut [usize], mut i: usize) -> usize {
    while up[i] != i {
        up[i] = up[up[i]];
        i = up[i];
    }
    i
}

fn join(up: &mut [usize], a: usize, b: usize) {
    let (a, b) = (root(up, a), root(up, b));
    up[a] = b;
}

pub fn mm(p: At) -> (f32, f32) {
    (p.0 as f32 * G, p.1 as f32 * G)
}

/// distance from a point to a line piece, millimetres
pub fn point_gap(p: (f32, f32), a: (f32, f32), b: (f32, f32)) -> f32 {
    let (dx, dy) = (b.0 - a.0, b.1 - a.1);
    let len = dx * dx + dy * dy;
    let t = if len > 0.0 { (((p.0 - a.0) * dx + (p.1 - a.1) * dy) / len).clamp(0.0, 1.0) } else { 0.0 };
    ((p.0 - a.0 - dx * t).powi(2) + (p.1 - a.1 - dy * t).powi(2)).sqrt()
}

fn gap(p: At, a: At, b: At) -> f32 {
    point_gap(mm(p), mm(a), mm(b))
}
