//! `para`, the command: a thin wrapper of the `parasite` library. The trust
//! record is the command's: the library takes `Trust` as an argument.

use std::fs;
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use parasite::{Checked, Options, Site, Stats, Trust};

mod serve;

/// musl's allocator serialises threads, and a build runs one page a thread;
/// Windows' does too as libpandoc.wasm is compiled. The command's alone: a
/// program using the library chooses its own.
#[cfg(any(target_env = "musl", windows))]
#[global_allocator]
static ALLOCATOR: mimalloc::MiMalloc = mimalloc::MiMalloc;

const USAGE: &str = "\
usage: para build [DIR] [--sandbox] [-o OUTPUT] [--config FILE] [-j N]
       para serve [DIR] [--port N] [--sandbox] [--config FILE] [-j N]
       para check [DIR] [--all] [--links] [--sandbox] [-o OUTPUT] [--config FILE]
       para preview PAGE [DIR] [--sandbox] [-o FILE] [--config FILE]
       para trust [DIR]
       para untrust [DIR]
       para --version

DIR is the site directory (default: the working directory). A site is built
untrusted unless `para trust` recorded it; --sandbox builds it untrusted
whatever the record says. -o writes the pages there instead of the config's
output; --config reads that file instead of the site's parasite.toml; -j (--jobs)
runs N threads instead of the config's [build] jobs (default: the processors
this process may use, its CPU affinity and cgroup quota counted). serve builds
the site into a folder of its own, not the output, shows it to this computer's
browsers at the address it prints (port 8000 or the next free one; --port: N
or none), and builds it again when a file changes, until Ctrl-C. check reads
the HTML files the last build wrote (build first); --all, every HTML file
in the output but the site's static files; --links, also whether each link
into the site leads to a file of it, and to an id there. preview writes the HTML page of
the source PAGE, as a build would make it, to standard output (-o: to FILE),
building nothing.";

fn main() -> ExitCode {
    give_module();
    match run(std::env::args().skip(1).collect()) {
        Ok(code) => code,
        Err(e) => {
            eprintln!("para: {e}");
            ExitCode::FAILURE
        }
    }
}

/// The libpandoc.wasm installed with this `para` (the sandbox an untrusted
/// site builds in): [`module_beside`] it, wherever that is. It stands for the
/// one whose path was built in; `LIBPANDOC_WASM` still names another.
fn give_module() {
    // (resolved: `para` started through a link to it)
    let Ok(exe) = std::env::current_exe().and_then(|e| e.canonicalize()) else {
        return;
    };
    if let Some(module) = module_beside(&exe, cfg!(windows)) {
        libpandoc::binding::sandboxed::give_wasm(module);
    }
}

/// libpandoc.wasm of the installation holding the program `exe`:
/// `share/libpandoc/` beside the `bin` it is in (a release as unpacked, a
/// conda or pixi environment's prefix). On `windows` also, for a program in a
/// conda environment's `Library\bin`, the environment's own `share`, where a
/// package for every platform installs. A program in any other folder has no
/// installation to look in: never the working directory, `PATH` or
/// `CONDA_PREFIX`, the module being the sandbox.
fn module_beside(exe: &Path, windows: bool) -> Option<PathBuf> {
    let named = |dir: &Path, name: &str| dir.file_name().is_some_and(|n| n.eq_ignore_ascii_case(name));
    let bin = exe.parent().filter(|d| named(d, "bin"))?;
    let root = bin.parent()?;
    let environment = root.parent().filter(|_| windows && named(root, "Library"));
    [Some(root), environment]
        .into_iter()
        .flatten()
        .map(|r| r.join("share").join("libpandoc").join("libpandoc.wasm"))
        .find(|m| m.is_file())
}

