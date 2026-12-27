//! 7 pours copper around everything, 8 writes on the board

use crate::Mode;
use crate::edit::Typing;
use crate::job::{Desk, cell, local};
use crate::parts::{Kit, THICK};
use crate::silk::{self, Label};
use crate::slab::{Ink, Slab};
use crate::sound::Sfx;
use crate::tools::{Aim, Tool};
use bevy::prelude::*;
use pcb::TOP as FRONT;

/// text thats being typed right now
#[derive(Resource, Default)]
pub struct Writing {
    pub now: Option<Label>,
    size: Option<f32>,
}

pub fn write(
    mut a: Aim,
    mut keys: ResMut<ButtonInput<KeyCode>>,
    mut typing: ResMut<Typing>,
    mut w: ResMut<Writing>,
    mut desk: ResMut<Desk>,
    slab: Single<Entity, With<Slab>>,
    mut ghost: Local<Option<(Entity, Label)>>,
    mut c: Commands,
    mut kit: Kit,
) {
    let size = w.size.unwrap_or(1.8);
    if *a.tool() != Tool::Text || desk.job.board.is_none() || *a.mode() != Mode::Edit {
        w.now = None;
    }
    let spot = a.at(Tool::Text, &desk).and_then(|p| Some((p, cell(desk.job.board.as_ref()?, p))));
    let mut done = false;
    if let Some(mut l) = w.now.clone() {
        for ch in std::mem::take(&mut typing.inbox) {
            match ch {
                '\u{8}' => drop(l.text.pop()),
                '\n' => done = true,
                ch if !ch.is_control() && l.text.chars().count() < 40 => l.text.push(ch),
                _ => {}
            }
        }
        let turn = keys.just_pressed(KeyCode::ArrowRight) as u8 * 3 + keys.just_pressed(KeyCode::ArrowLeft) as u8 + (keys.just_pressed(KeyCode::ArrowUp) || keys.just_pressed(KeyCode::ArrowDown)) as u8 * 2;
        l.rot = (l.rot + turn) % 4;
        let by = a.ptr().thick;
        if by != 0.0 {
            l.size = (l.size + 0.2 * by.signum()).clamp(1.0, 8.0);
            w.size = Some(l.size);
        }
        if a.ptr().cancel {
            w.now = None;
        } else if done || a.ptr().pressed {
            if !l.text.trim().is_empty() {
                desk.change().labels.push(l);
                a.play(Sfx::Pick);
            }
            w.now = None;
        } else if w.now.as_ref() != Some(&l) {
            w.now = Some(l);
        }
        keys.reset_all();
    } else if let Some((p, at)) = spot {
        let side = desk.side();
        let b = desk.job.board.as_ref().unwrap();
        let near = desk.job.labels.iter().position(|l| {
            let half = vec2(l.text.chars().count() as f32 * 0.47 * l.size, l.size * 0.7);
            let half = if l.rot % 2 == 1 { half.yx() } else { half };
            l.side == side && (p - local(b, l.at)).abs().cmple(half).all()
        });
        a.mark(local(b, at), 0.4, Ink::White);
        if a.ptr().pressed {
            typing.inbox.clear();
            // clicking old text changes it
            w.now = Some(match near {
                Some(i) => desk.change().labels.remove(i),
                None => Label { at, side, text: String::new(), size, rot: 0 },
            });
            a.play(Sfx::Detent);
        } else if a.ptr().cancel
            && let Some(i) = near
        {
            desk.change().labels.remove(i);
            a.play(Sfx::Strip);
        }
    }

    // what it will look like, with a cursor
    let want = w.now.as_ref().map(|l| Label { text: format!("{}_", l.text), ..l.clone() });
    if ghost.as_ref().map(|g| &g.1) != want.as_ref() {
        if let Some((e, _)) = ghost.take() {
            c.entity(e).try_despawn();
        }
        if let (Some(l), Some(b)) = (want, &desk.job.board) {
            let (y, up) = if l.side == FRONT { (0.15, 1.0) } else { (-THICK - 0.18, -1.0) };
            let m = kit.mats.add(StandardMaterial { unlit: true, base_color: Color::WHITE, ..default() });
            let e = c.spawn((kit.solid(silk::mesh(&silk::place(b, &l), y, up), &m), bevy::light::NotShadowCaster, ChildOf(*slab))).id();
            *ghost = Some((e, l));
        }
    }
}


/// click legs to join them with a big area of copper
pub fn fill(mut a: Aim, mut desk: ResMut<Desk>) {
    if *a.tool() != Tool::Fill || *a.mode() != Mode::Edit {
        return;
    }
    let side = desk.side();
    let Some(b) = &desk.job.board else { return };
    for s in &b.fills[side as usize] {
        a.mark(local(b, *s), 0.95, Ink::Blue);
    }
    let Some(p) = a.at(Tool::Fill, &desk) else { return };
    let near = b.holes.iter().map(|h| (local(b, h.at).distance(p), h.at)).filter(|h| h.0 < 1.5).min_by(|a, b| a.0.total_cmp(&b.0)).map(|h| h.1);
    if let Some(at) = near {
        a.mark(local(b, at), 1.05, Ink::White);
        if a.ptr().pressed {
            // anything joined to it by a trace is in or out together with it
            let nets = b.nets();
            let mine: Vec<pcb::At> = b.fills[side as usize].iter().copied().filter(|s| nets.at(side, *s) == nets.at(side, at)).collect();
            let b = desk.change().board.as_mut().unwrap();
            if mine.is_empty() {
                b.fill(side, at);
                a.play(Sfx::Spray);
            } else {
                b.fills[side as usize].retain(|s| !mine.contains(s));
                a.play(Sfx::Strip);
            }
            return;
        }
    } else if a.ptr().pressed {
        a.nope("click a leg or hole, the copper connects to that one");
    }
    if a.ptr().cancel && !desk.job.board.as_ref().unwrap().fills[side as usize].is_empty() {
        desk.change().board.as_mut().unwrap().fills[side as usize].clear();
        a.play(Sfx::Strip);
    }
}

