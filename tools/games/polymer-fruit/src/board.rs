//! 830 point breadboard: hole layout, nets and the mesh

use crate::look::{Canvas, Look, print};
use crate::shapes::Geo;
use bevy::prelude::*;

/// hole pitch
pub const P: f32 = 2.54;
const W: f32 = 65.0 * P;
const D: f32 = 22.0 * P;
const H: f32 = 8.5;
pub const MAT: f32 = 1.2;
/// height of the top face above the bench
pub const TOP: f32 = MAT + H;
/// where the board sits on the bench
pub const CENTER: Vec2 = vec2(0.0, 8.0);

pub const HOLES: u16 = 830;
pub const NETS: usize = 130;

/// 0..630 are the terminal strips (column * 10 + row, a to j), then 4 rails of 50
#[derive(Clone, Copy, PartialEq, Eq, Hash, Debug)]
pub struct Hole(pub u16);

const ROW_Z: [f32; 10] = [5.5, 4.5, 3.5, 2.5, 1.5, -1.5, -2.5, -3.5, -4.5, -5.5];
/// top +, top -, bottom +, bottom -
const RAIL_Z: [f32; 4] = [-9.5, -8.5, 8.5, 9.5];

impl Hole {
    pub fn all() -> impl Iterator<Item = Hole> {
        (0..HOLES).map(Hole)
    }

    /// bench position, x and z
    pub fn pos(self) -> Vec2 {
        let i = self.0 as usize;
        let (c, z) = if i < 630 {
            (i / 10, ROW_Z[i % 10])
        } else {
            let k = (i - 630) % 50;
            (2 + k / 5 * 6 + k % 5, RAIL_Z[(i - 630) / 50])
        };
        CENTER + vec2((c as f32 - 31.0) * P, z * P)
    }

    /// which metal strip this hole touches
    pub fn net(self) -> usize {
        let i = self.0 as usize;
        if i < 630 { i / 10 * 2 + (i % 10) / 5 } else { 126 + (i - 630) / 50 }
    }

    pub fn near(p: Vec2, max: f32) -> Option<Hole> {
        Self::all()
            .map(|h| (h, h.pos().distance_squared(p)))
            .filter(|h| h.1 < max * max)
            .min_by(|a, b| a.1.total_cmp(&b.1))
            .map(|h| h.0)
    }

    pub fn name(self) -> String {
        let i = self.0 as usize;
        if i < 630 {
            format!("{}{}", (b'a' + (i % 10) as u8) as char, i / 10 + 1)
        } else {
            ["top + rail", "top - rail", "bottom + rail", "bottom - rail"][(i - 630) / 50].into()
        }
    }

    /// parse names like e10 or top+3, used by scripts
    pub fn parse(s: &str) -> Option<Hole> {
        for (r, name) in ["top+", "top-", "bot+", "bot-"].iter().enumerate() {
            if let Some(n) = s.strip_prefix(name) {
                let n: u16 = n.parse().ok()?;
                return (1..=50).contains(&n).then(|| Hole(630 + r as u16 * 50 + n - 1));
            }
        }
        let row = s.bytes().next()?.wrapping_sub(b'a') as u16;
        let col: u16 = s.get(1..)?.parse().ok()?;
        (row < 10 && (1..=63).contains(&col)).then(|| Hole((col - 1) * 10 + row))
    }
}

pub fn over_board(p: Vec2) -> bool {
    let d = (p - CENTER).abs();
    d.x < W * 0.5 && d.y < D * 0.5
}

/// every hole is real geometry: chamfer, walls and a dark bottom
fn mesh() -> Mesh {
    let mut g = Geo::default();
    let cell = |c: i32, r: i32| vec2(c as f32 * P, (r as f32 + 0.5) * P);
    let (hw, hd, edge) = (W * 0.5, D * 0.5, 0.45);
    let clampv = |x: f32, z: f32| vec2(x.clamp(-hw + edge, hw - edge), z.clamp(-hd + edge, hd - edge));
    let holes: std::collections::HashSet<(i32, i32)> = Hole::all()
        .map(|h| {
            let p = (h.pos() - CENTER) / P;
            (p.x.round() as i32, (p.y - 0.5).round() as i32)
        })
        .collect();

    // square ring between two half sizes and heights
    let ring = |g: &mut Geo, c: Vec2, a: f32, ya: f32, b: f32, yb: f32, sa: f32, sb: f32, clip: bool| {
        let k = [vec2(-1., 1.), vec2(1., 1.), vec2(1., -1.), vec2(-1., -1.)];
        for i in 0..4 {
            let j = (i + 1) % 4;
            let at = |s: Vec2, h: f32, y: f32| {
                let mut p = c + s * h;
                if clip {
                    p = clampv(p.x, p.y);
                }
                vec3(p.x, y, p.y)
            };
            g.quad_shaded(
                [at(k[i], a, ya), at(k[j], a, ya), at(k[j], b, yb), at(k[i], b, yb)],
                [sa, sa, sb, sb],
            );
        }
    };

    for c in -32..=32 {
        for r in -11..11 {
            let p = cell(c, r);
            if holes.contains(&(c, r)) {
                ring(&mut g, p, P * 0.5, 0.0, 0.84, 0.0, 1.0, 0.97, true);
                ring(&mut g, p, 0.84, 0.0, 0.52, -0.45, 0.85, 0.42, false);
                ring(&mut g, p, 0.52, -0.45, 0.52, -3.0, 0.26, 0.015, false);
                let q = |x: f32, z: f32| vec3(p.x + x * 0.52, -3.0, p.y + z * 0.52);
                g.quad_shaded([q(-1., 1.), q(1., 1.), q(1., -1.), q(-1., -1.)], [0.01; 4]);
            } else if r != -1 && r != 0 {
                let (a, b) = (clampv(p.x - P * 0.5, p.y - P * 0.5), clampv(p.x + P * 0.5, p.y + P * 0.5));
                g.quad([vec3(a.x, 0., b.y), vec3(b.x, 0., b.y), vec3(b.x, 0., a.y), vec3(a.x, 0., a.y)]);
            }
        }
    }
    // center trench
    let (t, dep, x) = (P, -3.4, hw - edge);
    let v = |x: f32, y: f32, z: f32| vec3(x, y, z);
    g.quad_shaded([v(-x, dep, t - 0.6), v(x, dep, t - 0.6), v(x, dep, 0.), v(-x, dep, 0.)], [0.5, 0.5, 0.75, 0.75]);
    g.quad_shaded([v(-x, dep, 0.), v(x, dep, 0.), v(x, dep, 0.6 - t), v(-x, dep, 0.6 - t)], [0.75, 0.75, 0.5, 0.5]);
    g.quad_shaded([v(-x, 0., -t), v(-x, dep, 0.6 - t), v(x, dep, 0.6 - t), v(x, 0., -t)], [0.95, 0.5, 0.5, 0.95]);
    g.quad_shaded([v(x, 0., t), v(x, dep, t - 0.6), v(-x, dep, t - 0.6), v(-x, 0., t)], [0.95, 0.5, 0.5, 0.95]);

    // bevelled rim and sides
    let corners = [vec2(-1., 1.), vec2(1., 1.), vec2(1., -1.), vec2(-1., -1.)];
    for i in 0..4 {
        let (a, b) = (corners[i], corners[(i + 1) % 4]);
        let o = |s: Vec2, y: f32| vec3(s.x * hw, y, s.y * hd);
        let n = |s: Vec2| vec3(s.x * (hw - edge), 0.0, s.y * (hd - edge));
        g.quad([o(a, -edge), o(b, -edge), n(b), n(a)]);
        g.quad_shaded([o(a, -H), o(b, -H), o(b, -edge), o(a, -edge)], [0.7, 0.7, 1.0, 1.0]);
    }
    g.mesh()
}

