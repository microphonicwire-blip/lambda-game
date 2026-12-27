//! turns an arduino sketch into something the chip can run, with whatever arduino install is on this pc

use std::collections::HashSet;
use std::hash::{DefaultHasher, Hash, Hasher};
use std::path::{Path, PathBuf};
use std::process::Command;

#[derive(Clone, Debug)]
pub struct Tools {
    /// folder with avr-g++ in it, empty if its just on the path
    bin: PathBuf,
    /// arduinos own code
    core: PathBuf,
    libs: Vec<PathBuf>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Oops {
    /// counted from 1
    pub line: Option<usize>,
    pub text: String,
}

fn oops(text: impl Into<String>) -> Oops {
    Oops { line: None, text: text.into() }
}

fn tool(bin: &Path, name: &str) -> Command {
    let name = format!("{name}{}", std::env::consts::EXE_SUFFIX);
    #[allow(unused_mut)]
    let mut c = Command::new(if bin.as_os_str().is_empty() { name.into() } else { bin.join(name) });
    // no console windows popping up
    #[cfg(windows)]
    std::os::windows::process::CommandExt::creation_flags(&mut c, 0x0800_0000);
    c
}

/// newest folder in here
fn newest(dir: PathBuf) -> Option<PathBuf> {
    let version = |p: &PathBuf| -> Vec<u32> {
        let name = p.file_name().unwrap_or_default().to_string_lossy().into_owned();
        name.split(|c: char| !c.is_ascii_digit()).filter_map(|n| n.parse().ok()).collect()
    };
    std::fs::read_dir(dir).ok()?.flatten().map(|f| f.path()).filter(|p| p.is_dir()).max_by_key(version)
}

impl Tools {
    pub fn find() -> Option<Self> {
        let var = |k: &str| std::env::var_os(k).map(PathBuf::from);
        let home = var("HOME").or_else(|| var("USERPROFILE")).unwrap_or_default();
        // the new ide and arduino-cli keep things here
        let data = if cfg!(windows) {
            var("LOCALAPPDATA").unwrap_or_default().join("Arduino15")
        } else if cfg!(target_os = "macos") {
            home.join("Library/Arduino15")
        } else {
            home.join(".arduino15")
        };
        let ours = data.join("packages/arduino");
        // the old one is a single folder
        let old = ["C:/Program Files (x86)/Arduino", "C:/Program Files/Arduino", "/Applications/Arduino.app/Contents/Java", "/usr/share/arduino", "/usr/local/share/arduino"];
        let old = old.map(PathBuf::from);

        let cores = newest(ours.join("hardware/avr")).into_iter().chain(old.iter().map(|o| o.join("hardware/arduino/avr")));
        let core = cores.into_iter().find(|c| c.join("cores/arduino/Arduino.h").exists())?;
        let bins = newest(ours.join("tools/avr-gcc")).map(|b| b.join("bin")).into_iter().chain(old.iter().map(|o| o.join("hardware/tools/avr/bin"))).chain([PathBuf::new()]);
        let bin = bins.into_iter().find(|b| tool(b, "avr-g++").arg("--version").output().is_ok_and(|o| o.status.success()))?;

        let mut libs = vec![home.join("Arduino/libraries"), home.join("Documents/Arduino/libraries"), data.join("libraries"), core.join("libraries")];
        libs.extend(old.iter().map(|o| o.join("libraries")));
        libs.retain(|l| l.is_dir());
        Some(Self { bin, core, libs })
    }

    fn compile(&self, src: &Path, out: &Path, includes: &[PathBuf]) -> Result<(), String> {
        let c = src.extension().is_some_and(|e| e == "c");
        let mut cmd = tool(&self.bin, if c { "avr-gcc" } else { "avr-g++" });
        cmd.args(["-c", "-Os", "-w", "-mmcu=atmega328p", "-ffunction-sections", "-fdata-sections"]);
        cmd.args(["-DF_CPU=16000000L", "-DARDUINO=10819", "-DARDUINO_AVR_NANO", "-DARDUINO_ARCH_AVR"]);
        match src.extension().and_then(|e| e.to_str()) {
            Some("c") => cmd.arg("-std=gnu11"),
            Some("S") => cmd.args(["-x", "assembler-with-cpp"]),
            _ => cmd.args(["-std=gnu++11", "-fpermissive", "-fno-exceptions", "-fno-threadsafe-statics"]),
        };
        for i in includes {
            cmd.arg("-I").arg(i);
        }
        let done = cmd.arg(src).arg("-o").arg(out).output().map_err(|e| e.to_string())?;
        if done.status.success() { Ok(()) } else { Err(String::from_utf8_lossy(&done.stderr).into_owned()) }
    }

