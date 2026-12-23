//! Paths, so that a site means the same on every system (DESIGN, "Paths").
//! What a site and its output name is `/`-separated; what is given to the
//! system is the system's. On Windows a name from a site may also mean a
//! drive, a server, a device or a stream: [`nameable`] and [`same_volume`]
//! refuse those before the system is asked about them.

use std::io;
use std::path::{Component, Path, PathBuf, Prefix};

/// `path` resolved, as [`Path::canonicalize`], but on Windows without the
/// `\\?\` it puts in front, where the plain form names the same file: pandoc
/// and the programs a site starts take the plain form, and Rust's own file
/// operations add `\\?\` again where a path is too long without it.
pub(crate) fn real(path: &Path) -> io::Result<PathBuf> {
    Ok(plain(path.canonicalize()?))
}

/// `\\?\C:\a` as `C:\a` and `\\?\UNC\server\share\a` as
/// `\\server\share\a`, unless a name in it can be written only in the
/// first form (`nul`, a name ending in a dot). Any other path as it is (and
/// every path elsewhere than on Windows, where none has such a prefix).
fn plain(path: PathBuf) -> PathBuf {
    let mut parts = path.components();
    let Some(Component::Prefix(prefix)) = parts.next() else {
        return path;
    };
    let head = match prefix.kind() {
        Prefix::VerbatimDisk(d) => format!("{}:", d as char),
        Prefix::VerbatimUNC(server, share) => match (server.to_str(), share.to_str()) {
            (Some(server), Some(share)) => format!(r"\\{server}\{share}"),
            _ => return path,
        },
        _ => return path,
    };
    let rest = parts.as_path();
    let odd = |c: Component| matches!(c, Component::Normal(n) if !n.to_str().is_some_and(nameable));
    if rest.components().any(odd) {
        return path;
    }
    let mut plain = std::ffi::OsString::from(head);
    plain.push(rest);
    plain.into()
}

/// The drive or share `path` is on (Windows), in one spelling; none
/// elsewhere, and for a path that names none.
fn volume(path: &Path) -> Option<String> {
    let Some(Component::Prefix(prefix)) = path.components().next() else {
        return None;
    };
    Some(match prefix.kind() {
        Prefix::Disk(d) | Prefix::VerbatimDisk(d) => format!("{}:", d.to_ascii_lowercase() as char),
        Prefix::UNC(server, share) | Prefix::VerbatimUNC(server, share) => format!(
            r"\\{}\{}",
            server.to_string_lossy().to_lowercase(),
            share.to_string_lossy().to_lowercase()
        ),
        _ => prefix.as_os_str().to_string_lossy().into_owned(),
    })
}

/// `path` after its drive or share.
fn after_volume(path: &Path) -> &Path {
    let mut parts = path.components();
    match parts.next() {
        Some(Component::Prefix(_)) => parts.as_path(),
        _ => path,
    }
}

/// Whether the resolved path `path` is `root` or in it, whichever of
/// Windows' two forms each is in.
pub(crate) fn inside(path: &Path, root: &Path) -> bool {
    volume(path) == volume(root) && after_volume(path).starts_with(after_volume(root))
}

/// Whether the system may be asked about `path`, one a site named (joined
/// to the site's directory `root`): on Windows, it is on `root`'s drive or
/// share (opening `\\server\x` connects to the server, and sends the
/// user's credentials) and every name in it is [`nameable`]. Always,
/// elsewhere. Whether it is inside `root` is for [`inside`] to say, once it
/// is resolved.
pub(crate) fn same_volume(root: &Path, path: &Path) -> bool {
    !cfg!(windows)
        || volume(path) == volume(root)
            && (after_volume(path).components())
                .all(|c| !matches!(c, Component::Normal(n) if !n.to_str().is_some_and(nameable)))
}

