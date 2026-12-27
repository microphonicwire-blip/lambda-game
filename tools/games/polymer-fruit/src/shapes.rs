//! tiny mesh builder. everything in the scene is made with this, units are millimetres

use bevy::asset::RenderAssetUsages;
use bevy::mesh::{Indices, PrimitiveTopology};
use bevy::prelude::*;
use std::f32::consts::{PI, TAU};

#[derive(Default, Clone)]
pub struct Geo {
    pub pos: Vec<[f32; 3]>,
    pub nor: Vec<[f32; 3]>,
    /// millimetres along the surface, on round things around and up
    pub uv: Vec<[f32; 2]>,
    /// the same, but flat ends of round things are laid out flat
    pub flat: Vec<[f32; 2]>,
    pub col: Vec<[f32; 4]>,
    pub idx: Vec<u32>,
}

impl Geo {
    pub fn vert(&mut self, p: Vec3, n: Vec3, uv: Vec2) -> u32 {
        self.pos.push(p.into());
        self.nor.push(n.into());
        self.uv.push(uv.into());
        self.flat.push(uv.into());
        self.col.push([1.0; 4]);
        self.pos.len() as u32 - 1
    }

    /// flat quad, corners counter clockwise from the front
    pub fn quad(&mut self, p: [Vec3; 4]) {
        self.quad_shaded(p, [1.0; 4]);
    }

    /// flat quad with a baked brightness per corner
    pub fn quad_shaded(&mut self, p: [Vec3; 4], shade: [f32; 4]) {
        let n = (p[1] - p[0]).cross(p[2] - p[0]).normalize_or_zero();
        let m = n.abs();
        let lay = |p: Vec3| if m.y >= m.x.max(m.z) { p.xz() } else if m.x > m.z { p.zy() } else { p.xy() };
        let i = self.pos.len() as u32;
        for k in 0..4 {
            self.vert(p[k], n, lay(p[k]));
            let s = shade[k];
            *self.col.last_mut().unwrap() = [s, s, s, 1.0];
        }
        self.idx.extend([i, i + 1, i + 2, i, i + 2, i + 3]);
    }

    /// box with rounded edges, centered on the origin
    pub fn rbox(size: Vec3, r: f32) -> Self {
        const N: usize = 4;
        let mut g = Self::default();
        let h = size * 0.5;
        let r = r.min(h.min_element() * 0.999);
        let line = |half: f32| -> Vec<f32> {
            let inner = half - r;
            let bend = |i: usize| r * (PI * 0.25 * i as f32 / N as f32).tan();
            let mut v: Vec<f32> = (0..=N).rev().map(|i| -inner - bend(i)).collect();
            v.extend((0..=N).map(|i| inner + bend(i)));
            v
        };
        for axis in 0..3 {
            let (ua, va) = ((axis + 1) % 3, (axis + 2) % 3);
            let (us, vs) = (line(h[ua]), line(h[va]));
            for side in [-1.0, 1.0] {
                let base = g.pos.len() as u32;
                let w = us.len() as u32;
                for &v in &vs {
                    for &u in &us {
                        let mut p = Vec3::ZERO;
                        p[axis] = h[axis] * side;
                        p[ua] = u;
                        p[va] = v;
                        let core = p.clamp(-(h - r), h - r);
                        let n = (p - core).normalize_or_zero();
                        // the long side goes first, thats how metal gets brushed
                        g.vert(core + n * r, n, if size[ua] >= size[va] { vec2(u, v) } else { vec2(v, u) });
                    }
                }
                for j in 0..vs.len() as u32 - 1 {
                    for i in 0..w - 1 {
                        let a = base + j * w + i;
                        let (b, c, d) = (a + 1, a + w + 1, a + w);
                        if side > 0.0 {
                            g.idx.extend([a, b, c, a, c, d]);
                        } else {
                            g.idx.extend([a, c, b, a, d, c]);
                        }
                    }
                }
            }
        }
        g
    }

