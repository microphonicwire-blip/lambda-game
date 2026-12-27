//! little panel to pick a value when you grab a resistor, capacitor or display

use crate::edit::{Grip, Hand, Ptr, Typing, set_kind};
use crate::job::Desk;
use crate::bench::Stock;
use crate::parts::{Kind, Kit, bands};
use crate::sound::Sfx;
use bevy::prelude::*;
use crate::ui;
use bevy::text::FontSize;

pub struct Dial {
    /// part on the board, or none for the one in your hand
    pub onto: Option<u32>,
    /// first change makes an undo step, the rest of them dont
    pub changed: bool,
    pub kind: Kind,
    /// where the mouse was, the panel goes next to it
    pub from: Vec2,
    /// still holding the button from grabbing the part
    pub fresh: bool,
    pub text: String,
    /// what it was before the typing started
    pub base: Kind,
    /// which slider is being dragged
    pub drag: Option<usize>,
}

impl Dial {
    pub fn new(onto: Option<u32>, kind: Kind, from: Vec2, fresh: bool) -> Self {
        Self { onto, kind, from, fresh, text: String::new(), base: kind, drag: None, changed: false }
    }
}

const WIDE: f32 = 330.0;
const PAD: f32 = 18.0;
/// the slider lines, from the top of the panel
const TRACK_Y: [f32; 2] = [116.0, 194.0];

fn tall(k: Kind) -> f32 {
    if matches!(k, Kind::Guard(..)) { 254.0 } else { 176.0 }
}

/// how many values it has
fn sliders(k: Kind) -> usize {
    if k.buzzes() { 0 } else if matches!(k, Kind::Guard(..)) { 2 } else { 1 }
}

fn get(k: Kind, row: usize) -> Option<f64> {
    match (k, row) {
        (Kind::Guard(_, s), 1) => Some(s),
        _ => k.value(),
    }
}

fn put(k: Kind, row: usize, v: f64) -> Kind {
    match (k, row) {
        (Kind::Guard(volts, _), 1) => Kind::Guard(volts, v),
        _ => k.with(v),
    }
}

fn panel(d: &Dial, screen: Vec2) -> Rect {
    let size = vec2(WIDE, tall(d.kind));
    let x = if d.from.x > screen.x * 0.5 { d.from.x - WIDE - 70.0 } else { d.from.x + 70.0 };
    let at = vec2(x, d.from.y - size.y * 0.5);
    let at = at.clamp(Vec2::splat(12.0), (screen - size - 12.0).max(Vec2::splat(12.0)));
    Rect::from_corners(at, at + size)
}

/// the two halves of the active or passive switch, from the corner of the panel
fn halves() -> [(Kind, Rect); 2] {
    let w = (WIDE - 2.0 * PAD - 8.0) * 0.5;
    [(Kind::Buzzer, PAD), (Kind::Passive, PAD + w + 8.0)].map(|(k, x)| (k, Rect::new(x, 46.0, x + w, 88.0)))
}

/// values the slider clicks into, the ones you can buy
pub fn stops(k: Kind, row: usize) -> Vec<f64> {
    const E24: [f64; 24] = [
        1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1,
    ];
    let series = |from: i32, to: i32, every: usize| {
        let mut v: Vec<f64> = (from..to)
            .flat_map(|e| E24.iter().step_by(every).map(move |m| format!("{m}e{e}").parse().unwrap()))
            .collect();
        v.push(10f64.powi(to));
        v
    };
    match k {
        Kind::Fuse(_) => vec![0.05, 0.063, 0.1, 0.125, 0.2, 0.25, 0.315, 0.5, 0.63, 1.0, 1.25, 1.6, 2.0, 2.5, 3.15, 4.0, 5.0, 6.3, 8.0, 10.0],
        Kind::Guard(..) if row == 1 => vec![0.1, 0.2, 0.5, 1.0, 2.0, 3.0, 4.0, 5.0, 7.0, 10.0, 15.0, 20.0, 30.0, 45.0, 60.0],
        Kind::Guard(..) => vec![
            3.0, 3.3, 3.6, 4.0, 4.5, 5.0, 5.25, 5.5, 6.0, 6.5, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0, 12.6, 13.0, 14.0, 15.0, 16.0, 18.0, 20.0, 22.0, 24.0, 26.0,
            28.0, 30.0, 36.0, 40.0, 48.0, 60.0,
        ],
        Kind::Resistor(_) => series(0, 7, 1),
        Kind::Ceramic(_) => series(-12, -5, 2),
        Kind::Electro(_) => {
            let mut v = series(-7, -2, 4);
            v.retain(|f| *f <= 4.7e-3);
            v
        }
        Kind::Display(_) => vec![1.0, 2.0, 3.0, 4.0],
        Kind::Logic(_) => crate::gadgets::LOGIC.map(f64::from).to_vec(),
        Kind::Zener(_) => {
            let mut v = series(0, 2, 1);
            v.retain(|v| (2.4..=33.0).contains(v));
            v
        }
        _ => vec![],
    }
}

