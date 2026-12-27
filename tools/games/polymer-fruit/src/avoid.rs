//! keeps wires where you can see them: over small parts, around screens and tall ones

use crate::board::{CENTER, P};
use crate::edit::Placed;
use crate::parts::{Kind, turn_quat};
use crate::wires::{HUMPS, Hump, R, Route, WireShape};
use bevy::prelude::*;

/// a part seen from above
#[derive(Clone, Copy, Debug)]
pub struct Block {
    pub box_: Rect,
    pub top: f32,
    /// nobody wants a wire in front of one of these
    screen: bool,
}

impl Block {
    pub fn new(p: &Placed) -> Option<Self> {
        if matches!(p.kind, Kind::Wire(_)) {
            return None;
        }
        let (c, h) = p.kind.bounds(p.span);
        let q = turn_quat(p.rot);
        let (c, half) = (q * c, (q * vec3(h.x, 0.0, h.z)).abs());
        let mid = p.holes.iter().map(|h| h.pos()).sum::<Vec2>() / p.holes.len() as f32 + vec2(c.x, c.z);
        Some(Self {
            box_: Rect::from_center_half_size(mid, vec2(half.x, half.z)),
            top: c.y + h.y,
            screen: matches!(p.kind, Kind::Oled | Kind::Display(_)),
        })
    }
}

/// taller than this and it goes around instead
const TALL: f32 = 13.0;
const STEP: f32 = 0.4;

struct Look {
    humps: [Hump; HUMPS],
    /// how much of it is stuck under something
    hidden: f32,
    over_screen: bool,
    cost: f32,
}

impl Look {
    fn bad(&self) -> bool {
        self.hidden > 0.5 || self.over_screen || self.humps.iter().any(|h| h.top > TALL)
    }
}

fn look(w: &WireShape, blocks: &[Block]) -> Look {
    let plan = w.plan();
    let total: f32 = plan.windows(2).map(|s| s[0].distance(s[1])).sum();
    let at = |s: f32| {
        let mut left = s;
        for k in plan.windows(2) {
            let len = k[0].distance(k[1]);
            if left <= len {
                return k[0].lerp(k[1], left / len.max(1e-6));
            }
            left -= len;
        }
        *plan.last().unwrap()
    };
    let mut runs: Vec<Hump> = vec![];
    let (mut hidden, mut over_screen, mut cost) = (0.0, false, total + plan.len() as f32 * 3.0);
    let n = (total / STEP).ceil() as usize;
    for b in blocks {
        let under = b.box_.contains(w.a) || b.box_.contains(w.b);
        // touching is fine, going through isnt
        let (skin, wide) = (b.box_.inflate(R * 0.55), b.box_.inflate(R + 0.35));
        let mut run: Option<(Hump, bool)> = None;
        for i in 0..=n + 1 {
            let s = (i as f32 * STEP).min(total);
            let p = at(s);
            if i <= n && wide.contains(p) {
                let r = run.get_or_insert((Hump { from: s, to: s, top: b.top }, false));
                r.0.to = s;
                r.1 |= skin.contains(p);
                continue;
            }
            let Some((h, true)) = run.take() else { continue };
            // a hole under a part, all you can do is leave quickly
            if under && (h.from < 0.01 || h.to > total - 0.01) {
                hidden += h.to - h.from;
                cost += 20.0 + (h.to - h.from) * 6.0;
                continue;
            }
            over_screen |= b.screen;
            cost += b.top * 2.0 + if b.screen { 120.0 } else { 0.0 } + if b.top > TALL { 80.0 } else { 0.0 };
            runs.push(h);
        }
    }
    // neighbours turn into one, going down in between looks silly
    runs.sort_by(|a, b| a.from.total_cmp(&b.from));
    let mut merged: Vec<Hump> = vec![];
    for r in runs {
        let full = merged.len() == HUMPS;
        match merged.last_mut() {
            Some(l) if r.from - l.to < 4.0 || full => {
                (l.to, l.top) = (l.to.max(r.to), l.top.max(r.top));
            }
            _ => merged.push(r),
        }
    }
    let mut humps = [Hump::default(); HUMPS];
    humps[..merged.len()].copy_from_slice(&merged);
    Look { humps, hidden, over_screen, cost }
}

