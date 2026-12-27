use pcb::*;

fn board(holes: &[At]) -> Board {
    let mut b = Board::new(60, 40);
    holes.iter().for_each(|h| b.drill(*h).unwrap());
    b
}

fn go(b: &Board, from: At, to: At, width: f32) -> Result<Vec<(u8, At)>, NoRoute> {
    b.route(b.end(TOP, from), b.end(TOP, to), width, TOP)
}

fn dives(p: &[(u8, At)]) -> usize {
    p.windows(2).filter(|w| w[0].0 != w[1].0).count()
}

/// nothing that isnt connected may touch, checked the slow way
fn legal(b: &Board) {
    let nets = b.nets();
    let mut bits: Vec<(u8, At, At, f32, usize)> = vec![];
    for h in &b.holes {
        for l in [TOP, BOTTOM] {
            bits.push((l, h.at, h.at, h.pad(), nets.at(l, h.at).unwrap()));
        }
    }
    for t in &b.traces {
        for s in t.steps() {
            bits.push((s.0, s.1, s.2, t.width * 0.5, nets.at(s.0, s.1).unwrap()));
        }
    }
    for (i, x) in bits.iter().enumerate() {
        for y in &bits[..i] {
            if x.0 != y.0 || x.4 == y.4 {
                continue;
            }
            let ends = [
                point_gap(mm(x.1), mm(y.1), mm(y.2)),
                point_gap(mm(x.2), mm(y.1), mm(y.2)),
                point_gap(mm(y.1), mm(x.1), mm(x.2)),
                point_gap(mm(y.2), mm(x.1), mm(x.2)),
            ];
            // crossing diagonals dont have an end near anything
            let mid = |b: &(u8, At, At, f32, usize)| ((b.1.0 + b.2.0) as f32 * G * 0.5, (b.1.1 + b.2.1) as f32 * G * 0.5);
            let near = ends.into_iter().fold(point_gap(mid(x), mm(y.1), mm(y.2)), f32::min);
            assert!(near >= x.3 + y.3 + CLEAR - 2e-3, "{x:?} and {y:?} are {near} apart");
        }
    }
}

#[test]
fn drilling_follows_the_rules() {
    let mut b = board(&[(10, 10)]);
    assert_eq!(b.drill((10, 10)), Err(NoHole::Hole));
    assert_eq!(b.drill((12, 10)), Err(NoHole::Hole));
    assert_eq!(b.drill((1, 10)), Err(NoHole::Edge));
    assert_eq!(b.drill((14, 10)), Ok(()));
    let p = go(&b, (10, 10), (14, 10), WIDTH).unwrap();
    b.lay(p, WIDTH);
    b.drill((30, 10)).unwrap();
    let p = go(&b, (14, 10), (30, 10), WIDTH).unwrap();
    b.lay(p, WIDTH);
    assert_eq!(b.drill((22, 11)), Err(NoHole::Trace));
}

#[test]
fn straight_when_nothing_is_in_the_way() {
    let b = board(&[(5, 10), (45, 10), (45, 30)]);
    assert_eq!(go(&b, (5, 10), (45, 10), WIDTH).unwrap(), [(TOP, (5, 10)), (TOP, (45, 10))]);
    // one 45 degree bend, or two with a straight in the middle
    let p = go(&b, (5, 10), (45, 30), WIDTH).unwrap();
    assert!(p.len() == 3 && dives(&p) == 0, "{p:?}");
    for w in p.windows(2) {
        let (x, y) = ((w[1].1.0 - w[0].1.0).abs(), (w[1].1.1 - w[0].1.1).abs());
        assert!(x == 0 || y == 0 || x == y);
    }
}

#[test]
fn squeezes_between_chip_pins() {
    let mut b = board(&(0..8).map(|i| (10 + i * 4, 20)).collect::<Vec<_>>());
    b.drill((24, 8)).unwrap();
    b.drill((24, 32)).unwrap();
    let p = go(&b, (24, 8), (24, 32), WIDTH).unwrap();
    assert_eq!(dives(&p), 0);
    b.lay(p, WIDTH);
    legal(&b);
    // a fat one has to go all the way around
    let mut b = board(&(0..8).map(|i| (10 + i * 4, 20)).collect::<Vec<_>>());
    b.drill((24, 8)).unwrap();
    b.drill((24, 32)).unwrap();
    let p = go(&b, (24, 8), (24, 32), 1.0).unwrap();
    let long = Trace { id: 0, width: 1.0, path: p.clone(), burnt: vec![] }.length();
    assert!(dives(&p) == 0 && long > 25.0, "{long} {p:?}");
}