/// 0 to 1 along the slider
fn place(k: Kind, row: usize, all: &[f64]) -> f32 {
    let Some(v) = get(k, row) else { return 0.0 };
    let (a, b) = (all[0], all[all.len() - 1]);
    let f = if k.refits() {
        all.iter().position(|x| *x == v).unwrap_or(0) as f64 / (all.len() - 1) as f64
    } else {
        (v / a).ln() / (b / a).ln()
    };
    f.clamp(0.0, 1.0) as f32
}

pub fn closed(hand: Res<Hand>, text: Res<crate::label::Writing>) -> bool {
    hand.dial.is_none() && text.now.is_none()
}

pub fn run(
    window: Single<&Window>,
    mut ptr: ResMut<Ptr>,
    mut hand: ResMut<Hand>,
    mut typing: ResMut<Typing>,
    mut stock: ResMut<Stock>,
    mut desk: ResMut<Desk>,
    mut c: Commands,
    mut kit: Kit,
    mut sfx: MessageWriter<Sfx>,
) {
    let Some(mut d) = hand.dial.take() else { return };
    let r = panel(&d, vec2(window.width(), window.height()));
    let there = match d.onto {
        None => matches!(hand.grip, Grip::Part(_)),
        Some(id) => desk.job.part(id).is_some(),
    };
    if ptr.cancel || !there {
        return;
    }
    if d.fresh {
        // dragging it straight to the board keeps the last value
        if ptr.down && ptr.pos.distance(d.from) > 30.0 {
            return;
        }
        d.fresh = ptr.down;
    }
    if !d.fresh {
        // picked up for good, the next click places it
        hand.grabbed_at = None;
    }
    if ptr.pressed && !d.fresh {
        if !r.contains(ptr.pos) {
            // this click only closes the panel
            ptr.pressed = false;
            sfx.write(Sfx::Mode);
            return;
        }
        d.drag = (0..sliders(d.kind)).find(|i| (ptr.pos.y - r.min.y - TRACK_Y[*i]).abs() < 26.0);
    }
    if !ptr.down {
        d.drag = None;
    }

    let mut want = d.kind;
    if let Some(row) = d.drag {
        let all = stops(d.kind, row);
        let f = ((ptr.pos.x - r.min.x - PAD) / (WIDE - 2.0 * PAD)).clamp(0.0, 1.0);
        let near = all.iter().map(|v| put(d.kind, row, *v)).min_by(|a, b| (place(*a, row, &all) - f).abs().total_cmp(&(place(*b, row, &all) - f).abs()));
        want = near.unwrap();
        d.text.clear();
    }
    let mut done = false;
    if d.kind.buzzes() && ptr.pressed && !d.fresh
        && let Some((k, _)) = halves().into_iter().find(|h| h.1.contains(ptr.pos - r.min))
    {
        (want, done) = (k, true);
    }
    for ch in std::mem::take(&mut typing.inbox) {
        if d.text.is_empty() {
            d.base = d.kind;
        }
        match ch.to_ascii_lowercase() {
            '\u{8}' => drop(d.text.pop()),
            '\n' => done = true,
            ch if d.kind.takes(ch) && d.text.len() < 9 => d.text.push(ch),
            _ => continue,
        }
        if let Some(k) = d.base.typed(&d.text) {
            want = k;
        }
    }
    if ptr.wheel != 0.0 && sliders(d.kind) > 0 {
        // the slider closest to the mouse
        let row = (sliders(d.kind) == 2 && ptr.pos.y - r.min.y > (TRACK_Y[0] + TRACK_Y[1]) * 0.5) as usize;
        let all = stops(d.kind, row);
        let now = get(d.kind, row).unwrap_or(0.0);
        let i = if ptr.wheel > 0.0 {
            all.iter().position(|v| *v > now * 1.0001).unwrap_or(all.len() - 1)
        } else {
            all.iter().rposition(|v| *v < now * 0.9999).unwrap_or(0)
        };
        want = put(d.kind, row, all[i]);
        d.text.clear();
    }
    if d.kind.buzzes() && ptr.wheel != 0.0 {
        want = if d.kind == Kind::Buzzer { Kind::Passive } else { Kind::Buzzer };
    }
    if want != d.kind {
        d.kind = want;
        sfx.write(Sfx::Detent);
        if let Some(id) = d.onto {
            let job = if d.changed { &mut desk.job } else { desk.change() };
            job.part_mut(id).unwrap().kind = want;
            d.changed = true;
        } else {
            set_kind(want, &mut hand, &mut stock, &mut c, &mut kit);
        }
    }
    // nothing behind the panel gets the mouse
    (ptr.pressed, ptr.released, ptr.wheel, ptr.zoom, ptr.tray_scroll, ptr.ray) = (false, false, 0.0, 0.0, 0.0, None);
    if done {
        sfx.write(Sfx::Mode);
        // picking a size for a dead one swaps it for a new one
        if let Some(id) = d.onto
            && desk.job.part(id).is_some_and(|p| p.burnt.contains(&true))
        {
            let job = if d.changed { &mut desk.job } else { desk.change() };
            if let Some(mut p) = job.take(id) {
                p.burnt.clear();
                job.put(p);
            }
        }
    } else {
        hand.dial = Some(d);
    }
}

