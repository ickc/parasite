//! pandoc in a page (DESIGN, "Engine", "libpandoc.wasm in a web view"):
//! libpandoc.wasm run by a web view's own engine (WebKit's in a WKWebView),
//! each call sent through a [`Bridge`] that the host fills. For a build
//! that must not carry pandoc (an App Store application): para stays in
//! this process, only pandoc is elsewhere.
//!
//! [`WebView`] is the engine: a read or a write is one call, with the
//! same options and the same filters in the same order as [`crate::Libpandoc`]
//! (a Lua filter, citeproc and the include step run by pandoc in the page;
//! a wasm filter by the page's engine; para's own steps, Rust functions, in
//! this process, asked for by the page while the call waits). [`Broker`]
//! is a bridge ready to use: a queue the host's page takes calls from and
//! answers into, by four requests (`next`, `answer`, `host`, `file`), over
//! whatever the host has (a loopback server's routes, a custom scheme).
//!
//! **Where the wait is.** [`Engine`] is synchronous: [`Bridge::call`]
//! blocks the calling thread (para's: the caller runs it off any thread
//! that must not block, such as a UI's main thread or an async runtime's)
//! until the page answers, and runs para's own steps on that same thread
//! when the page asks for them. **A page that never answers**: a call taken
//! by the page and not answered within the limit ([`Broker::new`]'s
//! `limit`) fails, in words, and the page is told to stop it (its next
//! `next` is a cancel: it ends the worker running it and starts another); a
//! call that waits while no page takes or answers any for `start` (the page
//! not loaded, or gone) fails too.
//!
//! **The order.** The page is given a call at a time, the next once it
//! answered, so that a call's limit counts its own run only. The calls made
//! in [`Broker::first`] (a preview's) go before the others (a build's).
//!
//! **What pandoc reads.** The page has no files of its own: pandoc's reads
//! (a template and its partials, a Lua filter, a bibliography, an included
//! file) come to [`Broker::file`], answered from this process, read-only:
//! in an untrusted site only inside the engine's directories (the site and
//! the theme, links resolved), as libpandoc's directory sandbox mounts
//! them; in a trusted one any file this process may read.

use std::collections::{HashMap, VecDeque};
use std::path::PathBuf;
use std::sync::{Arc, Condvar, Mutex, MutexGuard, mpsc};
use std::thread::{self, ThreadId};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use crate::engine::{
    Document, Engine, Filter, MakeEngine, Reader, Trust, Writer, read_document, read_filters, read_options,
    write_call, write_options,
};
use crate::{Error, Result, paths};

/// What the page is asked for.
pub enum Request {
    /// A conversion (libpandoc's options; `input` its input).
    Convert {
        /// pandoc's options as libpandoc takes them, their `"filters"`
        /// entries pandoc's own (`{"type": "lua", "path": …}`,
        /// `{"type": "citeproc"}`, `{"type": "panclude", "roots": […]}`),
        /// `{"type": "wasm", "blob": NAME}` (a wasm filter, its module by
        /// the name [`Bridge::blob`] gave) or `{"type": "host", "index":
        /// I}` (a step of this process, asked for while the call waits).
        options: Value,
        input: Vec<u8>,
        /// What pandoc may read: these directories (untrusted), or any file
        /// this process may read (`None`, trusted).
        roots: Option<Vec<PathBuf>>,
    },
    /// One of libpandoc's queries (`{"query": "version"}`): its JSON.
    Query(Value),
}

/// A step of this process that a call's filters name (`{"type": "host",
/// "index": I}`): the document as pandoc's JSON in, the new one out.
pub type Host<'a> = dyn FnMut(usize, &[u8]) -> std::result::Result<Vec<u8>, String> + 'a;

/// The way to the page, which the host fills.
pub trait Bridge: Send + Sync {
    /// Sends `request` to the page and waits for its answer (the output's
    /// bytes, a query's JSON), running `host` for each step the page asks
    /// for meanwhile, on this thread. Bounded in time: a page that does not
    /// answer is an error, in words.
    fn call(&self, request: Request, host: &mut Host<'_>) -> Result<Vec<u8>>;
    /// Makes `bytes` (a wasm filter's module) the page's to ask for, by the
    /// name returned.
    fn blob(&self, bytes: Vec<u8>) -> String;
}

/// A step of para's own on the document (the include step's, a built-in
/// filter, the theme's).
type Step<'a> = Box<dyn FnMut(&mut Document) -> Result<()> + 'a>;

/// A call's filters as the page is given them, and the steps of this
/// process they name: one after another is one entry, `host`, so that the
/// document goes between the two once for them all.
#[derive(Default)]
struct Entries<'a> {
    entries: Vec<Value>,
    steps: Vec<Vec<Step<'a>>>,
}

