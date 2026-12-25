//! What a program that serves the built site and builds it again when a
//! file changes needs of the library (`para serve`; DESIGN, "Serving"):
//! where the site is served, what file a URL names, and what to watch. The
//! server and the watcher are the program's.

use std::path::{Component, Path, PathBuf};

use crate::files::{self, confined};
use crate::record::encode;
use crate::{Error, Result, Site, Trust, paths};

/// The default cache of the site in `dir` ([`crate::Options::cache`]):
/// `para/<hash of the site's path>` in the system's cache directory.
pub fn cache_dir(dir: &Path) -> Result<PathBuf> {
    let root = paths::real(dir).map_err(files::io(dir))?;
    let id = blake3::hash(root.as_os_str().as_encoded_bytes()).to_hex();
    let dir = dirs::cache_dir().ok_or_else(|| Error("no cache directory on this system: give one".into()))?;
    Ok(dir.join("para").join(&id[..16]))
}

/// What a path of a site's URLs is in its output ([`served`]).
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Served {
    /// This file, resolved.
    File(PathBuf),
    /// A folder with an `index.html`, named without its last `/`: a server
    /// sends the reader to the URL with it.
    Folder,
}

/// What a server answers for `path`, a URL's path below the site's
/// (percent-encoded, with no `/` before it, no query and no fragment), from
/// the files in `output` (resolved): `a/` is `a/index.html`. None: not
/// found. Hostile paths are: one that leaves the output, or names on
/// Windows something else than a file in it, is none before the system is
/// asked; so is, untrusted, one through a link leading out, which no build
/// makes. A name is matched as it is written, on every system (on macOS and
/// Windows `A/` finds the folder `a`, which the site's own server would
/// not).
pub fn served(output: &Path, trust: Trust, path: &str) -> Option<Served> {
    let folder = path.is_empty() || path.ends_with('/');
    let mut file = output.to_path_buf();
    if !path.is_empty() {
        for name in path.strip_suffix('/').unwrap_or(path).split('/') {
            let name = decode(name)?;
            let odd = matches!(&name[..], "" | "." | "..") || name.contains(['/', '\0']);
            if odd || !paths::nameable(&name) {
                return None;
            }
            file.push(name);
        }
    }
    let index = file.join("index.html");
    let asked = if folder { &index } else { &file };
    let real = confined(output, asked, trust).ok()?;
    if let (Ok(there), Ok(asked)) = (real.strip_prefix(output), asked.strip_prefix(output))
        && there != asked
        && there.to_string_lossy().to_lowercase() == asked.to_string_lossy().to_lowercase()
    {
        return None;
    }
    match real.is_file() {
        true => Some(Served::File(real)),
        false => (!folder && index.is_file()).then_some(Served::Folder),
    }
}

/// `%XX` decoded; none if that is not UTF-8, or a `%` is not followed by
/// two digits (which servers refuse).
fn decode(name: &str) -> Option<String> {
    let mut parts = name.split('%');
    let mut out = parts.next()?.as_bytes().to_vec();
    for p in parts {
        let hex = p.get(..2).filter(|h| h.bytes().all(|b| b.is_ascii_hexdigit()))?;
        out.push(u8::from_str_radix(hex, 16).ok()?);
        out.extend(&p.as_bytes()[2..]);
    }
    String::from_utf8(out).ok()
}

/// What a build of a site reads, for a program that builds it again when
/// something of it changes ([`Site::watched`]).
#[derive(Clone, Debug, Default)]
pub struct Watched {
    /// The site's directory, and the files and directories elsewhere that
    /// the config names or a page includes.
    roots: Vec<PathBuf>,
    /// What builds write: the outputs, the cache.
    made: Vec<PathBuf>,
}

impl Watched {
    /// The directories to watch where the system watches a whole tree at
    /// once: each with all below it (`true`), or by itself, holding a file
    /// elsewhere (its folder, as a program saving it puts a new file in its
    /// place). One reached by a link is not among them.
    pub fn trees(&self) -> Vec<(PathBuf, bool)> {
        let of = |r: &PathBuf| match r.is_dir() {
            true => Some((r.clone(), true)),
            false => r.parent().filter(|p| p.is_dir()).map(|p| (p.into(), false)),
        };
        self.roots.iter().filter_map(of).collect()
    }

    /// The directories to watch where the system watches one at a time:
    /// those of [`Watched::trees`] and each one below them that
    /// [`Watched::concerns`] a build.
    pub fn directories(&self) -> Vec<PathBuf> {
        let (mut all, mut todo) = (Vec::new(), Vec::new());
        for (dir, whole) in self.trees() {
            if whole { &mut todo } else { &mut all }.push(dir);
        }
        while let Some(dir) = todo.pop() {
            let entries = std::fs::read_dir(&dir).into_iter().flatten().flatten();
            let dirs = entries.filter(|e| e.file_type().is_ok_and(|t| t.is_dir()));
            todo.extend(dirs.map(|e| e.path()).filter(|p| self.concerns(p)));
            all.push(dir);
        }
        all.sort();
        all.dedup();
        all
    }

    /// Whether a build may come out otherwise after a change at `path`: not
    /// of a hidden file or of what builds write, nor of a file beside one
    /// elsewhere.
    pub fn concerns(&self, path: &Path) -> bool {
        let below = |r: &PathBuf| path.strip_prefix(r).is_ok_and(shown);
        !self.made.iter().any(|m| path.starts_with(m)) && self.roots.iter().any(below)
    }
}

