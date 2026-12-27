//! the project: the board, everything on it, and undo. the scene is only ever drawn from this

use crate::parts::{Kind, leg_offsets, turn_quat};
use crate::silk::Label;
use crate::slab::Paint;
use bevy::prelude::*;
use pcb::{At, Board, G};
use crate::chip::Flash;
use serde::{Deserialize, Serialize};
use std::sync::Arc;

/// solder needs this much to really hold
pub const GOOD: f32 = 0.8;
/// past this its a blob
pub const BLOB: f32 = 3.6;

/// a part with its legs in the board
#[derive(Serialize, Deserialize, Clone, PartialEq, Debug)]
pub struct Fitted {
    pub id: u32,
    pub kind: Kind,
    pub holes: Vec<At>,
    #[serde(default)]
    pub rot: u8,
    /// solder on every leg, 0 is none and 1 is just right
    pub solder: Vec<f32>,
    /// legs that got snipped
    pub cut: Vec<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pot: Option<f32>,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub right: bool,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub burnt: Vec<bool>,
    /// whats stored on a chip
    #[serde(default, with = "crate::chip::flash", skip_serializing_if = "no_flash")]
    pub flash: Arc<Flash>,
}

fn no_flash(f: &Arc<Flash>) -> bool {
    f.is_empty()
}

impl Fitted {
    pub fn new(kind: Kind, holes: Vec<At>, rot: u8) -> Self {
        let n = holes.len();
        Self { id: 0, kind, holes, rot, solder: vec![0.0; n], cut: vec![false; n], pot: None, right: false, burnt: vec![], flash: default() }
    }

    pub fn span(&self) -> f32 {
        if self.holes.len() > 1 { pcb::apart(self.holes[0], self.holes[1]) } else { 0.0 }
    }

    pub fn loose(&self) -> bool {
        self.solder.iter().all(|s| *s == 0.0)
    }

    /// where it sits on the board
    pub fn pose(&self, b: &Board) -> Transform {
        let at: Vec<Vec2> = self.holes.iter().map(|h| local(b, *h)).collect();
        let mid = at.iter().sum::<Vec2>() / at.len().max(1) as f32;
        let turn = if self.kind.bendy() {
            let d = at[1] - at[0];
            Quat::from_rotation_y(-d.y.atan2(d.x))
        } else {
            turn_quat(self.rot)
        };
        Transform::from_xyz(mid.x, 0.0, mid.y).with_rotation(turn)
    }
}

/// millimetres from the middle of the board
pub fn local(b: &Board, at: At) -> Vec2 {
    vec2(at.0 as f32 - b.w as f32 * 0.5, at.1 as f32 - b.h as f32 * 0.5) * G
}

/// closest grid point
pub fn cell(b: &Board, p: Vec2) -> At {
    ((p.x / G + b.w as f32 * 0.5).round() as i32, (p.y / G + b.h as f32 * 0.5).round() as i32)
}

pub fn half(b: &Board) -> Vec2 {
    vec2(b.w as f32, b.h as f32) * G * 0.5
}

#[derive(Serialize, Deserialize, Clone, PartialEq, Debug, Default)]
pub struct Job {
    #[serde(default)]
    pub board: Option<Board>,
    #[serde(default)]
    pub parts: Vec<Fitted>,
    /// solder that ran into the hole next door
    #[serde(default)]
    pub bridges: Vec<(At, At)>,
    /// terminal and which side, for the red and black supply lead
    #[serde(default)]
    pub leads: [Option<(u32, usize)>; 2],
    /// socket each laptop cable is in
    #[serde(default)]
    pub usb: [Option<u32>; 2],
    /// colour of the board
    #[serde(default)]
    pub paint: Paint,
    #[serde(default)]
    pub labels: Vec<Label>,
    /// no part outlines printed on it
    #[serde(default)]
    pub plain: bool,
}