impl<'a> Entries<'a> {
    fn step(&mut self, f: impl FnMut(&mut Document) -> Result<()> + 'a) {
        if self.entries.last().is_none_or(|e| e["type"] != "host") {
            self.entries
                .push(json!({"type": "host", "index": self.steps.len()}));
            self.steps.push(vec![]);
        }
        self.steps.last_mut().expect("one").push(Box::new(f));
    }
}

/// pandoc in the page that `bridge` reaches.
pub struct WebView {
    bridge: Arc<dyn Bridge>,
    /// The site (where para's steps run), then the theme: what an untrusted
    /// site's pandoc may read.
    dirs: Vec<PathBuf>,
    /// The wasm filters, by path: their modules' names at the bridge.
    wasm: HashMap<PathBuf, String>,
    /// pandoc's version in the page, asked once.
    version: String,
}

impl WebView {
    /// pandoc in the page, seeing `dirs` (the site first) when untrusted,
    /// with the wasm filters among `filters` handed to it. Asks the page
    /// for pandoc's version: a page that does not answer fails it.
    fn new(bridge: Arc<dyn Bridge>, dirs: Vec<PathBuf>, filters: &[&Filter]) -> Result<WebView> {
        let mut wasm = HashMap::new();
        for f in filters {
            if let Filter::Wasm(p) = f
                && !wasm.contains_key(p)
            {
                let bytes = std::fs::read(p).map_err(|e| Error(format!("{}: {e}", p.display())))?;
                wasm.insert(p.clone(), bridge.blob(bytes));
            }
        }
        let answer = bridge.call(Request::Query(json!({"query": "version"})), &mut no_host)?;
        let version = serde_json::from_slice::<Value>(&answer)
            .ok()
            .and_then(|v| v.as_str().map(String::from))
            .ok_or_else(|| Error("the page running pandoc did not say its version".into()))?;
        Ok(WebView {
            bridge,
            dirs,
            wasm,
            version,
        })
    }

    /// What makes a site's engine in the page that `bridge` reaches
    /// (`Options::engine`).
    pub fn maker(bridge: Arc<dyn Bridge>) -> MakeEngine {
        MakeEngine(Arc::new(move |dirs, filters| {
            Ok(Box::new(WebView::new(bridge.clone(), dirs, filters)?) as Box<dyn Engine>)
        }))
    }

    /// One call: `first` the include step's, `filters` the site's, after
    /// it; `post` after those, citeproc last (as [`crate::Libpandoc`]).
    fn pandoc<'a>(
        &self,
        mut options: Value,
        input: Vec<u8>,
        mut first: Entries<'a>,
        filters: impl Iterator<Item = &'a Filter>,
        post: Option<fn(&mut Document)>,
        trust: Trust,
    ) -> Result<Vec<u8>> {
        let told = options.clone();
        for f in filters {
            let entry = match f {
                Filter::Builtin(b) => {
                    let (b, told) = (*b, told.clone());
                    first.step(move |doc| b.run(doc, &told));
                    continue;
                }
                Filter::Wasm(p) => json!({"type": "wasm", "blob": self.wasm[p]}),
                Filter::Lua(p) => json!({"type": "lua", "path": paths::guest(p)}),
                Filter::External(p, _) => {
                    return Err(Error(format!(
                        "{}: an external filter cannot run with pandoc in a web view",
                        p.display()
                    )));
                }
            };
            first.entries.push(entry);
        }
        if let Some(f) = post {
            first.step(move |doc| {
                f(doc);
                Ok(())
            });
        }
        let Entries {
            mut entries,
            mut steps,
        } = first;
        if options.get("bibliography").is_some() {
            entries.push(json!({"type": "citeproc"}));
        }
        if !entries.is_empty() {
            options["filters"] = Value::Array(entries);
        }
        let roots = (trust == Trust::Untrusted).then(|| self.dirs.clone());
        let mut host = |i: usize, json: &[u8]| -> std::result::Result<Vec<u8>, String> {
            let steps = steps.get_mut(i).ok_or("no such step")?;
            let mut doc: Document = panir::from_slice(json).map_err(|e| e.to_string())?;
            for step in steps {
                step(&mut doc).map_err(|e| e.to_string())?;
            }
            Ok(panir::to_string(&doc).into_bytes())
        };
        self.bridge.call(
            Request::Convert {
                options,
                input,
                roots,
            },
            &mut host,
        )
    }
}

