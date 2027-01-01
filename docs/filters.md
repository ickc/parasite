---
title: Filters
description: pandoc filters for every page, one output, or the pages that ask.
---

A filter is one of four kinds:

| | Runs in | Needs a [trusted](trust.md) site |
|---|---|---|
| `{ builtin = "pandoc-xref" }` | `para` itself | no |
| `{ wasm = "f.wasm" }` | A WebAssembly sandbox with no files | no |
| `{ lua = "f.lua" }` | pandoc | yes |
| `{ external = "pandoc-crossref" }` | A program on `PATH`, or a path in the site | yes |

One filter is built in, [pandoc-xref](https://ickc.github.io/pandoc-xref/): it
numbers figures, tables, equations, listings, sections and theorems, and makes
`@fig:curve` a link that reads "Figure 1". It is the release of pandoc-xref that
the [changelog](https://github.com/ickc/parasite/blob/main/CHANGELOG.md) names;
for another, install that one and name it as `external` or `wasm`.

A wasm or Lua filter that is installed needs no path: `{ wasm = "pandoc-xref" }`
is `pandoc-xref.wasm`, looked for in the site's folder, then, as pandoc does,
in `filters/` of its data directories (`PANDOC_DATA_DIRS`, and `share/pandoc`
of a conda or pixi environment).

Say where each applies:

```toml
[read]                          # every page, every output
filters = [{ lua = "filters/dates.lua" }]

[profiles.html]                 # one output
filters = [{ builtin = "pandoc-xref" }]

[filters]                       # for the pages that name it
diagrams = { external = "filters/diagrams.py", cwd = "page" }
```

```yaml
# in a page's front matter
filters: [diagrams]
```

They run in the order written: the read's, then the page's, then the
output's, then citations.

Every filter is told the page's `number-sections` and `top-level-division`, as a
Lua filter of pandoc's is (`PANDOC_WRITER_OPTIONS`); an external or wasm filter
finds them in the environment variable of that name, as JSON
(`{"number-sections": true, …}`), which pandoc itself does not set.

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