impl Job {
    /// drop whatever doesnt make sense
    pub fn check(mut self) -> Self {
        self.board = self.board.map(Board::check);
        let Some(b) = &self.board else { return Self::default() };
        let mut used = vec![];
        self.parts.retain(|p| {
            let n = leg_offsets(p.kind, p.span(), 0).len();
            let ok = n > 0
                && [p.holes.len(), p.solder.len(), p.cut.len()] == [n; 3]
                && p.solder.iter().all(|s| s.is_finite())
                && p.holes.iter().all(|h| b.leg_hole(*h) && !used.contains(h));
            if ok {
                used.extend(&p.holes);
            }
            ok
        });
        let (w, h) = (b.w, b.h);
        self.labels.retain(|l| l.side < 2 && l.at.0 >= 0 && l.at.1 >= 0 && l.at.0 <= w && l.at.1 <= h && (0.5..=10.0).contains(&l.size) && l.text.chars().count() <= 40);
        self.bridges.retain(|(a, c)| b.leg_hole(*a) && b.leg_hole(*c));
        let ids: Vec<u32> = self.parts.iter().filter(|p| p.kind == Kind::Terminal).map(|p| p.id).collect();
        for l in &mut self.leads {
            *l = l.filter(|l| ids.contains(&l.0) && l.1 < 2);
        }
        let ports: Vec<u32> = self.parts.iter().filter(|p| p.kind == Kind::Usb).map(|p| p.id).collect();
        for u in &mut self.usb {
            *u = u.filter(|u| ports.contains(u));
        }
        self
    }

    pub fn part(&self, id: u32) -> Option<&Fitted> {
        self.parts.iter().find(|p| p.id == id)
    }

    pub fn part_mut(&mut self, id: u32) -> Option<&mut Fitted> {
        self.parts.iter_mut().find(|p| p.id == id)
    }

    pub fn taken(&self, at: At) -> bool {
        self.parts.iter().any(|p| p.holes.contains(&at))
    }

    pub fn put(&mut self, mut p: Fitted) -> u32 {
        p.id = self.parts.iter().map(|p| p.id + 1).max().unwrap_or(1);
        let id = p.id;
        self.parts.push(p);
        id
    }

    pub fn take(&mut self, id: u32) -> Option<Fitted> {
        let i = self.parts.iter().position(|p| p.id == id)?;
        for l in &mut self.leads {
            *l = l.filter(|l| l.0 != id);
        }
        for u in &mut self.usb {
            *u = u.filter(|u| *u != id);
        }
        Some(self.parts.remove(i))
    }

    /// leg under a spot on the board
    pub fn leg_near(&self, p: Vec2, max: f32) -> Option<(u32, usize, At)> {
        let b = self.board.as_ref()?;
        self.parts
            .iter()
            .flat_map(|f| f.holes.iter().enumerate().map(move |(i, h)| (local(b, *h).distance(p), f.id, i, *h)))
            .filter(|l| l.0 < max)
            .min_by(|a, b| a.0.total_cmp(&b.0))
            .map(|l| (l.1, l.2, l.3))
    }

    /// how far the tallest part sticks up
    pub fn tallest(&self) -> f32 {
        self.parts.iter().map(|p| p.kind.bounds(p.span())).map(|(c, h)| c.y + h.y).fold(0.0, f32::max)
    }

    /// what to do next, for the hint line
    pub fn todo(&self) -> (usize, usize) {
        let legs = self.parts.iter().flat_map(|p| &p.solder);
        (legs.clone().filter(|s| **s < GOOD).count(), legs.count())
    }
}

#[derive(Resource, Default)]
pub struct Desk {
    pub job: Job,
    past: Vec<Job>,
    future: Vec<Job>,
    /// back side up
    pub flipped: bool,
    /// just loaded, no need for every part to drop in
    pub quiet: bool,
}

impl Desk {
    pub fn load(job: Job) -> Self {
        Self { job, quiet: true, ..default() }
    }