/// [`real`], if `path` is inside one of `roots` (resolved already); the
/// system is not asked about a path on another drive or share.
pub(crate) fn real_within(roots: &[PathBuf], path: &Path) -> Option<PathBuf> {
    if !roots.iter().any(|r| same_volume(r, path)) {
        return None;
    }
    let real = real(path).ok()?;
    roots.iter().any(|r| inside(&real, r)).then_some(real)
}

/// Whether `name`, one segment of a path of the site's or the output's,
/// names on this system one file of that name in its folder and nothing
/// else. Always, but on Windows: there `\` separates, `a:b` is a stream of
/// `a` or a drive, `nul` and its like are devices, the characters `<>"|?*`
/// are no file's, and a dot or a space at the end is dropped.
pub(crate) fn nameable(name: &str) -> bool {
    !cfg!(windows) || windows_name(name)
}

fn windows_name(name: &str) -> bool {
    let refused = |c: char| c < ' ' || r#"\/:<>"|?*"#.contains(c);
    !name.contains(refused) && !name.ends_with(['.', ' ']) && !device(name)
}

/// Whether Windows takes `name` for a device: `con`, `nul.txt`, `com1`.
fn device(name: &str) -> bool {
    let stem = name.split('.').next().unwrap_or_default();
    let stem = stem.trim_end_matches(' ').to_ascii_uppercase();
    let numbered = |p: &str| {
        let mut n = stem.strip_prefix(p).unwrap_or_default().chars();
        matches!((n.next(), n.next()), (Some('0'..='9' | '¹' | '²' | '³'), None))
    };
    matches!(
        stem.as_str(),
        "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$"
    ) || numbered("COM")
        || numbered("LPT")
}

/// `path` as text with `/` between its names (which Windows takes too).
pub(crate) fn slashed(path: &Path) -> String {
    let text = path.to_string_lossy();
    match cfg!(windows) {
        true => text.replace('\\', "/"),
        false => text.into_owned(),
    }
}

/// `path` as libpandoc.wasm names it: its sandbox mounts Windows' `C:\a`
/// at `/c/a` (libpandoc-rs). Elsewhere, the path itself.
pub(crate) fn guest(path: &Path) -> PathBuf {
    if !cfg!(windows) {
        return path.into();
    }
    let mut parts = path.components();
    match parts.next() {
        Some(Component::Prefix(prefix)) => match prefix.kind() {
            Prefix::Disk(d) | Prefix::VerbatimDisk(d) => {
                let drive = d.to_ascii_lowercase() as char;
                format!("/{drive}{}", slashed(parts.as_path())).into()
            }
            _ => slashed(path).into(),
        },
        _ => slashed(path).into(),
    }
}

/// The host's path that [`guest`] made `path` of; any other as it is.
#[cfg(feature = "webview")]
pub(crate) fn host(path: &str) -> PathBuf {
    if cfg!(windows)
        && let Some(rest) = path.strip_prefix('/')
        && let Some((drive, rest)) = rest.split_once('/').or(Some((rest, "")))
        && let [d] = drive.as_bytes()
        && d.is_ascii_alphabetic()
    {
        return format!("{}:/{rest}", *d as char).into();
    }
    path.into()
}

