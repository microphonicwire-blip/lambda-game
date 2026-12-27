//! f while drilling: pick a part by name and get blue circles where its pins go

use crate::Mode;
use crate::dial::Pen;
use crate::edit::{Hand, Ptr, Typing, fresh_fit};
use crate::find::score;
use crate::gadgets::LOGIC;
use crate::job::{Desk, cell, local};
use crate::parts::{Kind, SPAN, THICK, Tint};
use crate::slab::{Ink, Marks, Pose, Slab, inside, on_board};
use crate::sound::Sfx;
use crate::tools::{Drill, Tool};
use bevy::prelude::*;
use crate::ui;
use bevy::text::FontSize;
use bevy::ui::UiTransform;
use pcb::{At, Board};

/// ring size, the white one fits inside
const RING: f32 = 1.1;
const ROWS: usize = 8;
const ROW: f32 = 30.0;
const WIDE: f32 = 340.0;
const TOP: f32 = 96.0;
const HEAD: f32 = 46.0;

/// pins of one part on the board
pub struct Layout {
    kind: Kind,
    pins: Vec<At>,
}

impl Layout {
    /// pins that still need a hole
    fn todo<'a>(&'a self, b: &'a Board) -> impl Iterator<Item = (usize, At)> + 'a {
        self.pins.iter().copied().enumerate().filter(|p| !b.leg_hole(p.1))
    }
}

#[derive(Resource, Default)]
pub struct Stencil {
    search: Option<Search>,
    /// following the mouse: what, rotation, and span for the bendy ones
    held: Option<(Kind, u8, f32)>,
    /// where the held one would go right now
    ghost: Option<Layout>,
    placed: Vec<Layout>,
}

#[derive(Default, Clone, PartialEq)]
pub struct Search {
    text: String,
    hits: Vec<usize>,
    at: usize,
}

impl Stencil {
    pub fn holding(&self) -> bool {
        self.held.is_some()
    }

    pub fn hint(&self) -> Option<String> {
        if self.search.is_some() {
            return Some("type a part, up and down to pick, enter takes it, esc closes".into());
        }
        if let Some((k, ..)) = self.held {
            let bend = if k.bendy() { ", q and e change the length" } else { "" };
            return Some(format!("click where the {} goes. r rotates{bend}, right click drops it", name(k)));
        }
        (!self.placed.is_empty()).then(|| "drill inside the blue circles, d does all of them, right click removes the layout. f finds another part".into())
    }

    /// pin the mouse is close enough to
    pub fn snap(&self, b: &Board, p: Vec2) -> Option<At> {
        let all = self.placed.iter().flat_map(|l| l.todo(b));
        let near = all.map(|(_, at)| (local(b, at).distance(p), at)).filter(|n| n.0 < 1.5);
        near.min_by(|a, b| a.0.total_cmp(&b.0)).map(|n| n.1)
    }

    /// which pin this is, for the label
    pub fn pin(&self, at: At) -> Option<String> {
        let l = self.placed.iter().find(|l| l.pins.contains(&at))?;
        let i = l.pins.iter().position(|p| *p == at)?;
        Some(format!("{} of the {}", l.kind.leg_names()[i], name(l.kind)))
    }

    #[cfg(test)]
    pub fn put(&mut self, kind: Kind, pins: Vec<At>) {
        self.placed.push(Layout { kind, pins });
    }

    /// done ones go away
    pub fn prune(&mut self, b: &Board) -> bool {
        let n = self.placed.len();
        self.placed.retain(|l| l.todo(b).next().is_some());
        self.placed.len() != n
    }
}

/// what it is, not which one
fn name(k: Kind) -> String {
    match k {
        Kind::Resistor(_) => "resistor".into(),
        Kind::Led(_) => "led".into(),
        Kind::Pot(_) => "pot".into(),
        Kind::Ceramic(_) => "ceramic capacitor".into(),
        Kind::Electro(_) => "electrolytic capacitor".into(),
        Kind::Zener(_) => "zener".into(),
        Kind::Fuse(_) => "fuse".into(),
        Kind::Guard(..) => "voltage guard".into(),
        Kind::Buzzer => "buzzer".into(),
        k => k.name(),
    }
}