fn no_host(_: usize, _: &[u8]) -> std::result::Result<Vec<u8>, String> {
    Err("no step of this process was named".into())
}

impl Engine for WebView {
    fn read(&self, source: &[u8], from: &Reader, trust: Trust) -> Result<Document> {
        let from = &*from.in_wasm();
        let options = read_options(from);
        let mut first = Entries::default();
        if let Some((roots, dir)) = &from.include {
            first.step(move |doc| {
                crate::quarto::includes(doc, dir, &roots[0]);
                Ok(())
            });
            first.entries.push(json!({"type": "panclude", "roots": roots}));
            first.step(move |doc| {
                crate::quarto::unwrap(doc, dir, &roots[0]);
                Ok(())
            });
        }
        let (filters, after) = read_filters(from);
        let json = self.pandoc(
            options.clone(),
            source.to_vec(),
            first,
            filters.iter(),
            None,
            trust,
        )?;
        read_document(&json, after, &options)
    }

    fn write(&self, doc: &Document, to: &Writer, trust: Trust) -> Result<Vec<u8>> {
        let to = &*to.in_wasm();
        let options = write_options(to);
        let call = write_call(doc, to, &options)?;
        let filters = call.filters.into_iter().map(|f| f.0);
        let input = call.input.into_bytes();
        self.pandoc(options, input, Entries::default(), filters, call.post, trust)
    }

    fn version(&self) -> String {
        self.version.clone()
    }
}

/// A [`Bridge`] as a queue: the engine's calls wait in it; the host's page
/// takes them ([`Broker::next`]), reads files ([`Broker::file`]), asks for
/// para's steps ([`Broker::host`]) and answers ([`Broker::answer`]).
///
/// The page's messages, as bytes: a call is a head (JSON) and a body, the
/// head's length first (4 bytes, little-endian): `{"id": N, "options": …,
/// "roots": […] or null}` (the directories its pandoc sees: resolved, and
/// as named where that differs) and the input, `{"id": N, "query": …}`, or
/// `{"cancel": N}` (stop call N); an answer is the same shape, `{"ok":
/// true}` and the output, or `{"error": {"kind": …, "message": …}}`.
pub struct Broker {
    state: Mutex<State>,
    /// `next` waits on it for a call.
    wake: Condvar,
    /// How long a call taken by the page may take.
    limit: Duration,
    /// How long a call may wait with no sign of a page: none taken, none
    /// answered.
    start: Duration,
}

#[derive(Default)]
struct State {
    ids: u64,
    /// Calls no page took yet: those of [`Broker::first`], and the others.
    ahead: VecDeque<u64>,
    queue: VecDeque<u64>,
    /// Calls given up whose page is to stop.
    cancels: VecDeque<u64>,
    /// The call the page runs.
    running: Option<u64>,
    /// When a page last took a call or answered one.
    seen: Option<Instant>,
    /// The threads in [`Broker::first`]: `queue` waits while there is one.
    first: Vec<ThreadId>,
    /// The next call is `queue`'s all the same: one between two `first`s,
    /// so that they cannot hold it for ever.
    turn: bool,
    calls: HashMap<u64, Live>,
    blobs: HashMap<String, Arc<Vec<u8>>>,
}

impl State {
    /// The message of the call to run now, if the page is free for one.
    fn take(&mut self) -> Option<Vec<u8>> {
        while self.running.is_none() {
            let id = if std::mem::take(&mut self.turn) && !self.queue.is_empty() {
                self.queue.pop_front()
            } else if !self.ahead.is_empty() {
                self.ahead.pop_front()
            } else if self.first.is_empty() {
                self.queue.pop_front()
            } else {
                None
            }?;
            // (one given up is not in `calls`)
            if let Some(live) = self.calls.get_mut(&id)
                && let Some(message) = live.message.take()
            {
                let _ = live.to_caller.send(Event::Taken);
                self.running = Some(id);
                self.seen = Some(Instant::now());
                return Some(message);
            }
        }
        None
    }
}

