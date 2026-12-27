// fibreglass under soldermask. holes are cut out here, their copper rings hide the edge

import bevy_pbr::render::{
    forward_io::{VertexOutput, FragmentOutput},
    pbr_fragment::pbr_input_from_standard_material,
    pbr_functions::{apply_pbr_lighting, main_pass_post_lighting_processing},
};

struct Board {
    // width and height in grid steps, how visible the grid is, brightness of the grid dots
    size: vec4<f32>,
}

@group(constants::MATERIAL_BIND_GROUP) @binding(100) var<uniform> board: Board;
// one texel per grid point, radius of the hole in it
@group(constants::MATERIAL_BIND_GROUP) @binding(101) var holes: texture_2d<f32>;
// copper fill, 4 texels per grid step. top in red, bottom in green
@group(constants::MATERIAL_BIND_GROUP) @binding(102) var fill: texture_2d<f32>;

const STEP: f32 = 0.635;

fn hash(p: vec2<f32>) -> f32 {
    let q = fract(p * vec2(0.1031, 0.1137));
    let r = q + dot(q, q.yx + 33.33);
    return fract((r.x + r.y) * r.x);
}

fn soft(p: vec2<f32>) -> f32 {
    let i = floor(p);
    let f = fract(p);
    let u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x), mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}

fn copper(p: vec2<f32>, back: bool) -> f32 {
    let last = vec2<i32>(textureDimensions(fill)) - 1;
    if last.x == 0 {
        return 0.0;
    }
    let q = p * 4.0;
    let i = vec2<i32>(floor(q));
    let f = fract(q);
    let a = textureLoad(fill, clamp(i, vec2(0), last), 0);
    let b = textureLoad(fill, clamp(i + vec2(1, 0), vec2(0), last), 0);
    let c = textureLoad(fill, clamp(i + vec2(0, 1), vec2(0), last), 0);
    let d = textureLoad(fill, clamp(i + vec2(1, 1), vec2(0), last), 0);
    let v = mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
    return select(v.r, v.g, back);
}

@fragment
fn fragment(in: VertexOutput, @builtin(front_facing) is_front: bool) -> FragmentOutput {
    // the back has its uv moved far away, so one material can tell them apart
    let back = in.uv.x > 5000.0;
    let p = in.uv - vec2(select(0.0, 10000.0, back), 0.0);
    let near = round(p);
    let last = vec2<i32>(textureDimensions(holes)) - 1;
    for (var y = -1; y <= 1; y++) {
        for (var x = -1; x <= 1; x++) {
            let c = near + vec2<f32>(f32(x), f32(y));
            let i = vec2<i32>(c);
            if any(i < vec2(0)) || any(i > last) {
                continue;
            }
            let r = textureLoad(holes, i, 0).r * 2.55;
            if r > 0.0 && distance(p, c) * STEP < r {
                discard;
            }
        }
    }

    var pbr = pbr_input_from_standard_material(in, is_front);
    // derivatives of the uv say how big a pixel is, so fine detail fades instead of flickering
    let px = max(length(fwidth(in.uv)), 1e-5) * STEP;
    let mm = p * STEP;
    let mask = pbr.material.base_color.rgb;

    // copper under the mask is brighter and sits a tiny bit higher
    let v = copper(p, back);
    let edge = clamp(px * 1.6, 0.06, 0.5);
    let on = smoothstep(0.5 - edge, 0.5 + edge, v);
    let e = 0.12;
    let slope = vec2(copper(p + vec2(e, 0.0), back) - copper(p - vec2(e, 0.0), back), copper(p + vec2(0.0, e), back) - copper(p - vec2(0.0, e), back));
    let lit = mask * 1.75 + vec3(0.035, 0.026, 0.008);

    // glass cloth, bundles going over and under each other. hides under copper
    let w = mm * 7.2;
    let over = step(0.0, sin(w.x * 0.5) * sin(w.y * 0.5));
    let bundle = mix(abs(sin(w.x)), abs(sin(w.y)), over);
    let fine = clamp(1.0 - px * 5.0, 0.0, 1.0) * (1.0 - on);
    let cloth = mask * (1.0 + (bundle - 0.6) * 0.22 * fine);
    pbr.material.base_color = vec4(mix(cloth, lit, on), 1.0);

    // mask is painted on, so its never perfectly flat
    let wave = vec2(soft(mm * 0.9) + soft(mm * 2.3) * 0.5, soft(mm * 0.9 + 37.0) + soft(mm * 2.3 + 37.0) * 0.5) - 0.75;
    let tilt = vec2(cos(w.x), cos(w.y)) * 0.012 * fine + wave * 0.006 - slope * 0.35 * clamp(1.0 - px * 1.5, 0.0, 1.0);
    pbr.N = normalize(pbr.N + vec3(tilt.x, 0.0, tilt.y));
    pbr.material.perceptual_roughness = clamp(pbr.material.perceptual_roughness + (soft(mm * 1.7) - 0.5) * 0.04 - on * 0.05, 0.08, 1.0);

    // drill grid, every pitch is brighter
    let d = distance(p, near) * STEP;
    let big = all(abs(near - round(near * 0.25) * 4.0) < vec2(0.1));
    let r = select(0.045, 0.085, big);
    let dot_ = 1.0 - smoothstep(r - px * 0.6, r + px * 0.6, d);
    let seen = select(0.22, 0.6, big) * clamp(1.0 - px * select(6.0, 2.5, big), 0.0, 1.0);
    let ink = dot_ * seen * board.size.z;

    var out: FragmentOutput;
    out.color = apply_pbr_lighting(pbr);
    out.color = vec4(mix(out.color.rgb, vec3(0.75, 0.95, 0.85) * board.size.w, ink), 1.0);
    out.color = main_pass_post_lighting_processing(pbr, out.color);
    return out;
}