/// one of everything that has its own set of holes
fn list() -> Vec<Kind> {
    let mut all = vec![];
    for k in Kind::TRAY {
        match k {
            Kind::Blank => {}
            Kind::Led(t) if t != Tint::Red => {}
            Kind::Display(_) => all.extend((1..=4).map(Kind::Display)),
            Kind::Logic(_) => all.extend(LOGIC.map(Kind::Logic)),
            k => all.push(k),
        }
    }
    all
}

fn search(text: &str) -> Vec<usize> {
    let mut hits: Vec<(u32, usize)> = list().iter().enumerate().filter_map(|(i, k)| Some((score(*k, &name(*k), text)?, i))).collect();
    hits.sort();
    hits.into_iter().map(|h| h.1).collect()
}

fn panel(screen: Vec2) -> Rect {
    let min = vec2((screen.x - WIDE) * 0.5, TOP);
    Rect::from_corners(min, min + vec2(WIDE, HEAD + ROWS as f32 * ROW + 8.0))
}

/// first row shown, so the picked one is always in view
fn first(s: &Search) -> usize {
    s.at.saturating_sub(ROWS - 1)
}

/// opening and typing, before anything else gets to see the keys
pub fn run(
    window: Single<&Window>,
    (mode, tool, hand, saw): (Res<Mode>, Res<Tool>, Res<Hand>, Res<crate::saw::Saw>),
    mut keys: ResMut<ButtonInput<KeyCode>>,
    mut ptr: ResMut<Ptr>,
    mut typing: ResMut<Typing>,
    mut s: ResMut<Stencil>,
    mut sfx: MessageWriter<Sfx>,
) {
    if *mode != Mode::Edit || *tool != Tool::Drill || saw.busy() || !hand.empty() {
        if s.search.is_some() || s.held.is_some() || !s.placed.is_empty() {
            *s = default();
        }
        return;
    }
    let Some(mut q) = s.search.clone() else {
        if keys.just_pressed(KeyCode::KeyF) {
            keys.clear_just_pressed(KeyCode::KeyF);
            typing.inbox.clear();
            (s.held, s.ghost) = (None, None);
            s.search = Some(Search { hits: search(""), ..default() });
            sfx.write(Sfx::Detent);
        }
        return;
    };
    let mut pick = None;
    let mut close = ptr.cancel;
    let r = panel(vec2(window.width(), window.height()));
    let row = ((ptr.pos.y - r.min.y - HEAD) / ROW).floor();
    let over = (r.contains(ptr.pos) && row >= 0.0 && row < ROWS as f32).then(|| first(&q) + row as usize).filter(|i| *i < q.hits.len());
    if ptr.pressed {
        pick = over;
        close |= !r.contains(ptr.pos);
    }
    let step = keys.just_pressed(KeyCode::ArrowDown) as i32 - keys.just_pressed(KeyCode::ArrowUp) as i32 + keys.just_pressed(KeyCode::Tab) as i32 - ptr.wheel.signum() as i32 * (ptr.wheel != 0.0) as i32;
    let before = q.text.clone();
    for ch in std::mem::take(&mut typing.inbox) {
        match ch {
            '\u{8}' => drop(q.text.pop()),
            '\n' => pick = Some(q.at),
            ch if !ch.is_control() && q.text.len() < 24 => q.text.extend(ch.to_lowercase()),
            _ => {}
        }
    }
    if q.text != before {
        (q.hits, q.at) = (search(&q.text), 0);
        sfx.write(Sfx::Detent);
    } else if step != 0 && !q.hits.is_empty() {
        q.at = (q.at as i32 + step).rem_euclid(q.hits.len() as i32) as usize;
        sfx.write(Sfx::Detent);
    }
    // nothing else gets these
    keys.reset_all();
    (ptr.pressed, ptr.cancel, ptr.wheel, ptr.zoom, ptr.ray) = (false, false, 0.0, 0.0, None);
    if let Some(i) = pick {
        if let Some(i) = q.hits.get(i) {
            s.held = Some((list()[*i], 0, SPAN));
            close = true;
            sfx.write(Sfx::Pick);
        } else {
            sfx.write(Sfx::Nope);
        }
    }
    let next = (!close).then_some(q);
    if s.search != next {
        s.search = next;
    }
}

