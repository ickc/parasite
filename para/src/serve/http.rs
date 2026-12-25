//! The web server of `para serve` (DESIGN, "Serving"): files of one folder
//! to browsers on this computer, by the standard library alone. A request
//! is hostile until read: any page of the internet can send one here. So it
//! is bounded in size and time, a thread each, and answered only when its
//! `Host` is this computer's name; one request a connection.

use std::fs::File;
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::net::{Shutdown, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

use parasite::{Served, Trust, served};

/// The most a request's line and headers may take (browsers send 1 or 2 KB,
/// more with a site's cookies), and the time they may.
const HEAD: usize = 32 << 10;
const HEAD_TIME: Duration = Duration::from_secs(if cfg!(test) { 2 } else { 10 });
/// How long a client may take none of an answer.
const WRITE_TIME: Duration = Duration::from_secs(30);
/// Connections at once: a browser opens six.
const CONNECTIONS: usize = 256;
/// How often a waiting page is written to, to find those gone.
const BEAT: Duration = Duration::from_secs(15);

/// What the pages are served from, and what they are told.
pub struct Pages {
    port: u16,
    output: PathBuf,
    trust: Trust,
    now: Mutex<Now>,
    changed: Condvar,
    connections: AtomicUsize,
}

/// The last build, as an open page needs it.
#[derive(Clone, Default)]
struct Now {
    /// The path the site is under (`/`, `/base/`).
    base: String,
    /// The build that last wrote something: a page of another one reloads.
    /// It names this process too, so that a page reloads after a restart.
    build: String,
    error: String,
    /// How many builds there were.
    count: u64,
}

impl Pages {
    pub fn new(port: u16, output: &Path, trust: Trust) -> Arc<Pages> {
        Arc::new(Pages {
            port,
            output: output.into(),
            trust,
            now: Mutex::default(),
            changed: Condvar::new(),
            connections: AtomicUsize::new(0),
        })
    }

    /// A build ended: whether it wrote something, and its error if it
    /// failed (`base` none: the site could not be opened).
    pub fn built(&self, base: Option<String>, wrote: bool, error: Option<String>) {
        let mut now = self.now.lock().unwrap();
        now.base = base.unwrap_or(std::mem::take(&mut now.base));
        now.count += 1;
        if wrote || now.build.is_empty() {
            now.build = format!("{}-{}", std::process::id(), now.count);
        }
        now.error = error.unwrap_or_default();
        self.changed.notify_all();
    }

    fn now(&self) -> Now {
        self.now.lock().unwrap().clone()
    }

    /// Answer every connection, each in a thread.
    pub fn listen(self: Arc<Self>, listener: TcpListener) {
        for stream in listener.incoming() {
            let Ok(stream) = stream else {
                // (too many files open: some will be closed)
                std::thread::sleep(Duration::from_millis(50));
                continue;
            };
            if self.connections.fetch_add(1, Ordering::Relaxed) >= CONNECTIONS {
                self.connections.fetch_sub(1, Ordering::Relaxed);
                continue;
            }
            let pages = self.clone();
            let answer = move || {
                // (a client gone is no error of ours)
                let _ = pages.answer(&stream);
                let _ = finish(&stream);
                pages.connections.fetch_sub(1, Ordering::Relaxed);
            };
            if std::thread::Builder::new().spawn(answer).is_err() {
                self.connections.fetch_sub(1, Ordering::Relaxed);
            }
        }
    }

    fn answer(&self, stream: &TcpStream) -> io::Result<()> {
        stream.set_write_timeout(Some(WRITE_TIME))?;
        let request = match read_head(stream)?.and_then(|h| Request::parse(&h, self.port)) {
            Ok(r) => r,
            Err(refused) => return Answer::refuse(refused).send(stream, false),
        };
        let now = self.now();
        match request.path.as_str() {
            "/.para/events" if request.head => Answer::text("text/event-stream", "").send(stream, true),
            "/.para/events" => self.events(stream),
            "/.para/serve.js" => Answer::text(JS, include_str!("page.js")).send(stream, request.head),
            path => (self.page(path, &request, &now)?).send(stream, request.head),
        }
    }

    /// What is at `path` of the site.
    fn page(&self, path: &str, request: &Request, now: &Now) -> io::Result<Answer> {
        let below = match path.strip_prefix(&now.base) {
            Some(p) => p,
            None if path == "/" || format!("{path}/") == now.base => return Ok(Answer::to(&now.base)),
            None => return self.missing(now),
        };
        match served(&self.output, self.trust, below) {
            Some(Served::File(f)) => Answer::file(&f, request.range.as_deref(), now),
            Some(Served::Folder) => Ok(Answer::to(&format!("{path}/{}", request.query))),
            None => self.missing(now),
        }
    }

    /// The site's `404.html`, as its server would show it, or ours.
    fn missing(&self, now: &Now) -> io::Result<Answer> {
        let mut answer = match served(&self.output, self.trust, "404.html") {
            Some(Served::File(f)) => Answer::file(&f, None, now)?,
            _ => {
                let html = "<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\" /><title>Not found</title></head><body><p>The site has no page at this address.</p></body></html>\n";
                Answer::text(HTML, with_script(html.as_bytes(), now))
            }
        };
        answer.status = "404 Not Found";
        Ok(answer)
    }

    /// The state now and at each build, for as long as the page listens.
    fn events(&self, mut stream: &TcpStream) -> io::Result<()> {
        write!(
            stream,
            "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n{COMMON}\r\n"
        )?;
        let mut seen = None;
        loop {
            let now = self.now.lock().unwrap();
            let same = |n: &mut Now| Some(n.count) == seen;
            let now = self
                .changed
                .wait_timeout_while(now, BEAT, same)
                .unwrap()
                .0
                .clone();
            let text = match Some(now.count) == seen {
                true => ":\n\n".to_string(),
                false => event(&now),
            };
            seen = Some(now.count);
            stream.write_all(text.as_bytes())?;
        }
    }
}

/// The message of a build: its name, then its error's lines.
fn event(now: &Now) -> String {
    let mut text = format!("data: {}\n", now.build);
    for line in now.error.split(['\n', '\r']).filter(|l| !l.is_empty()) {
        text += &format!("data: {line}\n");
    }
    text + "\n"
}

const HTML: &str = "text/html; charset=utf-8";
const JS: &str = "text/javascript; charset=utf-8";
/// In every answer. Nothing is kept, so a reload is the last build's; no
/// page of another origin may load a file of the site (as a script or an
/// image, which it could without asking).
const COMMON: &str =
    "Cache-Control: no-store\r\nCross-Origin-Resource-Policy: same-origin\r\nConnection: close\r\n";

/// A request this server answers.
#[derive(Debug, PartialEq)]
struct Request {
    head: bool,
    /// As written, from its `/`, without its query.
    path: String,
    /// Its query, `?` included.
    query: String,
    range: Option<String>,
}

/// A refusal: the status, and why.
type Refused = (&'static str, &'static str);
const BAD: Refused = ("400 Bad Request", "not a request this server reads");

impl Request {
    fn parse(head: &[u8], port: u16) -> Result<Request, Refused> {
        let head = std::str::from_utf8(head).map_err(|_| BAD)?;
        let mut lines = head.lines();
        let mut first = lines.next().unwrap_or_default().split(' ');
        let (Some(method), Some(target), Some(version), None) =
            (first.next(), first.next(), first.next(), first.next())
        else {
            return Err(BAD);
        };
        // (a browser writes `\` as `/`, and would read it so in a redirect)
        let plain = target.bytes().all(|b| b.is_ascii_graphic() && b != b'\\');
        if !version.starts_with("HTTP/1.") || !target.starts_with('/') || !plain {
            return Err(BAD);
        }
        let headers: Vec<(&str, &str)> = lines.filter_map(|l| l.split_once(':')).collect();
        let all = |name: &str| -> Vec<&str> {
            let of = headers.iter().filter(|h| h.0.eq_ignore_ascii_case(name));
            of.map(|h| h.1.trim()).collect()
        };
        // a page of the internet whose name was made to point here (DNS
        // rebinding) sends its own name
        if !matches!(all("host")[..], [host] if ours(host, port)) {
            return Err((
                "403 Forbidden",
                "para serve answers this computer only, at the address it printed",
            ));
        }
        if !matches!(method, "GET" | "HEAD") {
            return Err(("405 Method Not Allowed", "GET and HEAD only"));
        }
        let (path, query) = target.split_at(target.find('?').unwrap_or(target.len()));
        Ok(Request {
            head: method == "HEAD",
            path: path.into(),
            query: query.into(),
            range: all("range").first().map(|r| r.to_string()),
        })
    }
}

/// Whether `host` (a `Host` header) is this computer's name, at `port`.
fn ours(host: &str, port: u16) -> bool {
    let name = match host.strip_suffix(&format!(":{port}")) {
        Some(name) => name,
        None if port == 80 => host,
        None => return false,
    };
    name.eq_ignore_ascii_case("localhost") || matches!(name, "127.0.0.1" | "[::1]")
}

/// A request's line and headers, to the empty line that ends them.
fn read_head(mut stream: &TcpStream) -> io::Result<Result<Vec<u8>, Refused>> {
    let end = Instant::now() + HEAD_TIME;
    let (mut head, mut part) = (Vec::new(), [0; 4096]);
    loop {
        let left = end.saturating_duration_since(Instant::now());
        if left.is_zero() {
            return Ok(Err(("408 Request Timeout", "the request took too long")));
        }
        stream.set_read_timeout(Some(left))?;
        let n = match stream.read(&mut part) {
            Ok(0) => return Err(io::ErrorKind::UnexpectedEof.into()),
            Ok(n) => n,
            Err(e) if matches!(e.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut) => continue,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(e) => return Err(e),
        };
        // (the end may lie across two reads)
        let from = head.len().saturating_sub(3);
        head.extend(&part[..n]);
        if let Some(i) = head[from..].windows(4).position(|w| w == b"\r\n\r\n") {
            head.truncate(from + i);
            return Ok(Ok(head));
        }
        if head.len() > HEAD {
            return Ok(Err((
                "431 Request Header Fields Too Large",
                "the request is too long",
            )));
        }
    }
}

/// The end of an answer: what the client still sends is read for a moment,
/// as closing on it would take the answer back before it is read.
fn finish(mut stream: &TcpStream) -> io::Result<()> {
    stream.shutdown(Shutdown::Write)?;
    let end = Instant::now() + Duration::from_secs(2);
    let mut part = [0; 4096];
    loop {
        let left = end.saturating_duration_since(Instant::now());
        if left.is_zero() {
            return Ok(());
        }
        stream.set_read_timeout(Some(left))?;
        if stream.read(&mut part)? == 0 {
            return Ok(());
        }
    }
}

struct Answer {
    status: &'static str,
    /// Its own headers, each with its line's end.
    headers: String,
    body: Body,
}

enum Body {
    Bytes(Vec<u8>),
    /// So many bytes of the file from where it stands.
    File(File, u64),
}

impl Answer {
    fn text(kind: &str, body: impl Into<Vec<u8>>) -> Answer {
        Answer {
            status: "200 OK",
            headers: format!("Content-Type: {kind}\r\n"),
            body: Body::Bytes(body.into()),
        }
    }

    fn refuse((status, why): Refused) -> Answer {
        let mut answer = Answer::text("text/plain; charset=utf-8", format!("{why}\n"));
        answer.status = status;
        if status.starts_with("405") {
            answer.headers += "Allow: GET, HEAD\r\n";
        }
        answer
    }

    /// Elsewhere on this server: `to` is a path of ours or one asked for
    /// (its characters checked), and never starts `//`, as no name of a
    /// served path is empty.
    fn to(to: &str) -> Answer {
        let mut answer = Answer::text("text/plain; charset=utf-8", "");
        answer.status = "302 Found";
        answer.headers += &format!("Location: {to}\r\n");
        answer
    }

    fn file(path: &Path, range: Option<&str>, now: &Now) -> io::Result<Answer> {
        let kind = kind(path);
        if kind == HTML {
            return Ok(Answer::text(kind, with_script(&std::fs::read(path)?, now)));
        }
        let mut file = File::open(path)?;
        let len = file.metadata()?.len();
        let mut answer = Answer::text(kind, "");
        answer.headers += "Accept-Ranges: bytes\r\n";
        // Safari plays no video or sound from a server without ranges
        let (from, to) = match range.and_then(|r| part(r, len)) {
            Some((from, to)) => {
                answer.status = "206 Partial Content";
                answer.headers += &format!("Content-Range: bytes {from}-{}/{len}\r\n", to - 1);
                file.seek(SeekFrom::Start(from))?;
                (from, to)
            }
            None => (0, len),
        };
        answer.body = Body::File(file, to - from);
        Ok(answer)
    }

    fn send(self, mut stream: &TcpStream, head: bool) -> io::Result<()> {
        let len = match &self.body {
            Body::Bytes(b) => b.len() as u64,
            Body::File(_, len) => *len,
        };
        let (status, headers) = (self.status, self.headers);
        let start = format!("HTTP/1.1 {status}\r\n{headers}Content-Length: {len}\r\n{COMMON}\r\n");
        stream.write_all(start.as_bytes())?;
        match self.body {
            _ if head => Ok(()),
            Body::Bytes(b) => stream.write_all(&b),
            Body::File(f, len) => io::copy(&mut f.take(len), &mut stream).map(drop),
        }
    }
}

/// The part of a file of `len` bytes that a `Range` header asks for, from
/// and to (not included); none, the whole file is sent: several parts, or
/// none of the file's.
fn part(range: &str, len: u64) -> Option<(u64, u64)> {
    let (from, last) = range.strip_prefix("bytes=")?.split_once('-')?;
    let (from, to) = match (from, last) {
        ("", n) => (len.saturating_sub(n.parse().ok()?), len),
        (from, "") => (from.parse().ok()?, len),
        (from, last) => (
            from.parse().ok()?,
            last.parse::<u64>().ok()?.saturating_add(1).min(len),
        ),
    };
    (from < to).then_some((from, to))
}

/// `html` with the script that reloads it before its `</body>`. As it is
/// without one: a part of a page that a script fetches.
fn with_script(html: &[u8], now: &Now) -> Vec<u8> {
    let end = b"</body>";
    let at = html.windows(end.len()).rposition(|w| w.eq_ignore_ascii_case(end));
    let Some(at) = at else { return html.into() };
    let script = format!(
        "<script src=\"/.para/serve.js\" data-build=\"{}\"></script>",
        now.build
    );
    [&html[..at], script.as_bytes(), &html[at..]].concat()
}

/// A file's type, by its extension: those a site holds.
fn kind(path: &Path) -> &'static str {
    let ext = path.extension().and_then(|e| e.to_str()).unwrap_or_default();
    match ext.to_ascii_lowercase().as_str() {
        "html" | "htm" => HTML,
        "js" | "mjs" => JS,
        "css" => "text/css; charset=utf-8",
        "json" | "map" => "application/json",
        "xml" => "application/xml",
        "txt" | "md" => "text/plain; charset=utf-8",
        "wasm" => "application/wasm",
        "pdf" => "application/pdf",
        "svg" => "image/svg+xml",
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "gif" => "image/gif",
        "webp" => "image/webp",
        "avif" => "image/avif",
        "ico" => "image/x-icon",
        "woff2" => "font/woff2",
        "woff" => "font/woff",
        "ttf" => "font/ttf",
        "otf" => "font/otf",
        "mp4" | "m4v" => "video/mp4",
        "webm" => "video/webm",
        "mov" => "video/quicktime",
        "mp3" => "audio/mpeg",
        "m4a" => "audio/mp4",
        "ogg" => "audio/ogg",
        "wav" => "audio/wav",
        _ => "application/octet-stream",
    }
}