    /// spin a (radius, height) outline around Y, listed bottom to top on the outside
    pub fn lathe(profile: &[(f32, f32)], segs: u32) -> Self {
        let mut g = Self::default();
        let seg_n: Vec<Vec2> = profile
            .windows(2)
            .map(|w| vec2(w[1].1 - w[0].1, w[0].0 - w[1].0).normalize_or_zero())
            .collect();
        let round = TAU * profile.iter().map(|p| p.0).fold(0.0, f32::max);
        let mut along = 0.0;
        for (k, w) in profile.windows(2).enumerate() {
            let n = seg_n[k];
            let start = along;
            along += vec2(w[0].0, w[0].1).distance(vec2(w[1].0, w[1].1));
            // smooth shallow corners, keep sharp ones sharp
            let blend = |o: Option<&Vec2>| match o {
                Some(m) if m.dot(n) > 0.7 => (*m + n).normalize(),
                _ => n,
            };
            let n0 = blend(k.checked_sub(1).and_then(|k| seg_n.get(k)));
            let n1 = blend(seg_n.get(k + 1));
            let base = g.pos.len() as u32;
            for s in 0..=segs {
                let (sin, cos) = (s as f32 / segs as f32 * TAU).sin_cos();
                for ((r, y), n, v) in [(w[0], n0, start), (w[1], n1, along)] {
                    let nor = vec3(n.x * cos, n.y, n.x * sin);
                    g.vert(vec3(r * cos, y, r * sin), nor, vec2(s as f32 / segs as f32 * round, v));
                    if seg_n[k].y.abs() > 0.7 {
                        *g.flat.last_mut().unwrap() = [r * cos, r * sin];
                    }
                }
            }
            for s in 0..segs {
                let a = base + s * 2;
                g.idx.extend([a, a + 1, a + 3, a, a + 3, a + 2]);
            }
        }
        g
    }

    /// moulded plastic, thinner towards the top and bottom. `mid` is the height of the seam
    pub fn draft(mut self, mid: f32, slope: f32) -> Self {
        for (p, n) in self.pos.iter_mut().zip(&mut self.nor) {
            let y = p[1] - mid;
            for k in [0, 2] {
                p[k] -= p[k].signum() * y.abs() * slope;
            }
            if n[1].abs() < 0.6 {
                *n = (Vec3::from(*n) + Vec3::Y * slope * y.signum()).normalize().into();
            }
        }
        self
    }

    /// round tube along a path, with flat ends
    pub fn tube(path: &[Vec3], r: f32, segs: u32) -> Self {
        let mut g = Self::default();
        if path.len() < 2 {
            return g;
        }
        let dir = |i: usize| {
            let a = path[i.saturating_sub(1)];
            let b = path[(i + 1).min(path.len() - 1)];
            (b - a).normalize_or(Vec3::Y)
        };
        let mut side = dir(0).any_orthonormal_vector();
        let mut along = 0.0;
        for (i, &p) in path.iter().enumerate() {
            let d = dir(i);
            // carry the frame along so the tube never twists
            side = (side - d * side.dot(d)).normalize_or(d.any_orthonormal_vector());
            let up = d.cross(side);
            along += p.distance(path[i.saturating_sub(1)]);
            for s in 0..=segs {
                let (sin, cos) = (s as f32 / segs as f32 * TAU).sin_cos();
                let n = side * cos + up * sin;
                g.vert(p + n * r, n, vec2(s as f32 / segs as f32 * TAU * r, along));
            }
        }
        let w = segs + 1;
        for i in 0..path.len() as u32 - 1 {
            for s in 0..segs {
                let a = i * w + s;
                g.idx.extend([a, a + 1, a + w + 1, a, a + w + 1, a + w]);
            }
        }
        for (i, sign) in [(0, -1.0), (path.len() - 1, 1.0)] {
            let n = dir(i) * sign;
            let c = g.vert(path[i], n, Vec2::ZERO);
            let first = c + 1;
            for s in 0..=segs {
                let p = Vec3::from(g.pos[i * w as usize + s as usize]);
                g.vert(p, n, Vec2::ZERO);
            }
            for s in 0..segs {
                let (a, b) = (first + s, first + s + 1);
                g.idx.extend(if sign > 0.0 { [c, a, b] } else { [c, b, a] });
            }
        }
        g
    }

    pub fn xf(mut self, t: Transform) -> Self {
        for p in &mut self.pos {
            *p = t.transform_point(Vec3::from(*p)).into();
        }
        for n in &mut self.nor {
            *n = (t.rotation * (Vec3::from(*n) / t.scale)).normalize_or_zero().into();
        }
        self
    }

    pub fn at(self, x: f32, y: f32, z: f32) -> Self {
        self.xf(Transform::from_xyz(x, y, z))
    }

