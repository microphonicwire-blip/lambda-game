//! finds the way for a trace: 45 degree bends, stays clear of other copper, and only dives to
//! the other side when going around costs more than a via

use crate::*;
use std::cmp::Ordering;
use std::collections::BinaryHeap;

/// what a via costs in grid steps, about 10 mm of trace
const DIVE: f32 = 16.0;
/// leaving or reaching a hole on the far side. its free in real life, but you asked for this side
const FAR: f32 = 8.0;
/// small push towards fewer bends
const BEND: f32 = 0.35;

const DIRS: [At; 8] = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)];
const ANY: usize = 8;

/// where a trace starts or ends
#[derive(Clone, Copy, PartialEq, Debug)]
pub enum End {
    /// both sides
    Hole(At),
    /// one side only, on copper or on bare board
    Spot(u8, At),
}

impl End {
    pub fn at(self) -> At {
        match self {
            End::Hole(a) | End::Spot(_, a) => a,
        }
    }

    fn on(self, layer: u8) -> bool {
        match self {
            End::Hole(_) => true,
            End::Spot(l, _) => l == layer,
        }
    }
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum NoRoute {
    /// already the same copper
    Joined,
    /// the end is on top of something else
    Taken,
    Blocked,
}

impl NoRoute {
    pub fn why(self) -> &'static str {
        match self {
            NoRoute::Joined => "already connected",
            NoRoute::Taken => "too close to something else",
            NoRoute::Blocked => "no way through, try a thinner trace",
        }
    }
}

#[derive(PartialEq)]
struct Open {
    f: f32,
    g: f32,
    i: usize,
}

impl Eq for Open {}
impl Ord for Open {
    fn cmp(&self, o: &Self) -> Ordering {
        // smallest first, the one closest to done wins a tie
        o.f.total_cmp(&self.f).then(self.g.total_cmp(&o.g)).then(o.i.cmp(&self.i))
    }
}
impl PartialOrd for Open {
    fn partial_cmp(&self, o: &Self) -> Option<Ordering> {
        Some(self.cmp(o))
    }
}

/// where the middle of something `r` wide each way cant go. twice as fine as the grid, so
/// diagonals cant sneak between two points
struct Walls {
    w: usize,
    h: usize,
    no: [Vec<bool>; 2],
}

impl Walls {
    fn new(b: &Board, r: f32) -> Self {
        let (w, h) = (b.w as usize * 2 + 1, b.h as usize * 2 + 1);
        let mut no = vec![false; w * h];
        for y in 0..h {
            for x in 0..w {
                let edge = x.min(y).min(w - 1 - x).min(h - 1 - y) as f32 * G * 0.5;
                no[y * w + x] = edge < r + RIM - 1e-3;
            }
        }
        Self { w, h, no: [no.clone(), no] }
    }

    /// everything closer than `r` to a line piece
    fn add(&mut self, layer: u8, a: At, b: At, r: f32) {
        let half = G * 0.5;
        let grow = (r / half).ceil() as i32;
        let lo = |p: i32, q: i32| (p.min(q) * 2 - grow).max(0);
        let hi = |p: i32, q: i32, n: usize| (p.max(q) * 2 + grow).min(n as i32 - 1);
        for y in lo(a.1, b.1)..=hi(a.1, b.1, self.h) {
            for x in lo(a.0, b.0)..=hi(a.0, b.0, self.w) {
                if point_gap((x as f32 * half, y as f32 * half), mm(a), mm(b)) < r - 1e-3 {
                    self.no[layer as usize][y as usize * self.w + x as usize] = true;
                }
            }
        }
    }

    fn node(&self, layer: u8, p: At) -> bool {
        self.no[layer as usize][p.1 as usize * 2 * self.w + p.0 as usize * 2]
    }

    fn between(&self, layer: u8, a: At, b: At) -> bool {
        self.no[layer as usize][(a.1 + b.1) as usize * self.w + (a.0 + b.0) as usize]
    }
}

impl Board {
    /// what a click at `at` would grab, looking at `side`
    pub fn end(&self, side: u8, at: At) -> End {
        if self.hole_at(at).is_some() { End::Hole(at) } else { End::Spot(side, at) }
    }

    /// is there room for a trace to stop at a bare spot
    pub fn room(&self, end: End, width: f32) -> bool {
        let End::Spot(side, at) = end else { return true };
        if self.nets().at(side, at).is_some() {
            return true;
        }
        let r = width * 0.5;
        let edge = at.0.min(at.1).min(self.w - at.0).min(self.h - at.1) as f32 * G;
        edge >= r + RIM - 1e-3
            && self.holes.iter().all(|h| apart(h.at, at) >= h.pad() + r + CLEAR - 1e-3)
            && self.traces.iter().all(|t| t.steps().iter().all(|s| s.0 != side || gap(at, s.1, s.2) >= (t.width * 0.5 + r) + CLEAR - 1e-3))
    }

