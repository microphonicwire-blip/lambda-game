//! the hint line and the label next to the mouse

use crate::bench::Stock;
use crate::edit::{Grip, Hand, Hover, Placed, Ptr, Target, Typing};
use crate::find::Find;
use crate::job::{Desk, GOOD, cell, half, local};
use crate::parts::{Kind, Morgue, si};
use crate::play::Bridge;
use crate::saw::Saw;
use crate::slab::{Slab, on_board};
use crate::models::Gadget;
use crate::stencil::Stencil;
use crate::tools::{Spray, Tool, hint};
use crate::{Mode, Ui};
use bevy::prelude::*;

/// what a beginner should do now
fn next(desk: &Desk) -> &'static str {
    let j = &desk.job;
    let Some(b) = &j.board else { return "drag a blank pcb from the tray onto the saw to cut it to size, or on the mat to keep all of it" };
    let (todo, _) = j.todo();
    if b.holes.is_empty() && j.parts.is_empty() {
        "hold a part over the board and press d to drill holes for it, or pick the drill with 2"
    } else if j.parts.is_empty() {
        "put parts in from the tray. / finds one, r rotates it"
    } else if b.traces.is_empty() {
        "press 3 to spray traces between the legs, 4 to solder them"
    } else if todo > 0 {
        "press 4 to solder the legs in, they dont touch anything until you do"
    } else if j.usb != [None; 2] {
        "tab turns on the power. click the laptop to write code"
    } else if j.parts.iter().any(|p| p.kind == Kind::Usb) {
        "plug a usb cable from the laptop into the board, then press tab"
    } else if j.leads.contains(&None) {
        "plug the red and black lead into a power terminal, then press tab"
    } else {
        "tab turns on the power. drag the board to the bin to start over, ctrl z undoes"
    }
}