    /// compile a pile of files at once, skipping ones from last time
    fn compile_all(&self, files: &[PathBuf], dir: &Path, includes: &[PathBuf]) -> Result<Vec<PathBuf>, String> {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
        let jobs: Vec<(PathBuf, PathBuf)> = files
            .iter()
            .map(|f| {
                let mut h = DefaultHasher::new();
                f.hash(&mut h);
                f.metadata().and_then(|m| m.modified()).ok().hash(&mut h);
                (f.clone(), dir.join(format!("{:016x}.o", h.finish())))
            })
            .collect();
        let todo: Vec<_> = jobs.iter().filter(|j| !j.1.exists()).collect();
        let threads = std::thread::available_parallelism().map_or(2, |n| n.get()).clamp(1, 12);
        let fails: Vec<String> = std::thread::scope(|s| {
            let hands: Vec<_> = (0..threads)
                .map(|t| {
                    let mine: Vec<_> = todo.iter().skip(t).step_by(threads).copied().collect();
                    s.spawn(move || {
                        mine.iter()
                            .filter_map(|(src, out)| {
                                // half written files dont count as done
                                let tmp = out.with_extension(format!("{}.tmp", std::process::id()));
                                self.compile(src, &tmp, includes).and_then(|_| std::fs::rename(&tmp, out).map_err(|e| e.to_string())).err()
                            })
                            .collect::<Vec<_>>()
                    })
                })
                .collect();
            hands.into_iter().flat_map(|h| h.join().unwrap_or_default()).collect()
        });
        match fails.into_iter().next() {
            Some(e) => Err(e),
            None => Ok(jobs.into_iter().map(|j| j.1).collect()),
        }
    }

    /// folder of the library that has this header
    fn library(&self, header: &str) -> Option<PathBuf> {
        for root in &self.libs {
            for lib in std::fs::read_dir(root).ok()?.flatten().map(|f| f.path()) {
                if lib.join(header).exists() || lib.join("src").join(header).exists() {
                    return Some(lib);
                }
            }
        }
        None
    }

