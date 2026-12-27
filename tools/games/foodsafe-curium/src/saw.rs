//! the little table saw that cuts a blank down to size

use crate::bench::{Bin, Eye};
use crate::edit::{Hand, Pick, Ptr, Target, Typing, toss};
use crate::job::Desk;
use crate::look::Canvas;
use crate::parts::{Kit, THICK};
use crate::shapes::Geo;
use crate::slab::{BoardMat, Pose, board_mat, faces, sides};
use crate::sound::Sfx;
use crate::tools::chips;
use bevy::light::NotShadowCaster;
use bevy::prelude::*;
use pcb::{BLANK, Board, G, SMALLEST};
use std::f32::consts::{FRAC_PI_2, TAU};

/// near left corner of the bed, blanks get pushed into it
pub const CORNER: Vec3 = vec3(0.0, BED, -41.0);
const BED: f32 = 17.0;
const SIZE: Vec2 = vec2(126.0, 80.0);
const FULL: f32 = BLANK as f32 * G;
/// sizes click to half a pitch
const SNAP: f32 = 2.0;

#[derive(Default)]
enum Stage {
    #[default]
    Empty,
    /// picking a size
    Aim,
    Cut {
        t: f32,
    },
}

#[derive(Resource, Default)]
pub struct Saw {
    stage: Stage,
    size: (i32, i32),
    text: String,
    plates: Vec<Entity>,
    fresh: bool,
}

impl Saw {
    pub fn busy(&self) -> bool {
        !matches!(self.stage, Stage::Empty)
    }

    pub fn aiming(&self) -> bool {
        matches!(self.stage, Stage::Aim)
    }

    pub fn load(&mut self) {
        *self = Self { stage: Stage::Aim, size: (BLANK, BLANK), fresh: true, ..default() };
    }

    pub fn label(&self) -> String {
        let (w, h) = (self.size.0 as f32 * G, self.size.1 as f32 * G);
        let more = if self.text.is_empty() { "click to cut, or type something like 40x30".into() } else { format!("> {}", self.text) };
        format!("{w:.1} x {h:.1} mm\n{more}")
    }
}

/// moves along the cut
#[derive(Component)]
pub struct Head;
#[derive(Component)]
pub struct Blade;
/// red lines where it will cut, and the slots it leaves
#[derive(Component)]
pub struct Line {
    across: bool,
    slot: bool,
}
#[derive(Component)]
pub struct Piece;

const BLADE: f32 = 15.0;

