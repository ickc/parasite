//! `para serve` (DESIGN, "Serving"): the site built into a folder of its
//! own in para's cache, served to this computer's browsers, and built again
//! when a file of it changes.

mod http;

use std::collections::BTreeSet;
use std::fs;
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::sync::mpsc::{self, Receiver, Sender};
use std::time::{Duration, Instant};

use notify::{Config, EventKindMask, RecommendedWatcher, RecursiveMode, Watcher as _};
use parasite::{Options, Site, Stats, Trust, Watched};

use http::Pages;

/// The port, and how many after it are tried when it is taken.
const PORT: u16 = 8000;
const PORTS: u16 = 100;
/// A build starts when nothing has changed for this long (an editor saves
/// in steps, a sync brings many files), or after so long of changes.
const PAUSE: Duration = Duration::from_millis(200);
const PATIENCE: Duration = Duration::from_secs(3);

/// Serve the site in `dir` until the process ends, or the site cannot be
/// opened at the start. `options` are those of a build; its output and its
/// cache are serve's own.
pub fn serve(dir: &Path, trust: Trust, options: Options, port: Option<u16>) -> Result<(), String> {
    let folder = parasite::cache_dir(dir).map_err(|e| e.to_string())?.join("serve");
    let listener = listen(port)?;
    run(listener, &folder, dir, trust, options)
}

/// This computer's port `port`, or the first free one from [`PORT`].
fn listen(port: Option<u16>) -> Result<TcpListener, String> {
    let bind = |p: u16| TcpListener::bind(("127.0.0.1", p)).map_err(|e| format!("port {p}: {e}"));
    match port {
        Some(p) => bind(p),
        None => (PORT..PORT + PORTS)
            .find_map(|p| bind(p).ok())
            .map_or_else(|| bind(PORT), Ok),
    }
}

/// Build the site in `dir` into `folder`, serve it on `listener`, and build
/// it again after each change.
fn run(
    listener: TcpListener,
    folder: &Path,
    dir: &Path,
    trust: Trust,
    options: Options,
) -> Result<(), String> {
    let _alone = alone(folder)?;
    let options = Options {
        output: Some(folder.join("output")),
        cache: Some(folder.join("cache")),
        ..options
    };
    let port = listener.local_addr().map_err(|e| e.to_string())?.port();
    let mut listener = Some(listener);
    let mut site = Site::open(dir, trust, options.clone()).map_err(|e| e.to_string())?;
    let pages = Pages::new(port, site.output(), trust);
    let mut watcher = Watcher::new()?;
    let mut warned = Vec::new();
    loop {
        // watched before it is built: what changes from here on is seen
        watcher.watch(&site.watched());
        let built = site.build();
        if watcher.watch(&site.watched()) {
            // (a folder made meanwhile, a file outside the site that a page
            // now includes: changed, maybe, before it was watched)
            let _ = watcher.changes.send(None);
        }
        if site.warnings() != warned {
            warned = site.warnings().to_vec();
            warned.iter().for_each(|w| eprintln!("para: warning: {w}"));
        }
        let (wrote, error) = match built {
            Ok(s) => {
                let wrote = s != Stats::default();
                if wrote || listener.is_some() {
                    eprintln!("{}", crate::built_line(trust, &s));
                }
                (wrote, None)
            }
            // (it wrote the pages it could: an author at work on one is not
            // to wait for the mending of another)
            Err(e) => {
                eprintln!("para: {e}");
                (true, Some(e.to_string()))
            }
        };
        pages.built(Some(site.base()), wrote, error);
        if let Some(l) = listener.take() {
            println!("http://127.0.0.1:{port}{}  (Ctrl-C ends it)", site.base());
            let pages = pages.clone();
            std::thread::spawn(move || pages.listen(l));
        }
        // opened anew for each build, as the config and the theme are read
        // then; one that cannot be leaves the last, to say what to watch
        site = loop {
            watcher.wait(&site.watched());
            match Site::open(dir, trust, options.clone()) {
                Ok(s) => break s,
                Err(e) => {
                    eprintln!("para: {e}");
                    pages.built(None, false, Some(e.to_string()));
                }
            }
        };
    }
}