#[test]
fn small_detours_beat_vias_and_vias_beat_long_ones() {
    // a short wall
    let mut b = board(&[(20, 17), (20, 23), (10, 20), (30, 20)]);
    let p = go(&b, (20, 17), (20, 23), WIDTH).unwrap();
    b.lay(p, WIDTH);
    let p = go(&b, (10, 20), (30, 20), WIDTH).unwrap();
    assert_eq!(dives(&p), 0, "{p:?}");
    b.lay(p, WIDTH);
    legal(&b);
    // a wall across nearly the whole board
    let mut b = Board::new(100, 100);
    for h in [(50, 3), (50, 97), (45, 50), (55, 50)] {
        b.drill(h).unwrap();
    }
    let p = go(&b, (50, 3), (50, 97), WIDTH).unwrap();
    b.lay(p, WIDTH);
    let p = go(&b, (45, 50), (55, 50), WIDTH).unwrap();
    assert!(p.iter().any(|c| c.0 == BOTTOM), "{p:?}");
    b.lay(p, WIDTH);
    legal(&b);
    // between two bare spots it has to make its own vias
    let from = End::Spot(TOP, (45, 30));
    let p = b.route(from, End::Spot(TOP, (55, 30)), WIDTH, TOP).unwrap();
    assert_eq!(dives(&p), 2);
    let before = b.holes.len();
    let id = b.lay(p, WIDTH);
    assert_eq!(b.holes.len(), before + 2);
    legal(&b);
    b.scrape(id);
    assert_eq!(b.holes.len(), before);
}

#[test]
fn thin_diagonals_cant_cross() {
    let mut b = board(&[(10, 10), (30, 30), (30, 10), (10, 30)]);
    let p = go(&b, (10, 10), (30, 30), 0.15).unwrap();
    b.lay(p, 0.15);
    let p = go(&b, (30, 10), (10, 30), 0.15).unwrap();
    b.lay(p, 0.15);
    assert!(!b.nets().joined((10, 10), (30, 10)));
    legal(&b);
}

#[test]
fn says_why_not() {
    let mut b = board(&[(10, 10), (30, 10)]);
    let p = go(&b, (10, 10), (30, 10), WIDTH).unwrap();
    b.lay(p, WIDTH);
    assert_eq!(go(&b, (10, 10), (30, 10), WIDTH), Err(NoRoute::Joined));
    b.drill((20, 20)).unwrap();
    assert_eq!(go(&b, (20, 20), (10, 11), WIDTH), Err(NoRoute::Taken));
    // tapping into the middle of a trace is fine
    let p = go(&b, (20, 20), (20, 10), WIDTH).unwrap();
    b.lay(p, WIDTH);
    assert!(b.nets().joined((20, 20), (30, 10)));
}

/// lots of random traces, none of them may ever touch
#[test]
fn a_busy_board_stays_legal() {
    let mut b = Board::new(100, 80);
    let mut seed = 7u32;
    let mut rnd = |n: i32| {
        seed ^= seed << 13;
        seed ^= seed >> 17;
        seed ^= seed << 5;
        (seed % n as u32) as i32
    };
    while b.holes.len() < 60 {
        let _ = b.drill((rnd(100), rnd(80)));
    }
    let pads: Vec<At> = b.holes.iter().map(|h| h.at).collect();
    let mut laid = 0;
    for i in 0..45 {
        let (from, to) = (pads[rnd(60) as usize], pads[rnd(60) as usize]);
        let width = [0.15, 0.25, 0.4, 1.0][i % 4];
        if let Ok(p) = go(&b, from, to, width) {
            b.lay(p, width);
            laid += 1;
        }
    }
    assert!(laid > 25, "{laid}");
    legal(&b);
}

#[test]
fn bends_dont_make_more_resistors() {
    let mut b = board(&[(5, 10), (45, 30), (25, 35)]);
    let p = go(&b, (5, 10), (45, 30), WIDTH).unwrap();
    b.lay(p, WIDTH);
    let n = b.network();
    assert_eq!((n.runs.len(), n.nodes), (1, 3));
    // 10 mm of 0.25 mm trace is about 20 milliohm
    let mm = b.traces[0].length() as f64;
    assert!((n.runs[0].ohms - mm * 0.001966).abs() < 1e-4, "{}", n.runs[0].ohms);
    // a branch splits it in two and adds one
    let mid = b.traces[0].steps()[12].1;
    let p = go(&b, (25, 35), mid, WIDTH).unwrap();
    b.lay(p, WIDTH);
    let n = b.network();
    assert_eq!((n.runs.len(), n.nodes), (3, 4));
    assert_eq!(n.run_at.len(), n.runs.iter().map(|r| r.steps.len()).sum::<usize>());
}