pub fn setup(mut c: Commands, mut kit: Kit) {
    let (alu, black, steel, case, rubber) = (kit.look.alu.clone(), kit.look.black.clone(), kit.look.steel.clone(), kit.look.case.clone(), kit.look.rubber.clone());
    let mid = vec3(CORNER.x + SIZE.x * 0.5 - 3.0, 0.0, CORNER.z - SIZE.y * 0.5 + 3.0);
    let root = c
        .spawn((
            Target::Saw,
            Pick { c: vec3(0.0, 12.0, 0.0), h: vec3(SIZE.x * 0.5, 12.0, SIZE.y * 0.5) },
            Transform::from_translation(mid),
            Visibility::default(),
        ))
        .id();
    c.spawn((kit.shade(SIZE * 0.5 - 2.0, 3.0, 12.0, 0.65), Transform::from_xyz(0.0, 0.09, 0.0), ChildOf(root)));
    let mut put = |c: &mut Commands, g: Geo, m: &Handle<StandardMaterial>, y: f32| c.spawn((kit.solid(g, m), Transform::from_xyz(0.0, y, 0.0), ChildOf(root))).id();
    put(&mut c, Geo::rbox(vec3(SIZE.x - 6.0, BED - 5.0, SIZE.y - 6.0), 3.0), &case, 3.0 + (BED - 5.0) * 0.5);
    put(&mut c, Geo::rbox(vec3(SIZE.x, 3.0, SIZE.y), 1.2), &alu, BED - 1.5);
    let mut feet = Geo::default();
    for (x, z) in [(-1.0, -1.0), (1.0, -1.0), (-1.0, 1.0), (1.0, 1.0)] {
        feet.add(Geo::lathe(&[(5.0, 0.0), (5.0, 3.5), (0.0, 3.5)], 24).at(x * (SIZE.x * 0.5 - 10.0), 0.0, z * (SIZE.y * 0.5 - 10.0)));
    }
    put(&mut c, feet, &rubber, 0.0);
    // fences on the two sides the blank gets pushed against
    let mut fence = Geo::rbox(vec3(3.0, 4.0, SIZE.y), 0.8).at(-SIZE.x * 0.5 + 1.5, 0.0, 0.0);
    fence.add(Geo::rbox(vec3(SIZE.x, 4.0, 3.0), 0.8).at(0.0, 0.0, SIZE.y * 0.5 - 1.5));
    put(&mut c, fence, &black, BED + 1.0);
    // front panel: a green and a red button
    for (x, rgb) in [(-44.0, [34, 160, 74]), (-32.0, [186, 28, 24])] {
        let paint = kit.paint(rgb);
        let g = Geo::lathe(&[(3.6, 0.0), (3.6, 1.4), (3.2, 1.9), (0.0, 1.9)], 24);
        c.spawn((kit.solid(g, &paint), Transform::from_xyz(x, 8.6, SIZE.y * 0.5 - 3.4).with_rotation(Quat::from_rotation_x(FRAC_PI_2)), ChildOf(root)));
    }
    // rulers along both fences, millimetres
    let mut ruler = Canvas::new(SIZE.x, SIZE.y, 12.0);
    let ink = [40, 44, 50];
    for i in 0..=119 {
        let long = if i % 10 == 0 { 4.4 } else if i % 5 == 0 { 3.2 } else { 2.0 };
        ruler.rect(3.0 + i as f32 - 0.07, SIZE.y - 3.0 - long, 0.14, long, ink);
        if i < 74 {
            ruler.rect(3.0, SIZE.y - 3.0 - i as f32 - 0.07, long, 0.14, ink);
        }
        if i % 10 == 0 && i > 0 {
            ruler.text(&i.to_string(), 3.0 + i as f32, SIZE.y - 9.0, 2.2, ink, false);
            if i < 74 {
                ruler.text(&i.to_string(), 10.0, SIZE.y - 3.0 - i as f32, 2.2, ink, false);
            }
        }
    }
    let print = kit.print(ruler);
    c.spawn((print, Transform::from_xyz(0.0, BED + 0.03, 0.0), ChildOf(root)));

    // motor, guard and blade. origin is on top of the board at the front of the cut, it cuts towards -z
    let head = c.spawn((Head, Transform::default(), Visibility::default())).id();
    let yellow = kit.rough(crate::grain::Grain::Plastic, 20.0, crate::look::plastic([224, 158, 22], 0.4));
    let hub = 9.5;
    let side = Quat::from_rotation_z(-FRAC_PI_2);
    let turned = |g: Geo, x: f32| g.xf(Transform::from_xyz(x, hub, 0.0).with_rotation(side));
    let motor = Geo::lathe(&[(0.0, 0.0), (8.6, 0.0), (9.4, 0.8), (9.4, 24.0), (8.4, 26.0), (0.0, 26.0)], 40);
    c.spawn((kit.solid(turned(motor, 3.0), &yellow), ChildOf(head)));
    let mut ribs = Geo::default();
    for i in 0..5 {
        ribs.add(turned(Geo::lathe(&[(9.2, 0.0), (9.9, 0.2), (9.9, 1.3), (9.2, 1.5)], 40), 9.0 + i as f32 * 3.2));
    }
    ribs.add(turned(Geo::lathe(&[(6.0, 0.0), (6.0, 1.2), (0.0, 1.2)], 32), 28.8));
    // half round guard over the blade
    let guard: Vec<Vec3> = (0..=20).map(|i| { let a = i as f32 / 20.0 * std::f32::consts::PI; vec3(0.0, hub + a.sin() * (BLADE + 1.5), a.cos() * (BLADE + 1.5)) }).collect();
    ribs.add(Geo::tube(&guard, 2.1, 12));
    ribs.add(Geo::rbox(vec3(3.6, 5.0, 8.0), 1.0).at(1.6, hub + BLADE - 1.0, 0.0));
    c.spawn((kit.solid(ribs, &black), ChildOf(head)));
    let mut disc = Geo::lathe(&[(0.0, -0.35), (BLADE - 0.8, -0.35), (BLADE - 0.8, 0.35), (0.0, 0.35)], 64);
    for i in 0..36 {
        let t = Transform::from_rotation(Quat::from_rotation_y(i as f32 / 36.0 * TAU)) * Transform::from_xyz(BLADE - 0.4, 0.0, 0.0).with_rotation(Quat::from_rotation_y(0.5));
        disc.add(Geo::rbox(vec3(1.7, 0.9, 1.3), 0.1).xf(t));
    }
    disc.add(Geo::lathe(&[(3.4, -0.8), (3.4, 0.8), (0.0, 0.8)], 24));
    c.spawn((kit.solid(disc, &steel), Blade, Transform::from_xyz(0.0, hub, 0.0).with_rotation(side), ChildOf(head)));

    let laser = kit.mats.add(StandardMaterial {
        base_color: Color::srgba(0.0, 0.0, 0.0, 0.9),
        emissive: LinearRgba::rgb(1.0, 0.05, 0.03) * 900.0,
        alpha_mode: AlphaMode::Blend,
        ..default()
    });
    let slot = kit.mats.add(crate::look::plastic([52, 44, 30], 0.9));
    for across in [false, true] {
        for (is_slot, m) in [(false, &laser), (true, &slot)] {
            let w = if is_slot { 0.9 } else { 0.35 };
            let g = Geo::rbox(vec3(w, 0.05, 1.0), 0.02).at(0.0, 0.0, -0.5);
            c.spawn((Line { across, slot: is_slot }, kit.solid(g, m), Transform::default(), Visibility::Hidden, NotShadowCaster));
        }
    }
}