/// route and humps for one wire
pub fn settle(w: &mut WireShape, blocks: &[Block]) {
    let mut best = look(w, blocks);
    if best.bad() {
        let mut routes = vec![Route::XFirst, Route::ZFirst, Route::Straight];
        // halfway between the rows of holes
        routes.extend((-24..=24).map(|i| Route::AlongZ(CENTER.y + i as f32 * P * 0.5)));
        routes.extend((-66..=66).map(|i| Route::AlongX(CENTER.x + i as f32 * P * 0.5)));
        for r in routes {
            let try_ = WireShape { route: r, ..*w };
            let l = look(&try_, blocks);
            if l.cost < best.cost - 0.5 {
                w.route = r;
                best = l;
            }
        }
    }
    w.humps = best.humps;
}

/// whenever something on the board moved
pub fn tidy(
    changed: Query<(), Changed<Placed>>,
    mut gone: RemovedComponents<Placed>,
    placed: Query<(Entity, &Placed)>,
    mut wires: Query<&mut WireShape>,
) {
    if gone.read().count() == 0 && changed.is_empty() {
        return;
    }
    let blocks: Vec<Block> = placed.iter().filter_map(|p| Block::new(p.1)).collect();
    let mut all: Vec<(Entity, WireShape)> = placed.iter().filter_map(|p| wires.get(p.0).ok().map(|w| (p.0, *w))).collect();
    for i in 0..all.len() {
        let mut new = all[i].1;
        settle(&mut new, &blocks);
        // moved, or inside another wire
        let stuck = all[..i].iter().any(|o| o.1.layer == new.layer && new.crosses(&o.1));
        if stuck || new.route != all[i].1.route {
            new.layer = new.free_layer(all.iter().filter(|o| o.0 != all[i].0).map(|o| &o.1));
        }
        all[i].1 = new;
        if let Ok(mut w) = wires.get_mut(all[i].0) {
            w.set_if_neq(new);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::board::Hole;
    use crate::parts::Tint;

    fn wire(a: &str, b: &str) -> WireShape {
        let p = |s| Hole::parse(s).unwrap().pos();
        WireShape { a: p(a), b: p(b), ..WireShape::new(Tint::Red) }
    }

    fn part(kind: Kind, holes: &[&str]) -> Block {
        Block::new(&Placed { kind, holes: holes.iter().map(|h| Hole::parse(h).unwrap()).collect(), rot: 0, span: 4 }).unwrap()
    }

    /// no bit of insulation inside a part, unless it starts in there
    fn clear(w: &WireShape, blocks: &[Block]) {
        for p in w.path() {
            for b in blocks {
                let inside = b.box_.inflate(R * 0.4).contains(vec2(p.x, p.z));
                assert!(!inside || p.y > b.top + R * 0.7, "{p} in {b:?}");
            }
        }
    }

    #[test]
    fn hops_over_a_resistor() {
        let b = [part(Kind::Resistor(1e3), &["c10", "c14"])];
        let mut w = wire("a12", "e12");
        settle(&mut w, &b);
        assert_eq!(w.route, Route::XFirst);
        assert!(w.humps[0].top > 2.0);
        clear(&w, &b);
    }

    #[test]
    fn goes_around_a_screen() {
        let b = [part(Kind::Display(1), &["b20", "b21", "b22", "b23", "b24", "g24", "g23", "g22", "g21", "g20"])];
        let mut w = wire("c12", "c32");
        settle(&mut w, &b);
        assert!(matches!(w.route, Route::AlongZ(_)), "{:?}", w.route);
        assert_eq!(w.humps, [Hump::default(); HUMPS]);
        clear(&w, &b);
    }

    #[test]
    fn wires_never_share_a_spot() {
        let mut app = App::new();
        app.add_systems(Update, tidy);
        for (x, y) in [("a21", "bot+12"), ("a23", "bot-12"), ("b10", "b30"), ("a20", "e20")] {
            let holes = [x, y].map(|h| Hole::parse(h).unwrap()).to_vec();
            app.world_mut().spawn((wire(x, y), Placed { kind: Kind::Wire(Tint::Red), holes, rot: 0, span: 4 }));
        }
        app.update();
        let all: Vec<WireShape> = app.world_mut().query::<&WireShape>().iter(app.world()).copied().collect();
        for (i, a) in all.iter().enumerate() {
            assert!(all[..i].iter().all(|b| a.layer != b.layer || !a.crosses(b)), "{i}");
        }
        assert!(all.iter().any(|w| w.layer > 0));
    }

    #[test]
    fn leaves_neighbours_alone() {
        // plugged in right next to a chip
        let b = [part(Kind::Timer, &["e20", "e21", "e22", "e23", "f23", "f22", "f21", "f20"])];
        for (x, y) in [("d20", "a20"), ("d20", "d10"), ("g22", "j22")] {
            let mut w = wire(x, y);
            let before = w;
            settle(&mut w, &b);
            assert_eq!(w, before, "{x} {y}");
        }
    }
}