/// Whether no name of `path` is hidden.
fn shown(path: &Path) -> bool {
    let hidden = |c: Component| c.as_os_str().as_encoded_bytes().starts_with(b".");
    !path.components().any(hidden)
}

impl Site {
    /// The path the site is under where it is served, by its `url`: `/`,
    /// or `/base/` of `https://example.org/base`.
    pub fn base(&self) -> String {
        let site = self.config.site.url.split_once("://").map_or("", |u| u.1);
        match site.split_once('/').map_or("", |p| p.1).trim_matches('/') {
            "" => "/".into(),
            // (as a browser asks for it: ASCII, encoded)
            p => {
                p.chars().fold("/".to_string(), |url, c| match c.is_ascii() {
                    true => url + &encode(c.encode_utf8(&mut [0; 4])),
                    false => (c.encode_utf8(&mut [0; 4]).bytes()).fold(url, |u, b| u + &format!("%{b:02X}")),
                }) + "/"
            }
        }
    }

    /// What to watch, as the config is and by what the pages included in
    /// the last build (ask again after a build).
    pub fn watched(&self) -> Watched {
        let c = &self.config;
        let theme = c.site.theme.iter().filter(|_| self.builtin.is_none());
        let named = (theme.map(|t| self.root.join(t)))
            .chain(c.files.keys().chain(c.media.keys()).map(|d| self.root.join(d)));
        let includes = self.index.sources.values().flat_map(|s| &s.includes);
        let mut roots: Vec<PathBuf> = named
            .filter_map(|p| confined(&self.root, &p, self.trust).ok())
            .chain(self.citeproc.iter().flatten().cloned())
            .chain(includes.map(|i| PathBuf::from(&i.0)))
            .chain(self.config_file.clone())
            // (what is in the site is watched with it, unless hidden there)
            .filter(|p| !p.strip_prefix(&self.root).is_ok_and(shown))
            .collect();
        roots.push(self.root.clone());
        roots.sort();
        roots.dedup();
        let mut made = vec![self.output.clone(), self.own_output.clone(), self.cache.clone()];
        made.retain(|m| *m != self.root);
        Watched { roots, made }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_a_url_names() {
        let tmp = tempfile::tempdir().unwrap();
        let out = paths::real(tmp.path()).unwrap().join("out");
        for f in [
            "index.html",
            "a/index.html",
            "a b/é.png",
            "bare/x.txt",
            ".well-known/x",
        ] {
            std::fs::create_dir_all(out.join(f).parent().unwrap()).unwrap();
            std::fs::write(out.join(f), f).unwrap();
        }
        std::fs::write(out.with_file_name("secret"), "").unwrap();
        let at = |p: &str| served(&out, Trust::Untrusted, p);
        let file = |f: &str| Some(Served::File(out.join(f)));
        assert_eq!(at(""), file("index.html"));
        assert_eq!(at("a/"), file("a/index.html"));
        assert_eq!(at("a/index.html"), file("a/index.html"));
        assert_eq!(at("a"), Some(Served::Folder));
        assert_eq!(at("a%20b/%C3%A9.png"), file("a b/é.png"));
        assert_eq!(at(".well-known/x"), file(".well-known/x"));
        for none in [
            "b",
            "bare",
            "bare/",
            "index.html/",
            "A/",
            "A/index.html",
            "/",
            "//a",
            "a//index.html",
            "../secret",
            "a/../index.html",
            "%2e%2e/secret",
            "..%2fsecret",
            "a%2findex.html",
            "./index.html",
            "a%00",
            "a%",
            "a%2",
            "a%+1",
            "%ff",
            r"..\secret",
            r"a\index.html",
            "C:/x",
            "C:",
            "nul",
            "a/con.txt",
            "a./",
            "index.html::$DATA",
            "//server/share",
        ] {
            assert_eq!(at(none), None, "{none}");
        }
    }

    #[test]
    fn a_change_that_concerns_a_build() {
        let tmp = tempfile::tempdir().unwrap();
        let top = paths::real(tmp.path()).unwrap();
        let (site, near) = (top.join("site"), top.join("near"));
        for d in [
            "site/a/b",
            "site/.git/x",
            "site/output/a",
            "near/deep",
            "theme/assets",
        ] {
            std::fs::create_dir_all(top.join(d)).unwrap();
        }
        std::fs::write(near.join("part.md"), "").unwrap();
        let w = Watched {
            roots: vec![site.clone(), near.join("part.md"), top.join("theme")],
            made: vec![site.join("output"), top.join("cache")],
        };
        let mut dirs = vec![
            near.clone(),
            site.clone(),
            site.join("a"),
            site.join("a/b"),
            top.join("theme"),
            top.join("theme/assets"),
        ];
        dirs.sort();
        assert_eq!(w.directories(), dirs);
        for yes in [
            "site/new.md",
            "site/a/b/c/d.md",
            "near/part.md",
            "theme/page.html",
        ] {
            assert!(w.concerns(&top.join(yes)), "{yes}");
        }
        for no in [
            "site/.git/index",
            "site/a/.x.swp",
            "site/output/a/i.html",
            "near/other.md",
            "cache/i",
        ] {
            assert!(!w.concerns(&top.join(no)), "{no}");
        }
    }
}