/// put it down, take it away, and draw the circles
pub fn place(
    keys: Res<ButtonInput<KeyCode>>,
    pose: Res<Pose>,
    slab: Single<&Transform, With<Slab>>,
    mut desk: ResMut<Desk>,
    mut drill: ResMut<Drill>,
    mut ptr: ResMut<Ptr>,
    mut hand: ResMut<Hand>,
    mut marks: ResMut<Marks>,
    mut s: ResMut<Stencil>,
    mut sfx: MessageWriter<Sfx>,
) {
    let s = s.bypass_change_detection();
    let desk = desk.bypass_change_detection();
    let Some(b) = &desk.job.board else {
        (s.held, s.ghost) = (None, None);
        return s.placed.clear();
    };
    if s.prune(b) {
        sfx.write(Sfx::Ting);
    }
    let spot = on_board(&ptr, &slab, desk.flipped).filter(|p| !pose.moving(desk) && inside(&desk.job, *p));
    s.ghost = None;
    if let Some((kind, rot, span)) = &mut s.held {
        if keys.just_pressed(KeyCode::KeyR) {
            *rot = (*rot + 1) % 4;
            sfx.write(Sfx::Detent);
        }
        let bend = keys.just_pressed(KeyCode::KeyE) as i32 - keys.just_pressed(KeyCode::KeyQ) as i32;
        if kind.bendy() && bend != 0 {
            *span = (*span / 2.54 + bend as f32).round().clamp(3.0, 14.0) * 2.54;
            sfx.write(Sfx::Detent);
        }
        let fit = spot.and_then(|p| fresh_fit(&desk.job, *kind, p, *span, *rot));
        let mut done = ptr.cancel;
        if done {
            sfx.write(Sfx::Back);
        }
        if let Some(f) = fit {
            for at in &f.holes {
                marks.0.push((local(b, *at), RING, if f.bad.contains(at) { Ink::Red } else { Ink::Blue }));
            }
            if ptr.pressed {
                if !f.bad.is_empty() {
                    hand.say("something is in the way");
                    sfx.write(Sfx::Nope);
                } else if f.missing.is_empty() {
                    hand.say("those holes are all there already");
                    sfx.write(Sfx::Nope);
                } else {
                    s.placed.push(Layout { kind: *kind, pins: f.holes.clone() });
                    sfx.write(Sfx::Plug);
                    done = true;
                }
            }
            if !done {
                s.ghost = Some(Layout { kind: *kind, pins: f.holes });
            }
        }
        (ptr.pressed, ptr.cancel) = (false, false);
        if done {
            s.held = None;
        }
    } else if ptr.cancel
        && let Some(p) = spot
        && !b.leg_hole(cell(b, p))
        && let Some(i) = s.placed.iter().position(|l| l.pins.iter().any(|at| local(b, *at).distance(p) < 2.6))
    {
        s.placed.remove(i);
        ptr.cancel = false;
        sfx.write(Sfx::Back);
    } else if keys.just_pressed(KeyCode::KeyD) && !drill.busy() {
        let all: Vec<At> = s.placed.iter().flat_map(|l| l.todo(b)).map(|p| p.1).collect();
        if all.is_empty() {
            sfx.write(Sfx::Nope);
        }
        drill.queue.extend(all);
    }
    for l in &s.placed {
        for (_, at) in l.todo(b) {
            marks.0.push((local(b, at), RING, Ink::Blue));
        }
    }
}

#[derive(Component)]
pub struct Tag(usize);

