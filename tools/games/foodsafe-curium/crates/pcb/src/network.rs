//! turns copper into resistors. a run of trace with nothing branching off it is one resistor,
//! no matter how many bends it has, so big boards stay cheap to simulate

use crate::*;

/// ohms per square of 1 oz copper, 35 um thick
pub const SQUARE: f64 = 1.72e-8 / 35e-6;
/// copper gives up around here, the board under it long before
pub const MELTS: f64 = 350.0;

/// a piece of trace between two places where something else connects
#[derive(Clone, Debug)]
pub struct Run {
    pub a: usize,
    pub b: usize,
    pub ohms: f64,
    /// thinnest spot, that one burns first
    pub width: f32,
    /// in order, a to b
    pub steps: Vec<Step>,
    /// where a is
    pub from: At,
}

impl Run {
    /// every point on the way from a to b
    pub fn path(&self) -> Vec<(u8, At)> {
        let mut at = self.from;
        let mut out = vec![(self.steps.first().map_or(TOP, |s| s.0), at)];
        for s in &self.steps {
            at = if s.1 == at { s.2 } else { s.1 };
            out.push((s.0, at));
        }
        out
    }

    /// degrees above the room at this current, ipc-2221 for traces on the outside
    pub fn heat(&self, amps: f64) -> f64 {
        heat(self.width, amps)
    }
}

pub fn heat(width: f32, amps: f64) -> f64 {
    // the formula wants square mils
    let area = width as f64 * 0.035 / (0.0254 * 0.0254);
    (amps.abs() / (0.048 * area.powf(0.725))).powf(1.0 / 0.44)
}

/// amps for a 10 degree rise
pub fn rated(width: f32) -> f64 {
    let area = width as f64 * 0.035 / (0.0254 * 0.0254);
    0.048 * 10f64.powf(0.44) * area.powf(0.725)
}

#[derive(Default, Clone, Debug)]
pub struct Network {
    pub nodes: usize,
    /// node of every hole on the board
    pub hole: Vec<usize>,
    pub runs: Vec<Run>,
    pub run_at: HashMap<Step, usize>,
}

impl Board {
    pub fn network(&self) -> Network {
        // same step sprayed twice counts once, with the wider one
        let mut width: HashMap<Step, f32> = HashMap::new();
        let mut order = vec![];
        for t in &self.traces {
            for s in t.steps().into_iter().filter(|s| !t.burnt.contains(s)) {
                width.entry(s).and_modify(|w| *w = w.max(t.width)).or_insert_with(|| {
                    order.push(s);
                    t.width
                });
            }
        }
        // a hole is one point on both sides
        type Key = (u8, At);
        let holes: HashMap<At, usize> = self.holes.iter().enumerate().map(|(i, h)| (h.at, i)).collect();
        let key = |l: u8, p: At| -> Key { if holes.contains_key(&p) { (2, p) } else { (l, p) } };
        let mut touch: HashMap<Key, Vec<Step>> = HashMap::new();
        for s in &order {
            touch.entry(key(s.0, s.1)).or_default().push(*s);
            touch.entry(key(s.0, s.2)).or_default().push(*s);
        }
        let mut n = Network { nodes: self.holes.len(), hole: (0..self.holes.len()).collect(), ..Default::default() };
        let mut ids: HashMap<Key, usize> = self.holes.iter().enumerate().map(|(i, h)| ((2, h.at), i)).collect();
        // a via in the middle of a trace is just more trace
        let stop = |k: &Key| touch[k].len() != 2 || (k.0 == 2 && !self.holes[holes[&k.1]].via);
        let mut done: std::collections::HashSet<Step> = Default::default();
        for s in &order {
            for (from, first) in [(key(s.0, s.1), s), (key(s.0, s.2), s)] {
                if done.contains(first) || !stop(&from) {
                    continue;
                }
                let mut run = Run { a: 0, b: 0, ohms: 0.0, width: f32::INFINITY, steps: vec![], from: from.1 };
                let (mut at, mut next) = (from, *first);
                loop {
                    done.insert(next);
                    let w = width[&next];
                    run.ohms += SQUARE * (apart(next.1, next.2) / w) as f64;
                    run.width = run.width.min(w);
                    run.steps.push(next);
                    let (p, q) = (key(next.0, next.1), key(next.0, next.2));
                    at = if at == p { q } else { p };
                    if stop(&at) {
                        break;
                    }
                    match touch[&at].iter().find(|t| !done.contains(*t)) {
                        Some(t) => next = *t,
                        None => break,
                    }
                }
                let mut node = |k: Key| {
                    *ids.entry(k).or_insert_with(|| {
                        n.nodes += 1;
                        n.nodes - 1
                    })
                };
                (run.a, run.b) = (node(from), node(at));
                for s in &run.steps {
                    n.run_at.insert(*s, n.runs.len());
                }
                n.runs.push(run);
            }
        }
        // a fill is so wide it might as well be one point
        for side in [TOP, BOTTOM] {
            for g in self.pour(side).into_iter().flat_map(|p| p.groups) {
                let nodes: Vec<usize> = g.iter().filter_map(|at| Some(n.hole[*holes.get(at)?])).collect();
                let Some(&to) = nodes.first() else { continue };
                let swap = |i: &mut usize| {
                    if nodes.contains(i) {
                        *i = to;
                    }
                };
                n.hole.iter_mut().for_each(swap);
                n.runs.iter_mut().for_each(|r| {
                    swap(&mut r.a);
                    swap(&mut r.b);
                });
            }
        }
        n
    }
}
