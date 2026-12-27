//! a small code editor: text, cursor, selection, undo and python colours. no graphics in here

use std::collections::HashSet;

#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Debug, Default)]
pub struct Pos {
    pub line: usize,
    pub col: usize,
}

pub fn pos(line: usize, col: usize) -> Pos {
    Pos { line, col }
}

#[derive(Clone, PartialEq)]
struct Undo {
    lines: Vec<Vec<char>>,
    cur: Pos,
}

#[derive(Clone, PartialEq)]
pub struct Editor {
    pub lines: Vec<Vec<char>>,
    pub cur: Pos,
    /// other end of the selection
    pub from: Option<Pos>,
    /// column the cursor wants to be in when moving up and down
    want: usize,
    undo: Vec<Undo>,
    redo: Vec<Undo>,
    /// typing in a row is one undo step
    typing: bool,
    /// first line on screen, and how far its scrolled sideways
    pub top: usize,
    pub left: usize,
    /// arduino code instead of python
    pub c: bool,
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Go {
    Left,
    Right,
    Up,
    Down,
    WordLeft,
    WordRight,
    Home,
    End,
    PageUp(usize),
    PageDown(usize),
    Start,
    Finish,
}

fn word(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}

impl Default for Editor {
    fn default() -> Self {
        Self::new("")
    }
}

impl Editor {
    pub fn new(text: &str) -> Self {
        let clean = text.replace("\r\n", "\n").replace('\t', "    ");
        Self {
            lines: clean.split('\n').map(|l| l.chars().collect()).collect(),
            cur: pos(0, 0),
            from: None,
            want: 0,
            undo: vec![],
            redo: vec![],
            typing: false,
            c: false,
            top: 0,
            left: 0,
        }
    }

    pub fn text(&self) -> String {
        let mut s = String::new();
        for (i, l) in self.lines.iter().enumerate() {
            if i > 0 {
                s.push('\n');
            }
            s.extend(l);
        }
        s
    }

    fn clamp(&self, p: Pos) -> Pos {
        let line = p.line.min(self.lines.len() - 1);
        pos(line, p.col.min(self.lines[line].len()))
    }

    pub fn selection(&self) -> Option<(Pos, Pos)> {
        let f = self.from.filter(|f| *f != self.cur)?;
        Some((f.min(self.cur), f.max(self.cur)))
    }

    pub fn selected(&self) -> String {
        let Some((a, b)) = self.selection() else { return String::new() };
        if a.line == b.line {
            return self.lines[a.line][a.col..b.col].iter().collect();
        }
        let mut s: String = self.lines[a.line][a.col..].iter().collect();
        for l in &self.lines[a.line + 1..b.line] {
            s.push('\n');
            s.extend(l);
        }
        s.push('\n');
        s.extend(&self.lines[b.line][..b.col]);
        s
    }

    fn remember(&mut self, typing: bool) {
        if !(typing && self.typing) {
            self.undo.push(Undo { lines: self.lines.clone(), cur: self.cur });
            if self.undo.len() > 200 {
                self.undo.remove(0);
            }
        }
        self.typing = typing;
        self.redo.clear();
    }

    pub fn undo(&mut self) {
        if let Some(u) = self.undo.pop() {
            self.redo.push(Undo { lines: std::mem::replace(&mut self.lines, u.lines), cur: self.cur });
            (self.cur, self.from, self.typing) = (u.cur, None, false);
        }
    }

    pub fn redo(&mut self) {
        if let Some(u) = self.redo.pop() {
            self.undo.push(Undo { lines: std::mem::replace(&mut self.lines, u.lines), cur: self.cur });
            (self.cur, self.from, self.typing) = (u.cur, None, false);
        }
    }

    fn cut_out(&mut self) {
        let Some((a, b)) = self.selection() else { return };
        let tail = self.lines[b.line].split_off(b.col);
        self.lines[a.line].truncate(a.col);
        self.lines[a.line].extend(tail);
        self.lines.drain(a.line + 1..=b.line);
        self.cur = a;
        self.from = None;
    }