/// pin names next to the circles
pub fn tags(
    s: Res<Stencil>,
    desk: Res<Desk>,
    pen: Res<Pen>,
    slab: Single<&Transform, With<Slab>>,
    cam: Single<(&Camera, &GlobalTransform)>,
    mut q: Query<(&Tag, &mut Node, &mut Text, &mut Visibility, &mut UiTransform, &mut TextFont)>,
    mut c: Commands,
) {
    let mut want: Vec<(Vec2, Rot2, f32, &str)> = vec![];
    if let Some(b) = &desk.job.board {
        let y = if desk.flipped { -THICK } else { 0.0 };
        let see = |p: Vec2| cam.0.world_to_viewport(cam.1, slab.transform_point(vec3(p.x, y, p.y))).ok();
        for l in s.placed.iter().chain(&s.ghost) {
            let at: Vec<Vec2> = l.pins.iter().map(|p| local(b, *p)).collect();
            let (lo, hi) = at.iter().fold((Vec2::MAX, Vec2::MIN), |a, p| (a.0.min(*p), a.1.max(*p)));
            for (i, _) in l.todo(b) {
                let out = outward(at[i], lo, hi);
                let (Some(p), Some(q)) = (see(at[i]), see(at[i] + out)) else { continue };
                let mm = p.distance(q);
                let dir = (q - p).normalize_or(Vec2::Y);
                let name = l.kind.leg_names()[i];
                let size = (mm * 0.95).clamp(9.0, 18.0);
                let len = name.len() as f32 * size * 0.58;
                // sideways when the next pins name would be in the way
                let tilt = dir.y.abs() > 0.7 && len > mm * 2.4;
                let far = mm * 1.75 + if tilt || dir.x.abs() > 0.7 { len * 0.5 } else { size * 0.6 };
                want.push((p + dir * far, if tilt { Rot2::degrees(-90.0) } else { Rot2::IDENTITY }, size, name));
            }
        }
    }
    let have = q.iter().count();
    for (tag, mut node, mut text, mut vis, mut turn, mut font) in &mut q {
        let Some((p, rot, size, name)) = want.get(tag.0) else {
            vis.set_if_neq(Visibility::Hidden);
            continue;
        };
        vis.set_if_neq(Visibility::Visible);
        (node.left, node.top) = (px(p.x - 50.0), px(p.y - 10.0));
        if text.0 != *name {
            text.0 = name.to_string();
        }
        turn.set_if_neq(UiTransform { rotation: *rot, ..default() });
        font.font_size = FontSize::Px(*size);
    }
    for i in have..want.len() {
        c.spawn((
            Tag(i),
            Node { position_type: PositionType::Absolute, width: px(100), height: px(20), ..default() },
            Text::default(),
            TextLayout { justify: Justify::Center, ..default() },
            TextFont { font: pen.0.clone().into(), ..default() },
            TextColor(ui::INK),
            TextShadow { offset: Vec2::splat(1.0), color: Color::BLACK.with_alpha(0.9) },
            UiTransform::default(),
            Visibility::Hidden,
        ));
    }
}

/// away from the part, so names dont end up inside of it
fn outward(p: Vec2, lo: Vec2, hi: Vec2) -> Vec2 {
    let (size, mid) = (hi - lo, (lo + hi) * 0.5);
    if size.y < 0.1 {
        return Vec2::Y;
    }
    if size.x < 0.1 {
        return Vec2::X;
    }
    let edge = |v: f32, a: f32, b: f32| (v - a).min(b - v);
    // on a square one the corners could go either way, so look at which side its flush with
    let (x, y) = (edge(p.x, lo.x, hi.x), edge(p.y, lo.y, hi.y));
    if y <= x + 0.1 && !(x < 0.1 && size.x < size.y) { vec2(0.0, (p.y - mid.y).signum()) } else { vec2((p.x - mid.x).signum(), 0.0) }
}

#[derive(Component)]
pub struct Panel;

