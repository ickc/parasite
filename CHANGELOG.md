# Changelog

`para`'s numbered releases. Tags up to `v0.4.3` are the Python generator this
repository held before (`pandoc-para` on PyPI), a different program.

## Unreleased

- A site opened while another `para` previews it on the same cache no longer
  fails that preview (its theme's templates were deleted and written again).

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