    pub fn insert(&mut self, s: &str) {
        let one = s.chars().count() == 1 && s != "\n";
        self.remember(one && self.selection().is_none());
        self.cut_out();
        for ch in s.chars() {
            match ch {
                '\r' => {}
                '\n' => {
                    let tail = self.lines[self.cur.line].split_off(self.cur.col);
                    self.lines.insert(self.cur.line + 1, tail);
                    self.cur = pos(self.cur.line + 1, 0);
                }
                '\t' => {
                    for _ in 0..4 {
                        self.lines[self.cur.line].insert(self.cur.col, ' ');
                        self.cur.col += 1;
                    }
                }
                c => {
                    self.lines[self.cur.line].insert(self.cur.col, c);
                    self.cur.col += 1;
                }
            }
        }
        self.from = None;
        self.want = self.cur.col;
    }

    /// enter keeps the indent, and adds one after a colon
    /// spaces per indent
    fn step(&self) -> usize {
        if self.c { 2 } else { 4 }
    }

    /// something got typed, a closing bracket goes back one indent
    pub fn typed(&mut self, s: &str) {
        let Pos { line, col } = self.cur;
        if self.c && s == "}" && self.selection().is_none() && col >= 2 && self.lines[line].iter().all(|c| *c == ' ') {
            self.backspace();
        }
        self.insert(s);
    }

    pub fn newline(&mut self) {
        let at = self.selection().map_or(self.cur, |s| s.0);
        let before = &self.lines[at.line][..at.col];
        let mut pad = before.iter().take_while(|c| **c == ' ').count();
        let said: String = before.iter().collect();
        if self.c {
            pad += if said.trim_end().ends_with('{') { 2 } else { 0 };
            return self.insert(&format!("\n{}", " ".repeat(pad)));
        }
        let code = said.split('#').next().unwrap_or("").trim_end();
        if code.ends_with(':') {
            pad += 4;
        } else if ["return", "break", "continue", "pass", "raise"].iter().any(|k| code.trim_start().split(' ').next() == Some(k)) {
            pad = pad.saturating_sub(4);
        }
        self.insert(&format!("\n{}", " ".repeat(pad)));
    }

    pub fn backspace(&mut self) {
        if self.selection().is_none() {
            let line = &self.lines[self.cur.line];
            let col = self.cur.col;
            let to = if col == 0 {
                if self.cur.line == 0 {
                    return;
                }
                pos(self.cur.line - 1, self.lines[self.cur.line - 1].len())
            } else if line[..col].iter().all(|c| *c == ' ') {
                // one indent at a time
                pos(self.cur.line, (col - 1) / self.step() * self.step())
            } else {
                pos(self.cur.line, col - 1)
            };
            self.remember(true);
            self.from = Some(to);
        } else {
            self.remember(false);
        }
        self.cut_out();
        self.want = self.cur.col;
    }

    pub fn delete(&mut self) {
        if self.selection().is_none() {
            let mut to = self.cur;
            if to.col < self.lines[to.line].len() {
                to.col += 1;
            } else if to.line + 1 < self.lines.len() {
                to = pos(to.line + 1, 0);
            } else {
                return;
            }
            self.from = Some(to);
        }
        self.remember(false);
        self.cut_out();
    }

    pub fn select_all(&mut self) {
        self.from = Some(pos(0, 0));
        self.cur = pos(self.lines.len() - 1, self.lines.last().unwrap().len());
    }