struct Live {
    /// The message, until the page takes it.
    message: Option<Vec<u8>>,
    /// What pandoc may read (canonical), `None` for any file.
    roots: Option<Vec<PathBuf>>,
    to_caller: mpsc::Sender<Event>,
}

enum Event {
    Taken,
    Host(usize, Vec<u8>, mpsc::Sender<std::result::Result<Vec<u8>, String>>),
    Answer(Vec<u8>),
}

/// What [`Broker::file`] found.
#[derive(Debug, PartialEq, Eq)]
pub enum FileAnswer {
    /// A file's bytes (`open`).
    File(Vec<u8>),
    /// A file's or a directory's kind and size (`stat`; `open` of a
    /// directory).
    Stat { dir: bool, size: u64 },
    /// A directory's entries, each with whether it is a directory (`list`).
    List(Vec<(String, bool)>),
    /// Nothing there.
    Missing,
    /// Outside what the call may read, or no such call.
    Refused,
}

/// What [`Broker::file`] is asked.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum FileOp {
    /// A file's bytes, or a directory's kind.
    Open,
    Stat,
    List,
}

fn lock(m: &Mutex<State>) -> MutexGuard<'_, State> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

/// A head and a body, the head's length first.
pub fn frame(head: &Value, body: &[u8]) -> Vec<u8> {
    let head = head.to_string().into_bytes();
    let mut out = Vec::with_capacity(4 + head.len() + body.len());
    out.extend_from_slice(&(head.len() as u32).to_le_bytes());
    out.extend_from_slice(&head);
    out.extend_from_slice(body);
    out
}

/// A frame's head and body.
pub fn unframe(bytes: &[u8]) -> Option<(Value, &[u8])> {
    let n = u32::from_le_bytes(bytes.get(..4)?.try_into().ok()?) as usize;
    let head = serde_json::from_slice(bytes.get(4..4 + n)?).ok()?;
    Some((head, &bytes[4 + n..]))
}

impl Broker {
    /// A broker whose calls may take `limit` once the page took them, and
    /// wait `start` with no page taking or answering any.
    pub fn new(limit: Duration, start: Duration) -> Arc<Broker> {
        Arc::new(Broker {
            state: Mutex::new(State::default()),
            wake: Condvar::new(),
            limit,
            start,
        })
    }

    /// The page's next message (a call, once it answered the last, or a
    /// cancel), waiting `wait` at most for one: `None` then.
    pub fn next(&self, wait: Duration) -> Option<Vec<u8>> {
        let until = Instant::now() + wait;
        let mut s = lock(&self.state);
        loop {
            if let Some(id) = s.cancels.pop_front() {
                return Some(frame(&json!({"cancel": id}), b""));
            }
            if let Some(message) = s.take() {
                return Some(message);
            }
            let now = Instant::now();
            if now >= until {
                return None;
            }
            s = self
                .wake
                .wait_timeout(s, until - now)
                .unwrap_or_else(|e| e.into_inner())
                .0;
        }
    }

    /// The page's answer to call `id` (a frame); one to a call given up is
    /// dropped.
    pub fn answer(&self, id: u64, answer: Vec<u8>) {
        let mut s = lock(&self.state);
        if let Some(live) = s.calls.get(&id) {
            let _ = live.to_caller.send(Event::Answer(answer));
        }
        if s.running == Some(id) {
            s.running = None;
            s.seen = Some(Instant::now());
        }
        drop(s);
        self.wake.notify_all();
    }