/// `from` renamed over `to`. Windows refuses while another process holds
/// `to` open without letting it be deleted (a virus scanner, an indexer, a
/// server): tried again for about a second.
pub(crate) fn rename(from: &Path, to: &Path) -> io::Result<()> {
    let mut wait = std::time::Duration::from_millis(10);
    loop {
        let done = std::fs::rename(from, to);
        // ERROR_ACCESS_DENIED, ERROR_SHARING_VIOLATION
        let held = |e: &io::Error| cfg!(windows) && matches!(e.raw_os_error(), Some(5 | 32));
        match done {
            Err(e) if held(&e) && wait.as_millis() < 500 && !to.is_dir() => {
                std::thread::sleep(wait);
                wait *= 2;
            }
            done => return done,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names_windows_takes_for_something_else() {
        for name in [
            "a.md",
            "con-text",
            "console",
            "nullable.md",
            "com10",
            "..a",
            "é ü.png",
            "a%3Ab",
        ] {
            assert!(windows_name(name), "{name}");
        }
        for name in [
            r"a\b",
            "a:b",
            "C:",
            "a.md::$DATA",
            "con",
            "NUL.txt",
            "aux .md",
            "Com1",
            "lpt¹",
            "CONIN$",
            "a.",
            "a ",
            ".. ",
            "a?b",
            "a*",
            "a<b",
            "a|b",
            "a\"b",
            "a\nb",
        ] {
            assert!(!windows_name(name), "{name:?}");
        }
        assert_eq!(nameable("a:b"), !cfg!(windows));
    }

    #[cfg(windows)]
    #[test]
    fn forms_of_a_windows_path() {
        let p = Path::new;
        assert_eq!(plain(p(r"\\?\C:\a\b").into()), p(r"C:\a\b"));
        assert_eq!(plain(p(r"\\?\UNC\server\share\a").into()), p(r"\\server\share\a"));
        // only the first form names these
        for kept in [r"\\?\C:\a\nul", r"\\?\C:\a.\b"] {
            assert_eq!(plain(p(kept).into()), p(kept));
        }
        assert!(inside(p(r"\\?\C:\site\a"), p(r"C:\site")));
        assert!(inside(p(r"c:\site\a"), p(r"C:\site")));
        assert!(!inside(p(r"D:\site\a"), p(r"C:\site")));
        assert!(!inside(p(r"C:\siteb"), p(r"C:\site")));

        let root = p(r"C:\site");
        for ours in [
            "a.md",
            r"sub\a.md",
            "sub/a.md",
            r"..\x",
            r"\x",
            r"C:\site\a",
            "C:a",
        ] {
            assert!(same_volume(root, &root.join(ours)), "{ours}");
        }
        for theirs in [
            r"D:\x",
            "D:x",
            r"\\server\share\x",
            "//server/share/x",
            r"\\?\UNC\server\share\x",
            r"\\.\pipe\x",
            r"\\?\GLOBALROOT\Device\x",
            "nul",
            "sub/con.md",
            "a.md:stream",
            "a.md::$DATA",
        ] {
            assert!(!same_volume(root, &root.join(theirs)), "{theirs}");
        }

        assert_eq!(guest(p(r"C:\Users\a b\x.md")), p("/c/Users/a b/x.md"));
        assert_eq!(guest(p(r"\\?\D:\x")), p("/d/x"));
        assert_eq!(slashed(p(r"a\b/c")), "a/b/c");
    }

    #[cfg(all(windows, feature = "webview"))]
    #[test]
    fn a_guest_path_back() {
        assert_eq!(host("/c/Users/x"), Path::new("C:/Users/x"));
        assert_eq!(host("/c"), Path::new("C:/"));
        assert_eq!(host("/etc/passwd"), Path::new("/etc/passwd"));
        assert_eq!(host("C:/x"), Path::new("C:/x"));
    }

    /// A file held open without sharing its deletion: the rename waits for
    /// it, and fails if it is never let go.
    #[cfg(windows)]
    #[test]
    fn a_rename_over_a_file_held_open() {
        use std::os::windows::fs::OpenOptionsExt as _;
        let dir = tempfile::tempdir().unwrap();
        let (from, to) = (dir.path().join("new"), dir.path().join("old"));
        std::fs::write(&from, "new").unwrap();
        std::fs::write(&to, "old").unwrap();
        let hold = || {
            std::fs::OpenOptions::new()
                .read(true)
                .share_mode(0)
                .open(&to)
                .unwrap()
        };
        let held = hold();
        assert!(rename(&from, &to).is_err());
        std::thread::scope(|s| {
            s.spawn(move || {
                std::thread::sleep(std::time::Duration::from_millis(100));
                drop(held);
            });
            rename(&from, &to).unwrap();
        });
        assert_eq!(std::fs::read_to_string(&to).unwrap(), "new");
    }
}
