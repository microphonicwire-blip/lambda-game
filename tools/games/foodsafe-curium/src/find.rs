//! press / and type to find something on the tray

use crate::Mode;
use crate::bench::{Conveyor, SLOT_PITCH, Stock};
use crate::edit::{Grip, Hand, Ptr, Typing};
use crate::parts::Kind;
use crate::sound::Sfx;
use bevy::prelude::*;

#[derive(Resource, Default)]
pub struct Find {
    text: Option<String>,
    /// what it found, tray slots with their names
    hits: Vec<(usize, String)>,
    at: usize,
}

impl Find {
    pub fn open(&self) -> bool {
        self.text.is_some()
    }

    pub fn hint(&self) -> &str {
        self.hits.get(self.at).map_or("nothing like that on the tray", |h| &h.1)
    }
}

/// other names people have for things
fn also(k: Kind) -> &'static str {
    match k {
        Kind::Fuse(_) => "glass overcurrent protection",
        Kind::Guard(..) => "overvoltage protector voltage fuse",
        Kind::Esp32 => "micropython controller cpu wifi",
        Kind::Usb => "type c connector socket data power",
        Kind::Reg => "voltage ldo ld1117 power 3v3",
        Kind::Oled => "ssd1306 display",
        Kind::Fet => "mosfet",
        Kind::Npn | Kind::Pnp => "transistor bjt",
        Kind::Timer => "ne555",
        Kind::Logic(_) => "chip gate logic",
        Kind::Electro(_) | Kind::Ceramic(_) => "capacitor",
        Kind::Display(_) => "7 segment display digit",
        Kind::Buzzer | Kind::Passive => "active passive beeper speaker",
        Kind::Pot(_) => "potentiometer knob",
        Kind::Button => "push switch",
        Kind::Blank => "board fr4 copper",
        Kind::Terminal => "connector screw 2 pin power",
        _ => "",
    }
}

/// every word has to be in there somewhere, names count before nicknames
pub fn score(k: Kind, name: &str, text: &str) -> Option<u32> {
    let name = name.to_lowercase();
    let mut sum = 0;
    for w in text.split_whitespace() {
        sum += if name.starts_with(w) {
            0
        } else if name.split_whitespace().any(|n| n.starts_with(w)) {
            1
        } else if name.contains(w) {
            2
        } else if also(k).contains(w) {
            3
        } else {
            return None;
        };
    }
    Some(sum)
}

pub fn run(
    mut keys: ResMut<ButtonInput<KeyCode>>,
    mut ptr: ResMut<Ptr>,
    mode: Res<Mode>,
    mut hand: ResMut<Hand>,
    mut typing: ResMut<Typing>,
    stock: Res<Stock>,
    mut belt: ResMut<Conveyor>,
    mut find: ResMut<Find>,
    mut sfx: MessageWriter<Sfx>,
) {
    let free = *mode == Mode::Edit && matches!(hand.grip, Grip::Empty);
    let ctrl = keys.any_pressed([KeyCode::ControlLeft, KeyCode::ControlRight, KeyCode::SuperLeft, KeyCode::SuperRight]);
    if !find.open() {
        if free && !ctrl && keys.just_pressed(KeyCode::Slash) {
            typing.inbox.clear();
            *find = Find { text: Some(String::new()), hits: vec![(0, "find a part: type its name".into())], at: 0 };
            sfx.write(Sfx::Detent);
        }
        return;
    }
    if !free || ptr.pressed || ptr.cancel {
        ptr.cancel = false;
        find.text = None;
        return;
    }
    let step = keys.just_pressed(KeyCode::ArrowDown) as i32 - keys.just_pressed(KeyCode::ArrowUp) as i32 + keys.just_pressed(KeyCode::Tab) as i32;
    let mut text = find.text.clone().unwrap_or_default();
    let before = text.clone();
    for ch in std::mem::take(&mut typing.inbox) {
        match ch {
            '\u{8}' => drop(text.pop()),
            '\n' => {
                find.text = None;
                if !text.trim().is_empty() && let Some(h) = find.hits.get(find.at) {
                    hand.fetch = Some(h.0);
                } else {
                    sfx.write(Sfx::Nope);
                }
                keys.reset_all();
                return;
            }
            ch if !ch.is_control() && text.len() < 24 => text.extend(ch.to_lowercase()),
            _ => {}
        }
    }
    // nothing else gets to see these keys
    keys.reset_all();
    if text == before && step == 0 {
        return;
    }
    sfx.write(Sfx::Detent);
    if text != before {
        let mut hits: Vec<_> = stock.0.iter().enumerate().filter_map(|(i, k)| Some((score(*k, &k.name(), &text)?, i))).collect();
        hits.sort();
        let many = hits.len();
        find.hits = hits
            .into_iter()
            .enumerate()
            .map(|(n, (_, i))| {
                let more = if many > 1 { format!(", {} of {many}, tab for the next", n + 1) } else { String::new() };
                (i, format!("find: {text}   >   {}{more}. enter grabs it", stock.0[i].name()))
            })
            .collect();
        if text.trim().is_empty() {
            find.hits = vec![(0, "find a part: type its name".into())];
        }
        find.at = 0;
    } else if !find.hits.is_empty() {
        find.at = (find.at as i32 + step).rem_euclid(find.hits.len() as i32) as usize;
    }
    if !text.trim().is_empty() && let Some(h) = find.hits.get(find.at) {
        // the short way around
        let len = stock.0.len() as f32 * SLOT_PITCH;
        let goal = (2.0 - h.0 as f32) * SLOT_PITCH;
        let turns = ((belt.offset - goal) / len).round();
        belt.goal = Some(goal + turns * len);
        belt.speed = 0.0;
    }
    find.text = Some(text);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn finds_things() {
        let best = |t: &str| {
            let hits = Kind::TRAY.iter().filter_map(|k| Some((score(*k, &k.name(), t)?, *k)));
            hits.min_by_key(|h| h.0).map(|h| h.1)
        };
        assert_eq!(best("screw"), Some(Kind::Terminal));
        assert_eq!(best("mosfet"), Some(Kind::Fet));
        assert_eq!(best("555"), Some(Kind::Timer));
        assert_eq!(best("blank"), Some(Kind::Blank));
        assert!(matches!(best("fuse"), Some(Kind::Fuse(_))));
        assert!(matches!(best("overvoltage"), Some(Kind::Guard(..))));
        assert_eq!(best("esp"), Some(Kind::Esp32));
        assert_eq!(best("usb"), Some(Kind::Usb));
        assert!(matches!(best("res"), Some(Kind::Resistor(_))));
        assert!(matches!(best("rgb"), Some(Kind::Rgb)));
        assert_eq!(best("pcb"), Some(Kind::Blank));
        assert_eq!(best("banana"), None);
        // nothing on the tray is unfindable
        for k in Kind::TRAY {
            assert!(score(k, &k.name(), &k.name().to_lowercase()).is_some());
        }
    }
}