fn run(args: Vec<String>) -> Result<ExitCode, String> {
    let mut args = args.into_iter();
    let command = args.next().unwrap_or_default();
    let (mut dir, mut sandbox, mut output, mut config) = (None, false, None, None);
    let (mut all, mut links, mut page, mut jobs, mut port) = (false, false, None, None, None);
    while let Some(a) = args.next() {
        match a.as_str() {
            "--sandbox" => sandbox = true,
            "--all" if command == "check" => all = true,
            "--links" if command == "check" => links = true,
            "--port" if command == "serve" => {
                let n = args.next().ok_or("--port: no number given")?;
                port = Some(n.parse().map_err(|_| format!("--port: {n}: not a port"))?);
            }
            "-o" | "--output" if command == "serve" => {
                return Err(
                    "serve has no -o: it writes to a folder of its own, never to the site's output".into(),
                );
            }
            "-o" | "--output" => output = Some(PathBuf::from(args.next().ok_or("-o: no directory given")?)),
            "--config" => config = Some(PathBuf::from(args.next().ok_or("--config: no file given")?)),
            "-j" | "--jobs" => {
                let n = args.next().ok_or("--jobs: no number given")?;
                jobs = Some(
                    n.parse::<usize>()
                        .map_err(|_| format!("--jobs: {n}: not a number"))?,
                );
            }
            "-h" | "--help" => {
                println!("{USAGE}");
                return Ok(ExitCode::SUCCESS);
            }
            _ if command == "preview" && page.is_none() && !a.starts_with('-') => {
                page = Some(PathBuf::from(a))
            }
            _ if a.starts_with('-') || dir.is_some() => return Err(format!("{a}: unexpected\n{USAGE}")),
            _ => dir = Some(PathBuf::from(a)),
        }
    }
    let dir = dir.unwrap_or_else(|| ".".into());
    let trust = || {
        Ok::<_, String>(match !sandbox && trusted(&record_path()?, &dir)? {
            true => Trust::Trusted,
            false => Trust::Untrusted,
        })
    };
    let options = Options {
        // (a preview's -o is its page's file)
        output: output.clone().filter(|_| command != "preview"),
        cache: None,
        config,
        jobs,
        ..Options::default()
    };
    let open = || {
        let (trust, options) = (trust()?, options.clone());
        let site = Site::open(&dir, trust, options).map_err(|e| e.to_string())?;
        Ok::<_, String>((site, trust))
    };
    match command.as_str() {
        "build" => {
            let (mut site, trust) = open()?;
            let built = site.build();
            for w in site.warnings() {
                eprintln!("para: warning: {w}");
            }
            let s = built.map_err(|e| e.to_string())?;
            eprintln!("{}", built_line(trust, &s));
        }
        "serve" => serve::serve(&dir, trust()?, options.clone(), port)?,
        "check" => {
            let site = open()?.0;
            let faults = match all {
                true => site.check_all(),
                false => site.check(),
            };
            let checked = faults.map_err(|e| e.to_string())?;
            for (page, fault) in &checked.faults {
                eprintln!("{page}: {fault}");
            }
            eprintln!("{}", checked_line(&checked));
            let mut sound = checked.faults.is_empty();
            if links {
                let checked = site.check_links(all).map_err(|e| e.to_string())?;
                for (page, fault) in &checked.faults {
                    eprintln!("{page}: {fault}");
                }
                let n = checked.faults.len();
                eprintln!("checked {} links: {n} lead nowhere", checked.links);
                sound &= n == 0;
            }
            if !sound {
                return Ok(ExitCode::FAILURE);
            }
        }
        "preview" => {
            let page = page.ok_or(format!("preview: no page given\n{USAGE}"))?;
            let text = fs::read_to_string(&page).map_err(|e| format!("{}: {e}", page.display()))?;
            let html = open()?
                .0
                .preview(&real(&page)?, &text)
                .map_err(|e| e.to_string())?;
            match &output {
                Some(f) => fs::write(f, html).map_err(|e| format!("{}: {e}", f.display()))?,
                None => {
                    std::io::Write::write_all(&mut std::io::stdout(), &html).map_err(|e| e.to_string())?
                }
            }
        }
        "trust" | "untrust" => record(&record_path()?, &dir, command == "trust")?,
        "-h" | "--help" => println!("{USAGE}"),
        "-V" | "--version" => println!("{}", version()),
        _ => return Err(format!("{command:?}: not a command\n{USAGE}")),
    }
    Ok(ExitCode::SUCCESS)
}

/// What a build did, in a line.
fn built_line(trust: Trust, s: &Stats) -> String {
    let mode = format!("{trust:?}").to_lowercase();
    format!(
        "{mode}: read {}, rendered {}, wrote {}; search wrote {}; images made {}, copied {}",
        s.read, s.render, s.write, s.search, s.resized, s.derivatives
    )
}

/// What `para check` says last, as `build` says its counts.
fn checked_line(c: &Checked) -> String {
    match c.faults.len() {
        0 => format!("checked {}: every one parses as XML", files(c.files)),
        n => format!("checked {}: {n} with a fault above", files(c.files)),
    }
}