#[derive(Component)]
pub struct Panel;

#[derive(Resource)]
pub struct Pen(pub Handle<Font>);

pub fn setup(mut c: Commands, mut fonts: ResMut<Assets<Font>>) {
    c.insert_resource(Pen(fonts.add(Font::from_bytes(crate::ui::FACE.to_vec()))));
}

pub fn draw(
    window: Single<&Window>,
    hand: Res<Hand>,
    pen: Res<Pen>,
    old: Query<Entity, With<Panel>>,
    mut last: Local<Option<(Kind, String, Vec2, Option<usize>)>>,
    mut c: Commands,
) {
    let screen = vec2(window.width(), window.height());
    let now = hand.dial.as_ref().map(|d| (d.kind, d.text.clone(), panel(d, screen).min, d.drag));
    if *last == now {
        return;
    }
    *last = now;
    old.iter().for_each(|e| c.entity(e).despawn());
    let Some(d) = &hand.dial else { return };
    let r = panel(d, screen);
    let ink = ui::INK;
    let font = |s: f32| TextFont { font: pen.0.clone().into(), font_size: FontSize::Px(s), ..default() };
    let spot = |x: f32, y: f32| Node { position_type: PositionType::Absolute, left: px(x), top: px(y), ..default() };
    c.spawn((
        Panel,
        Node { width: px(WIDE), height: px(r.height()), border: UiRect::all(px(1)), border_radius: BorderRadius::all(px(ui::ROUND)), ..spot(r.min.x, r.min.y) },
        BackgroundColor(ui::BACK),
        BorderColor::all(ui::LINE),
        GlobalZIndex(15),
    ))
    .with_children(|c| {
        c.spawn((spot(PAD, 14.0), Text::new(d.kind.name()), font(15.0), TextColor(ink)));
        // what the real one has printed on it
        if let Kind::Resistor(ohms) = d.kind {
            let bands = bands(ohms);
            let body = Node { width: px(74), height: px(20), border_radius: BorderRadius::all(px(ui::ROUND)), ..spot(WIDE - PAD - 74.0, 13.0) };
            c.spawn((body, BackgroundColor(Color::srgb_u8(214, 178, 128)))).with_children(|c| {
                let n = bands.len();
                for (i, [r, g, b]) in bands.into_iter().enumerate() {
                    let x = if i + 1 == n { 60.0 } else { 9.0 + i as f32 * 11.0 };
                    c.spawn((Node { width: px(6), height: px(20), ..spot(x, 0.0) }, BackgroundColor(Color::srgb_u8(r, g, b))));
                }
            });
        }
        let foot = |c: &mut ChildSpawnerCommands| {
            c.spawn((spot(PAD, r.height() - 22.0), Text::new("enter takes it. shift + grab skips this"), font(11.0), TextColor(ink.with_alpha(0.5))));
        };
        if d.kind.buzzes() {
            for (k, r) in halves() {
                let on = k == d.kind;
                c.spawn((
                    Node {
                        width: px(r.width()),
                        height: px(r.height()),
                        align_items: AlignItems::Center,
                        justify_content: JustifyContent::Center,
                        border_radius: BorderRadius::all(px(ui::ROUND)),
                        ..spot(r.min.x, r.min.y)
                    },
                    BackgroundColor(if on { ui::PICK } else { ui::FIELD }),
                    children![(Text::new(if k == Kind::Buzzer { "active" } else { "passive" }), font(16.0), TextColor(ui::on(on)))],
                ));
            }
            let about = if d.kind == Kind::Buzzer { "beeps by itself when it gets power,\nalways the same pitch" } else { "plays any pitch, but needs a signal\nlike tone() or pwm. steady power is silent" };
            c.spawn((spot(PAD, 101.0), Text::new(about), font(13.0), TextColor(ink.with_alpha(0.75))));
            return foot(c);
        }
        let bad = !d.text.is_empty() && d.base.typed(&d.text).is_none();
        let field = Node {
            width: px(WIDE - 2.0 * PAD),
            height: px(36),
            padding: UiRect::axes(px(12), px(0)),
            align_items: AlignItems::Center,
            border: UiRect::all(px(if bad { 2.0 } else { 1.0 })),
            border_radius: BorderRadius::all(px(ui::ROUND)),
            ..spot(PAD, 46.0)
        };
        let edge = if bad { ui::INK } else { ui::DIM };
        c.spawn((field, BackgroundColor(ui::FIELD), BorderColor::all(edge))).with_children(|c| {
            if d.text.is_empty() {
                c.spawn((Text::new(d.kind.typed_hint().unwrap_or_default()), font(14.0), TextColor(ink.with_alpha(0.45))));
            } else {
                c.spawn((Text::new(d.text.clone()), font(17.0), TextColor(ink)));
                c.spawn((Node { width: px(1.5), height: px(18), margin: UiRect::left(px(2)), ..default() }, BackgroundColor(ink)));
            }
        });
        for row in 0..sliders(d.kind) {
            let y = TRACK_Y[row];
            if row == 1 {
                c.spawn((spot(PAD, y - 34.0), Text::new("seconds it stays off"), font(12.0), TextColor(ink.with_alpha(0.6))));
            }
            let all = stops(d.kind, row);
            let w = WIDE - 2.0 * PAD;
            let f = place(d.kind, row, &all);
            let bar = |w: f32, x: f32| Node { width: px(w), height: px(2), ..spot(x, y - 1.0) };
            c.spawn((bar(w, PAD), BackgroundColor(ui::LINE)));
            c.spawn((bar(w * f, PAD), BackgroundColor(ui::INK)));
            // a mark and a number every 10x
            let marks: Vec<f64> = match d.kind {
                Kind::Display(_) | Kind::Logic(_) => all.clone(),
                Kind::Zener(_) => vec![2.4, 3.3, 5.1, 9.1, 15.0, 33.0],
                Kind::Guard(..) if row == 0 => vec![3.0, 5.0, 9.0, 12.0, 24.0, 60.0],
                Kind::Guard(..) => vec![0.1, 0.5, 1.0, 3.0, 10.0, 60.0],
                _ => all.iter().copied().filter(|v| (v.log10() - v.log10().round()).abs() < 1e-6).collect(),
            };
            for v in marks {
                let k = put(d.kind, row, v);
                let x = PAD + w * place(k, row, &all);
                c.spawn((Node { width: px(1.5), height: px(8), ..spot(x - 0.75, y + 7.0) }, BackgroundColor(ink.with_alpha(0.35))));
                let name = match k {
                    Kind::Display(n) => n.to_string(),
                    Kind::Logic(n) => format!("{n:02}"),
                    Kind::Guard(..) => format!("{v}"),
                    _ => crate::parts::si(v, ""),
                };
                c.spawn((
                    Node { width: px(40), justify_content: JustifyContent::Center, ..spot(x - 20.0, y + 16.0) },
                    children![(Text::new(name), font(11.0), TextColor(ink.with_alpha(0.55)))],
                ));
            }
            let size = if d.drag == Some(row) { 20.0 } else { 16.0 };
            c.spawn((
                Node { width: px(size * 0.5), height: px(size), border_radius: BorderRadius::all(px(1)), ..spot(PAD + w * f - size * 0.25, y - size * 0.5) },
                BackgroundColor(ink),
            ));
        }
        foot(c);
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn slider_covers_everything() {
        for k in [Kind::Resistor(1.0), Kind::Ceramic(1e-9), Kind::Electro(1e-6), Kind::Display(1), Kind::Zener(5.1), Kind::Logic(4), Kind::Fuse(1.0), Kind::Guard(5.0, 3.0)] {
            for row in 0..sliders(k) {
            let all = stops(k, row);
            assert!(all.windows(2).all(|w| w[0] < w[1]), "{all:?}");
            for v in &all {
                // the part takes the value as it is
                assert_eq!(get(put(k, row, *v), row), Some(*v));
            }
            assert_eq!((place(put(k, row, all[0]), row, &all), place(put(k, row, *all.last().unwrap()), row, &all)), (0.0, 1.0));
            }
        }
        assert!(stops(Kind::Resistor(1.0), 0).contains(&4700.0));
        assert_eq!(Kind::Resistor(1.0).with(220.0).name(), "220Ω resistor");
    }
}