    /// Runs `f`, the calls it makes on this thread going before all others,
    /// which wait until it ends: for what someone waits for
    /// ([`crate::Site::preview`], [`crate::Site::open`]), so that a build
    /// meanwhile delays it by the one call that runs. Between two of these a
    /// waiting call has its turn.
    pub fn first<T>(&self, f: impl FnOnce() -> T) -> T {
        struct End<'a>(&'a Broker, ThreadId);
        impl Drop for End<'_> {
            fn drop(&mut self) {
                let mut s = lock(&self.0.state);
                if let Some(i) = s.first.iter().position(|t| *t == self.1) {
                    s.first.swap_remove(i);
                }
                s.turn = s.first.is_empty() && !s.queue.is_empty();
                drop(s);
                self.0.wake.notify_all();
            }
        }
        let me = thread::current().id();
        lock(&self.state).first.push(me);
        let _end = End(self, me);
        f()
    }

    /// Para's step `index` of call `id` on `doc` (pandoc's JSON), run by
    /// the waiting caller: blocks until it is done.
    pub fn host(&self, id: u64, index: usize, doc: Vec<u8>) -> std::result::Result<Vec<u8>, String> {
        let to_caller = lock(&self.state)
            .calls
            .get(&id)
            .map(|l| l.to_caller.clone())
            .ok_or("the call ended")?;
        let (tx, rx) = mpsc::channel();
        to_caller
            .send(Event::Host(index, doc, tx))
            .map_err(|_| "the call ended")?;
        rx.recv().map_err(|_| "the call ended")?
    }

    /// A wasm filter's module, by its name.
    pub fn blob(&self, name: &str) -> Option<Arc<Vec<u8>>> {
        lock(&self.state).blobs.get(name).cloned()
    }

    /// What `path` (absolute) is, for call `id`'s pandoc: read-only, within
    /// its roots (links resolved) when it has some.
    pub fn file(&self, id: u64, op: FileOp, path: &str) -> FileAnswer {
        let roots = match lock(&self.state).calls.get(&id) {
            Some(live) => live.roots.clone(),
            None => return FileAnswer::Refused,
        };
        // (the page's pandoc names Windows' `C:\a` as `/c/a`)
        let path = paths::host(path);
        if !path.is_absolute() || path.as_os_str().as_encoded_bytes().contains(&0) {
            return FileAnswer::Refused;
        }
        if let Some(roots) = &roots
            && !roots.iter().any(|r| paths::same_volume(r, &path))
        {
            return FileAnswer::Refused;
        }
        let real = match paths::real(&path) {
            Ok(real) => real,
            Err(_) => return FileAnswer::Missing,
        };
        if let Some(roots) = &roots
            && !roots.iter().any(|r| paths::inside(&real, r))
        {
            return FileAnswer::Refused;
        }
        let Ok(meta) = std::fs::metadata(&real) else {
            return FileAnswer::Missing;
        };
        match op {
            FileOp::Stat => FileAnswer::Stat {
                dir: meta.is_dir(),
                size: meta.len(),
            },
            FileOp::Open if meta.is_dir() => FileAnswer::Stat { dir: true, size: 0 },
            FileOp::Open => std::fs::read(&real).map_or(FileAnswer::Missing, FileAnswer::File),
            FileOp::List => match std::fs::read_dir(&real) {
                Ok(entries) => FileAnswer::List(
                    entries
                        .flatten()
                        .map(|e| {
                            let dir = e.file_type().is_ok_and(|t| t.is_dir());
                            (e.file_name().to_string_lossy().into_owned(), dir)
                        })
                        .collect(),
                ),
                Err(_) => FileAnswer::Missing,
            },
        }
    }
}

/// The roots resolved, which a file read for the page must be inside; and
/// what the page's pandoc is to see: those, then any of `dirs` whose name
/// differs from its resolved one (a link on the way, as macOS's `/var` to
/// `/private/var`), as pandoc may be given either.
fn resolved(dirs: &[PathBuf]) -> (Vec<PathBuf>, Vec<PathBuf>) {
    let found: Vec<(&PathBuf, PathBuf)> = (dirs.iter())
        .filter_map(|d| Some((d, paths::real(d).ok()?)))
        .collect();
    let canonical: Vec<PathBuf> = found.iter().map(|f| f.1.clone()).collect();
    let mut mounts = canonical.clone();
    mounts.extend(
        (found.iter())
            .filter(|f| !canonical.contains(f.0))
            .map(|f| f.0.clone()),
    );
    (canonical, mounts)
}