/// The folder as this process's alone, as long as the file is held: two
/// builds at once in it would each take the other's files for changed.
fn alone(folder: &Path) -> Result<fs::File, String> {
    let fail = |e: std::io::Error| format!("{}: {e}", folder.display());
    fs::create_dir_all(folder).map_err(fail)?;
    let file = fs::File::create(folder.join("lock")).map_err(fail)?;
    match file.try_lock() {
        Err(fs::TryLockError::WouldBlock) => Err("another `para serve` serves this site already".into()),
        // (a file system without locks: served as it is)
        _ => Ok(file),
    }
}

/// The system's word that a file changed.
struct Watcher {
    system: RecommendedWatcher,
    /// The directories watched.
    dirs: BTreeSet<PathBuf>,
    /// A path that changed; none: some may have.
    changes: Sender<Option<PathBuf>>,
    changed: Receiver<Option<PathBuf>>,
    /// A directory could not be watched, and it was said.
    said: bool,
}

impl Watcher {
    fn new() -> Result<Watcher, String> {
        let (changes, changed) = mpsc::channel();
        let to = changes.clone();
        let heard = move |event: notify::Result<notify::Event>| {
            // (gone: the process ends)
            let _ = match event {
                Ok(e) if !e.need_rescan() => e.paths.into_iter().try_for_each(|p| to.send(Some(p))),
                _ => to.send(None),
            };
        };
        // not a file opened or read, as a build does
        let config = Config::default()
            .with_event_kinds(EventKindMask::CORE)
            .with_follow_symlinks(false);
        let system =
            RecommendedWatcher::new(heard, config).map_err(|e| format!("cannot watch files: {e}"))?;
        Ok(Watcher {
            system,
            dirs: BTreeSet::new(),
            changes,
            changed,
            said: false,
        })
    }

    /// Watch what `site` names; whether that was more than before.
    fn watch(&mut self, site: &Watched) -> bool {
        // Linux watches one directory at a time, so those a build does not
        // read (`.git`, `.pixi`: thousands) are left out, and one made again
        // under its old name is watched anew. macOS and Windows watch a
        // whole tree at once.
        let each = cfg!(target_os = "linux");
        let dirs: Vec<(PathBuf, RecursiveMode)> = match each {
            true => (site.directories().into_iter())
                .map(|d| (d, RecursiveMode::NonRecursive))
                .collect(),
            false => (site.trees().into_iter())
                .map(|(d, whole)| match whole {
                    true => (d, RecursiveMode::Recursive),
                    false => (d, RecursiveMode::NonRecursive),
                })
                .collect(),
        };
        let mut more = false;
        for (dir, mode) in dirs {
            let new = self.dirs.insert(dir.clone());
            if !new && !each {
                continue;
            }
            match self.system.watch(&dir, mode) {
                Ok(()) => more |= new,
                // (a directory just removed is no fault)
                Err(e) if !self.said && dir.is_dir() => {
                    self.said = true;
                    eprintln!("para: warning: changes in {} are not seen: {e}", dir.display());
                }
                Err(_) => {}
            }
        }
        more
    }

    /// Wait for a change that concerns the site, and then for a pause.
    fn wait(&self, site: &Watched) {
        let concerns = |c: &Option<PathBuf>| c.as_ref().is_none_or(|p| site.concerns(p));
        while !self.changed.recv().is_ok_and(|c| concerns(&c)) {}
        let end = Instant::now() + PATIENCE;
        let mut quiet = Instant::now() + PAUSE;
        loop {
            let left = quiet.min(end).saturating_duration_since(Instant::now());
            match self.changed.recv_timeout(left) {
                Ok(c) if concerns(&c) => quiet = Instant::now() + PAUSE,
                Ok(_) => {}
                Err(_) => return,
            }
        }
    }
}

#[cfg(test)]
mod tests;