/// part of the blank, `at` is its near left corner in grid steps
fn plate(c: &mut Commands, kit: &mut Kit, boards: &mut Assets<BoardMat>, at: (i32, i32), size: (i32, i32)) -> Entity {
    let mid = CORNER + vec3((at.0 as f32 + size.0 as f32 * 0.5) * G, THICK, -(at.1 as f32 + size.1 as f32 * 0.5) * G);
    let e = c.spawn((Piece, Transform::from_translation(mid), Visibility::default())).id();
    let mat = boards.add(board_mat(None, size.0, size.1, default(), &mut kit.images));
    c.spawn((Mesh3d(kit.meshes.add(faces(size.0, size.1).mesh())), MeshMaterial3d(mat), ChildOf(e)));
    let edge = kit.paint([188, 172, 112]);
    c.spawn((kit.solid(sides(size.0, size.1), &edge), ChildOf(e)));
    e
}

/// "40x30", "40 x 30" or just "40" for a square
fn parse(s: &str) -> Option<(i32, i32)> {
    let mut n = s.split(['x', ' ', '*', ',']).filter(|p| !p.is_empty()).map(|p| p.parse::<f32>().ok());
    let w = n.next()??;
    let h = match n.next() {
        Some(h) => h?,
        None => w,
    };
    let steps = |v: f32| ((v / G).round() as i32).clamp(SMALLEST, BLANK);
    n.next().is_none().then_some((steps(w), steps(h)))
}

fn from_mouse(p: Vec2) -> (i32, i32) {
    let steps = |mm: f32| {
        let n = ((mm / G / SNAP).round() * SNAP) as i32;
        if n >= BLANK - 5 { BLANK } else { n.max(SMALLEST) }
    };
    (steps(p.x - CORNER.x), steps(CORNER.z - p.y))
}

