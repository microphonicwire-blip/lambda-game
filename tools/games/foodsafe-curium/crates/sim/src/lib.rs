//! circuit solver. no graphics in here.
//!
//! resistors, capacitors and closed switches form a positive conductance network. it gets
//! factorised once per topology change with a star-mesh elimination that only ever adds
//! positive numbers, so floating nodes keep full precision. everything else (leds, supply,
//! capacitor state) talks to the network through a small port matrix, so one timestep is a
//! few dot products plus a tiny newton solve.

use std::collections::HashMap;

pub mod runner;

pub type Node = usize;
/// node 0 is the black lead of the supply
pub const GND: Node = 0;

/// leak from every node to ground, keeps floating nodes defined (1 gigaohm)
const GMIN: f64 = 1e-9;
/// leak across every diode (10 megaohm)
pub const G_DIODE: f64 = 1e-7;
/// transistors leak a lot less, or an open base would turn them on
const G_LEAK: f64 = 1e-10;
const R_CONTACT: f64 = 0.05;
const R_SUPPLY: f64 = 0.01;
const VT: f64 = 0.025852;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Diode {
    pub is: f64,
    pub n: f64,
    pub rs: f64,
    /// average current that kills it
    pub i_max: f64,
    /// conducts backwards past this many volts
    pub bv: f64,
}

/// ebers-moll, `is` is the transport current
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Bjt {
    pub is: f64,
    pub bf: f64,
    pub br: f64,
    pub pnp: bool,
    /// average watts that kill it
    pub p_max: f64,
}

/// n channel, square law, with the body diode everyone forgets
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Mos {
    pub vt: f64,
    pub k: f64,
    pub bv: f64,
    pub p_max: f64,
}