    /// with a selection a move just drops it, unless shift is held
    pub fn go(&mut self, g: Go, shift: bool) {
        self.typing = false;
        let had = self.selection();
        if shift && self.from.is_none() {
            self.from = Some(self.cur);
        }
        if !shift {
            self.from = None;
            if let Some((a, b)) = had
                && matches!(g, Go::Left | Go::Right)
            {
                self.cur = if g == Go::Left { a } else { b };
                self.want = self.cur.col;
                return;
            }
        }
        let Pos { line, col } = self.cur;
        let len = self.lines[line].len();
        let last = self.lines.len() - 1;
        let vertical = |l: usize| pos(l, self.want.min(self.lines[l].len()));
        self.cur = match g {
            Go::Left if col > 0 => pos(line, col - 1),
            Go::Left | Go::WordLeft if col == 0 && line > 0 => pos(line - 1, self.lines[line - 1].len()),
            Go::Right if col < len => pos(line, col + 1),
            Go::Right | Go::WordRight if col == len && line < last => pos(line + 1, 0),
            Go::WordLeft => {
                let l = &self.lines[line];
                let mut c = col;
                while c > 0 && !word(l[c - 1]) {
                    c -= 1;
                }
                while c > 0 && word(l[c - 1]) {
                    c -= 1;
                }
                pos(line, c)
            }
            Go::WordRight => {
                let l = &self.lines[line];
                let mut c = col;
                while c < len && word(l[c]) {
                    c += 1;
                }
                while c < len && !word(l[c]) {
                    c += 1;
                }
                pos(line, c)
            }
            Go::Home => {
                // first to the text, then to the edge
                let text = self.lines[line].iter().take_while(|c| **c == ' ').count();
                pos(line, if col == text { 0 } else { text })
            }
            Go::End => pos(line, len),
            Go::Up if line > 0 => vertical(line - 1),
            Go::Up => pos(0, 0),
            Go::Down if line < last => vertical(line + 1),
            Go::Down => pos(last, len),
            Go::PageUp(n) => vertical(line.saturating_sub(n)),
            Go::PageDown(n) => vertical((line + n).min(last)),
            Go::Start => pos(0, 0),
            Go::Finish => pos(last, self.lines[last].len()),
            _ => self.cur,
        };
        if !matches!(g, Go::Up | Go::Down | Go::PageUp(_) | Go::PageDown(_)) {
            self.want = self.cur.col;
        }
    }

    pub fn click(&mut self, at: Pos, extend: bool) {
        self.typing = false;
        if extend {
            self.from.get_or_insert(self.cur);
        } else {
            self.from = None;
        }
        self.cur = self.clamp(at);
        self.want = self.cur.col;
    }

    pub fn pick_word(&mut self) {
        let l = &self.lines[self.cur.line];
        let (mut a, mut b) = (self.cur.col, self.cur.col);
        while a > 0 && word(l[a - 1]) {
            a -= 1;
        }
        while b < l.len() && word(l[b]) {
            b += 1;
        }
        self.from = Some(pos(self.cur.line, a));
        self.cur.col = b;
    }

    /// lines touched by the selection
    fn block(&self) -> std::ops::RangeInclusive<usize> {
        match self.selection() {
            Some((a, b)) => a.line..=if b.col == 0 && b.line > a.line { b.line - 1 } else { b.line },
            None => self.cur.line..=self.cur.line,
        }
    }

    pub fn tab(&mut self, back: bool) {
        if self.selection().is_none() && !back {
            let n = self.step() - self.cur.col % self.step();
            return self.insert(&" ".repeat(n));
        }
        self.remember(false);
        let step = self.step();
        for l in self.block() {
            let line = &mut self.lines[l];
            let shift = if back {
                let n = line.iter().take_while(|c| **c == ' ').count().min(step);
                line.drain(..n);
                -(n as isize)
            } else if line.is_empty() {
                0
            } else {
                line.splice(0..0, vec![' '; step]);
                step as isize
            };
            let fix = |p: &mut Pos| {
                if p.line == l {
                    p.col = p.col.saturating_add_signed(shift);
                }
            };
            fix(&mut self.cur);
            self.from.iter_mut().for_each(fix);
        }
    }

    pub fn comment(&mut self) {
        self.remember(false);
        let b = self.block();
        let pad = |l: &[char]| l.iter().take_while(|c| **c == ' ').count();
        let used: Vec<usize> = b.filter(|l| pad(&self.lines[*l]) < self.lines[*l].len()).collect();
        let mark: &[char] = if self.c { &['/', '/'] } else { &['#'] };
        let on = used.iter().any(|l| !self.lines[*l][pad(&self.lines[*l])..].starts_with(mark));
        let at = used.iter().map(|l| pad(&self.lines[*l])).min().unwrap_or(0);
        for l in used {
            let line = &mut self.lines[l];
            if on {
                line.splice(at..at, mark.iter().copied().chain([' ']));
            } else {
                let p = pad(line);
                let n = mark.len() + (line.get(p + mark.len()) == Some(&' ')) as usize;
                line.drain(p..p + n);
            }
        }
        self.cur = self.clamp(self.cur);
        self.from = self.from.map(|f| self.clamp(f));
    }