    pub fn add(&mut self, o: Self) -> &mut Self {
        let base = self.pos.len() as u32;
        self.pos.extend(o.pos);
        self.nor.extend(o.nor);
        self.uv.extend(o.uv);
        self.flat.extend(o.flat);
        self.col.extend(o.col);
        self.idx.extend(o.idx.iter().map(|i| i + base));
        self
    }

    /// which way u runs on the surface, normal maps need it
    fn tangents(&self) -> Vec<[f32; 4]> {
        let mut sum = vec![(Vec3::ZERO, Vec3::ZERO); self.pos.len()];
        for t in self.idx.chunks_exact(3) {
            let [a, b, c] = [t[0] as usize, t[1] as usize, t[2] as usize];
            let p = |i: usize| Vec3::from(self.pos[i]);
            let uv = |i: usize| Vec2::from(self.uv[i]);
            let (e1, e2, d1, d2) = (p(b) - p(a), p(c) - p(a), uv(b) - uv(a), uv(c) - uv(a));
            let det = d1.perp_dot(d2);
            if det.abs() < 1e-12 {
                continue;
            }
            // bigger triangles count for more
            let (u, v) = ((e1 * d2.y - e2 * d1.y) * det.signum(), (e2 * d1.x - e1 * d2.x) * det.signum());
            for i in [a, b, c] {
                sum[i].0 += u;
                sum[i].1 += v;
            }
        }
        self.nor
            .iter()
            .zip(sum)
            .map(|(n, (u, v))| {
                let n = Vec3::from(*n);
                let t = (u - n * n.dot(u)).try_normalize().unwrap_or_else(|| n.try_normalize().map_or(Vec3::X, |n| n.any_orthonormal_vector()));
                // bevy wants the third axis to point up the picture, v goes down
                t.extend(if n.cross(t).dot(v) > 0.0 { -1.0 } else { 1.0 }).into()
            })
            .collect()
    }

    pub fn mesh(self) -> Mesh {
        let tangents = self.tangents();
        let mut m = Mesh::new(PrimitiveTopology::TriangleList, RenderAssetUsages::default());
        m.insert_attribute(Mesh::ATTRIBUTE_POSITION, self.pos);
        m.insert_attribute(Mesh::ATTRIBUTE_NORMAL, self.nor);
        m.insert_attribute(Mesh::ATTRIBUTE_UV_0, self.uv);
        m.insert_attribute(Mesh::ATTRIBUTE_UV_1, self.flat);
        m.insert_attribute(Mesh::ATTRIBUTE_TANGENT, tangents);
        if self.col.iter().any(|c| c[0] != 1.0) {
            m.insert_attribute(Mesh::ATTRIBUTE_COLOR, self.col);
        }
        m.insert_indices(Indices::U32(self.idx));
        m
    }
}

/// round off the corners of a polyline
pub fn fillet(pts: &[Vec3], r: f32) -> Vec<Vec3> {
    let mut pts = pts.to_vec();
    pts.dedup_by(|a, b| a.distance_squared(*b) < 1e-4);
    let mut out = vec![pts[0]];
    for w in pts.windows(3) {
        let (a, b, c) = (w[0], w[1], w[2]);
        let cut = r.min(a.distance(b) * 0.48).min(b.distance(c) * 0.48);
        let (p, q) = (b + (a - b).normalize() * cut, b + (c - b).normalize() * cut);
        for i in 0..=8 {
            let t = i as f32 / 8.0;
            out.push(p.lerp(b, t).lerp(b.lerp(q, t), t));
        }
    }
    out.push(*pts.last().unwrap());
    out
}

/// slice a polyline between two distances along it
pub fn slice(path: &[Vec3], from: f32, to: f32) -> Vec<Vec3> {
    let mut out = vec![];
    let mut s = 0.0;
    for w in path.windows(2) {
        let len = w[0].distance(w[1]);
        let (a, b) = ((from - s).max(0.0), (to - s).min(len));
        if len > 0.0 && b > a {
            if out.is_empty() {
                out.push(w[0].lerp(w[1], a / len));
            }
            out.push(w[0].lerp(w[1], b / len));
        }
        s += len;
    }
    out
}

pub fn length(path: &[Vec3]) -> f32 {
    path.windows(2).map(|w| w[0].distance(w[1])).sum()
}