    /// change something in a way that can be undone
    pub fn change(&mut self) -> &mut Job {
        self.past.push(self.job.clone());
        self.future.clear();
        if self.past.len() > 200 {
            self.past.remove(0);
        }
        &mut self.job
    }

    /// take back a change like it never happened
    pub fn cancel(&mut self) {
        if let Some(j) = self.past.pop() {
            self.job = j;
        }
    }

    /// something to undo, something to redo
    pub fn can(&self) -> (bool, bool) {
        (!self.past.is_empty(), !self.future.is_empty())
    }

    pub fn steps(&self) -> usize {
        self.past.len()
    }

    pub fn undo(&mut self) -> bool {
        let Some(j) = self.past.pop() else { return false };
        self.future.push(std::mem::replace(&mut self.job, j));
        self.flipped &= self.job.board.is_some();
        true
    }

    pub fn redo(&mut self) -> bool {
        let Some(j) = self.future.pop() else { return false };
        self.past.push(std::mem::replace(&mut self.job, j));
        self.flipped &= self.job.board.is_some();
        true
    }

    /// layer you are looking at
    pub fn side(&self) -> u8 {
        if self.flipped { pcb::BOTTOM } else { pcb::TOP }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::parts::Tint;

    #[test]
    fn undo_goes_both_ways() {
        let mut d = Desk::default();
        d.change().board = Some(Board::new(40, 30));
        d.change().board.as_mut().unwrap().drill((10, 10)).unwrap();
        assert!(d.undo());
        assert!(d.job.board.as_ref().unwrap().holes.is_empty());
        assert!(d.undo() && !d.undo() && d.job.board.is_none());
        assert!(d.redo() && d.redo() && !d.redo());
        assert_eq!(d.job.board.unwrap().holes.len(), 1);
    }

    #[test]
    fn legs_land_in_their_holes() {
        let mut b = Board::new(60, 60);
        let at = [(20, 20), (24, 20)];
        at.iter().for_each(|a| b.drill(*a).unwrap());
        for rot in 0..4 {
            // turn the holes with it
            let legs = leg_offsets(Kind::Led(Tint::Red), 0.0, rot);
            let holes: Vec<At> = legs.iter().map(|l| cell(&b, local(&b, (22, 20)) + *l)).collect();
            let pose = Fitted::new(Kind::Led(Tint::Red), holes.clone(), rot).pose(&b);
            for (l, h) in leg_offsets(Kind::Led(Tint::Red), 0.0, 0).iter().zip(&holes) {
                let p = pose.transform_point(vec3(l.x, 0.0, l.y));
                assert!(vec2(p.x, p.z).distance(local(&b, *h)) < 1e-3, "rot {rot}");
            }
        }
        // a resistor at a funny angle
        let r = Fitted::new(Kind::Resistor(1.0), vec![(10, 10), (22, 26)], 0);
        let pose = r.pose(&b);
        for (l, h) in leg_offsets(r.kind, r.span(), 0).iter().zip(&r.holes) {
            let p = pose.transform_point(vec3(l.x, 0.0, l.y));
            assert!(vec2(p.x, p.z).distance(local(&b, *h)) < 1e-3);
        }
    }

    #[test]
    fn nonsense_gets_dropped() {
        let mut b = Board::new(60, 60);
        [(20, 20), (24, 20)].iter().for_each(|a| b.drill(*a).unwrap());
        let led = Fitted::new(Kind::Led(Tint::Red), vec![(20, 20), (24, 20)], 0);
        let mut j = Job { board: Some(b), leads: [Some((9, 0)), None], ..default() };
        j.put(led.clone());
        // same holes twice, no hole there, missing legs
        j.put(led.clone());
        j.put(Fitted::new(Kind::Led(Tint::Red), vec![(30, 20), (34, 20)], 0));
        j.put(Fitted::new(Kind::Button, vec![(20, 20)], 0));
        let j = j.check();
        assert_eq!((j.parts.len(), j.leads), (1, [None, None]));
    }
}