impl Bridge for Broker {
    fn call(&self, request: Request, host: &mut Host<'_>) -> Result<Vec<u8>> {
        let (tx, rx) = mpsc::channel();
        let id = {
            let mut s = lock(&self.state);
            s.ids += 1;
            let id = s.ids;
            let (message, roots) = match request {
                Request::Convert {
                    options,
                    input,
                    roots,
                } => {
                    let (canonical, mounts) = match roots {
                        Some(r) => {
                            let (canonical, mounts) = resolved(&r);
                            (Some(canonical), Some(mounts))
                        }
                        None => (None, None),
                    };
                    let head = json!({"id": id, "options": options, "roots": mounts});
                    (frame(&head, &input), canonical)
                }
                Request::Query(q) => (frame(&json!({"id": id, "query": q}), b""), Some(vec![])),
            };
            s.calls.insert(
                id,
                Live {
                    message: Some(message),
                    roots,
                    to_caller: tx,
                },
            );
            match s.first.contains(&thread::current().id()) {
                true => s.ahead.push_back(id),
                false => s.queue.push_back(id),
            }
            id
        };
        self.wake.notify_all();
        let begun = Instant::now();
        let mut taken: Option<Instant> = None;
        let outcome = loop {
            let until = match taken {
                Some(t) => t + self.limit,
                // (it may wait long behind others, a big build's)
                None => lock(&self.state).seen.map_or(begun, |s| s.max(begun)) + self.start,
            };
            match rx.recv_timeout(until.saturating_duration_since(Instant::now())) {
                Ok(Event::Taken) => taken = Some(Instant::now()),
                Ok(Event::Host(i, doc, reply)) => {
                    let _ = reply.send(host(i, &doc));
                }
                Ok(Event::Answer(bytes)) => break Ok(bytes),
                Err(_) => {
                    let moved = |s: Instant| s + self.start > Instant::now();
                    if taken.is_none() && lock(&self.state).seen.is_some_and(moved) {
                        continue;
                    }
                    break Err(match taken {
                        Some(_) => format!(
                            "pandoc in the web view gave no answer in {} s",
                            self.limit.as_secs()
                        ),
                        None => format!(
                            "no page running pandoc took the call in {} s",
                            self.start.as_secs()
                        ),
                    });
                }
            }
        };
        {
            let mut s = lock(&self.state);
            s.calls.remove(&id);
            if s.running == Some(id) {
                // (given up: told first to stop it, then given the next)
                s.running = None;
                s.cancels.push_back(id);
            }
        }
        self.wake.notify_all();
        let bytes = outcome.map_err(Error)?;
        let (head, body) = unframe(&bytes).ok_or_else(|| Error("the page's answer is not a frame".into()))?;
        if head.get("ok").and_then(Value::as_bool) == Some(true) {
            return Ok(body.to_vec());
        }
        let e = &head["error"];
        Err(Error(format!(
            "{}: {}",
            e["kind"].as_str().unwrap_or("PandocError"),
            e["message"].as_str().unwrap_or("pandoc in the web view failed")
        )))
    }

    fn blob(&self, bytes: Vec<u8>) -> String {
        let name = blake3::hash(&bytes).to_hex().to_string();
        lock(&self.state).blobs.insert(name.clone(), Arc::new(bytes));
        name
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A page that answers each call with its input reversed, after
    /// reading a file of the call's.
    #[test]
    fn a_call_through_the_broker() {
        let broker = Broker::new(Duration::from_secs(5), Duration::from_secs(5));
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join("t.txt"), "inside").unwrap();
        let outside = tempfile::tempdir().unwrap();
        std::fs::write(outside.path().join("o.txt"), "outside").unwrap();
        let page = {
            let (b, dir, outside) = (
                broker.clone(),
                dir.path().to_path_buf(),
                outside.path().to_path_buf(),
            );
            std::thread::spawn(move || {
                let m = b.next(Duration::from_secs(5)).unwrap();
                let (head, body) = unframe(&m).unwrap();
                let id = head["id"].as_u64().unwrap();
                let inside = b.file(id, FileOp::Open, dir.join("t.txt").to_str().unwrap());
                assert_eq!(inside, FileAnswer::File(b"inside".to_vec()));
                let refused = b.file(id, FileOp::Open, outside.join("o.txt").to_str().unwrap());
                assert_eq!(refused, FileAnswer::Refused);
                let up = b.file(id, FileOp::Open, &format!("{}/../x", dir.display()));
                assert!(matches!(up, FileAnswer::Refused | FileAnswer::Missing));
                let stepped = b.host(id, 0, body.to_vec()).unwrap();
                let mut out = stepped;
                out.reverse();
                b.answer(id, frame(&json!({"ok": true}), &out));
            })
        };
        let mut host = |i: usize, doc: &[u8]| -> std::result::Result<Vec<u8>, String> {
            assert_eq!(i, 0);
            Ok([doc, b"!"].concat())
        };
        let out = broker
            .call(
                Request::Convert {
                    options: json!({}),
                    input: b"abc".to_vec(),
                    roots: Some(vec![dir.path().to_path_buf()]),
                },
                &mut host,
            )
            .unwrap();
        page.join().unwrap();
        assert_eq!(out, b"!cba");
        assert_eq!(
            broker.file(1, FileOp::Stat, "/"),
            FileAnswer::Refused,
            "the call ended"
        );
    }

