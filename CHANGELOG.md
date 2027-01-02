# Changelog

`para`'s numbered releases. Tags up to `v0.4.3` are the Python generator this
repository held before (`pandoc-para` on PyPI), a different program.

## Unreleased

- libpandoc v0.2.0: what the files a page includes may add to it is bounded
  (20 MB in all, a notebook's images not counted), in a site that is not trusted
  too; a file included with `encoding="GBK"`, or another name the system knows,
  is read in it; and a filter is told the names of the files as the `pandoc`
  command tells it.
- pandadown's fix of a page that stopped the build, with `wrap: auto`.

## 0.7.0

- A row's head (`th` in a table's body) has the line of its row in the themes
  ink and para.
- On Windows, a `para.exe` in a conda environment's `Library\bin` finds
  libpandoc.wasm in the environment's `share\libpandoc\` too.
- libpandoc.wasm is looked for beside `para` only when the folder holding it
  is named `bin`, as in every release.
- pandoc-xref 0.4.0 is built in: `{ builtin = "pandoc-xref" }`, wherever a filter is named, numbers
  figures, tables, equations, listings, sections and theorems and the references
  to them, with nothing to install, in a site you have not trusted too.
- Filters are told how a page's sections are numbered. One of `[read]` was told
  that they are not, whatever the page said, and an external one nothing: so
  pandoc-xref as `{ wasm = … }` in `[read]` counted theorems within sections from
  0.1 on a page with `number-sections: true`. An external filter now has the
  writer's options in `PANDOC_WRITER_OPTIONS`, as libpandoc gives them.
- The library: `Site::warnings` says what opening the site left out from the
  opening on, no longer only after a build, and `Site::programs_left_out` names
  the programs left out that every HTML page has as filters.
- In a site that is not trusted, what a page of a few kilobytes can ask for is
  bounded: it has 100 listings at most, a table's fields each counted as one,
  100 galleries, 100 tags and 100 categories; more is the page's error.
- A glob with many stars (`contents`, `exclude`) no longer takes a time that
  grows with the power of their number.

## 0.6.0

- The bar's last entries that are icons alone (GitHub, a feed) stand at its
  right end, by the search. A site with a `[graph]` has its page's icon there
  too, before them, with no entry written; an entry of the bar for that page is
  shown instead, and `[graph] icon = false` leaves the icon out.
- A wasm or Lua filter installed in one of pandoc's data directories
  (`PANDOC_DATA_DIRS`, or a conda or pixi environment's `share/pandoc`) is
  named without a path: `{ wasm = "pandoc-xref" }`.
- `para serve`: see the site in a browser while you write it. It builds the
  site into a folder of its own (never the output), serves it to this computer
  only, and the page reloads after each change; a failed build's message is
  shown on the page.
- `para check --links`: the links that lead nowhere in the site, to a file or
  to an `id` in a page. Nothing is fetched.
- A page that can no longer be read (its metadata broken) stays in the output
  as it was last built, and the build is an error as before; it used to be
  removed until it was mended.
- `para build -o elsewhere` no longer reads Markdown files it finds in the
  configured `output` as pages.
- A photograph a camera stored turned (its EXIF orientation) opens in a
  gallery's lightbox at its right shape. Galleries' pages are read again once.
- The post graph's card, its enlarged view and its page have the theme's colours,
  so that they can be read in the dark, and pass axe's WCAG 2.2 AA checks. By the
  keyboard, the card's links are its lists, no longer the picture's dots too.
- A notebook's Markdown cells are one document for footnotes and link
  references: one may be used in a cell and defined in another. Pages are
  read again once.

## 0.5.1

- Windows: the first build of a site you have not trusted, which compiles
  pandoc's WebAssembly once for the computer, takes a third of the time (65 s
  for 208 s on 4 processors).
- libpandoc v0.1.1: the tabs of an included file are read as the main
  document's.

## 0.5.0

The first release of `para`, the Rust generator. An alpha: before 1.0,
anything may change.

- pandoc in process, through libpandoc v0.1.0, or for a site you have not
  trusted, in libpandoc's WebAssembly build, which sees only the site.
- Incremental builds, pages that are valid XHTML5, and `para check`.
- HTML pages, slidy and reveal.js decks, PDFs by LaTeX or Typst; blogs and
  documentation with listings, feeds, search and a post graph.
- Two built-in themes, `para` and `ink`.
- Wasm, Lua and external JSON filters, and citeproc. An external filter that
  is a script without the execute bit is run by the interpreter of its
  extension, as pandoc does.
- Binaries for Linux on x86-64 and aarch64 (glibc 2.28 or later, and builds
  for musl: Alpine and the like only), macOS 15 or later on Intel and Apple
  silicon, and Windows on x86-64. `scripts/install` chooses Linux's by the
  system's C library. A site builds the same on each. (On Windows a tag,
  category or alias that no file there can be named, `a:b`, is an error
  naming it.)

The manual: <https://ickc.github.io/parasite>.