fn files(n: usize) -> String {
    match n {
        1 => "1 HTML file".into(),
        n => format!("{n} HTML files"),
    }
}

/// `para 0.5.0`, and the commit it was built from when the build was told
/// it (`PARA_COMMIT`, which the release workflow sets).
fn version() -> String {
    let v = env!("CARGO_PKG_VERSION");
    match option_env!("PARA_COMMIT").filter(|c| !c.is_empty()) {
        Some(commit) => format!("para {v} ({commit})"),
        None => format!("para {v}"),
    }
}

/// The builder's record of trusted directories, outside any site: one
/// resolved path a line.
fn record_path() -> Result<PathBuf, String> {
    // none found: an error, not a relative path (a site could hold one)
    let dir = dirs::config_dir().ok_or("no config directory on this system for the trust record")?;
    Ok(dir.join("para").join("trusted"))
}

/// Record `dir` as trusted, or not.
fn record(path: &Path, dir: &Path, trust: bool) -> Result<(), String> {
    let dir = real(dir)?;
    let mut dirs = read_record(path)?;
    dirs.retain(|d| *d != dir);
    if trust {
        dirs.push(dir);
    }
    let text: String = dirs.iter().map(|d| format!("{}\n", d.display())).collect();
    let fail = |e: std::io::Error| format!("{}: {e}", path.display());
    fs::create_dir_all(path.parent().unwrap_or(Path::new("."))).map_err(fail)?;
    fs::write(path, text).map_err(fail)
}

fn read_record(path: &Path) -> Result<Vec<PathBuf>, String> {
    match fs::read_to_string(path) {
        Ok(text) => Ok(text.lines().map(PathBuf::from).collect()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Vec::new()),
        Err(e) => Err(format!("{}: {e}", path.display())),
    }
}

fn trusted(path: &Path, dir: &Path) -> Result<bool, String> {
    Ok(read_record(path)?.contains(&real(dir)?))
}

fn real(dir: &Path) -> Result<PathBuf, String> {
    dir.canonicalize().map_err(|e| format!("{}: {e}", dir.display()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_module_beside_the_program() {
        let tmp = tempfile::tempdir().unwrap();
        let exe = tmp.path().join("bin").join("para");
        assert_eq!(module_beside(&exe, false), None);
        let put = |prefix: &Path| {
            let share = prefix.join("share").join("libpandoc");
            fs::create_dir_all(&share).unwrap();
            fs::write(share.join("libpandoc.wasm"), "").unwrap();
            share.join("libpandoc.wasm")
        };
        let module = put(tmp.path());
        assert_eq!(module_beside(&exe, false), Some(module.clone()));
        // a program that is not in a `bin` has no installation
        assert_eq!(module_beside(&tmp.path().join("tools").join("para"), false), None);
        // a conda environment's `Library\bin` on Windows: its prefix's share
        let library = tmp.path().join("Library").join("bin").join("para.exe");
        assert_eq!(module_beside(&library, true), Some(module));
        assert_eq!(module_beside(&library, false), None);
        // and the one beside `bin` comes first
        let beside = put(&tmp.path().join("Library"));
        assert_eq!(module_beside(&library, true), Some(beside));
    }

    #[test]
    fn check_says_what_it_read() {
        let mut ok = Checked::default();
        ok.files = 12;
        assert_eq!(
            checked_line(&ok),
            "checked 12 HTML files: every one parses as XML"
        );
        let mut bad = Checked::default();
        (bad.files, bad.faults) = (1, vec![("a.html".into(), "line 1: x".into())]);
        assert_eq!(checked_line(&bad), "checked 1 HTML file: 1 with a fault above");
    }

    #[test]
    fn trust_and_untrust() {
        let tmp = tempfile::tempdir().unwrap();
        let (path, site) = (tmp.path().join("para/trusted"), tmp.path().join("site"));
        fs::create_dir(&site).unwrap();
        assert!(!trusted(&path, &site).unwrap());
        record(&path, &site, true).unwrap();
        record(&path, &site.join("."), true).unwrap();
        assert!(trusted(&path, &site).unwrap());
        assert_eq!(read_record(&path).unwrap().len(), 1);
        record(&path, &site, false).unwrap();
        assert!(!trusted(&path, &site).unwrap());
    }
}
