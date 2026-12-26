---
title: Filters
description: pandoc filters for every page, one output, or the pages that ask.
---

A filter is one of three kinds:

| | Runs in | Needs a [trusted](trust.md) site |
|---|---|---|
| `{ wasm = "f.wasm" }` | A WebAssembly sandbox with no files | no |
| `{ lua = "f.lua" }` | pandoc | yes |
| `{ external = "pandoc-crossref" }` | A program on `PATH`, or a path in the site | yes |

A wasm or Lua filter that is installed needs no path: `{ wasm = "pandoc-xref" }`
is `pandoc-xref.wasm`, looked for in the site's folder, then, as pandoc does,
in `filters/` of its data directories (`PANDOC_DATA_DIRS`, and `share/pandoc`
of a conda or pixi environment).

Say where each applies:

```toml
[read]                          # every page, every output
filters = [{ lua = "filters/dates.lua" }]

[profiles.html]                 # one output
filters = [{ external = "pandoc-crossref" }]

[filters]                       # for the pages that name it
diagrams = { external = "filters/diagrams.py", cwd = "page" }
```

```yaml
# in a page's front matter
filters: [diagrams]
```

They run in the order written: the read's, then the page's, then the
output's, then citations.

An external filter speaks pandoc's JSON, so any filter that works with
`pandoc --filter` works here. `cwd` says whether it runs in the site's folder
or the page's. A Lua filter finds its page's source as
`PANDOC_STATE.input_files[1]`.

A wasm filter can be written in Rust with
[panir](https://github.com/ickc/panir). It is the kind to prefer for a filter
you share: whoever uses it need not trust it with their files.

`para` sees when a filter's own file changes, but not the files a filter reads
by itself, nor a new version of a program of the same name. To rebuild after
such a change, delete the build cache (`~/.cache/para` on Linux,
`~/Library/Caches/para` on macOS, `%LOCALAPPDATA%\para` on Windows).