    /// The built-in filter in the page's engine makes what it makes in
    /// libpandoc's (whose output is the program's): at a write and at a
    /// read, before the call, inside it and after it, whatever the trust;
    /// and inside a call, what follows it here is the same step.
    #[cfg(feature = "libpandoc")]
    #[test]
    fn the_built_in_filter_as_libpandoc() {
        use crate::engine::tests::{XREF, examples, writer};
        let secs = Duration::from_secs(20);
        let broker = Broker::new(secs, secs);
        // (a page whose pandoc is libpandoc here)
        let b = broker.clone();
        let page = move || {
            while let Some(m) = b.next(Duration::from_secs(5)) {
                let (head, input) = unframe(&m).unwrap();
                let id = head["id"].as_u64().unwrap();
                if !head["query"].is_null() {
                    b.answer(id, frame(&json!({"ok": true}), b"\"3.15\""));
                    continue;
                }
                let filters = head["options"]["filters"].as_array().cloned();
                let filters = filters.unwrap_or_default().into_iter().map(|f| {
                    let Some(i) = f["index"].as_u64() else {
                        // (the Lua filter, as the page's pandoc names it)
                        let path = paths::host(f["path"].as_str().unwrap());
                        return libpandoc::Filter::lua(path.to_str().unwrap());
                    };
                    let b = b.clone();
                    libpandoc::Filter::raw(move |doc, _| Ok(b.host(id, i as usize, doc.to_vec())?))
                });
                let out = libpandoc::convert_with(&head["options"], Some(input), filters.collect());
                b.answer(id, frame(&json!({"ok": true}), &out.unwrap().bytes));
            }
        };
        std::thread::spawn(page);
        let dir = tempfile::tempdir().unwrap();
        let lua = dir.path().join("identity.lua");
        std::fs::write(&lua, "return {}\n").unwrap();
        let lua = Filter::Lua(lua);
        let dirs = vec![dir.path().to_path_buf()];
        let native = crate::Libpandoc::new(dirs.clone(), std::iter::empty(), Default::default()).unwrap();
        let web = WebView::new(broker, dirs, &[]).unwrap();
        for (name, text) in examples() {
            for (trust, filters) in [
                (Trust::Trusted, vec![XREF]),
                (Trust::Trusted, vec![lua.clone(), XREF]),
                (Trust::Trusted, vec![XREF, lua.clone()]),
                (Trust::Untrusted, vec![XREF]),
            ] {
                let from = Reader {
                    filters: filters.clone(),
                    ..Reader::plain("markdown")
                };
                let doc = web.read(&text, &from, trust).unwrap();
                assert_eq!(doc, native.read(&text, &from, trust).unwrap(), "{name}");
                let doc = web.read(&text, &Reader::plain("markdown"), trust).unwrap();
                for to in ["html5", "latex"] {
                    let mut w = writer(filters.clone());
                    w.format = to.into();
                    let ours = web.write(&doc, &w, trust).unwrap();
                    let theirs = native.write(&doc, &w, trust).unwrap();
                    assert_eq!(
                        String::from_utf8_lossy(&ours),
                        String::from_utf8_lossy(&theirs),
                        "{name} {to}"
                    );
                }
            }
        }
        let mut all = Entries::default();
        all.step(|_| Ok(()));
        all.step(|_| Ok(()));
        all.entries.push(json!({"type": "citeproc"}));
        all.step(|_| Ok(()));
        let host = |i: usize| json!({"type": "host", "index": i});
        assert_eq!(all.entries, [host(0), json!({"type": "citeproc"}), host(1)]);
    }

    /// A call the page takes and never answers fails at the limit, and the
    /// page is told to stop it; one no page takes fails at `start`.
    #[test]
    fn a_page_that_never_answers() {
        let broker = Broker::new(Duration::from_millis(200), Duration::from_millis(300));
        let b = broker.clone();
        let page = std::thread::spawn(move || {
            let m = b.next(Duration::from_secs(5)).unwrap();
            let id = unframe(&m).unwrap().0["id"].as_u64().unwrap();
            let cancel = b.next(Duration::from_secs(5)).unwrap();
            assert_eq!(unframe(&cancel).unwrap().0, json!({"cancel": id}));
        });
        let e = broker
            .call(Request::Query(json!({"query": "version"})), &mut no_host)
            .unwrap_err();
        assert!(e.0.contains("no answer"), "{e}");
        page.join().unwrap();
        let e = broker
            .call(Request::Query(json!({"query": "version"})), &mut no_host)
            .unwrap_err();
        assert!(e.0.contains("took the call"), "{e}");
    }

