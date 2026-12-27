//! copper fill. floods one side of the board, stays clear of everything that isnt part of it,
//! and drops the bits nothing connects to

use crate::*;

/// cells per grid step
pub const FINE: i32 = 4;
/// a bit more than between traces, like most boards
const AWAY: f32 = 0.25;
/// gap around its own pads, so they still solder, and the four bridges across it
const RELIEF: f32 = 0.25;
const SPOKE: f32 = 0.45;

pub struct Pour {
    pub w: usize,
    pub h: usize,
    pub on: Vec<bool>,
    /// holes that ended up in the same piece of copper
    pub groups: Vec<Vec<At>>,
}

impl Board {
    /// add a hole to the fill on a side, or take it out again
    pub fn fill(&mut self, side: u8, at: At) -> bool {
        let f = &mut self.fills[side as usize];
        if let Some(i) = f.iter().position(|h| *h == at) {
            f.remove(i);
            return false;
        }
        f.push(at);
        true
    }

    pub fn pour(&self, side: u8) -> Option<Pour> {
        let seeds: Vec<At> = self.fills[side as usize].iter().copied().filter(|s| self.hole_at(*s).is_some()).collect();
        if seeds.is_empty() {
            return None;
        }
        let nets = self.nets();
        let mine: Vec<usize> = seeds.iter().filter_map(|s| nets.at(side, *s)).collect();
        let own = |at: At| nets.at(side, at).is_some_and(|n| mine.contains(&n));

        let cell = G / FINE as f32;
        let (w, h) = ((self.w * FINE) as usize + 1, (self.h * FINE) as usize + 1);
        let rim = (RIM / cell).ceil() as usize;
        let mut on: Vec<bool> = (0..w * h).map(|i| { let (x, y) = (i % w, i / w); x.min(y).min(w - 1 - x).min(h - 1 - y) >= rim }).collect();
        // everything closer than r to a line piece
        let mut paint = |a: At, b: At, r: f32, f: &mut dyn FnMut(f32, f32) -> Option<bool>| {
            let (a, b) = (mm(a), mm(b));
            let lo = |p: f32, q: f32| (((p.min(q) - r) / cell).floor().max(0.0)) as usize;
            let hi = |p: f32, q: f32, n: usize| (((p.max(q) + r) / cell).ceil() as usize).min(n - 1);
            for y in lo(a.1, b.1)..=hi(a.1, b.1, h) {
                for x in lo(a.0, b.0)..=hi(a.0, b.0, w) {
                    let p = (x as f32 * cell, y as f32 * cell);
                    if point_gap(p, a, b) < r
                        && let Some(v) = f(p.0 - a.0, p.1 - a.1)
                    {
                        on[y * w + x] = v;
                    }
                }
            }
        };
        for t in &self.traces {
            for s in t.steps().into_iter().filter(|s| s.0 == side && !own(s.1)) {
                paint(s.1, s.2, t.width * 0.5 + AWAY, &mut |_, _| Some(false));
            }
        }
        for o in &self.holes {
            if own(o.at) {
                if !o.via {
                    let gap = o.pad() + RELIEF;
                    paint(o.at, o.at, gap, &mut |x, y| ((x * x + y * y).sqrt() > o.pad() && x.abs().min(y.abs()) > SPOKE * 0.5).then_some(false));
                }
            } else {
                paint(o.at, o.at, o.pad() + AWAY, &mut |_, _| Some(false));
            }
        }

        // only keep what can be reached from a hole
        let mut group = vec![0u32; w * h];
        let mut groups: Vec<Vec<At>> = vec![];
        let mut todo = vec![];
        for s in &seeds {
            let i = (s.1 * FINE) as usize * w + (s.0 * FINE) as usize;
            if !on.get(i).copied().unwrap_or(false) {
                continue;
            }
            if group[i] > 0 {
                groups[group[i] as usize - 1].push(*s);
                continue;
            }
            groups.push(vec![*s]);
            let n = groups.len() as u32;
            group[i] = n;
            todo.push(i);
            while let Some(i) = todo.pop() {
                let (x, y) = (i % w, i / w);
                let next = [(x > 0).then(|| i - 1), (x + 1 < w).then_some(i + 1), (y > 0).then(|| i - w), (y + 1 < h).then_some(i + w)];
                for j in next.into_iter().flatten() {
                    if on[j] && group[j] == 0 {
                        group[j] = n;
                        todo.push(j);
                    }
                }
            }
        }
        on.iter_mut().zip(&group).for_each(|(o, g)| *o = *g > 0);
        Some(Pour { w, h, on, groups })
    }
}
