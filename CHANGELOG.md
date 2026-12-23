# Changelog

`para`'s numbered releases. Tags up to `v0.4.3` are the Python generator this
repository held before (`pandoc-para` on PyPI), a different program.

## Unreleased

- A site opened while another `para` previews it on the same cache no longer
  fails that preview (its theme's templates were deleted and written again).
- Linux binaries for glibc 2.28 or later (they needed 2.35), and builds for
  musl (`linux-64-musl`, `linux-aarch64-musl`: Alpine and the like only).
  `scripts/install` chooses by the system's C library.
- Binaries for Linux on x86-64 and aarch64, macOS 15 or later on Intel and
  Apple silicon, and Windows on x86-64. A site builds the same on each.
  (On Windows a tag, category or alias that no file there can be named,
  `a:b`, is an error naming it.)
- The tarball's command, `bin/para`, is the program itself (no launcher, no
  `libexec/`): it finds `libpandoc.wasm` from where it is.
- An external filter that is a script without the execute bit is run by the
  interpreter of its extension, as pandoc does.
- AVIF on macOS no longer looks for libavif in the working directory.
- An app's web view running pandoc sees an untrusted site reached through a
  link (macOS's temporary folders): the library names the directory both ways.

## 0.5.0

The first release of `para`, the Rust generator. An alpha: before 1.0,
anything may change.

- pandoc in process, through libpandoc v0.1.0, or for a site you have not
  trusted, in libpandoc's WebAssembly build, which sees only the site.
- Incremental builds, pages that are valid XHTML5, and `para check`.
- HTML pages, slidy and reveal.js decks, PDFs by LaTeX or Typst; blogs and
  documentation with listings, feeds, search and a post graph.
- Two built-in themes, `para` and `ink`.
- Wasm, Lua and external JSON filters, and citeproc.
- Binaries for Linux on x86-64 (glibc 2.35 or later) and macOS on Apple
  silicon.

The manual: <https://ickc.github.io/parasite>.
