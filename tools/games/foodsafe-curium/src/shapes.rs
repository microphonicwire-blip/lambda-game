//! tiny mesh builder. everything in the scene is made with this, units are millimetres

use bevy::asset::RenderAssetUsages;
use bevy::mesh::{Indices, PrimitiveTopology};
use bevy::prelude::*;
use std::f32::consts::{PI, TAU};

#[derive(Default, Clone)]
pub struct Geo {
    pub pos: Vec<[f32; 3]>,
    pub nor: Vec<[f32; 3]>,
    pub uv: Vec<[f32; 2]>,
    pub col: Vec<[f32; 4]>,
    pub idx: Vec<u32>,
}

impl Geo {
    pub fn vert(&mut self, p: Vec3, n: Vec3, uv: Vec2) -> u32 {
        self.pos.push(p.into());
        self.nor.push(n.into());
        self.uv.push(uv.into());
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
        let uv = [Vec2::ZERO, Vec2::X, Vec2::ONE, Vec2::Y];
        let i = self.pos.len() as u32;
        for k in 0..4 {
            self.vert(p[k], n, uv[k]);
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
                        g.vert(core + n * r, n, vec2(u / size[ua] + 0.5, v / size[va] + 0.5));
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
        for (k, w) in profile.windows(2).enumerate() {
            let n = seg_n[k];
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
                for ((r, y), n) in [(w[0], n0), (w[1], n1)] {
                    let nor = vec3(n.x * cos, n.y, n.x * sin);
                    g.vert(vec3(r * cos, y, r * sin), nor, vec2(s as f32 / segs as f32, y));
                }
            }
            for s in 0..segs {
                let a = base + s * 2;
                g.idx.extend([a, a + 1, a + 3, a, a + 3, a + 2]);
            }
        }
        g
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
        for (i, &p) in path.iter().enumerate() {
            let d = dir(i);
            // carry the frame along so the tube never twists
            side = (side - d * side.dot(d)).normalize_or(d.any_orthonormal_vector());
            let up = d.cross(side);
            for s in 0..=segs {
                let (sin, cos) = (s as f32 / segs as f32 * TAU).sin_cos();
                let n = side * cos + up * sin;
                g.vert(p + n * r, n, vec2(s as f32 / segs as f32, i as f32));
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

    /// chip body: two halves that get narrower away from the seam
    pub fn mold(size: Vec3, slope: f32, r: f32) -> Self {
        let mut g = Self::default();
        for up in [1.0f32, -1.0] {
            let h = size.y * 0.5;
            let mut half = Self::rbox(vec3(size.x, h, size.z), r);
            for (p, n) in half.pos.iter_mut().zip(&mut half.nor) {
                let k = (p[1] * up / h + 0.5) * slope;
                p[0] -= k * p[0].signum() * (p[0].abs() / size.x * 2.0);
                p[2] -= k * p[2].signum() * (p[2].abs() / size.z * 2.0);
                *n = (Vec3::from(*n) + Vec3::Y * up * (1.0 - n[1].abs()) * slope / h).normalize().into();
            }
            g.add(half.at(0.0, h * 0.5 * up, 0.0));
        }
        g
    }

    /// flat outline pulled up along Y, optionally with a hole. both outlines go around the
    /// same way (x towards z) with the same number of points
    pub fn pull(outer: &[Vec2], inner: Option<&[Vec2]>, h: f32) -> Self {
        let mut g = Self::default();
        let n = outer.len();
        let v = |p: Vec2, y: f32| vec3(p.x, y, p.y);
        let mut wall = |line: &[Vec2], out: f32| {
            // soft corners stay smooth, hard ones hard
            let edge = |i: usize| { let d = line[(i + 1) % n] - line[i % n]; vec2(d.y, -d.x).normalize_or_zero() * out };
            for i in 0..n {
                let me = edge(i);
                let mix = |o: Vec2| if o.dot(me) > 0.6 { (o + me).normalize() } else { me };
                let (a, b) = (mix(edge(i + n - 1)), mix(edge(i + 1)));
                let (p, q) = (line[i], line[(i + 1) % n]);
                let k = [(p, 0.0, a), (p, h, a), (q, h, b), (q, 0.0, b)].map(|(p, y, m)| g.vert(v(p, y), v(m, 0.0), Vec2::ZERO));
                if out > 0.0 { g.idx.extend([k[0], k[1], k[2], k[0], k[2], k[3]]) } else { g.idx.extend([k[0], k[2], k[1], k[0], k[3], k[2]]) }
            }
        };
        wall(outer, 1.0);
        if let Some(inner) = inner {
            wall(inner, -1.0);
        }
        let mid = outer.iter().sum::<Vec2>() / n as f32;
        for (y, up) in [(0.0, -1.0), (h, 1.0)] {
            for i in 0..n {
                let j = (i + 1) % n;
                let (a, b) = inner.map_or((mid, mid), |l| (l[i], l[j]));
                let k = [outer[i], outer[j], b, a].map(|p| g.vert(v(p, y), Vec3::Y * up, Vec2::ZERO));
                if up > 0.0 { g.idx.extend([k[0], k[2], k[1], k[0], k[3], k[2]]) } else { g.idx.extend([k[0], k[1], k[2], k[0], k[2], k[3]]) }
            }
        }
        g
    }

    /// piece of a cylinder with a picture on it, facing +Z
    pub fn wrap(r: f32, w: f32, h: f32) -> Self {
        let mut g = Self::default();
        const N: u32 = 16;
        for i in 0..=N {
            let t = i as f32 / N as f32;
            let (s, c) = ((t - 0.5) * w / r).sin_cos();
            for (y, v) in [(-0.5, 1.0), (0.5, 0.0)] {
                g.vert(vec3(s * r, y * h, c * r), vec3(s, 0.0, c), vec2(t, v));
            }
        }
        for i in 0..N {
            let a = i * 2;
            g.idx.extend([a, a + 2, a + 3, a, a + 3, a + 1]);
        }
        g
    }

    /// soft shadow on the floor under a rounded box, fades out over `soft`
    pub fn shade(half: Vec2, r: f32, soft: f32, dark: f32) -> Self {
        let mut g = Self::default();
        let r = r.min(half.min_element());
        const STEPS: u32 = 5;
        const ROUND: u32 = 32;
        // starts a bit inside the edge
        let inset = (soft * 0.3).min(r.max(half.min_element() * 0.5));
        for k in 0..=STEPS {
            let t = k as f32 / STEPS as f32;
            let off = -inset + t * (soft + inset);
            for i in 0..ROUND {
                let q = i / (ROUND / 4);
                let a = (q as f32 + (i % (ROUND / 4)) as f32 / (ROUND / 4 - 1) as f32) * PI * 0.5;
                let side = [vec2(1., 1.), vec2(-1., 1.), vec2(-1., -1.), vec2(1., -1.)][q as usize];
                let p = side * (half - r) + Vec2::from_angle(a) * (r + off).max(0.0) + side * (r + off).min(0.0);
                g.vert(vec3(p.x, 0.0, p.y), Vec3::Y, Vec2::ZERO);
                *g.col.last_mut().unwrap() = [1.0, 1.0, 1.0, dark * (1.0 - t).powi(2)];
            }
        }
        let mid = g.vert(Vec3::ZERO, Vec3::Y, Vec2::ZERO);
        g.col.last_mut().unwrap()[3] = dark;
        for i in 0..ROUND {
            let j = (i + 1) % ROUND;
            g.idx.extend([mid, j, i]);
            for k in 0..STEPS {
                let (a, b, c, d) = (k * ROUND + i, k * ROUND + j, (k + 1) * ROUND + j, (k + 1) * ROUND + i);
                g.idx.extend([a, b, c, a, c, d]);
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
        self.col.extend(o.col);
        self.idx.extend(o.idx.iter().map(|i| i + base));
        self
    }

    /// mesh for textured materials. uvs are millimetres, laid on from whichever side a
    /// triangle faces, u always runs sideways
    pub fn skin(self) -> Mesh {
        let mut g = Self::default();
        let mut tan: Vec<[f32; 4]> = vec![];
        let mut seen = vec![[u32::MAX; 3]; self.pos.len()];
        for t in self.idx.chunks_exact(3) {
            let n: Vec3 = t.iter().map(|&i| Vec3::from(self.nor[i as usize])).sum::<Vec3>().abs();
            let axis = if n.y >= n.x && n.y >= n.z { 1 } else if n.x > n.z { 0 } else { 2 };
            let (u, v) = [(Vec3::Z, Vec3::Y), (Vec3::X, Vec3::Z), (Vec3::X, Vec3::Y)][axis];
            for &i in t {
                let i = i as usize;
                if seen[i][axis] == u32::MAX {
                    let (p, n) = (Vec3::from(self.pos[i]), Vec3::from(self.nor[i]));
                    seen[i][axis] = g.vert(p, n, vec2(p.dot(u), p.dot(v)));
                    *g.col.last_mut().unwrap() = self.col[i];
                    let side = (u - n * n.dot(u)).normalize_or(n.any_orthonormal_vector());
                    tan.push(side.extend(-n.cross(side).dot(v).signum()).into());
                }
                g.idx.push(seen[i][axis]);
            }
        }
        let mut m = g.mesh();
        m.insert_attribute(Mesh::ATTRIBUTE_TANGENT, tan);
        m
    }

    pub fn mesh(self) -> Mesh {
        let mut m = Mesh::new(PrimitiveTopology::TriangleList, RenderAssetUsages::default());
        m.insert_attribute(Mesh::ATTRIBUTE_POSITION, self.pos);
        m.insert_attribute(Mesh::ATTRIBUTE_NORMAL, self.nor);
        m.insert_attribute(Mesh::ATTRIBUTE_UV_0, self.uv);
        if self.col.iter().any(|c| *c != [1.0; 4]) {
            m.insert_attribute(Mesh::ATTRIBUTE_COLOR, self.col);
        }
        m.insert_indices(Indices::U32(self.idx));
        m
    }
}

/// rectangle with round corners, always 32 points
pub fn round_rect(half: Vec2, r: f32) -> Vec<Vec2> {
    let r = r.min(half.min_element());
    let arc = |q: usize| {
        let side = [vec2(1., 1.), vec2(-1., 1.), vec2(-1., -1.), vec2(1., -1.)][q];
        (0..8).map(move |i| side * (half - r) + Vec2::from_angle((q as f32 + i as f32 / 7.0) * PI * 0.5) * r)
    };
    (0..4).flat_map(arc).collect()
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

#[cfg(test)]
mod tests {
    use super::*;

    /// triangles have to face the same way as their normals
    #[test]
    fn faces_point_outside() {
        let (o, i) = (round_rect(vec2(4.0, 2.0), 1.5), round_rect(vec2(3.0, 1.0), 0.9));
        let shapes = [
            ("pull", Geo::pull(&o, None, 2.0)),
            ("pipe", Geo::pull(&o, Some(&i), 2.0)),
            ("mold", Geo::mold(vec3(8.0, 2.0, 6.0), 0.2, 0.1)),
            ("wrap", Geo::wrap(3.0, 4.0, 2.0)),
            ("shade", Geo::shade(vec2(4.0, 3.0), 1.0, 2.0, 0.5)),
            ("round shade", Geo::shade(vec2(3.0, 3.0), 3.0, 2.0, 0.5)),
        ];
        for (name, g) in shapes {
            for t in g.idx.chunks(3) {
                let p = |k: usize| Vec3::from(g.pos[t[k] as usize]);
                let n: Vec3 = t.iter().map(|&k| Vec3::from(g.nor[k as usize])).sum();
                let face = (p(1) - p(0)).cross(p(2) - p(0));
                assert!(face.length() < 1e-4 || face.normalize().dot(n.normalize()) > 0.3, "{name} {:?}", [p(0), p(1), p(2)]);
            }
        }
    }
}