    /// The version asked, on a thread of its own, once `n` calls wait.
    fn ask(broker: &Arc<Broker>, n: usize) -> thread::JoinHandle<Result<Vec<u8>>> {
        let b = broker.clone();
        let asked = thread::spawn(move || b.call(Request::Query(json!({})), &mut no_host));
        while lock(&broker.state).queue.len() < n {
            thread::sleep(Duration::from_millis(1));
        }
        asked
    }

    /// The page's next call, if there is one for it now.
    fn taken(broker: &Broker) -> Option<u64> {
        let m = broker.next(Duration::ZERO)?;
        unframe(&m).unwrap().0["id"].as_u64()
    }

    fn done(broker: &Broker, id: u64) {
        broker.answer(id, frame(&json!({"ok": true}), b""));
    }

    /// A page that asks for more is given a call only once it answered the
    /// last; the calls of `first` go before those that waited longer, with
    /// none of these between them; and between two `first`s one of these
    /// has its turn.
    #[test]
    fn what_someone_waits_for_goes_first() {
        let secs = Duration::from_secs(20);
        let broker = Broker::new(secs, secs);
        // a build's calls: 1 to 4
        let mut build: Vec<_> = (1..=4).map(|n| ask(&broker, n)).collect();
        assert_eq!(taken(&broker), Some(1));
        assert_eq!(taken(&broker), None, "one at a time");
        // two previews of two calls, one after the other: 5 and 6, 7 and 8
        let (go, gone) = mpsc::channel::<()>();
        let b = broker.clone();
        let previews = thread::spawn(move || {
            for _ in 0..2 {
                b.first(|| {
                    for _ in 0..2 {
                        b.call(Request::Query(json!({})), &mut no_host).unwrap();
                        gone.recv().unwrap();
                    }
                });
            }
        });
        let waits = || {
            while lock(&broker.state).ahead.is_empty() {
                thread::sleep(Duration::from_millis(1));
            }
        };
        waits();
        done(&broker, 1);
        assert_eq!(taken(&broker), Some(5));
        done(&broker, 5);
        assert_eq!(taken(&broker), None, "the preview is not done");
        go.send(()).unwrap();
        waits();
        assert_eq!(taken(&broker), Some(6));
        done(&broker, 6);
        go.send(()).unwrap();
        waits();
        assert_eq!(taken(&broker), Some(2), "the build's turn");
        done(&broker, 2);
        for id in [7, 8] {
            waits();
            assert_eq!(taken(&broker), Some(id));
            done(&broker, id);
            go.send(()).unwrap();
        }
        previews.join().unwrap();
        for id in [3, 4] {
            assert_eq!(taken(&broker), Some(id));
            done(&broker, id);
        }
        for b in build.drain(..) {
            b.join().unwrap().unwrap();
        }
    }

    /// A build's calls wait far longer than `start` and `limit` behind one
    /// another: none fails while the page works.
    #[test]
    fn a_long_queue_is_no_page_gone() {
        let broker = Broker::new(Duration::from_secs(1), Duration::from_secs(1));
        let calls: Vec<_> = (1..=25).map(|n| ask(&broker, n)).collect();
        for _ in 0..25 {
            let id = taken(&broker).unwrap();
            thread::sleep(Duration::from_millis(100));
            done(&broker, id);
        }
        for c in calls {
            c.join().unwrap().unwrap();
        }
    }

    /// A call given up: the page is told to stop it, then has the next.
    #[test]
    fn the_next_call_after_one_given_up() {
        let broker = Broker::new(Duration::from_millis(100), Duration::from_secs(20));
        let slow = ask(&broker, 1);
        assert_eq!(taken(&broker), Some(1));
        let next = ask(&broker, 1);
        assert!(slow.join().unwrap().is_err());
        let cancel = broker.next(Duration::ZERO).unwrap();
        assert_eq!(unframe(&cancel).unwrap().0, json!({"cancel": 1}));
        assert_eq!(taken(&broker), Some(2));
        done(&broker, 2);
        next.join().unwrap().unwrap();
    }
}