pub fn hints(
    hover: Res<Hover>,
    hand: Res<Hand>,
    mode: Res<Mode>,
    ptr: Res<Ptr>,
    (desk, tool, spray, saw): (Res<Desk>, Res<Tool>, Res<Spray>, Res<Saw>),
    slab: Single<&Transform, With<Slab>>,
    placed: Query<&Placed>,
    bridge: Res<Bridge>,
    morgue: Morgue,
    stock: Res<Stock>,
    (typing, find, stencil, scope): (Res<Typing>, Res<Find>, Res<Stencil>, Res<crate::scope::Bench>),
    gadgets: Query<&Gadget>,
    mut ui: ResMut<Ui>,
) {
    let line: String = match (&*mode, &hand.grip) {
        _ if find.open() => find.hint().into(),
        _ if hand.note.is_some() => hand.note.as_ref().unwrap().0.clone(),
        _ if saw.aiming() => "move the mouse to pick a size, click to cut. esc takes the blank back".into(),
        _ if saw.busy() => String::new(),
        (Mode::Play, _) if *tool == Tool::Meter => "click for the red tip, right click for black. without it black sits on ground. 1 puts it away".into(),
        _ if *tool == Tool::Meter => "power is off, so it measures ohms and beeps. left click red, right click black. tab for volts".into(),
        _ if stencil.hint().is_some() => stencil.hint().unwrap(),
        (_, Grip::Lead { .. }) => "click a power terminal to plug it in".into(),
        (Mode::Play, _) => "hold the button, point at copper to measure it, f flips the board".into(),
        (_, Grip::Board { .. }) => "drop it in the bin, or let go to put it back".into(),
        (_, Grip::Empty) if *tool != Tool::Hand => hint(*tool, &spray, &desk).into(),
        (_, Grip::Empty) => next(&desk).into(),
        (_, Grip::Part(h)) if h.missing > 0 => "white circles need holes, press d to drill them. r rotates".into(),
        (_, Grip::Part(h)) => match h.kind {
            Kind::Blank => "drop it on the saw to cut it, or on the mat to keep it this size",
            Kind::Resistor(_) | Kind::Zener(_) | Kind::Fuse(_) => "type a value, it bends to fit any two holes. shift click places more",
            Kind::Diode => "bends to fit any two holes, r turns it around. shift click places more",
            Kind::Buzzer | Kind::Passive => "a or p for active or passive, r rotates, shift click places more",
            k if k.typed_hint().is_some() => "type a value, r rotates, shift click places more, bin deletes",
            Kind::Usb => "the opening has to be at the edge of the board or the plug wont reach. r rotates",
            Kind::Esp32 => "wants 3.3V on 3V3, ground, and EN pulled up with 10k. D+ and D- go to the usb port",
            _ => "r rotates, shift click places more, bin deletes",
        }
        .into(),
    };

    let spot = on_board(&ptr, &slab, desk.flipped).filter(|p| crate::slab::inside(&desk.job, *p));
    let volts = |v: f64| si((v * 1e4).round() / 1e4, "V");
    let sized = |k: Kind| match k.typed_hint() {
        Some(_) if !typing.text.is_empty() => format!("{}\n> {}", k.name(), typing.text),
        Some(hint) => format!("{}\n{hint}", k.name()),
        None => k.name(),
    };
    // copper under the mouse
    let copper = || -> Option<String> {
        let (b, p) = (desk.job.board.as_ref()?, spot?);
        let at = cell(b, p);
        let near = b.holes.iter().find(|h| local(b, h.at).distance(p) < h.pad() + 0.2);
        if let Some(h) = near {
            let leg = desk.job.leg_near(local(b, h.at), 0.1).and_then(|(id, k, _)| {
                let f = desk.job.part(id)?;
                let state = match f.solder[k] {
                    0.0 => "not soldered",
                    s if s < GOOD => "cold joint",
                    s if s >= crate::job::BLOB => "way too much solder",
                    _ => "soldered",
                };
                Some(format!("{}, {}\n{state}", f.kind.name(), f.kind.leg_names()[k]))
            });
            let mut s = leg.unwrap_or_else(|| if h.via { "via".into() } else { "empty hole".into() });
            if let Some(v) = bridge.hole(h.at) {
                s += &format!("\n{}", volts(v));
            }
            return Some(s);
        }
        let c = p + half(b);
        if let Some((t, step)) = b.trace_near(desk.side(), c.x, c.y, 0.25) {
            let mut s = format!("{} mm trace, good for {:.1} A", t.width, pcb::rated(t.width));
            if let Some((v, a, heat)) = bridge.step(step) {
                s += &format!("\n{}  {}", volts(v), si((a * 1e7).round() / 1e7, "A"));
                if heat > 1.0 {
                    s += &format!("  {:.0} degrees over the room", heat.min(999.0));
                }
            }
            return Some(s);
        }
        if *tool == Tool::Drill
            && let Some(at) = stencil.snap(b, p)
        {
            return stencil.pin(at);
        }
        (*tool == Tool::Drill).then(|| format!("{:.2}, {:.2} mm", at.0 as f32 * pcb::G, at.1 as f32 * pcb::G))
    };
    let label = match (hover.hit, &hand.grip) {
        _ if saw.aiming() => saw.label(),
        _ if saw.busy() => String::new(),
        (_, Grip::Part(h)) if h.kind.typed_hint().is_some() => sized(h.kind),
        (_, Grip::Lead { port, .. }) => port.map(|p| ["left side", "right side"][p.1].into()).unwrap_or_default(),
        (_, Grip::Part(_) | Grip::Board { .. }) => String::new(),
        (Some((_, Target::Board | Target::Part, _)), _) if *tool == Tool::Spray => match (&spray.from, copper()) {
            (None, Some(c)) => format!("{}\n{c}", spray.label()),
            _ => spray.label(),
        },
        (Some((e, Target::Part, _)), _) if *tool == Tool::Hand => match placed.get(e) {
            Ok(p) => {
                let mut s = p.kind.name();
                if morgue.dead(e) {
                    s = format!("burnt {s}");
                }
                if let (Kind::Led(_) | Kind::Diode | Kind::Zener(_) | Kind::Buzzer | Kind::Npn | Kind::Pnp | Kind::Fet, Some(a)) = (p.kind, bridge.amps(e)) {
                    s += &format!("  {}", si((a * 1e7).round() / 1e7, "A"));
                }
                if let (Kind::Guard(..), Ok(g), true) = (p.kind, gadgets.get(e), bridge.running()) {
                    let l = g.link.lock().unwrap();
                    s += if l.on { "\nletting power through" } else if l.tripped { "\ntoo many volts, cut it off" } else { "\noff" };
                }
                if *mode == Mode::Edit && p.kind.typed_hint().is_some() && !p.kind.refits() {
                    let loose = desk.job.part(p.id).is_some_and(crate::job::Fitted::loose);
                    s += if loose { "\nright click changes it" } else { "\nsoldered in, desolder it to change it" };
                }
                if bridge.running() {
                    for (k, n) in p.kind.leg_names().iter().enumerate() {
                        if let Some(v) = bridge.leg(e, k) {
                            s += &format!("\n{n}  {}", volts(v));
                        }
                    }
                }
                s
            }
            _ => String::new(),
        },
        (Some((_, Target::Board | Target::Part, _)), _) => copper().unwrap_or_default(),
        (Some((_, Target::Slot(i), _)), _) => sized(stock.0[i]),
        (Some((_, Target::Knob(k), _)), _) => format!("{}\ndrag or scroll, shift for fine", ["voltage", "current limit"][k]),
        (Some((_, Target::Lead(i), _)), _) => format!("{} lead", ["+", "-"][i]),
        (Some((_, Target::Usb(i), _)), _) => ["a to c cable, always gives 5V", "c to c cable, only gives 5V when CC1 or CC2\nhas 5.1k to ground"][i].into(),
        (Some((_, t @ (Target::Dial(_) | Target::Auto | Target::Scope | Target::Probe(_)), _)), _) => crate::scope::hint(t, &scope).unwrap_or_default(),
        (Some((_, Target::Switch, _)), _) => "power".into(),
        (Some((_, Target::Laptop, _)), _) => "laptop\nclick to write code for the esp32".into(),
        (Some((_, Target::Meter, _)), _) => "multimeter".into(),
        (Some((_, Target::Saw, _)), _) => "saw\ndrop a blank pcb on it".into(),
        _ => String::new(),
    };
    ui.set_if_neq(Ui { hint: line, label, rate: bridge.rate() });
}
