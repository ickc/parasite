//! Serving, by raw sockets, as a client would tidy a hostile request.

use std::collections::BTreeMap;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpStream;
use std::time::SystemTime;

use super::*;

/// What the server at `port` answers to `request`, as it is.
fn raw(port: u16, request: &[u8]) -> String {
    let mut s = TcpStream::connect(("127.0.0.1", port)).unwrap();
    // (refused, it may stop reading)
    let _ = s.write_all(request);
    let mut answer = Vec::new();
    let _ = s.read_to_end(&mut answer);
    String::from_utf8_lossy(&answer).into_owned()
}

fn ask(port: u16, method: &str, path: &str, more: &str) -> String {
    let head = format!("{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{more}\r\n");
    raw(port, head.as_bytes())
}

fn get(port: u16, path: &str) -> String {
    ask(port, "GET", path, "")
}

fn status(answer: &str) -> &str {
    answer.get(9..12).unwrap_or(answer)
}

fn body(answer: &str) -> &str {
    answer.split_once("\r\n\r\n").map_or("", |a| a.1)
}

/// A page that listens: each build's name, and its error.
struct Listening(BufReader<TcpStream>);

impl Listening {
    fn at(port: u16) -> Listening {
        let mut s = TcpStream::connect(("127.0.0.1", port)).unwrap();
        // (generous: a build on a slow machine)
        s.set_read_timeout(Some(Duration::from_secs(300))).unwrap();
        write!(s, "GET /.para/events HTTP/1.1\r\nHost: localhost:{port}\r\n\r\n").unwrap();
        let mut l = Listening(BufReader::new(s));
        while !l.line().is_empty() {}
        l
    }

    fn line(&mut self) -> String {
        let mut line = String::new();
        assert_ne!(self.0.read_line(&mut line).unwrap(), 0, "the server closed");
        line.trim_end().into()
    }

    fn next(&mut self) -> (String, String) {
        let mut lines = Vec::new();
        loop {
            let line = self.line();
            match line.strip_prefix("data: ") {
                Some(l) => lines.push(l.to_string()),
                None if line.is_empty() && !lines.is_empty() => break,
                None => {}
            }
        }
        (lines.remove(0), lines.join("\n"))
    }

    /// The first build that `is` one waited for: a system may tell of one
    /// change twice.
    fn until(&mut self, is: impl Fn(&str, &str) -> bool) -> String {
        loop {
            let (build, error) = self.next();
            if is(&build, &error) {
                return build;
            }
        }
    }
}

/// A server of the folder `out`, its state after one build.
fn pages(out: &Path, base: &str) -> (u16, std::sync::Arc<Pages>) {
    let listener = listen(Some(0)).unwrap();
    let port = listener.local_addr().unwrap().port();
    let out = out.canonicalize().unwrap();
    let pages = Pages::new(port, &out, Trust::Untrusted);
    pages.built(Some(base.into()), true, None);
    let to = pages.clone();
    std::thread::spawn(move || to.listen(listener));
    (port, pages)
}

fn write(path: &Path, text: &str) {
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, text).unwrap();
}

fn a_folder() -> tempfile::TempDir {
    let tmp = tempfile::tempdir().unwrap();
    let out = tmp.path().join("out");
    write(&out.join("index.html"), "<html><body>front</BODY></html>");
    write(&out.join("a/index.html"), "<html><body>a</body></html>");
    write(&out.join("part.html"), "<li>a part</li>");
    write(&out.join("v.mp4"), "0123456789");
    write(&tmp.path().join("secret"), "secret");
    tmp
}