pub fn draw(window: Single<&Window>, s: Res<Stencil>, pen: Res<Pen>, old: Query<Entity, With<Panel>>, mut last: Local<Option<(Search, Vec2)>>, mut c: Commands) {
    let screen = vec2(window.width(), window.height());
    let now = s.search.clone().map(|q| (q, screen));
    if *last == now {
        return;
    }
    *last = now;
    old.iter().for_each(|e| c.entity(e).despawn());
    let Some(q) = &s.search else { return };
    let r = panel(screen);
    let ink = ui::INK;
    let font = |s: f32| TextFont { font: pen.0.clone().into(), font_size: FontSize::Px(s), ..default() };
    let spot = |x: f32, y: f32| Node { position_type: PositionType::Absolute, left: px(x), top: px(y), ..default() };
    c.spawn((
        Panel,
        Node { width: px(r.width()), height: px(r.height()), border: UiRect::all(px(1)), border_radius: BorderRadius::all(px(ui::ROUND)), ..spot(r.min.x, r.min.y) },
        BackgroundColor(ui::BACK),
        BorderColor::all(ui::LINE),
        GlobalZIndex(15),
    ))
    .with_children(|c| {
        let (text, dim) = if q.text.is_empty() { ("which part are the holes for?".into(), 0.45) } else { (format!("{}|", q.text), 1.0) };
        c.spawn((spot(16.0, 14.0), Text::new(text), font(16.0), TextColor(ink.with_alpha(dim))));
        if q.hits.is_empty() {
            c.spawn((spot(16.0, HEAD + 6.0), Text::new("nothing like that"), font(14.0), TextColor(ink.with_alpha(0.5))));
        }
        let all = list();
        for (row, i) in q.hits.iter().enumerate().skip(first(q)).take(ROWS) {
            let k = all[*i];
            let y = HEAD + (row - first(q)) as f32 * ROW;
            let on = row == q.at;
            let back = if on { ui::PICK } else { Color::NONE };
            let ink = ui::on(on);
            c.spawn((
                Node {
                    width: px(WIDE - 16.0),
                    height: px(ROW - 2.0),
                    padding: UiRect::axes(px(8), px(0)),
                    align_items: AlignItems::Center,
                    justify_content: JustifyContent::SpaceBetween,
                    border_radius: BorderRadius::all(px(ui::ROUND)),
                    ..spot(8.0, y)
                },
                BackgroundColor(back),
                children![
                    (Text::new(name(k)), font(14.0), TextColor(ink)),
                    (Text::new(format!("{} pins", k.pins().len())), font(12.0), TextColor(ink.with_alpha(0.6)))
                ],
            ));
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn finds_layouts_by_plain_names() {
        let all = list();
        let best = |t: &str| search(t).first().map(|i| all[*i]);
        assert!(matches!(best("led"), Some(Kind::Led(_))));
        assert!(matches!(best("resistor"), Some(Kind::Resistor(_))));
        assert!(matches!(best("capacitor"), Some(Kind::Ceramic(_) | Kind::Electro(_))));
        assert!(matches!(best("fuse"), Some(Kind::Fuse(_))));
        assert_eq!((best("esp"), best("usb"), best("4 digit")), (Some(Kind::Esp32), Some(Kind::Usb), Some(Kind::Display(4))));
        assert_eq!((best("3.3"), best("74hc595")), (Some(Kind::Reg), Some(Kind::Logic(595))));
        assert_eq!(best("banana"), None);
        // only one led in there, no colours
        assert_eq!(all.iter().filter(|k| matches!(k, Kind::Led(_))).count(), 1);
        assert_eq!(search("").len(), all.len());
    }

    #[test]
    fn circles_go_away_one_by_one() {
        let mut b = Board::new(60, 60);
        let mut s = Stencil::default();
        s.put(Kind::Led(Tint::Red), vec![(20, 20), (24, 20)]);
        s.put(Kind::Button, vec![(40, 10), (40, 22), (48, 10), (48, 22)]);
        let near = local(&b, (20, 20)) + vec2(0.9, 0.7);
        assert_eq!(s.snap(&b, near), Some((20, 20)));
        assert_eq!(s.pin((24, 20)).unwrap(), "- of the led");
        b.drill((20, 20)).unwrap();
        assert!(!s.prune(&b) && s.placed.len() == 2);
        assert_eq!(s.placed[0].todo(&b).collect::<Vec<_>>(), [(1, (24, 20))]);
        assert_eq!(s.snap(&b, near), None);
        b.drill((24, 20)).unwrap();
        assert!(s.prune(&b) && s.placed.len() == 1);
    }

    #[test]
    fn names_point_away() {
        let (lo, hi) = (vec2(-7.6, -7.6), vec2(7.6, 7.6));
        assert_eq!(outward(vec2(-7.6, 5.0), lo, hi), vec2(-1.0, 0.0));
        assert_eq!(outward(vec2(5.0, 7.6), lo, hi), vec2(0.0, 1.0));
        // both rows of a dip
        assert_eq!(outward(vec2(-3.8, 3.8), vec2(-3.8, -3.8), vec2(3.8, 3.8)), vec2(0.0, 1.0));
        assert_eq!(outward(vec2(0.0, 0.0), Vec2::ZERO, vec2(5.0, 0.0)), Vec2::Y);
    }
}