    /// best path between two ends, `side` is the one you are looking at
    pub fn route(&self, from: End, to: End, width: f32, side: u8) -> Result<Vec<(u8, At)>, NoRoute> {
        let nets = self.nets();
        let net = |e: End| match e {
            End::Hole(a) => nets.at(TOP, a),
            End::Spot(l, a) => nets.at(l, a),
        };
        let mine = [net(from), net(to)];
        if from.at() == to.at() || (mine[0].is_some() && mine[0] == mine[1]) {
            return Err(NoRoute::Joined);
        }
        if !self.room(from, width) || !self.room(to, width) {
            return Err(NoRoute::Taken);
        }
        let own = |n: Option<usize>| n.is_some() && mine.contains(&n);

        let mut walls = Walls::new(self, width * 0.5);
        let mut deep = Walls::new(self, VIA);
        for h in &self.holes {
            for l in [TOP, BOTTOM] {
                if !own(nets.at(l, h.at)) {
                    walls.add(l, h.at, h.at, h.pad() + width * 0.5 + CLEAR);
                }
                // holes dont overlap, no matter whos they are
                deep.add(l, h.at, h.at, h.pad() + VIA + CLEAR);
            }
        }
        for t in &self.traces {
            for s in t.steps() {
                if !own(nets.at(s.0, s.1)) {
                    walls.add(s.0, s.1, s.2, (t.width + width) * 0.5 + CLEAR);
                    deep.add(s.0, s.1, s.2, t.width * 0.5 + VIA + CLEAR);
                }
            }
        }
        // copper youre connecting to reaches the edge rule before the trace does
        let own_hole: std::collections::HashSet<At> = self.holes.iter().filter(|h| own(nets.at(TOP, h.at))).map(|h| h.at).collect();

        let (w, h) = (self.w as usize + 1, self.h as usize + 1);
        let id = |l: u8, p: At, d: usize| ((l as usize * h + p.1 as usize) * w + p.0 as usize) * 9 + d;
        let size = w * h * 2 * 9;
        let mut best = vec![f32::INFINITY; size];
        let mut came = vec![u32::MAX; size];
        let goal = to.at();
        let guess = |l: u8, p: At| {
            let (x, y) = ((p.0 - goal.0).abs() as f32, (p.1 - goal.1).abs() as f32);
            let dive = match to {
                End::Hole(_) if l != side => FAR,
                End::Spot(k, _) if l != k => FAR.min(DIVE),
                _ => 0.0,
            };
            x.max(y) + x.min(y) * (std::f32::consts::SQRT_2 - 1.0) + dive
        };
        let far = |e: End, l: u8| if matches!(e, End::Hole(_)) && l != side { FAR } else { 0.0 };
        let mut open = BinaryHeap::new();
        for l in [TOP, BOTTOM].into_iter().filter(|l| from.on(*l)) {
            let i = id(l, from.at(), ANY);
            best[i] = far(from, l);
            open.push(Open { f: best[i] + guess(l, from.at()), g: best[i], i });
        }
        let end = loop {
            let Some(Open { g, i, .. }) = open.pop() else { return Err(NoRoute::Blocked) };
            if g > best[i] {
                continue;
            }
            // the last hop was a step onto a finished route
            let (d, cell) = (i % 9, i / 9);
            let p: At = ((cell % w) as i32, (cell / w % h) as i32);
            let l = (cell / w / h) as u8;
            if p == goal && to.on(l) {
                break i;
            }
            let mut offer = |j: usize, cost: f32, l: u8, q: At| {
                if cost < best[j] {
                    best[j] = cost;
                    came[j] = i as u32;
                    open.push(Open { f: cost + guess(l, q), g: cost, i: j });
                }
            };
            for (k, s) in DIRS.iter().enumerate() {
                let turn = if d == ANY { 0 } else { (k + 8 - d) % 8 };
                if !matches!(turn, 0 | 1 | 7) {
                    continue;
                }
                let q = (p.0 + s.0, p.1 + s.1);
                if q.0 < 0 || q.1 < 0 || q.0 > self.w || q.1 > self.h || walls.node(l, q) || walls.between(l, p, q) {
                    continue;
                }
                let len = if s.0 != 0 && s.1 != 0 { std::f32::consts::SQRT_2 } else { 1.0 };
                let bend = if turn == 0 { 0.0 } else { BEND };
                let arrive = if q == goal { far(to, l) } else { 0.0 };
                offer(id(l, q, k), g + len + bend + arrive, l, q);
            }
            // through the board
            let hole = own_hole.contains(&p);
            if hole || (!deep.node(TOP, p) && !deep.node(BOTTOM, p) && !walls.node(1 - l, p)) {
                offer(id(1 - l, p, ANY), g + if hole { FAR } else { DIVE }, 1 - l, p);
            }
        };

        let mut path = vec![];
        let mut i = end;
        loop {
            let cell = i / 9;
            path.push(((cell / w / h) as u8, ((cell % w) as i32, (cell / w % h) as i32)));
            if came[i] == u32::MAX {
                break;
            }
            i = came[i] as usize;
        }
        path.reverse();
        Ok(corners(path))
    }
}

/// leave only the points where something changes
fn corners(path: Vec<(u8, At)>) -> Vec<(u8, At)> {
    let mut out: Vec<(u8, At)> = vec![];
    for (i, p) in path.iter().enumerate() {
        if i > 0 && i + 1 < path.len() {
            let (a, b) = (path[i - 1], path[i + 1]);
            let same = a.0 == p.0 && b.0 == p.0;
            let straight = (p.1.0 - a.1.0, p.1.1 - a.1.1) == (b.1.0 - p.1.0, b.1.1 - p.1.1);
            if same && straight {
                continue;
            }
        }
        out.push(*p);
    }
    out
}