#[test]
fn what_is_answered() {
    let tmp = a_folder();
    let (port, pages) = pages(&tmp.path().join("out"), "/");
    let front = get(port, "/?x=1");
    assert_eq!(status(&front), "200");
    assert!(front.contains("Cache-Control: no-store\r\n"), "{front}");
    assert!(
        front.contains("Content-Type: text/html; charset=utf-8\r\n"),
        "{front}"
    );
    // the script, in the answer and not in the file
    assert!(
        body(&front).contains("front<script src=\"/.para/serve.js\" data-build="),
        "{front}"
    );
    assert!(body(&front).ends_with("</script></BODY></html>"), "{front}");
    assert!(
        !fs::read_to_string(tmp.path().join("out/index.html"))
            .unwrap()
            .contains("script")
    );
    assert_eq!(body(&get(port, "/part.html")), "<li>a part</li>");
    assert!(body(&get(port, "/.para/serve.js")).contains("EventSource"));
    // a folder
    assert!(get(port, "/a?q=1").contains("302 Found"));
    assert!(get(port, "/a?q=1").contains("Location: /a/?q=1\r\n"));
    assert_eq!(status(&get(port, "/a/")), "200");
    // none, and the site's own page for it
    let none = get(port, "/none");
    assert_eq!(status(&none), "404");
    assert!(none.contains("/.para/serve.js"), "{none}");
    write(&tmp.path().join("out/404.html"), "<html><body>lost</body></html>");
    let none = get(port, "/none/deep");
    assert!(status(&none) == "404" && none.contains("lost"), "{none}");
    // HEAD: what GET says, without the body
    let head = ask(port, "HEAD", "/v.mp4", "");
    assert!(
        head.contains("Content-Length: 10\r\n") && body(&head).is_empty(),
        "{head}"
    );
    // parts, for Safari's video
    let part = |r: &str| ask(port, "GET", "/v.mp4", &format!("Range: {r}\r\n"));
    for (range, says, bytes) in [
        ("bytes=0-1", "bytes 0-1/10", "01"),
        ("bytes=7-", "bytes 7-9/10", "789"),
        ("bytes=-2", "bytes 8-9/10", "89"),
        ("bytes=8-18446744073709551615", "bytes 8-9/10", "89"),
    ] {
        let answer = part(range);
        assert_eq!((status(&answer), body(&answer)), ("206", bytes), "{range}");
        assert!(answer.contains(&format!("Content-Range: {says}\r\n")), "{answer}");
    }
    for whole in [
        "bytes=10-",
        "bytes=5-2",
        "bytes=0-1,3-4",
        "bytes=x-",
        "bytes=-0",
        "lines=1-2",
    ] {
        let answer = part(whole);
        assert_eq!((status(&answer), body(&answer)), ("200", "0123456789"), "{whole}");
    }
    // a failed build: its message is data, in no page
    let error = "a.md: <script>alert(1)</script>\r\ndata: x\n\nline";
    pages.built(None, false, Some(error.into()));
    let (_, said) = Listening::at(port).next();
    assert_eq!(said, "a.md: <script>alert(1)</script>\ndata: x\nline");
    assert!(!get(port, "/").contains("alert"));
}

#[test]
fn a_site_under_a_path() {
    let tmp = a_folder();
    let (port, _) = pages(&tmp.path().join("out"), "/base/");
    for (from, to) in [("/", "/base/"), ("/base", "/base/"), ("/base/a", "/base/a/")] {
        let answer = get(port, from);
        assert!(
            answer.contains(&format!("Location: {to}\r\n")),
            "{from}: {answer}"
        );
    }
    assert!(get(port, "/base/").contains("front"));
    assert_eq!(status(&get(port, "/a/")), "404");
    assert_eq!(status(&get(port, "/basement/")), "404");
}