    /// the hex file, `dir` is for temporary stuff and gets reused
    pub fn build(&self, code: &str, dir: &Path) -> Result<String, Vec<Oops>> {
        let one = |e: String| vec![oops(e)];
        std::fs::create_dir_all(dir).map_err(|e| one(e.to_string()))?;
        let mut h = DefaultHasher::new();
        (&self.core, &self.bin).hash(&mut h);
        let cache = dir.join(format!("{:x}", h.finish()));

        let core = self.core.join("cores/arduino");
        let mut includes = vec![core.clone(), self.core.join("variants/eightanaloginputs"), self.core.join("variants/standard")];
        let mut sources = vec![];
        let mut seen = HashSet::new();
        let mut todo = headers(code);
        while let Some(h) = todo.pop() {
            if !seen.insert(h.clone()) || core.join(&h).exists() {
                continue;
            }
            let Some(lib) = self.library(&h) else { continue };
            let src = lib.join("src");
            let (root, deep) = if src.is_dir() { (src, true) } else { (lib, false) };
            if includes.contains(&root) {
                continue;
            }
            let files = files_in(&root, deep);
            for f in &files {
                todo.extend(headers(&std::fs::read_to_string(f).unwrap_or_default()));
            }
            if root.join("utility").is_dir() {
                includes.push(root.join("utility"));
            }
            includes.push(root);
            sources.extend(files.into_iter().filter(|f| !f.extension().is_some_and(|e| e == "h" || e == "hpp")));
        }

        let sketch = dir.join("sketch.cpp");
        let object = dir.join("sketch.o");
        std::fs::write(&sketch, prepare(code)).map_err(|e| one(e.to_string()))?;
        // look at the sketch first, its the one with mistakes in it
        self.compile(&sketch, &object, &includes).map_err(|e| complaints(&e))?;

        let core_files: Vec<PathBuf> = files_in(&core, true).into_iter().filter(|f| !f.extension().is_some_and(|e| e == "h")).collect();
        let mut objects = vec![object];
        objects.extend(self.compile_all(&sources, &cache, &includes).map_err(|e| complaints(&e))?);
        let core_objects = self.compile_all(&core_files, &cache, &includes[..2]).map_err(|e| complaints(&e))?;
        // as a library, so only what the sketch uses ends up in it
        let lib = cache.join("core.a");
        if !lib.exists() {
            let done = tool(&self.bin, "avr-ar").arg("rcs").arg(&lib).args(&core_objects).output().map_err(|e| one(e.to_string()))?;
            if !done.status.success() {
                return Err(one(String::from_utf8_lossy(&done.stderr).into_owned()));
            }
        }
        objects.push(lib);

        let elf = dir.join("sketch.elf");
        let done = tool(&self.bin, "avr-gcc")
            .args(["-Os", "-w", "-mmcu=atmega328p", "-Wl,--gc-sections", "-o"])
            .arg(&elf)
            .args(&objects)
            .arg("-lm")
            .output()
            .map_err(|e| one(e.to_string()))?;
        if !done.status.success() {
            return Err(complaints(&String::from_utf8_lossy(&done.stderr)));
        }
        let hex = dir.join("sketch.hex");
        let done = tool(&self.bin, "avr-objcopy").args(["-O", "ihex", "-R", ".eeprom"]).arg(&elf).arg(&hex).output().map_err(|e| one(e.to_string()))?;
        if !done.status.success() {
            return Err(one(String::from_utf8_lossy(&done.stderr).into_owned()));
        }
        std::fs::read_to_string(hex).map_err(|e| one(e.to_string()))
    }
}

fn files_in(dir: &Path, deep: bool) -> Vec<PathBuf> {
    let mut out = vec![];
    for p in std::fs::read_dir(dir).into_iter().flatten().flatten().map(|f| f.path()) {
        if p.is_dir() {
            if deep || p.file_name().is_some_and(|n| n == "utility") {
                out.extend(files_in(&p, true));
            }
        } else if p.extension().and_then(|e| e.to_str()).is_some_and(|e| ["c", "cpp", "S", "h", "hpp"].contains(&e)) {
            out.push(p);
        }
    }
    out.sort();
    out
}

fn headers(code: &str) -> Vec<String> {
    code.lines()
        .filter_map(|l| l.trim().strip_prefix('#')?.trim().strip_prefix("include"))
        .filter_map(|l| l.split(['<', '>', '"']).nth(1).map(|h| h.trim().to_string()))
        .collect()
}

/// same length, but comments, strings and preprocessor lines are blank
fn bare(code: &str) -> Vec<char> {
    let c: Vec<char> = code.chars().collect();
    let mut out = c.clone();
    let mut i = 0;
    let blank = |out: &mut Vec<char>, from: usize, to: usize| {
        for ch in &mut out[from..to] {
            if *ch != '\n' {
                *ch = ' ';
            }
        }
    };
    let mut fresh = true;
    while i < c.len() {
        let from = i;
        let two = |a: char, b: char| c[from] == a && c.get(from + 1) == Some(&b);
        if two('/', '/') || fresh && c[i] == '#' {
            while i < c.len() && c[i] != '\n' {
                // the line goes on after a backslash
                i += if c[i] == '\\' && from != i && c[from] == '#' { 2 } else { 1 };
            }
            i = i.min(c.len());
            blank(&mut out, from, i);
        } else if two('/', '*') {
            i += 2;
            while i < c.len() && !(c[i] == '/' && c[i - 1] == '*' && i > from + 2) {
                i += 1;
            }
            i = (i + 1).min(c.len());
            blank(&mut out, from, i);
        } else if c[i] == '"' || c[i] == '\'' {
            i += 1;
            while i < c.len() && c[i] != c[from] && c[i] != '\n' {
                i += if c[i] == '\\' { 2 } else { 1 };
            }
            i = (i + 1).min(c.len());
            blank(&mut out, from, i);
        } else {
            fresh = c[i] == '\n' || fresh && c[i].is_whitespace();
            i += 1;
        }
    }
    out
}

/// functions can be used before they are written in a sketch, c++ needs to be told about them
fn prototypes(code: &str) -> (Vec<String>, usize) {
    let c = bare(code);
    let (mut out, mut first) = (vec![], None);
    let (mut depth, mut start) = (0, 0);
    for (i, ch) in c.iter().enumerate() {
        match ch {
            '{' => {
                if depth == 0 {
                    let head: String = c[start..i].iter().collect();
                    let text = head.split_whitespace().collect::<Vec<_>>().join(" ");
                    let word = text.split([' ', '(']).next().unwrap_or("");
                    let odd = ["struct", "class", "enum", "union", "namespace", "template", "extern", "typedef", "using"].contains(&word);
                    if let Some(p) = text.find('(')
                        && text.ends_with(')')
                        && !odd
                        && !text[..p].contains(['=', ':'])
                        && text[..p].trim().contains([' ', '*'])
                    {
                        let at = start + head.chars().take_while(|c| c.is_whitespace()).count();
                        first.get_or_insert(at);
                        // defaults may only be there once
                        let args: Vec<&str> = text[p + 1..text.len() - 1].split(',').map(|a| a.split('=').next().unwrap_or("").trim()).collect();
                        if !text.contains('=') {
                            out.push(format!("{}({});", &text[..p], args.join(", ")));
                        }
                    }
                }
                depth += 1;
            }
            '}' => {
                depth -= 1;
                if depth == 0 {
                    start = i + 1;
                }
            }
            ';' if depth == 0 => start = i + 1,
            _ => {}
        }
    }
    (out, first.unwrap_or(c.len()))
}

fn prepare(code: &str) -> String {
    let (protos, at) = prototypes(code);
    let before: String = code.chars().take(at).collect();
    let after: String = code.chars().skip(at).collect();
    let line = before.matches('\n').count() + 1;
    format!("#include <Arduino.h>\n#line 1 \"sketch.ino\"\n{before}\n{}\n#line {line} \"sketch.ino\"\n{after}\n", protos.join("\n"))
}

/// what gcc said, without the noise
fn complaints(text: &str) -> Vec<Oops> {
    let mut out: Vec<Oops> = vec![];
    for l in text.lines() {
        if let Some(at) = l.find("error: ") {
            let line = l.strip_prefix("sketch.ino:").and_then(|r| r.split(':').next()).and_then(|n| n.parse().ok());
            let text = l[at + 7..].replace(['‘', '’'], "'");
            // files outside the sketch need their name
            let place = if line.is_none() { l[..at].rsplit(['/', '\\']).next().unwrap_or("").trim() } else { "" };
            out.push(Oops { line, text: format!("{place}{}{text}", if place.is_empty() { "" } else { " " }) });
        } else if let Some(at) = l.find("undefined reference to ") {
            out.push(oops(format!("{} doesnt exist anywhere", &l[at + 23..].replace(['`', '\''], ""))));
        } else if l.contains("will not fit in region") || l.contains("overflowed by") {
            out.push(oops("the sketch is too big for the chip"));
        }
    }
    out.dedup();
    out.truncate(8);
    if out.is_empty() {
        out.push(oops(text.lines().last().unwrap_or("the compiler gave up").trim()));
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn finds_functions() {
        let code = "#include <Wire.h>\n// void no() {\nint a = 3;\nstruct P { int x; };\nconst char *s = \"{\";\nvoid setup() {\n  if (a) { go(1); }\n}\nvoid loop() { }\n\nint go(int x, char *y)\n{\n return '}';\n}\nfloat half(float x = 2) { return x; }\n";
        let (p, at) = prototypes(code);
        assert_eq!(p, ["void setup();", "void loop();", "int go(int x, char *y);"]);
        assert!(code[at..].starts_with("void setup"));
        assert_eq!(headers(code), ["Wire.h"]);
        assert!(prepare(code).contains("#line 6 \"sketch.ino\"\nvoid setup"));
    }

    #[test]
    fn reads_errors() {
        let e = complaints("sketch.ino: In function 'void loop()':\nsketch.ino:12:3: error: 'blah' was not declared in this scope\n   blah();\n");
        assert_eq!(e, [Oops { line: Some(12), text: "'blah' was not declared in this scope".into() }]);
    }
}