impl Diode {
    /// build a diode that drops `vf` volts at `i` amps
    pub fn from_vf(vf: f64, i: f64, n: f64, rs: f64) -> Self {
        let is = i / (((vf - i * rs) / (n * VT)).exp() - 1.0);
        Self { is, n, rs, i_max: 0.09, bv: f64::INFINITY }
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Part {
    Resistor { a: Node, b: Node, ohms: f64 },
    Capacitor { a: Node, b: Node, farads: f64, esr: f64 },
    Diode { a: Node, k: Node, d: Diode },
    Switch { a: Node, b: Node, closed: bool },
    /// `pos` 0..1, 0 puts the wiper at `a`
    Pot { a: Node, w: Node, b: Node, ohms: f64, pos: f64 },
    /// bench supply, constant voltage until it hits `amps`
    Supply { pos: Node, neg: Node, volts: f64, amps: f64 },
    /// something driving `a` to `volts` above `b` through a resistance, like a chip pin.
    /// changing the volts is cheap, changing the ohms redoes the network
    Drive { a: Node, b: Node, volts: f64, ohms: f64 },
    /// takes a set current out of `a` and into `b`
    Sink { a: Node, b: Node, amps: f64 },
    Bjt { b: Node, c: Node, e: Node, q: Bjt },
    Mos { g: Node, d: Node, s: Node, m: Mos },
    /// inductor with its winding resistance. `emf` is what a spinning motor pushes back,
    /// `amps` is the current in it right now
    Coil { a: Node, b: Node, henry: f64, ohms: f64, emf: f64, amps: f64 },
}

/// a drive with this much resistance counts as unplugged
pub const OPEN: f64 = 1e9;

#[derive(Clone, Copy)]
enum Dev {
    Diode { part: usize, d: Diode, vcrit: f64 },
    Supply { part: usize, volts: f64, amps: f64 },
    /// half of a transistor. `gain` of its current also comes out of the device `mate` away
    Junction { part: usize, d: Diode, vcrit: f64, gain: f64, mate: isize, p_max: f64 },
    /// drain to source, the gate is the device right after it
    Channel { part: usize, m: Mos },
    /// just looks at a voltage
    Gate { part: usize },
}

struct Cap {
    part: usize,
    g: f64,
    dt_c: f64,
    /// voltage on the ideal capacitor
    v: f64,
}

/// one elimination step: node, 1/sum, neighbours
struct Elim {
    node: Node,
    inv: f64,
    links: Vec<(Node, f64)>,
}

pub struct Circuit {
    pub parts: Vec<Part>,
    nodes: usize,
    dt: f64,
    elim: Vec<Elim>,
    caps: Vec<Cap>,
    /// part and current of every drive and sink, their ports come after the capacitors
    srcs: Vec<(usize, f64)>,
    /// volts across each of those, measured at the end of every step
    src_v: Vec<f64>,
    /// part to index in `srcs`
    src_at: Vec<usize>,
    /// solved networks for switch and pin states seen before, they tend to come back
    seen: HashMap<Vec<u32>, (Vec<Elim>, Vec<f64>)>,
    key: Vec<u32>,
    devs: Vec<Dev>,
    ports: Vec<(Node, Node)>,
    /// port impedance, devices first then capacitors
    z: Vec<f64>,
    /// volts at device r from one amp in device c, with what transistors pass along
    ze: Vec<f64>,
    /// has transistors
    wild: bool,
    v_dev: Vec<f64>,
    i_port: Vec<f64>,
    burnt: Vec<bool>,
    heat: Vec<f64>,
    jac: Vec<f64>,
    rhs: Vec<f64>,
    voc: Vec<f64>,
    pub time: f64,
    /// steps where newton gave up, should stay 0
    pub stuck: u64,
}

impl Circuit {
    pub fn new(nodes: usize, parts: Vec<Part>, dt: f64) -> Self {
        let n = parts.len();
        let mut c = Self {
            parts,
            nodes: nodes.max(1),
            dt,
            elim: vec![],
            caps: vec![],
            srcs: vec![],
            src_v: vec![],
            src_at: vec![],
            seen: HashMap::new(),
            key: vec![],
            devs: vec![],
            ports: vec![],
            z: vec![],
            ze: vec![],
            wild: false,
            v_dev: vec![],
            i_port: vec![],
            burnt: vec![false; n],
            heat: vec![0.0; n],
            jac: vec![],
            rhs: vec![],
            voc: vec![],
            time: 0.0,
            stuck: 0,
        };
        c.rebuild();
        c
    }

    pub fn dt(&self) -> f64 {
        self.dt
    }

    pub fn set_dt(&mut self, dt: f64) {
        self.dt = dt;
        self.rebuild();
    }

    pub fn set_switch(&mut self, part: usize, on: bool) {
        if let Part::Switch { closed, .. } = &mut self.parts[part]
            && *closed != on
        {
            *closed = on;
            self.reswitch();
        }
    }

    pub fn set_pot(&mut self, part: usize, p: f64) {
        if let Part::Pot { pos, .. } = &mut self.parts[part] {
            *pos = p.clamp(0.0, 1.0);
            self.rebuild();
        }
    }

    pub fn set_supply(&mut self, part: usize, v: f64, a: f64) {
        if let Part::Supply { volts, amps, .. } = &mut self.parts[part] {
            (*volts, *amps) = (v, a);
        }
        for (k, d) in self.devs.iter_mut().enumerate() {
            if let Dev::Supply { part: p, volts, amps } = d
                && *p == part
            {
                (*volts, *amps) = (v, a);
                self.i_port[k] = f64::NAN;
            }
        }
    }

    pub fn set_drive(&mut self, part: usize, v: f64, r: f64) {
        let Part::Drive { volts, ohms, .. } = &mut self.parts[part] else { return };
        *volts = v;
        if *ohms != r {
            *ohms = r;
            self.reswitch();
        }
        if let Some(s) = self.srcs.get_mut(self.src_at[part]) {
            s.1 = if r < OPEN { v / r } else { 0.0 };
        }
    }

    pub fn set_sink(&mut self, part: usize, i: f64) {
        if let Part::Sink { amps, .. } = &mut self.parts[part] {
            *amps = i;
        }
        if let Some(s) = self.srcs.get_mut(self.src_at[part]) {
            s.1 = -i;
        }
    }

    pub fn set_ohms(&mut self, part: usize, r: f64) {
        if let Part::Resistor { ohms, .. } = &mut self.parts[part]
            && *ohms != r
        {
            *ohms = r;
            self.rebuild();
        }
    }

    pub fn set_emf(&mut self, part: usize, volts: f64) {
        if let Part::Coil { emf, .. } = &mut self.parts[part] {
            *emf = volts;
        }
        let k = self.src_at[part];
        if k < self.srcs.len() {
            self.srcs[k].1 = -self.coil(part).1;
        }
    }

    /// conductance of a coil for this step, and the current it brings along from the last one
    fn coil(&self, part: usize) -> (f64, f64) {
        let Part::Coil { henry, ohms, emf, amps, .. } = self.parts[part] else { return (0.0, 0.0) };
        let l = henry / self.dt;
        let g = 1.0 / (ohms + l);
        (g, (l * amps - emf) * g)
    }

    /// volts across a drive, sink or coil after the last step, no matter what changed since
    #[inline]
    pub fn across(&self, part: usize) -> Option<f64> {
        self.src_v.get(self.src_at[part]).copied().filter(|v| v.is_finite())
    }

    pub fn is_burnt(&self, part: usize) -> bool {
        self.burnt[part]
    }

    pub fn set_burnt(&mut self, part: usize) {
        self.burnt[part] = true;
        self.rebuild();
    }

    fn state_key(&self) -> Vec<u32> {
        self.parts
            .iter()
            .filter_map(|p| match p {
                Part::Switch { closed, .. } => Some(*closed as u32),
                Part::Drive { ohms, .. } => Some((*ohms as f32).to_bits()),
                _ => None,
            })
            .collect()
    }

    /// a switch or pin changed, nothing else did
    fn reswitch(&mut self) {
        let new = self.state_key();
        let old = std::mem::replace(&mut self.key, new);
        if self.seen.len() > 200 {
            self.seen.clear();
        }
        match self.seen.remove(&self.key) {
            Some((elim, z)) => {
                let last = (std::mem::replace(&mut self.elim, elim), std::mem::replace(&mut self.z, z));
                self.seen.insert(old, last);
                self.couple(self.ports.len());
                self.i_port.fill(f64::NAN);
            }
            None => {
                let last = (std::mem::take(&mut self.elim), std::mem::take(&mut self.z));
                self.seen.insert(old, last);
                self.build();
            }
        }
    }

    fn rebuild(&mut self) {
        self.seen.clear();
        self.key = self.state_key();
        self.build();
    }

    /// refactor the network, keeps capacitor charge and device state
    fn build(&mut self) {
        let n = self.nodes;
        let mut g = vec![0.0; n * n];
        let mut to_gnd = vec![GMIN; n];
        let mut link = |a: Node, b: Node, s: f64| {
            if a == b {
            } else if a == GND || b == GND {
                to_gnd[a.max(b)] += s;
            } else {
                g[a * n + b] += s;
                g[b * n + a] += s;
            }
        };

        let old_caps = std::mem::take(&mut self.caps);
        // transistors have two each, kept in order
        let mut old: Vec<(usize, f64)> =
            self.devs.iter().zip(&self.v_dev).map(|(d, v)| (d.part(), *v)).collect();
        self.devs.clear();
        self.ports.clear();
        let mut cap_ports = vec![];
        let mut src_ports = vec![];
        self.srcs.clear();

        for (i, p) in self.parts.iter().enumerate() {
            match *p {
                Part::Resistor { .. } | Part::Capacitor { .. } if self.burnt[i] => {}
                Part::Resistor { a, b, ohms } => link(a, b, 1.0 / ohms.max(1e-6)),
                Part::Switch { a, b, closed } => {
                    if closed {
                        link(a, b, 1.0 / R_CONTACT)
                    }
                }
                Part::Pot { a, w, b, ohms, pos } => {
                    link(a, w, 1.0 / (ohms * pos + 1.0));
                    link(w, b, 1.0 / (ohms * (1.0 - pos) + 1.0));
                }
                Part::Capacitor { a, b, farads, esr } => {
                    let dt_c = self.dt / farads;
                    let gc = 1.0 / (esr + dt_c);
                    link(a, b, gc);
                    let v = old_caps.iter().find(|c| c.part == i).map_or(0.0, |c| c.v);
                    self.caps.push(Cap { part: i, g: gc, dt_c, v });
                    cap_ports.push((a, b));
                }
                Part::Diode { a, k, d } => {
                    if !self.burnt[i] {
                        link(a, k, G_DIODE);
                        let nvt = d.n * VT;
                        let vcrit = nvt * (nvt / (d.is * std::f64::consts::SQRT_2)).ln();
                        self.devs.push(Dev::Diode { part: i, d, vcrit });
                        self.ports.push((a, k));
                    }
                }
                Part::Bjt { b, c, e, q } => {
                    if !self.burnt[i] {
                        for (far, beta, bv, mate, rs) in [(e, q.bf, 6.0, 1, 0.3), (c, q.br, 60.0, -1, 1.0)] {
                            link(b, far, G_LEAK);
                            let gain = beta / (1.0 + beta);
                            let d = Diode { is: q.is / gain, n: 1.0, rs, i_max: 0.0, bv };
                            let vcrit = VT * (VT / (d.is * std::f64::consts::SQRT_2)).ln();
                            self.devs.push(Dev::Junction { part: i, d, vcrit, gain, mate, p_max: q.p_max });
                            self.ports.push(if q.pnp { (far, b) } else { (b, far) });
                        }
                    }
                }
                Part::Mos { g, d, s, m } => {
                    if !self.burnt[i] {
                        link(d, s, G_LEAK);
                        self.devs.push(Dev::Channel { part: i, m });
                        self.ports.push((d, s));
                        self.devs.push(Dev::Gate { part: i });
                        self.ports.push((g, s));
                    }
                }
                Part::Coil { a, b, .. } => {
                    let (g, carry) = self.coil(i);
                    link(a, b, g);
                    self.srcs.push((i, -carry));
                    src_ports.push((a, b));
                }
                Part::Supply { pos, neg, volts, amps } => {
                    // its own resistance lives in the network, otherwise it fights the leaks
                    link(pos, neg, 1.0 / R_SUPPLY);
                    self.devs.push(Dev::Supply { part: i, volts, amps });
                    self.ports.push((pos, neg));
                }
                Part::Drive { a, b, volts, ohms } => {
                    // open ones keep their port so the pin can still be measured
                    if ohms < OPEN {
                        link(a, b, 1.0 / ohms);
                    }
                    self.srcs.push((i, if ohms < OPEN { volts / ohms } else { 0.0 }));
                    src_ports.push((a, b));
                }
                Part::Sink { a, b, amps } => {
                    self.srcs.push((i, -amps));
                    src_ports.push((a, b));
                }
            }
        }
        self.src_at = vec![usize::MAX; self.parts.len()];
        self.srcs.iter().enumerate().for_each(|(k, s)| self.src_at[s.0] = k);
        self.src_v.resize(self.srcs.len(), f64::NAN);
        self.ports.extend(cap_ports);
        self.ports.extend(src_ports);
        self.v_dev = self
            .devs
            .iter()
            .map(|d| match old.iter().position(|o| o.0 == d.part()) {
                Some(k) => old.remove(k).1,
                None => d.first_guess(),
            })
            .collect();

        // star-mesh elimination, sparsest node first
        self.elim.clear();
        let mut left: Vec<Node> = (1..n).collect();
        while !left.is_empty() {
            let degree = |k: Node| left.iter().filter(|&&j| g[k * n + j] > 0.0).count();
            let at = (0..left.len()).min_by_key(|&i| degree(left[i])).unwrap();
            let k = left.swap_remove(at);
            let links: Vec<(Node, f64)> =
                left.iter().map(|&j| (j, g[k * n + j])).filter(|l| l.1 > 0.0).collect();
            let inv = 1.0 / (links.iter().map(|l| l.1).sum::<f64>() + to_gnd[k]);
            for (x, &(i, gi)) in links.iter().enumerate() {
                to_gnd[i] += gi * to_gnd[k] * inv;
                for &(j, gj) in &links[x + 1..] {
                    let s = gi * gj * inv;
                    g[i * n + j] += s;
                    g[j * n + i] += s;
                }
            }
            self.elim.push(Elim { node: k, inv, links });
        }

        // port impedance matrix
        let np = self.ports.len();
        self.z = vec![0.0; np * np];
        let mut col = vec![0.0; n];
        for c in 0..np {
            let (a, b) = self.ports[c];
            for (node, sign) in [(a, 1.0), (b, -1.0)] {
                if node == GND {
                    continue;
                }
                col.fill(0.0);
                col[node] = 1.0;
                self.solve(&mut col);
                for (r, &(pa, pb)) in self.ports.iter().enumerate() {
                    self.z[r * np + c] += sign * (col[pa] - col[pb]);
                }
            }
        }
        let nd = self.devs.len();
        for (i, d) in self.devs.iter().enumerate() {
            self.z[i * np + i] += d.series();
        }
        self.wild = self.devs.iter().any(|d| !matches!(d, Dev::Diode { .. } | Dev::Supply { .. }));
        self.couple(np);
        // nan makes the next step do a full solve
        self.i_port = vec![f64::NAN; np];
        self.voc = vec![0.0; nd];
        self.rhs = vec![0.0; nd];
        self.jac = vec![0.0; nd * nd];
    }

    fn couple(&mut self, np: usize) {
        let nd = self.devs.len();
        self.ze = (0..nd * nd).map(|i| self.z[i / nd * np + i % nd]).collect();
        for (c, d) in self.devs.iter().enumerate() {
            if let Dev::Junction { gain, mate, .. } = d {
                let m = c.wrapping_add_signed(*mate);
                for r in 0..nd {
                    self.ze[r * nd + c] -= gain * self.z[r * np + m];
                }
            }
        }
    }

    /// injected node currents in, node voltages out
    fn solve(&self, x: &mut [f64]) {
        x[GND] = 0.0;
        for e in &self.elim {
            let s = x[e.node] * e.inv;
            for &(j, g) in &e.links {
                x[j] += g * s;
            }
        }
        for e in self.elim.iter().rev() {
            let s: f64 = e.links.iter().map(|&(j, g)| g * x[j]).sum();
            x[e.node] = (x[e.node] + s) * e.inv;
        }
    }

    #[inline]
    pub fn step(&mut self) {
        let nd = self.devs.len();
        let np = self.ports.len();

        for (c, i) in self.caps.iter().zip(&mut self.i_port[nd..]) {
            *i = c.g * c.v;
        }
        for (s, i) in self.srcs.iter().zip(&mut self.i_port[nd + self.caps.len()..]) {
            *i = s.1;
        }
        if nd > 0 {
            for r in 0..nd {
                let row = &self.z[r * np + nd..(r + 1) * np];
                self.voc[r] = row.iter().zip(&self.i_port[nd..]).map(|(z, i)| z * i).sum();
            }
            self.stuck += !self.newton(nd, np) as u64;
        }

        for (k, c) in self.caps.iter_mut().enumerate() {
            let row = &self.z[(nd + k) * np..(nd + k + 1) * np];
            let v: f64 = row.iter().zip(&self.i_port).map(|(z, i)| z * i).sum();
            c.v += (v - c.v) * c.g * c.dt_c;
        }

        for (k, v) in self.src_v.iter_mut().enumerate() {
            let k = nd + self.caps.len() + k;
            let row = &self.z[k * np..(k + 1) * np];
            *v = row.iter().zip(&self.i_port).map(|(z, i)| z * i).sum();
        }
        for k in 0..self.srcs.len() {
            let (part, carried) = self.srcs[k];
            if let Part::Coil { .. } = self.parts[part] {
                let now = self.coil(part).0 * self.src_v[k] - carried;
                if let Part::Coil { amps, .. } = &mut self.parts[part] {
                    *amps = now;
                }
                self.srcs[k].1 = -self.coil(part).1;
            }
        }

        // leds die if the average current stays way over their limit
        let mut died = false;
        for (k, d) in self.devs.iter().enumerate() {
            if let Dev::Diode { part, d, .. } = d {
                let i = -self.i_port[k];
                let h = &mut self.heat[*part];
                *h += (i * i - *h) * (self.dt / 0.08).min(1.0);
                if *h > d.i_max * d.i_max {
                    self.burnt[*part] = true;
                    died = true;
                }
            }
            if let (Dev::Junction { part, p_max, mate: 1, .. } | Dev::Channel { part, m: Mos { p_max, .. } }, false) = (d, died) {
                // the gate takes no current, so this works for both kinds
                let mut watts = -(self.i_port[k] * self.v_dev[k] + self.i_port[k + 1] * self.v_dev[k + 1]);
                // plus what the silicon itself eats
                for j in [k, k + 1] {
                    if let Dev::Junction { d, .. } = &self.devs[j] {
                        watts += self.i_port[j].powi(2) * d.rs;
                    }
                }
                let h = &mut self.heat[*part];
                *h += (watts - *h) * (self.dt / 0.3).min(1.0);
                if *h > *p_max {
                    self.burnt[*part] = true;
                    died = true;
                }
            }
        }
        if died {
            // solve again without it so nobody sees half a step
            self.rebuild();
            return self.step();
        }
        self.time += self.dt;
    }

    #[inline]
    fn newton(&mut self, nd: usize, np: usize) -> bool {
        // most steps barely move, so check if the last answer still holds before solving
        let still_good = (0..nd).all(|r| {
            let row = &self.z[r * np..r * np + nd];
            let zi: f64 = row.iter().zip(&self.i_port).map(|(z, i)| z * i).sum();
            (self.voc[r] + zi - self.v_dev[r]).abs() < self.devs[r].tolerance()
        });
        if still_good {
            return true;
        }
        if self.iterate(nd, np, 0.0) {
            return true;
        }
        if !self.wild {
            return self.newton_careful(nd, np);
        }
        // start with a leak across everything so its nearly linear, then take it away
        self.v_dev.iter_mut().zip(&self.devs).for_each(|(v, d)| *v = d.first_guess());
        let (mut good, mut leak, mut ratio) = (self.v_dev.clone(), 1.0, 0.1);
        let mut worked = f64::INFINITY;
        for _ in 0..60 {
            if self.iterate(nd, np, leak) {
                good.copy_from_slice(&self.v_dev);
                if leak == 0.0 {
                    return true;
                }
                worked = leak;
                leak = if leak < 1e-12 { 0.0 } else { leak * ratio };
            } else {
                // too big a jump, go back and take a smaller one
                self.v_dev.copy_from_slice(&good);
                if worked.is_infinite() {
                    leak *= 10.0;
                    continue;
                }
                ratio = ratio.sqrt();
                leak = worked * ratio;
            }
        }
        // nearly there beats nothing
        if worked.is_infinite() {
            self.i_port[..nd].fill(0.0);
        }
        worked < 1e-9
    }

    /// plain newton from the last answer. `leak` adds that much conductance to every junction
    fn iterate(&mut self, nd: usize, np: usize, leak: f64) -> bool {
        let mut ok = false;
        for round in 0..if self.wild { 80 } else { 30 } {
            // bouncing between two spots, so take smaller steps
            let late = if self.wild { (round / 20).min(3) } else { 0 };
            let damp = [1.0, 0.5, 0.3, 0.3][late];
            // way overloaded parts sit in numeric noise, close is fine there
            let slack = [1.0, 1.0, 100.0, 1000.0][late] * damp;
            // linearise every device around the last guess
            for r in 0..nd {
                self.rhs[r] = self.voc[r];
                for c in 0..nd {
                    self.jac[r * nd + c] = (r == c) as u8 as f64;
                }
            }
            for c in 0..nd {
                let v = self.v_dev[c];
                let (mut i, mut g) = self.devs[c].eval(v);
                if let Dev::Gate { .. } = self.devs[c] {
                    continue;
                }
                if let Dev::Channel { m, .. } = self.devs[c] {
                    let vg = self.v_dev[c + 1];
                    let (id, gd, gm) = m.eval(v, vg);
                    (i, g) = (-id, gd);
                    for r in 0..nd {
                        let z = self.ze[r * nd + c];
                        self.jac[r * nd + c + 1] += z * gm;
                        self.rhs[r] += z * gm * vg;
                    }
                }
                if leak > 0.0 && !matches!(self.devs[c], Dev::Supply { .. }) {
                    (i, g) = (i - leak * v, g + leak);
                }
                let ieq = i + g * v;
                let plain = !self.devs[c].passes(v);
                for r in 0..nd {
                    let z = if plain { self.z[r * np + c] } else { self.ze[r * nd + c] };
                    self.jac[r * nd + c] += z * g;
                    self.rhs[r] += z * ieq;
                }
            }
            lu_solve(&mut self.jac, &mut self.rhs, nd);

            let mut done = true;
            for k in 0..nd {
                let old = self.v_dev[k];
                let new = old + (self.devs[k].limit(self.rhs[k], old) - old) * damp;
                if !new.is_finite() {
                    return false;
                }
                if (new - old).abs() > self.devs[k].tolerance() * slack {
                    done = false;
                }
                self.v_dev[k] = new;
            }
            if done {
                ok = true;
                break;
            }
        }
        if !ok {
            return false;
        }
        self.i_port[..nd].fill(0.0);
        for k in 0..nd {
            let v = self.v_dev[k];
            match self.devs[k] {
                Dev::Channel { m, .. } => self.i_port[k] -= m.eval(v, self.v_dev[k + 1]).0,
                Dev::Junction { gain, mate, .. } => {
                    let i = self.devs[k].eval(v).0;
                    self.i_port[k] += i;
                    if self.devs[k].passes(v) {
                        self.i_port[k.wrapping_add_signed(mate)] -= gain * i;
                    }
                }
                d => self.i_port[k] += d.eval(v).0,
            }
        }
        true
    }

    /// slow but sure: the circuit is the minimum of a convex energy, so newton plus an exact
    /// line search along each step always walks downhill to the answer.
    /// `y` is the device currents, `v = voc + z*y` always holds
    #[cold]
    fn newton_careful(&mut self, nd: usize, np: usize) -> bool {
        let volts = |z: &[f64], y: &[f64]| -> Vec<f64> {
            (0..nd).map(|r| (0..nd).map(|c| z[r * np + c] * y[c]).sum()).collect()
        };
        let mut y = vec![0.0; nd];
        let mut ok = false;
        for _ in 0..300 {
            let zy = volts(&self.z, &y);
            let v: Vec<f64> = zy.iter().zip(&self.voc).map(|(a, b)| a + b).collect();
            for r in 0..nd {
                self.rhs[r] = self.voc[r];
                for c in 0..nd {
                    self.jac[r * nd + c] = (r == c) as u8 as f64;
                }
            }
            let mut lin = Vec::with_capacity(nd);
            for c in 0..nd {
                let (i, g) = self.devs[c].eval(v[c]);
                lin.push((i + g * v[c], g));
                for r in 0..nd {
                    let z = self.z[r * np + c];
                    self.jac[r * nd + c] += z * g;
                    self.rhs[r] += z * (i + g * v[c]);
                }
            }
            lu_solve(&mut self.jac, &mut self.rhs, nd);
            let dy: Vec<f64> = (0..nd).map(|k| lin[k].0 - lin[k].1 * self.rhs[k] - y[k]).collect();
            let dv = volts(&self.z, &dy);
            if dv.iter().zip(&self.devs).all(|(d, dev)| d.abs() < dev.tolerance()) {
                ok = true;
                break;
            }
            // energy slope at distance t along the step
            let slope = |t: f64| -> f64 {
                (0..nd)
                    .map(|k| dv[k] * (y[k] + t * dy[k] - self.devs[k].eval(v[k] + t * dv[k]).0))
                    .sum()
            };
            let mut t = 1.0;
            if slope(1.0) > 0.0 {
                let (mut lo, mut hi) = (0.0, 1.0);
                for _ in 0..50 {
                    t = (lo + hi) * 0.5;
                    if slope(t) > 0.0 { hi = t } else { lo = t }
                }
            }
            for k in 0..nd {
                y[k] += t * dy[k];
            }
        }
        for (k, zy) in volts(&self.z, &y).into_iter().enumerate() {
            self.v_dev[k] = self.voc[k] + zy;
            self.i_port[k] = self.devs[k].eval(self.v_dev[k]).0;
        }
        ok
    }

    /// voltage of every node relative to ground
    pub fn node_voltages(&self) -> Vec<f64> {
        let mut x = vec![0.0; self.nodes];
        for (&(a, b), i) in self.ports.iter().zip(&self.i_port) {
            x[a] += i;
            x[b] -= i;
        }
        self.solve(&mut x);
        x
    }

    /// forward current of a diode or coil, collector or drain current, or output of a supply
    pub fn current(&self, part: usize) -> f64 {
        self.device_currents().find(|c| c.0 == part).map_or(0.0, |c| c.1)
    }

    #[inline]
    fn supply_amps(&self, k: usize) -> f64 {
        self.i_port[k] - self.v_dev[k] / R_SUPPLY
    }

    pub fn device_currents(&self) -> impl Iterator<Item = (usize, f64)> + '_ {
        let devs = self.devs.iter().enumerate().filter_map(|(k, d)| match d {
            Dev::Diode { part, .. } | Dev::Channel { part, .. } => Some((*part, -self.i_port[k])),
            Dev::Supply { part, .. } => Some((*part, self.supply_amps(k))),
            Dev::Junction { part, mate: -1, .. } => Some((*part, self.i_port[k])),
            Dev::Junction { .. } | Dev::Gate { .. } => None,
        });
        let coils = self.srcs.iter().filter_map(|(p, _)| match self.parts[*p] {
            Part::Coil { amps, .. } => Some((*p, amps)),
            _ => None,
        });
        devs.chain(coils)
    }
}

impl Mos {
    /// drain current and its slopes to the drain and gate voltage
    #[inline]
    fn eval(&self, vd: f64, vg: f64) -> (f64, f64, f64) {
        // the channel works both ways, whichever end is lower is the source
        let (d, g, back) = if vd < 0.0 { (-vd, vg - vd, true) } else { (vd, vg, false) };
        const SOFT: f64 = 0.05;
        let x = (g - self.vt) / SOFT;
        let (over, slope) = if x > 40.0 { (g - self.vt, 1.0) } else { (SOFT * x.exp().ln_1p(), 1.0 / (1.0 + (-x).exp())) };
        let (id, gd, gm) = if d < over {
            (self.k * (over - d * 0.5) * d, self.k * (over - d), self.k * d * slope)
        } else {
            (self.k * over * over * 0.5, 0.0, self.k * over * slope)
        };
        let (mut i, mut gd, gm) = if back { (-id, gd + gm, -gm) } else { (id, gd, gm) };
        const BODY: f64 = 1e-13;
        let e = (-vd / VT).min(200.0).exp();
        i -= BODY * (e - 1.0);
        gd += BODY * e / VT;
        if vd > self.bv {
            i += vd - self.bv;
            gd += 1.0;
        }
        (i, gd, gm)
    }
}

impl Dev {
    fn part(&self) -> usize {
        match self {
            Dev::Diode { part, .. } | Dev::Supply { part, .. } | Dev::Junction { part, .. } => *part,
            Dev::Channel { part, .. } | Dev::Gate { part } => *part,
        }
    }