#[test]
fn hostile_requests() {
    let tmp = a_folder();
    let out = tmp.path().join("out");
    #[cfg(unix)]
    {
        std::os::unix::fs::symlink(tmp.path().join("secret"), out.join("leak")).unwrap();
        std::os::unix::fs::symlink(tmp.path(), out.join("up")).unwrap();
        // a name that would be another server's address
        let evil = PathBuf::from(format!("{}/\\evil.example", out.display()));
        write(&evil.join("index.html"), "");
    }
    let (port, _) = pages(&out, "/");
    // another name, none, two, another port
    for host in [
        "Host: evil.example\r\n".to_string(),
        format!("Host: evil.example:{port}\r\n"),
        format!("Host: localhost.evil.example:{port}\r\n"),
        format!("Host: 127.0.0.1:{port}.evil.example\r\n"),
        format!("Host: evil@127.0.0.1:{port}\r\n"),
        "Host: localhost\r\n".into(),
        "Host: localhost:1\r\n".into(),
        "Host:\r\n".into(),
        String::new(),
        format!("Host: localhost:{port}\r\nHost: evil.example\r\n"),
    ] {
        for path in ["/", "/.para/events", "/.para/serve.js"] {
            let answer = raw(port, format!("GET {path} HTTP/1.1\r\n{host}\r\n").as_bytes());
            assert_eq!(status(&answer), "403", "{host}{answer}");
            assert!(!answer.contains("front"));
        }
    }
    for host in ["localhost", "LocalHost", "127.0.0.1", "[::1]"] {
        let answer = raw(
            port,
            format!("GET / HTTP/1.1\r\nhost: {host}:{port}\r\n\r\n").as_bytes(),
        );
        assert_eq!(status(&answer), "200", "{host}");
    }
    // out of the folder, and names Windows takes for something else
    for path in [
        "/../secret",
        "/a/../../secret",
        "/%2e%2e/secret",
        "/%2E%2E%2Fsecret",
        "/..%5csecret",
        "/%00",
        "/index.html%00",
        "/index.html%00.txt",
        "//a/",
        "//evil.example",
        "/C:/x",
        "/C:%5Cx",
        "/c%3a",
        "/nul",
        "/NUL.txt",
        "/a/con",
        "/index.html.",
        "/index.html::$DATA",
        "/a%2findex.html",
        "/%",
        "/%zz",
        "/%ff",
        "/leak",
        "/up/secret",
    ] {
        let answer = get(port, path);
        assert_eq!(status(&answer), "404", "{path}: {answer}");
        assert!(!answer.contains("Location"), "{path}: {answer}");
        assert!(
            body(&answer).contains("no page at this address"),
            "{path}: {answer}"
        );
    }
    #[cfg(unix)]
    assert!(get(port, "/%5Cevil.example").contains("Location: /%5Cevil.example/\r\n"));
    // methods
    for method in ["POST", "PUT", "DELETE", "OPTIONS", "CONNECT", "TRACE", "get", "X"] {
        let answer = ask(port, method, "/", "");
        assert!(
            status(&answer) == "405" && answer.contains("Allow: GET, HEAD\r\n"),
            "{method}: {answer}"
        );
    }
    // no request
    let host = format!("Host: localhost:{port}");
    for bad in [
        format!("GET / HTTP/1.1 x\r\n{host}\r\n\r\n"),
        format!("GET /\r\n{host}\r\n\r\n"),
        format!("GET / HTTP/2\r\n{host}\r\n\r\n"),
        format!("GET http://evil.example/ HTTP/1.1\r\n{host}\r\n\r\n"),
        format!("GET * HTTP/1.1\r\n{host}\r\n\r\n"),
        format!("GET /a\rSet-Cookie:x HTTP/1.1\r\n{host}\r\n\r\n"),
        format!("GET /é HTTP/1.1\r\n{host}\r\n\r\n"),
        format!("GET /..\\secret HTTP/1.1\r\n{host}\r\n\r\n"),
        format!("GET /\\evil.example HTTP/1.1\r\n{host}\r\n\r\n"),
        "\r\n\r\n".into(),
    ] {
        assert_eq!(status(&raw(port, bad.as_bytes())), "400", "{bad:?}");
    }
    assert_eq!(status(&raw(port, b"\xff\xfe\r\n\r\n")), "400");
    // without end
    let long = "x".repeat(200_000);
    assert_eq!(status(&raw(port, format!("GET /{long}").as_bytes())), "431");
    assert_eq!(status(&ask(port, "GET", "/", &format!("X: {long}\r\n"))), "431");
}

/// Clients that send nothing, or a part, stop no other; and end.
#[test]
fn slow_clients() {
    let tmp = a_folder();
    let (port, _) = pages(&tmp.path().join("out"), "/");
    let mut slow: Vec<TcpStream> = (0..50)
        .map(|i| {
            let mut s = TcpStream::connect(("127.0.0.1", port)).unwrap();
            s.write_all(&b"GET / HTTP/1.1\r\nHost"[..i % 20]).unwrap();
            s
        })
        .collect();
    assert_eq!(status(&get(port, "/")), "200");
    let mut answer = String::new();
    slow[19].read_to_string(&mut answer).unwrap();
    assert_eq!(status(&answer), "408");
}

/// Every file below `dir`, with its bytes and its time.
fn snapshot(dir: &Path) -> BTreeMap<PathBuf, (Vec<u8>, SystemTime)> {
    let (mut all, mut todo) = (BTreeMap::new(), vec![dir.to_path_buf()]);
    while let Some(d) = todo.pop() {
        for e in fs::read_dir(d).unwrap().map(Result::unwrap) {
            match e.file_type().unwrap().is_dir() {
                true => todo.push(e.path()),
                false => {
                    let at = e.path().strip_prefix(dir).unwrap().into();
                    let time = e.metadata().unwrap().modified().unwrap();
                    all.insert(at, (fs::read(e.path()).unwrap(), time));
                }
            }
        }
    }
    all
}

/// A site in the folder `top`, with a static file that is Markdown (in the
/// output, no source of the site).
fn a_site(top: &Path) -> PathBuf {
    let site = top.join("site");
    let config = "[site]\ntitle = \"T\"\nurl = \"https://example.org/base\"\nfeed = true\n\n[[collections]]\ndir = \"\"\nlisted = true\n\n[files]\nstatic = \"static\"\n";
    write(&site.join("parasite.toml"), config);
    write(&site.join("static/read.md"), "# Not a page\n");
    for i in 0..5 {
        write(&site.join(format!("p{i}.md")), &post(i, "First."));
    }
    site
}

fn post(i: usize, text: &str) -> String {
    format!(
        "---\ntitle: Post {i}\ndate: 2026-01-0{}\ntags: [t]\n---\n\n{text}\n",
        i + 1
    )
}