    /// scroll so the cursor is on a screen of this many lines and columns
    pub fn reveal(&mut self, rows: usize, cols: usize) {
        let Pos { line, col } = self.cur;
        if line < self.top {
            self.top = line;
        } else if line >= self.top + rows {
            self.top = line + 1 - rows;
        }
        if col < self.left + 4 {
            self.left = col.saturating_sub(8);
        } else if col >= self.left + cols {
            self.left = col + 8 - cols.min(col + 8);
        }
    }

    pub fn scroll(&mut self, by: f32) {
        let max = self.lines.len().saturating_sub(3) as f32;
        self.top = (self.top as f32 + by).clamp(0.0, max) as usize;
    }
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Ink {
    Plain,
    Keyword,
    Text,
    Number,
    Comment,
    Name,
    Builtin,
}

const KEYWORDS: &str = "False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield self";
const BUILTINS: &str = "print range len int float str bytes bytearray list dict set tuple open min max sum abs round enumerate zip map filter sorted reversed isinstance hasattr getattr setattr input ord chr hex bin bool type super memoryview any all";

/// colour of every character in `lines[shown]`
pub fn colours(lines: &[Vec<char>], shown: std::ops::Range<usize>, c: bool) -> Vec<Vec<Ink>> {
    if c {
        return c_colours(lines, shown);
    }
    let keywords: HashSet<&str> = KEYWORDS.split(' ').collect();
    let builtins: HashSet<&str> = BUILTINS.split(' ').collect();
    let mut out = vec![];
    // inside a triple quoted string
    let mut long: Option<char> = None;
    for (n, l) in lines.iter().enumerate().take(shown.end) {
        let mut ink = vec![Ink::Plain; l.len()];
        let mut i = 0;
        let triple = |i: usize, q: char| l[i..].len() >= 3 && l[i..i + 3].iter().all(|c| *c == q);
        let mut last_word = String::new();
        while i < l.len() {
            let start = i;
            if let Some(q) = long {
                while i < l.len() && !triple(i, q) {
                    i += 1;
                }
                if i < l.len() {
                    i += 3;
                    long = None;
                }
                ink[start..i].fill(Ink::Text);
                continue;
            }
            match l[i] {
                '#' => {
                    ink[i..].fill(Ink::Comment);
                    break;
                }
                q @ ('"' | '\'') => {
                    if triple(i, q) {
                        long = Some(q);
                        i += 3;
                    } else {
                        i += 1;
                        while i < l.len() && l[i] != q {
                            i += 1 + (l[i] == '\\') as usize;
                        }
                        i = (i + 1).min(l.len());
                    }
                    ink[start..i].fill(Ink::Text);
                }
                c if c.is_ascii_digit() => {
                    while i < l.len() && (word(l[i]) || l[i] == '.') {
                        i += 1;
                    }
                    ink[start..i].fill(Ink::Number);
                }
                c if word(c) => {
                    while i < l.len() && word(l[i]) {
                        i += 1;
                    }
                    let w: String = l[start..i].iter().collect();
                    let kind = if keywords.contains(w.as_str()) {
                        Ink::Keyword
                    } else if last_word == "def" || last_word == "class" {
                        Ink::Name
                    } else if builtins.contains(w.as_str()) && (start == 0 || l[start - 1] != '.') {
                        Ink::Builtin
                    } else if l.get(i) == Some(&'(') {
                        Ink::Name
                    } else {
                        Ink::Plain
                    };
                    ink[start..i].fill(kind);
                    last_word = w;
                }
                _ => i += 1,
            }
        }
        if n >= shown.start {
            out.push(ink);
        }
    }
    out
}

const C_WORDS: &str = "void int long short char byte bool boolean float double word unsigned signed const static volatile struct class enum union public private protected if else for while do switch case default break continue return sizeof new delete this true false auto typedef template typename using namespace operator virtual inline extern PROGMEM uint8_t int8_t uint16_t int16_t uint32_t int32_t uint64_t int64_t size_t String HIGH LOW INPUT OUTPUT INPUT_PULLUP LED_BUILTIN NULL nullptr RISING FALLING CHANGE MSBFIRST LSBFIRST HEX DEC BIN OCT A0 A1 A2 A3 A4 A5 A6 A7";
const C_BUILTINS: &str = "setup loop pinMode digitalWrite digitalRead analogRead analogWrite analogReference delay delayMicroseconds millis micros pulseIn shiftOut shiftIn tone noTone attachInterrupt detachInterrupt digitalPinToInterrupt interrupts noInterrupts map constrain min max abs sq sqrt pow sin cos tan random randomSeed Serial Wire SPI EEPROM Servo SoftwareSerial F bitRead bitWrite bitSet bitClear lowByte highByte isDigit isAlpha";

fn c_colours(lines: &[Vec<char>], shown: std::ops::Range<usize>) -> Vec<Vec<Ink>> {
    let keywords: HashSet<&str> = C_WORDS.split(' ').collect();
    let builtins: HashSet<&str> = C_BUILTINS.split(' ').collect();
    let mut out = vec![];
    let mut comment = false;
    for (n, l) in lines.iter().enumerate().take(shown.end) {
        let mut ink = vec![Ink::Plain; l.len()];
        let mut i = 0;
        while i < l.len() {
            let start = i;
            let two = |i: usize, a: char, b: char| l[i] == a && l.get(i + 1) == Some(&b);
            if comment || two(i, '/', '*') {
                i += if comment { 0 } else { 2 };
                comment = true;
                while i < l.len() && comment {
                    comment = !two(i, '*', '/');
                    i += if comment { 1 } else { 2 };
                }
                ink[start..i].fill(Ink::Comment);
            } else if two(i, '/', '/') {
                ink[i..].fill(Ink::Comment);
                break;
            } else if l[i] == '#' {
                while i < l.len() && !l[i].is_whitespace() {
                    i += 1;
                }
                ink[start..i].fill(Ink::Keyword);
                // the file name of an include
                if l[start..i].iter().collect::<String>() == "#include" {
                    let end = (i..l.len()).find(|k| two(*k, '/', '/')).unwrap_or(l.len());
                    ink[i..end].fill(Ink::Text);
                    i = end;
                }
            } else if l[i] == '"' || l[i] == '\'' {
                i += 1;
                while i < l.len() && l[i] != l[start] {
                    i += 1 + (l[i] == '\\') as usize;
                }
                i = (i + 1).min(l.len());
                ink[start..i].fill(Ink::Text);
            } else if l[i].is_ascii_digit() {
                while i < l.len() && (word(l[i]) || l[i] == '.') {
                    i += 1;
                }
                ink[start..i].fill(Ink::Number);
            } else if word(l[i]) {
                while i < l.len() && word(l[i]) {
                    i += 1;
                }
                let w: String = l[start..i].iter().collect();
                ink[start..i].fill(if keywords.contains(w.as_str()) {
                    Ink::Keyword
                } else if builtins.contains(w.as_str()) && (start == 0 || l[start - 1] != '.') {
                    Ink::Builtin
                } else if l.get(i) == Some(&'(') {
                    Ink::Name
                } else {
                    Ink::Plain
                });
            } else {
                i += 1;
            }
        }
        if n >= shown.start {
            out.push(ink);
        }
    }
    out
}

/// what the board prints, with the few escape codes micropython uses
#[derive(Clone, PartialEq)]
pub struct Term {
    pub lines: Vec<Vec<char>>,
    pub col: usize,
    /// lines scrolled up from the bottom
    pub up: usize,
    esc: Option<String>,
}

impl Default for Term {
    fn default() -> Self {
        Self { lines: vec![vec![]], col: 0, up: 0, esc: None }
    }
}

impl Term {
    pub fn push(&mut self, s: &str) {
        for ch in s.chars() {
            let last = self.lines.last_mut().unwrap();
            if let Some(e) = &mut self.esc {
                if ch.is_ascii_digit() || ch == '[' || ch == ';' {
                    e.push(ch);
                    continue;
                }
                let n = e.trim_start_matches('[').parse().unwrap_or(1);
                self.esc = None;
                match ch {
                    'K' => last.truncate(self.col),
                    'D' => self.col = self.col.saturating_sub(n),
                    'C' => self.col += n,
                    _ => {}
                }
                continue;
            }
            match ch {
                '\u{1b}' => self.esc = Some(String::new()),
                '\r' => self.col = 0,
                '\u{8}' => self.col = self.col.saturating_sub(1),
                '\n' => {
                    self.lines.push(vec![]);
                    self.col = 0;
                    if self.lines.len() > 2000 {
                        self.lines.drain(..500);
                    }
                }
                c if c.is_control() => {}
                c => {
                    while last.len() < self.col {
                        last.push(' ');
                    }
                    if self.col < last.len() {
                        last[self.col] = c;
                    } else {
                        last.push(c);
                    }
                    self.col += 1;
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn typing_and_undo() {
        let mut e = Editor::new("");
        "while True:".chars().for_each(|c| e.insert(&c.to_string()));
        e.newline();
        e.insert("pass");
        e.newline();
        e.insert("x");
        assert_eq!(e.text(), "while True:\n    pass\nx");
        (0..4).for_each(|_| e.undo());
        assert_eq!(e.text(), "while True:");
        e.redo();
        assert_eq!(e.text(), "while True:\n    ");
        e.backspace();
        assert_eq!(e.text(), "while True:\n");
        e.backspace();
        assert_eq!(e.text(), "while True:");
    }

    #[test]
    fn selecting() {
        let mut e = Editor::new("one two\nthree\nfour");
        e.click(pos(0, 4), false);
        e.click(pos(1, 2), true);
        assert_eq!(e.selected(), "two\nth");
        e.insert("X");
        assert_eq!(e.text(), "one Xree\nfour");
        e.select_all();
        e.tab(false);
        assert_eq!(e.text(), "    one Xree\n    four");
        e.tab(true);
        e.comment();
        assert_eq!(e.text(), "# one Xree\n# four");
        e.comment();
        assert_eq!(e.text(), "one Xree\nfour");
        e.go(Go::Start, false);
        e.go(Go::Down, false);
        e.go(Go::End, true);
        assert_eq!(e.selected(), "four");
        e.click(pos(99, 99), false);
        assert_eq!(e.cur, pos(1, 4));
        e.go(Go::WordLeft, false);
        assert_eq!(e.cur, pos(1, 0));
    }

    #[test]
    fn colouring() {
        let e = Editor::new("def f(x): # hi\n '''a\nb''' 12 \"q");
        let c = colours(&e.lines, 0..3, false);
        assert_eq!((c[0][0], c[0][4], c[0][10]), (Ink::Keyword, Ink::Name, Ink::Comment));
        assert_eq!((c[2][0], c[2][5], c[2][8]), (Ink::Text, Ink::Number, Ink::Text));
    }

    #[test]
    fn arduino_code() {
        let e = Editor::new("#include <Wire.h> // x\nint a = 0x3C; /* b\nc */ delay(5);");
        let k = colours(&e.lines, 0..3, true);
        assert_eq!((k[0][0], k[0][10], k[0][19]), (Ink::Keyword, Ink::Text, Ink::Comment));
        assert_eq!((k[1][0], k[1][8], k[1][15], k[2][0], k[2][5]), (Ink::Keyword, Ink::Number, Ink::Comment, Ink::Comment, Ink::Builtin));
        let mut e = Editor { c: true, ..Editor::new("") };
        "void loop() {".chars().for_each(|c| e.typed(&c.to_string()));
        e.newline();
        e.typed("x();");
        e.newline();
        e.typed("}");
        assert_eq!(e.text(), "void loop() {\n  x();\n}");
        e.comment();
        assert!(e.text().ends_with("\n// }"));
        e.comment();
        assert!(e.text().ends_with("\n}"));
    }

    #[test]
    fn terminal() {
        let mut t = Term::default();
        t.push("abc\u{8}\u{8}\u{1b}[KX\r\n>>> hi\u{1b}[2DYO");
        let s: Vec<String> = t.lines.iter().map(|l| l.iter().collect()).collect();
        assert_eq!(s, ["aX", ">>> YO"]);
    }
}