    /// past breakdown the current just goes straight through instead of to the other half
    #[inline]
    fn passes(&self, v: f64) -> bool {
        matches!(self, Dev::Junction { d, .. } if v > -d.bv)
    }

    fn first_guess(&self) -> f64 {
        match self {
            Dev::Supply { volts, .. } => *volts,
            _ => 0.0,
        }
    }

    fn series(&self) -> f64 {
        match self {
            Dev::Diode { d, .. } | Dev::Junction { d, .. } => d.rs,
            Dev::Channel { .. } => 0.5,
            _ => 0.0,
        }
    }

    /// volts, the supply is tight because its current is read across 10 milliohms
    #[inline]
    fn tolerance(&self) -> f64 {
        match self {
            Dev::Supply { .. } => 1e-7,
            _ => 1e-6,
        }
    }

    /// current pushed into the network and its slope (as positive conductance)
    #[inline]
    fn eval(&self, v: f64) -> (f64, f64) {
        match *self {
            Dev::Diode { d, .. } | Dev::Junction { d, .. } => {
                let nvt = d.n * VT;
                if v < -d.bv {
                    return (d.is - v - d.bv, 1.0);
                }
                let e = (v / nvt).min(200.0).exp();
                (-d.is * (e - 1.0), d.is * e / nvt)
            }
            Dev::Supply { volts, amps, .. } => {
                // norton source behind R_SUPPLY, backs off once it hits the current limit
                let knee = volts - amps * R_SUPPLY;
                if v < knee {
                    // just under 1 so it isnt a perfect current source (100k output)
                    let g = (1.0 - 1e-7) / R_SUPPLY;
                    (volts / R_SUPPLY - (knee - v) * g, -g)
                } else {
                    (volts / R_SUPPLY, 0.0)
                }
            }
            Dev::Channel { .. } | Dev::Gate { .. } => (0.0, 0.0),
        }
    }

