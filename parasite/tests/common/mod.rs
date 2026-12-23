//! What the tests of several systems share.

#![allow(dead_code)] // (each test file uses its own)

use std::path::{Path, PathBuf};

/// A link at `at` to `to`, as a site could hold one. False, the test to be
/// left out, only where Windows gives this user no privilege to make one.
pub fn symlink(to: impl AsRef<Path>, at: impl AsRef<Path>) -> bool {
    let (to, at) = (to.as_ref(), at.as_ref());
    #[cfg(unix)]
    std::os::unix::fs::symlink(to, at).unwrap();
    #[cfg(windows)]
    {
        use std::os::windows::fs::{symlink_dir, symlink_file};
        let made = match to.is_dir() {
            true => symlink_dir(to, at),
            false => symlink_file(to, at),
        };
        // ERROR_PRIVILEGE_NOT_HELD
        if made.as_ref().is_err_and(|e| e.raw_os_error() == Some(1314)) {
            eprintln!("skipped: no privilege to make a symbolic link");
            return false;
        }
        made.unwrap();
    }
    true
}

/// `path` resolved, as the library gives a path: on Windows without the
/// `\\?\` that `canonicalize` puts in front.
pub fn real(path: &Path) -> PathBuf {
    let real = path.canonicalize().unwrap();
    match real.to_str().and_then(|s| s.strip_prefix(r"\\?\")) {
        Some(plain) => plain.into(),
        None => real,
    }
}

/// `path` from the directory `root`, `/`-separated.
pub fn from(root: &Path, path: &Path) -> String {
    let rest = path.strip_prefix(root).unwrap();
    let names: Vec<_> = rest.iter().map(|n| n.to_str().unwrap()).collect();
    names.join("/")
}