const SPIN_UP: f32 = 0.3;
const PASS: f32 = 0.75;
const TURN: f32 = 0.35;

pub fn run(
    time: Res<Time>,
    mut ptr: ResMut<Ptr>,
    mut saw: ResMut<Saw>,
    mut typing: ResMut<Typing>,
    mut desk: ResMut<Desk>,
    mut pose: ResMut<Pose>,
    (mut eye, mut hand): (ResMut<Eye>, ResMut<Hand>),
    mut head: Single<&mut Transform, With<Head>>,
    mut blade: Single<&mut Transform, (With<Blade>, Without<Head>)>,
    mut lines: Query<(&Line, &mut Transform, &mut Visibility), (Without<Head>, Without<Blade>)>,
    pieces: Query<&Transform, (With<Piece>, Without<Head>, Without<Blade>, Without<Line>)>,
    bin: Single<(Entity, &GlobalTransform), With<Bin>>,
    mut boards: ResMut<Assets<BoardMat>>,
    mut c: Commands,
    mut kit: Kit,
    mut sfx: MessageWriter<Sfx>,
) {
    let dt = time.delta_secs();
    let saw = &mut *saw;
    let top = CORNER + Vec3::Y * THICK;
    let rest = Transform::from_xyz(CORNER.x + 88.0, BED + 6.0, CORNER.z - 56.0).with_rotation(Quat::from_rotation_y(0.0));
    let mut goal = rest;
    let mut spin = 0.0;
    let (w, h) = (saw.size.0 as f32 * G, saw.size.1 as f32 * G);
    let mut done = [0.0, 0.0];
    let mut show = false;
    match &mut saw.stage {
        Stage::Empty => {}
        Stage::Aim => {
            if std::mem::take(&mut saw.fresh) {
                eye.close_up(vec2(CORNER.x + FULL * 0.5, CORNER.z - FULL * 0.5), Vec2::splat(FULL * 0.5 + 6.0));
                saw.plates = vec![plate(&mut c, &mut kit, &mut boards, (0, 0), (BLANK, BLANK))];
            }
            goal = Transform::from_translation(vec3(CORNER.x + FULL + 6.0, top.y + 6.0, CORNER.z + 12.0));
            show = true;
            let mut go = ptr.pressed && ptr.ray.is_some();
            for ch in std::mem::take(&mut typing.inbox) {
                match ch {
                    '\n' => go = true,
                    '\u{8}' => drop(saw.text.pop()),
                    ch if (ch.is_ascii_digit() || ".x ".contains(ch)) && saw.text.len() < 11 => saw.text.push(ch),
                    _ => {}
                }
            }
            // moving the mouse takes over again
            if ptr.delta.length() > 3.0 {
                saw.text.clear();
            }
            let new = if saw.text.is_empty() { ptr.on_plane(top.y).map(from_mouse) } else { parse(&saw.text) };
            if let Some(new) = new.filter(|n| *n != saw.size) {
                saw.size = new;
                sfx.write(Sfx::Detent);
            }
            if ptr.cancel {
                ptr.cancel = false;
                saw.plates.drain(..).for_each(|e| c.entity(e).despawn());
                saw.stage = Stage::Empty;
                eye.reset();
                sfx.write(Sfx::Back);
            } else if go {
                ptr.pressed = false;
                let (a, b) = saw.size;
                saw.plates.drain(..).for_each(|e| c.entity(e).despawn());
                saw.plates.push(plate(&mut c, &mut kit, &mut boards, (0, 0), (a, b)));
                if a < BLANK {
                    saw.plates.push(plate(&mut c, &mut kit, &mut boards, (a, 0), (BLANK - a, BLANK)));
                }
                if b < BLANK {
                    saw.plates.push(plate(&mut c, &mut kit, &mut boards, (0, b), (a, BLANK - b)));
                }
                saw.stage = Stage::Cut { t: 0.0 };
            }
        }
        Stage::Cut { t } => {
            let before = *t;
            *t += dt;
            let t = *t;
            spin = 1.0;
            let cuts = [saw.size.0 < BLANK, saw.size.1 < BLANK];
            let mut from = SPIN_UP;
            for (i, _) in cuts.iter().enumerate().filter(|c| *c.1) {
                let u = ((t - from) / PASS).clamp(0.0, 1.0);
                done[i] = u;
                if before < from && t >= from {
                    sfx.write(Sfx::Saw);
                }
                if t < from + PASS + TURN * 0.4 {
                    // first one goes away from you, second one along the front
                    let len = if i == 0 { FULL } else { w };
                    let run = -BLADE * 0.6 + (len + BLADE * 1.2) * u;
                    let lift = if t < from { (from - t) / SPIN_UP * 14.0 } else { ((t - from - PASS) / TURN).max(0.0) * 14.0 };
                    let at = if i == 0 { top + vec3(w, 0.0, -run) } else { top + vec3(run, 0.0, -h) };
                    let turn = Quat::from_rotation_y(if i == 0 { 0.0 } else { -FRAC_PI_2 });
                    goal = Transform::from_translation(at + Vec3::Y * lift).with_rotation(turn);
                    if u > 0.0 && u < 1.0 {
                        chips(&mut c, &mut kit, at, turn * Vec3::Z, 2);
                    }
                    break;
                }
                from += PASS + TURN;
            }
            if t > from + 0.12 {
                // scraps to the bin, the rest to the mat
                for (i, e) in saw.plates.drain(..).enumerate() {
                    if i > 0 && let Ok(at) = pieces.get(e) {
                        toss(e, *at, *bin, &mut c);
                    } else {
                        c.entity(e).despawn();
                    }
                }
                desk.change().board = Some(Board::new(saw.size.0, saw.size.1));
                desk.flipped = false;
                pose.from = Some((top + vec3(w * 0.5, 0.0, -h * 0.5), 1.0));
                saw.stage = Stage::Empty;
                eye.reset();
                hand.say("now drill some holes: 2");
                sfx.write(Sfx::Pick);
            }
        }
    }

    let k = 1.0 - (-dt * 22.0).exp();
    head.translation = head.translation.lerp(goal.translation, k);
    head.rotation = head.rotation.slerp(goal.rotation, k);
    if spin > 0.0 {
        blade.rotation *= Quat::from_rotation_y(-dt * 41.0);
    }
    let (w, h) = (saw.size.0 as f32 * G, saw.size.1 as f32 * G);
    for (l, mut t, mut v) in &mut lines {
        let cut = if l.across { saw.size.1 < BLANK } else { saw.size.0 < BLANK };
        let u = done[l.across as usize];
        let on = cut && if l.slot { u > 0.0 } else { show };
        v.set_if_neq(if on { Visibility::Visible } else { Visibility::Hidden });
        let len = if l.across { w } else { FULL } * if l.slot { u } else { 1.0 };
        let at = top + Vec3::Y * 0.05 + if l.across { vec3(0.0, 0.0, -h) } else { vec3(w, 0.0, 0.0) };
        t.set_if_neq(
            Transform::from_translation(at)
                .with_rotation(Quat::from_rotation_y(if l.across { -FRAC_PI_2 } else { 0.0 }))
                .with_scale(vec3(1.0, 1.0, len.max(0.01))),
        );
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sizes() {
        assert_eq!(parse("40x30"), Some((63, 47)));
        assert_eq!(parse("40 x 30"), Some((63, 47)));
        assert_eq!(parse("50"), Some((79, 79)));
        // never bigger than the blank or too small to hold
        assert_eq!(parse("500x1"), Some((BLANK, SMALLEST)));
        assert_eq!((parse("x"), parse("4x5x6"), parse("4..x")), (None, None, None));
        let p = vec2(CORNER.x + 40.6, CORNER.z - 30.5);
        assert_eq!(from_mouse(p), (64, 48));
        assert_eq!(from_mouse(vec2(400.0, 400.0)), (BLANK, SMALLEST));
    }
}