#[test]
fn vias_dont_split_a_trace() {
    let mut b = Board::new(100, 100);
    let path = vec![(TOP, (10, 10)), (TOP, (20, 10)), (BOTTOM, (20, 10)), (BOTTOM, (40, 10)), (TOP, (40, 10)), (TOP, (50, 10))];
    b.drill((10, 10)).unwrap();
    b.drill((50, 10)).unwrap();
    b.lay(path, WIDTH);
    let n = b.network();
    assert_eq!(n.runs.len(), 1);
    assert_eq!(n.runs[0].steps.len(), 40);
    assert!(b.nets().joined((10, 10), (50, 10)));
}

#[test]
fn burnt_traces_dont_conduct() {
    let mut b = board(&[(5, 10), (45, 10)]);
    let p = go(&b, (5, 10), (45, 10), WIDTH).unwrap();
    b.lay(p, WIDTH);
    let s = b.traces[0].steps()[20];
    b.traces[0].burnt.push(s);
    assert!(!b.nets().joined((5, 10), (45, 10)));
    let n = b.network();
    assert!(n.runs.iter().all(|r| !(r.a < 2 && r.b < 2)));
}

#[test]
fn heat_matches_the_tables() {
    // 10 mil outside, 10 degrees: a bit under an amp
    assert!((0.8..1.0).contains(&rated(0.25)), "{}", rated(0.25));
    assert!((heat(0.25, rated(0.25)) - 10.0).abs() < 0.01);
    assert!(heat(0.25, 0.02) < 0.1);
    assert!(heat(0.25, 6.0) > MELTS);
}

#[test]
fn broken_saves_get_cleaned() {
    let mut b = Board::new(40, 40);
    b.holes = vec![Hole { at: (5, 5), via: false }, Hole { at: (5, 5), via: false }, Hole { at: (500, 5), via: false }];
    b.traces.push(Trace { id: 0, width: 0.25, path: vec![(0, (5, 5)), (0, (9, 7))], burnt: vec![] });
    b.traces.push(Trace { id: 1, width: 0.25, path: vec![(0, (5, 5)), (0, (900, 5))], burnt: vec![] });
    b.traces.push(Trace { id: 2, width: 0.25, path: vec![(0, (5, 5)), (0, (9, 9))], burnt: vec![] });
    let b = b.check();
    assert_eq!((b.holes.len(), b.traces.len(), b.traces[0].id), (1, 1, 2));
}

#[test]
fn quick_enough_to_preview() {
    let mut b = Board::new(BLANK, BLANK);
    for y in 0..9 {
        for x in 0..40 {
            let _ = b.drill((8 + x * 4, 20 + y * 18));
        }
    }
    let t = std::time::Instant::now();
    go(&b, (8, 20), (164, 164), WIDTH).unwrap();
    println!("full board route {:?}", t.elapsed());
    if !cfg!(debug_assertions) {
        assert!(t.elapsed().as_millis() < 250);
    }
}

#[test]
fn fill_joins_its_holes_and_nothing_else() {
    let mut b = Board::new(80, 60);
    for h in [(10, 10), (60, 40), (30, 30), (40, 12)] {
        b.drill(h).unwrap();
    }
    assert!(b.pour(TOP).is_none());
    assert!(b.fill(TOP, (10, 10)) && b.fill(TOP, (60, 40)));
    let n = b.network();
    assert_eq!(n.hole[0], n.hole[1]);
    assert!(n.hole[2] != n.hole[0] && n.hole[3] != n.hole[0]);
    let p = b.pour(TOP).unwrap();
    let on = |x: f32, y: f32| p.on[(y / G * FINE as f32).round() as usize * p.w + (x / G * FINE as f32).round() as usize];
    let (x, y) = pcb::mm((30, 30));
    // clear of a hole thats not in it, solid a bit further
    assert!(!on(x, y) && !on(x + PAD + 0.1, y) && on(x + PAD + 0.6, y));
    // spokes reach its own hole, the corners between them dont
    let (x, y) = pcb::mm((10, 10));
    assert!(on(x + PAD + 0.12, y) && !on(x + 0.7, y + 0.7));
    assert!(!on(0.1, 10.0));

    // a trace all the way across cuts it in half
    b.traces.push(pcb::Trace { id: 0, width: 0.25, path: vec![(TOP, (50, 0)), (TOP, (50, 60))], burnt: vec![] });
    let n = b.network();
    assert_ne!(n.hole[0], n.hole[1]);
    assert_eq!(b.pour(TOP).unwrap().groups.len(), 2);
    // the other side doesnt care
    b.fill(BOTTOM, (10, 10));
    b.fill(BOTTOM, (60, 40));
    let n = b.network();
    assert_eq!(n.hole[0], n.hole[1]);
    // and out again
    assert!(!b.fill(TOP, (10, 10)));
}