    /// stop newton from launching the exponential to infinity
    #[inline]
    fn limit(&self, new: f64, old: f64) -> f64 {
        match *self {
            Dev::Diode { d, vcrit, .. } | Dev::Junction { d, vcrit, .. } => creep(new, old, d.n * VT, vcrit),
            // the body diode points the other way
            Dev::Channel { .. } => -creep(-new, -old, VT, 0.65),
            _ => new,
        }
    }
}

/// limit how far a junction goes in one go
#[inline]
fn creep(new: f64, old: f64, nvt: f64, vcrit: f64) -> f64 {
    if new <= vcrit || (new - old).abs() <= 2.0 * nvt {
        new
    } else if old > 0.0 {
        let a = 1.0 + (new - old) / nvt;
        if a > 0.0 { old + nvt * a.ln() } else { vcrit }
    } else {
        vcrit
    }
}

/// gaussian elimination with partial pivoting, answer lands in b
#[inline]
fn lu_solve(a: &mut [f64], b: &mut [f64], n: usize) {
    if n == 1 {
        b[0] /= a[0];
        return;
    }
    for c in 0..n {
        let p = (c..n).max_by(|&x, &y| a[x * n + c].abs().total_cmp(&a[y * n + c].abs())).unwrap();
        if p != c {
            for k in c..n {
                a.swap(c * n + k, p * n + k);
            }
            b.swap(c, p);
        }
        let inv = 1.0 / a[c * n + c];
        for r in c + 1..n {
            let f = a[r * n + c] * inv;
            if f != 0.0 {
                for k in c + 1..n {
                    a[r * n + k] -= f * a[c * n + k];
                }
                b[r] -= f * b[c];
            }
        }
    }
    for r in (0..n).rev() {
        let s: f64 = (r + 1..n).map(|k| a[r * n + k] * b[k]).sum();
        b[r] = (b[r] - s) / a[r * n + r];
    }
}
