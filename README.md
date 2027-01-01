# para.site

A static site generator on pandoc, in Rust. The library is the
crate `parasite`, the command `para`. pandoc runs in process through
[libpandoc](https://github.com/ickc/libpandoc) (by
[libpandoc-rs](https://github.com/ickc/libpandoc-rs)), or, for a site you
have not trusted, inside libpandoc's WebAssembly build, which sees only the
site.

**How to use it: <https://ickc.github.io/parasite>** (its sources are in
`docs/`). The specification is `DESIGN.md`.

Up to v0.4.3 this repository was the Python generator (`pandoc-para` on PyPI,
BSD-3-Clause, tag `v0.4.3`), which this one succeeds; its `parasite.toml` was
another. The first two weeks of this one were in another repository, now
private: `ickc/parasite-rs#N` in a commit's message is a pull request there.

## What it does

- **pandoc first**: pandoc's Markdown, its options, its Lua filters and its
  template language; no second template language.
- **Incremental**: a site is a graph of pure functions; a build runs what
  changed, and one more page costs the same in a site of 10 pages as in one
  of 1,000.
- **Valid XHTML5**: every page it writes parses as XML; `para check` says
  where one does not, and with `--links` which links lead nowhere in the
  site.
- **Untrusted by default**: a site directory you have not trusted (`para
  trust DIR`) is built with pandoc in a directory sandbox, its reads kept
  inside the site, of its own filters only the wasm ones run, and no program
  started.
- **Many outputs from one source**: HTML pages, slidy and reveal.js decks,
  PDFs by LaTeX or Typst (trusted sites), per page or per collection.
- **Blogs and documentation**: collections, listings by year, tags and
  categories (an overview of each listing every term's posts), an RSS
  feed, sitemaps; listings inside a page (a list, a
  table, or a pandoc template of the site's); a bar and sidebars, filled
  from a directory and fetched once rather than written into every page;
  previous and next links; aliases; folder metadata; translations, written
  by hand or converted by OpenCC; notebooks, read as stored; galleries,
  a folder's pictures as a grid of links, opened in a lightbox with
  script.
- **Search and a post graph**: Pagefind linked in as a library, and a
  graph of the posts' links and shared sources drawn by paragraphic's
  viewer.
- **Filters**: pandoc-xref built in (numbered figures, tables, equations and
  theorems, and references to them), wasm filters, Lua filters and external
  JSON filters (the last two for trusted sites), and citeproc.
- **Two built-in themes**: `para` (small, no framework, light and dark; the
  default) and `ink` (para's page in black and white), both tested for
  accessibility (WCAG 2 AA), and a site may carry its own.

Some of Quarto's spellings are read too (callouts, `.panel-tabset`,
`{{< include >}}`, `fig-alt`, `listing:`, `_metadata.yml`). They are there
for sites that come from it, and may go in any release before 1.0
(`DESIGN.md`, "Quarto compatibility").

## Install

Linux x86_64 and aarch64 and macOS 15 or later, Intel and Apple silicon
(libpandoc's library is built for 15). On Linux there are two builds, and the
installer takes the one for the system's C library:

- `linux-64`, `linux-aarch64`, for glibc 2.28 or later: RHEL and AlmaLinux 8,
  Debian 10, Ubuntu 20.04, or later. They use the system's zlib, GMP and
  libstdc++, which those systems' images have.
- `linux-64-musl`, `linux-aarch64-musl`, for Alpine and the like only: a
  program for musl, which does not run on a glibc system. Alpine needs
  libraries its base does not have, and the installer needs `curl`:

  ```sh
  apk add curl gmp libstdc++
  ```

```sh
curl -fsSL https://raw.githubusercontent.com/ickc/parasite/main/scripts/install | sh -s -- ~/.local/opt/para
~/.local/opt/para/bin/para --version     # para 0.6.0 (the commit it was built from)
```

`scripts/install [DIR [RELEASE]]` downloads the release's tarball for the
platform (`para-linux-64.tar.gz`, `para-linux-64-musl.tar.gz`,
`para-osx-arm64.tar.gz` and the like, about 75 MB) and its `SHA256SUMS`, checks one against the other, and puts
the whole tree in `DIR` (default `~/.local/opt/para`) in one swap; the
command is `DIR/bin/para`, which can be linked from a directory on `PATH`.
`DIR` must be absent, empty or an earlier install. Running it again
updates. It needs `curl`, `tar`, and `sha256sum` or `shasum`. A download
that fails in a way that may pass (a 5xx answer, a connection refused,
dropped or timed out) is tried again twice, 5 and 10 s later; any other
failure (a 404) stops it at once.

**Windows** (x86_64, Windows 10 or later): download, check, unpack and put
`bin` on `PATH`. In PowerShell:

```powershell
$url = "https://github.com/ickc/parasite/releases/latest/download"
curl.exe -fL -O "$url/para-win-64.tar.gz" -O "$url/SHA256SUMS"
$sum = (Get-FileHash para-win-64.tar.gz).Hash.ToLower()
Select-String -Quiet -SimpleMatch "$sum  para-win-64.tar.gz" SHA256SUMS   # True
mkdir "$env:LOCALAPPDATA\Programs\para"
tar -xzf para-win-64.tar.gz -C "$env:LOCALAPPDATA\Programs\para"
```

Then add `%LOCALAPPDATA%\Programs\para\bin` to your `PATH` ("Edit
environment variables for your account" in the Start menu). To update,
delete the folder and unpack the new tarball in its place.

The tarball holds `bin/para` (default features; on Windows `bin/para.exe`
with `bin/pandoc.dll` beside it), libpandoc's shared library in `lib/`,
`share/libpandoc/libpandoc.wasm` (for untrusted sites, found from where
`para` is, so the tree can be moved: `share/libpandoc/` beside the `bin`
that holds it, and on Windows also `PREFIX\share\libpandoc\` for a
`PREFIX\Library\bin\para.exe`, a conda environment's layout;
`LIBPANDOC_WASM` names another), and `share/doc/para/` (`LICENSE.md`,
`THIRD-PARTY-NOTICES.txt`: the Rust crates linked in and the web assets
compiled in, each with its licence text; libpandoc's `libpandoc-COPYING.md`
and notices, with the pointer to its source; and `BUILDINFO`: the commit,
the run that built it, and the libpandoc files it holds by checksum). The
programs a site may start (`pixi.toml`) are not in it.

**Releases.** The installer takes the newest numbered release. Before 1.0 any
may change what a site says or how it looks (`CHANGELOG.md`), so a site can
pin one, by fetching the installer at its tag and naming it:

```sh
curl -fsSL https://raw.githubusercontent.com/ickc/parasite/v0.6.0/scripts/install | sh -s -- ~/.local/opt/para v0.6.0
```

`continuous` is the newest build of `main`, replaced on every push once CI has
passed: for trying a change before its release, and it may break. `para
--version` and `BUILDINFO` say which commit it is:

```sh
curl -fsSL https://raw.githubusercontent.com/ickc/parasite/main/scripts/install | sh -s -- ~/.local/opt/para continuous
```

**In a site.** The sites built with `para` share one install per machine,
at the installer's default directory, and call it there: a pixi task of
the site's installs it (and, run again, updates it), and its tasks run
`$HOME/.local/opt/para/bin/para`, so nothing of `para`'s is in the site:

```toml
[tasks]
para-install = "curl -fsSL https://raw.githubusercontent.com/ickc/parasite/main/scripts/install | sh"
build = "$HOME/.local/opt/para/bin/para build"
```

**In GitHub Actions**, the same line, the cache directories kept between
runs (`~/.cache/para`, the build cache, so that a run builds what changed
since the last; and `~/.cache/wasmtime`, where libpandoc.wasm is compiled
once, for an untrusted build; on macOS they are under `~/Library/Caches`),
and `para trust` where the site runs its own filters or programs
(`DESIGN.md`, "Trust"):

```yaml
- uses: actions/cache@v4
  with:
    path: |
      ~/.cache/para
      ~/.cache/wasmtime
    key: para-${{ runner.os }}-${{ github.sha }}
    restore-keys: para-${{ runner.os }}-
- name: para
  run: |
    curl -fsSL https://raw.githubusercontent.com/ickc/parasite/main/scripts/install | sh
    echo "$HOME/.local/opt/para/bin" >> "$GITHUB_PATH"
- run: para trust .        # only a site that runs its own filters or programs
- run: para build
```

**An output that is a symbolic link.** An untrusted site's output
directory that is a link (to a checkout of a pages branch, say) is refused
unless the output is named on the command line, the builder's choice
rather than the site's: `para build -o output` (`DESIGN.md`, "Trust"). A
trusted site's is followed.

**Verifying.** The installer's checksum catches a download cut short or a
release caught half-replaced (run it again), not a release replaced on
purpose, as `SHA256SUMS` comes from the same place. Each tarball and
`SHA256SUMS` has a build provenance attestation, made by this repository's
workflow from the commit it names:

```sh
gh attestation verify para-linux-64.tar.gz -R ickc/parasite
```

## Build and run

Rust 1.97 or later. Building needs libpandoc 1.20 or later, found as
libpandoc-rs finds it (`LIBPANDOC_PREFIX`, an unpacked release; see its
README, "Finding libpandoc"), and `libpandoc.wasm` for untrusted sites
(`LIBPANDOC_WASM`). `scripts/ci-local` fetches both from libpandoc's
release `v0.1.1` into `.libpandoc/` when they are unset (it needs the
GitHub CLI, `gh`; on Windows, Git's bash), its musl build on Alpine, where
`para` is linked dynamically (`.cargo/config.toml`). On Windows libpandoc's
`bin` must be on `PATH` to run what was built, and `bash scripts/test` sees to
it. On a Linux whose libstdc++ is older than GCC 13's (Ubuntu 22.04), the
linker asks for a symbol libpandoc's library names and never loads:
`RUSTFLAGS="-C link-arg=-Wl,--allow-shlib-undefined"`.

```sh
cargo build --release
para build [DIR] [--sandbox] [-o OUTPUT] [--config FILE] [-j N]  # untrusted unless `para trust DIR`
para serve [DIR] [--port N]                               # see it in a browser as you write (DESIGN, "Serving")
para check [DIR] [--all] [--links]                        # every page built parses as XML; its links lead somewhere
para preview PAGE [DIR] [-o FILE]                         # PAGE's HTML, as built, building nothing
para trust [DIR]                                          # build DIR trusted from now on
para untrust [DIR]
```

A site is a directory with a `parasite.toml`: every key is in
`docs/reference.md` (a test holds it to `parasite/src/config.rs`), its reasons
in `DESIGN.md`. The smallest one for a new site:

```toml
[site]
title = "My site"

[read]
from = "pfm"
```

`from` is the Markdown the pages are written in. `pfm` is pandoc's Markdown
on CommonMark's rules, read by [pandadown](https://github.com/ickc/pandadown),
and what a new site should use; `pandadown:gfm` and `pandadown:commonmark_x`
are pandadown's too. Any reader of pandoc's can be given
(`markdown+emoji`), and without `from` it is pandoc's `markdown`. A page
can name its own in its front matter (`from: pfm`).

`-j N` (`--jobs`) runs N threads; else `[build] jobs` in the config; else
the processors the process may use (Rust's `available_parallelism`: the
CPU affinity, and a cgroup's CPU quota on Linux). `para build` ends with a
line counting what it did, among them `images made N, copied M`: the
image copies made by decoding (none when nothing changed) and copied into
the output.

### Images

An image a Markdown page shows (`![alt](photo.jpg)`), a local still JPEG
or PNG at least 800 pixels wide, gets smaller copies beside it in the
output (`photo.480w.1a2b3c4d5e.jpg`: the width, and a hash of the image
and the settings), named in a `srcset` with a `sizes` for where it is
(the text, a figure, a gallery); every such image gets its `width` and
`height` (as shown: its EXIF orientation applied) and `loading="lazy"`.
The copies are made once and kept in the site's cache: a build with no
image changed decodes nothing. A page's preview image (`image:` in the
front matter, the Open Graph image) is its 1200-pixel copy. GIFs, SVGs,
other formats, remote images and raw HTML's `<img>` are left as they are.
An image over 200 million pixels is not decoded: an error names it.

```toml
[images]
resize = true            # off: every image as it is (with its size and lazy loading)
avif = false             # AVIF copies too, in a <picture>: see below
widths = [480, 800, 1200, 1600]   # the copies' widths, ascending; narrower than the second: left as it is
jpeg-quality = 80        # 1–100
avif-quality = 60        # a JPEG's AVIF, 0–100 (libavif's; 4:2:0)
avif-png-quality = 80    # a PNG's AVIF, 0–100 (4:4:4, its transparency kept)
avif-speed = 6           # libaom's, 0 (slowest, smallest) to 10

[images.sizes]           # instead of the theme's `sizes`, for a site's own theme
body = "(max-width: 50rem) 100vw, 48rem"
figure = "…"
gallery = "…"
card = "(max-width: 40rem) 100vw, 20rem"   # a listing's card (below)

[build]
jobs = 8                 # threads; `-j N` overrides
```

A copy is never wider than the image, and an author's `{width=300px}`
stops the copies at twice that. A JPEG stays a JPEG and a PNG a PNG (its
transparency kept), each with its metadata dropped, its colour profile
converted to sRGB.

**AVIF** needs libavif (1.x, SONAME 16) with libaom where the site is
built: para.site loads the library when a build starts, from the system's
library path or `$CONDA_PREFIX/lib` (pixi's or conda's environment), and
starts no program. With pixi, the site's `pixi.toml`:

```toml
[dependencies]
libavif = "*"
aom = "*"
```

On Alpine it is the system's: `apk add libavif`, which brings libaom (conda's
libraries are built for glibc and do not load on musl, so neither do the
programs `pixi.toml` declares).

Without them, `avif = true` gives one warning and JPEG and PNG copies
alone. A JPEG's AVIF copies are 4:2:0 at `avif-quality`; a PNG's (a plot, a
screenshot) are 4:4:4, so thin coloured lines and text stay sharp, with
its transparency, at `avif-png-quality`: at 80, no visible loss, and a
fifth to a half of the PNG copies' bytes up to 800 pixels (measured on
plots and screenshots, DESIGN, "Images"); a plot of few colours, which
PNG compresses well, can weigh more as AVIF at 1600 pixels and over. The preview image's URL (Open Graph, the feed) is
never AVIF. AVIF is slow to make: a build of photographs' copies takes
some 28 times as long with it (DESIGN, "Images"), once.

**A listing's cards.** A template that shows a listing's newest posts as
cards with their preview (`$for(grid)$`; the `para` and `ink` themes show
none) gets, besides `$grid.image$` (the 1200-pixel copy), the card's
`image-srcset` (the copies up to 1200 pixels), `image-avif` (the same in
AVIF, with `avif = true`), `image-sizes` (`[images.sizes] card`, by
default the column of `para` or `ink`, else `100vw`), and `image-width`
and `image-height` (the image's, as shown), each absent when there is
none:

```html
$if(grid.image-avif)$<picture><source type="image/avif" srcset="$grid.image-avif$" sizes="$grid.image-sizes$" />$endif$<img src="$grid.image$"$if(grid.image-srcset)$ srcset="$grid.image-srcset$" sizes="$grid.image-sizes$"$endif$ alt="" loading="lazy" />$if(grid.image-avif)$</picture>$endif$
```

`width="$grid.image-width$" height="$grid.image-height$"` reserve the
card's space before the image loads; with them the style sheet needs
`height: auto` (or its own `aspect-ratio`) for the image.

Cargo features of `parasite`: `subprocess` (anything that starts a
process: external filters, a PDF engine, pdf2svg; chosen by `para`),
`search` (Pagefind), `opencc` (pages converted into another script) and
`avif` (libavif loaded at run time), the last three on by default. Without
one, a site asking for it gets one warning and the rest is built.

The programs para.site may start are declared in `pixi.toml`, with their
hashes in `pixi.lock`: pdf2svg, pandoc-crossref (built for libpandoc's
pandoc) and Typst. `pixi install`, then put `.pixi/envs/default/bin` on
`PATH` to build sites that use them. A PDF profile's LaTeX is the system's.
Building and testing para.site needs none of them; its `avif` environment
(libavif and libaom, libraries) is what `scripts/ci-local` tests AVIF
with.

## Test

```sh
scripts/ci-local
```

runs the format check, clippy (`scripts/clippy`) and the tests
(`scripts/test`), with the default features and without any (the build
without `subprocess` keeps compiling). Tests that need a program the machine
lacks (LaTeX) skip that part. CI (`.github/workflows/ci.yml`) runs the same
script on Linux x86_64, and `scripts/clippy` and `scripts/test` on Linux
aarch64, macOS and Windows.

The accessibility test of the built-in themes (axe-core, WCAG 2 A and AA,
light and dark, every focus stop, on `scripts/a11y/site` built with each
theme) needs podman and Playwright's image
(`mcr.microsoft.com/playwright:v1.65.1-noble`), and the network once, for
`npm ci` and for the `para` theme's fonts from font.kolen.dev (kept in
`target/a11y/fonts` and served to the browser from there, which has no
network). It is not part of `scripts/ci-local`:

```sh
scripts/a11y/run                          # the fixture, both themes
scripts/a11y/run target/x/index.html      # and built pages under target/
A11Y_ALL=1 A11Y_SHOTS=1 scripts/a11y/run  # every element; screenshots in target/a11y/shots
```

`para serve` with browsers (WebKit and Chromium: the page reloads after an
edit and shows a failed build's message) is `scripts/serve/run`, with the
same image and `scripts/a11y/run`'s npm packages. Neither is it part of
`scripts/ci-local`.

## Licence

Copyright (C) 2026 Kolen Cheung. The source is under the GNU General Public
License, version 2 or (at your option) any later version (`LICENSE.md`), the
licence of pandoc and of libpandoc, except three copies of other projects
kept as data and written into the sites that use them:

- paragraphic's viewer (`parasite/src/theme/paragraphic/`, written into a
  site with the post graph) is BSD-3-Clause, as its `LICENSE` and its files'
  headers state;
- reveal.js 6.0.2 (`parasite/src/theme/revealjs/`, written into a site with
  a reveal.js deck) is MIT, as its `LICENSE` and its files' headers state;
- PhotoSwipe 5.4.4 (`parasite/src/theme/photoswipe/`, written into a site
  with a gallery) is MIT, as its `LICENSE` and its files' headers state.

The built-in themes' templates derive from pandoc's (BSD-3-Clause): see
each theme's README. A released binary also links
crates under the Apache License 2.0, which combines with version 3 of the
GPL and not with version 2: the binary as a whole is distributed under
version 3 or later.

The release's `share/doc/para/THIRD-PARTY-NOTICES.txt` lists the crates the
binary links and the assets above, each with its licence: it is made by
`scripts/notices` (`cargo-about`; `about.toml` lists the licences accepted,
and a new one fails the build until it is read and added; `scripts/ci-local`
checks it when `cargo-about` is installed).