/// What `para build` does, with a cache for it.
fn build(top: &Path) -> Result<Stats, String> {
    let options = Options {
        cache: Some(top.join("cache")),
        ..Options::default()
    };
    let mut site = Site::open(top.join("site"), Trust::Trusted, options).map_err(|e| e.to_string())?;
    site.build().map_err(|e| e.to_string())
}

/// `para serve` of the site in `top`, in a thread that ends with the tests.
fn serving(top: &Path, options: Options) -> u16 {
    let listener = listen(Some(0)).unwrap();
    let port = listener.local_addr().unwrap().port();
    let (folder, site) = (top.join("serve"), top.join("site"));
    std::thread::spawn(move || run(listener, &folder, &site, Trust::Trusted, options).unwrap());
    port
}

/// The edits below, of the site in `top`.
fn edit(top: &Path) {
    write(&top.join("site/p3.md"), &post(3, "Second."));
    write(&top.join("site/new/page.md"), "# New\n");
}

/// The site's output is not serving's: it is left as it is, and the next
/// build does what it would have done had nothing been served.
#[test]
fn the_output_is_left_alone() {
    let (served, twin) = (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
    for top in [served.path(), twin.path()] {
        a_site(top);
        build(top).unwrap();
    }
    let before = snapshot(&served.path().join("site/output"));
    let cache = snapshot(&served.path().join("cache"));

    let port = serving(served.path(), Options::default());
    let mut page = Listening::at(port);
    let first = page.next().0;
    assert!(get(port, "/base/p3/").contains("First."));
    // what a real build writes, no more: the static file is no page
    assert_eq!(status(&get(port, "/base/static/read.md")), "200");
    for not in ["/base/output/static/read/", "/base/static/read/"] {
        assert_eq!(status(&get(port, not)), "404", "{not}");
    }
    write(&served.path().join("site/p3.md"), &post(3, "Draft."));
    page.until(|b, _| b != first);
    edit(served.path());
    while !get(port, "/base/new/page/").contains("New") || !get(port, "/base/p3/").contains("Second.") {
        page.next();
    }
    assert!(before == snapshot(&served.path().join("site/output")));
    assert!(cache == snapshot(&served.path().join("cache")));

    edit(twin.path());
    let (after, alone) = (build(served.path()).unwrap(), build(twin.path()).unwrap());
    assert_eq!(after, alone);
    assert_eq!(after.read, 2);
    let bytes = |top: &Path| -> BTreeMap<PathBuf, Vec<u8>> {
        let files = snapshot(&top.join("site/output")).into_iter();
        files.map(|(p, f)| (p, f.0)).collect()
    };
    assert!(bytes(served.path()) == bytes(twin.path()));
    assert_eq!(build(served.path()).unwrap(), Stats::default());
}

/// A failed build ends nothing: the pages stay, the error is told, and is
/// gone when a build succeeds.
#[test]
fn a_failed_build() {
    let tmp = tempfile::tempdir().unwrap();
    let site = a_site(tmp.path());
    // the config is the builder's, outside the site
    let config = tmp.path().join("elsewhere/my.toml");
    let text = fs::read_to_string(site.join("parasite.toml")).unwrap();
    write(&config, &text);
    let options = Options {
        config: Some(config.clone()),
        ..Options::default()
    };
    let port = serving(tmp.path(), options);
    let mut page = Listening::at(port);
    assert_eq!(page.next().1, "");
    // a page
    write(&site.join("p1.md"), "---\ntitle: [\n---\n\nBroken.\n");
    page.until(|_, e| e.contains("p1.md"));
    assert!(get(port, "/base/p1/").contains("First."));
    write(&site.join("p1.md"), &post(1, "Mended."));
    page.until(|_, e| e.is_empty());
    assert!(get(port, "/base/p1/").contains("Mended."));
    // the config
    write(&config, "[site\n");
    page.until(|_, e| e.contains("my.toml"));
    assert!(get(port, "/base/p1/").contains("Mended."));
    write(&config, &text.replace("/base", "/moved"));
    page.until(|_, e| e.is_empty());
    assert!(get(port, "/moved/p1/").contains("Mended."));
    assert!(get(port, "/").contains("Location: /moved/\r\n"));
}

#[test]
fn one_server_a_site_and_a_port_of_its_own() {
    let tmp = tempfile::tempdir().unwrap();
    let held = alone(tmp.path()).unwrap();
    assert!(alone(tmp.path()).unwrap_err().contains("already"));
    drop(held);
    alone(tmp.path()).unwrap();
    let taken = listen(Some(0)).unwrap();
    let port = taken.local_addr().unwrap().port();
    assert!(taken.local_addr().unwrap().ip().is_loopback());
    assert!(listen(Some(port)).unwrap_err().contains(&port.to_string()));
}