/// the springy metal you can just about see in every hole
fn clips() -> Mesh {
    let mut g = Geo::default();
    for h in Hole::all() {
        let p = h.pos() - CENTER;
        for s in [-1.0, 1.0] {
            // leans in towards the middle, so it catches some light
            let at = |x: f32, y: f32, z: f32| vec3(p.x + x * s, y, p.y + z * s);
            g.quad_shaded([at(-0.1, -2.6, 0.44), at(-0.1, -2.6, -0.44), at(-0.5, -1.0, -0.44), at(-0.5, -1.0, 0.44)], [0.1, 0.1, 0.8, 0.8]);
        }
    }
    g.mesh()
}

pub fn spawn(
    commands: &mut Commands,
    look: &Look,
    meshes: &mut Assets<Mesh>,
    mats: &mut Assets<StandardMaterial>,
    images: &mut Assets<Image>,
) {
    let root = Transform::from_xyz(CENTER.x, TOP, CENTER.y);
    commands.spawn((Mesh3d(meshes.add(mesh())), MeshMaterial3d(look.abs_white.clone()), root));
    commands.spawn((Mesh3d(meshes.add(clips())), MeshMaterial3d(look.steel.clone()), root, bevy::light::NotShadowCaster));

    let mut c = Canvas::new(W, D, 14.0);
    let ink = [44, 44, 48];
    let (red, blue) = ([200, 36, 40], [28, 78, 178]);
    let x = |col: f32| W * 0.5 + (col - 31.0) * P;
    let z = |row: f32| D * 0.5 + row * P;
    for (row, name) in "abcdefghij".chars().enumerate() {
        for col in [-1.0, 63.0] {
            c.text(&name.to_string(), x(col), z(ROW_Z[row]), 1.35, ink, true);
        }
    }
    for n in 0..63 {
        if n == 0 || (n + 1) % 5 == 0 {
            for row in [-6.6, 6.6] {
                c.text(&(n + 1).to_string(), x(n as f32), z(row), 1.35, ink, false);
            }
        }
    }
    for (plus, minus) in [(-10.3, -7.7), (7.7, 10.3)] {
        c.rect(x(0.6), z(plus) - 0.2, 60.8 * P, 0.4, red);
        c.rect(x(0.6), z(minus) - 0.2, 60.8 * P, 0.4, blue);
    }
    for col in [0.3, 61.7] {
        for r in [0, 2] {
            c.text("+", x(col), z(RAIL_Z[r]), 1.6, red, false);
            c.rect(x(col) - 0.65, z(RAIL_Z[r + 1]) - 0.15, 1.3, 0.3, blue);
        }
    }
    commands.spawn((
        print(c, meshes, mats, images),
        root.with_translation(root.translation + Vec3::Y * 0.02),
    ));
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn holes_are_unique_and_named() {
        assert_eq!(Hole::all().count(), 830);
        for h in Hole::all() {
            assert_eq!(Hole::near(h.pos(), 0.1), Some(h));
            if h.0 < 630 {
                assert_eq!(Hole::parse(&h.name()), Some(h));
            }
        }
    }

    #[test]
    fn strips_connect_like_the_real_thing() {
        let net = |s| Hole::parse(s).unwrap().net();
        assert_eq!(net("a1"), net("e1"));
        assert_ne!(net("e1"), net("f1"));
        assert_ne!(net("a1"), net("a2"));
        assert_eq!(net("top+1"), net("top+50"));
        assert_ne!(net("top+1"), net("top-1"));
        let mut all: Vec<_> = Hole::all().map(Hole::net).collect();
        all.sort();
        all.dedup();
        assert_eq!(all, (0..NETS).collect::<Vec<_>>());
    }
}
