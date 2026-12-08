---
title: Filters
description: The code a site runs, named in its parasite.toml.
---

A site lists the filters it may use in `[filters.NAME]`, in the order they run. A filter
is code from something you installed, never a path in the site: Python, a function
taking and returning a panflute document named as an importable `module:function`; or
Lua, by name, found where packages install Lua filters (the environment's
`share/pandoc/filters/`, as pandoc-forge's packages do) or in pandoc's user data
directory.

```toml
[filters.amsthm]
lua = "amsthm"
default = true

[filters.pannb]
python = "pannb:main"
inputs = ["ipynb"]
default = true

[filters.texp]
python = "texp.panflute_filter:main"
```

| key | meaning |
|---|---|
| `python` | the function, `module:function` |
| `lua` | the Lua filter's name (`amsthm` is `amsthm.lua`) |
| `at` | `"read"` (the default): after reading, for every output; `"render"`: for an output whose profile names it in its `filters`, or of a document that names it; `"pre-render"`: the same, but before the output's other render filters (the theme's), in a pandoc call of its own that tells a Lua filter the output's `FORMAT` (`html`, `latex`, `revealjs`), as Quarto runs a filter `at: pre-ast` |
| `inputs` | a read filter for these input formats only (extensions without the dot) |
| `default` | a read filter runs on every document |

A document chooses among them with Quarto's key, by name:

```yaml
filters: [texp, -pantable]
```

turns `texp` on and `pantable` (a default) off. A name the site does not list fails that
page, with a message saying where to add it. A Quarto document's path, alone or as
`{path: …, at: …}`, is a name like any other: it runs only if the site lists it under
that name (`[filters."../x.lua"]` with `lua = "./x.lua"`), when the site says (its `at`,
not the document's). The filters run in the site's order, not the document's, so two
documents with the same filters run them the same way.

A site's own Lua filter (`lua = "./x.lua"`, with `[site] local-code = true`) runs in its
source's folder, as Quarto runs filters, so a file it opens is the page's.

Read filters run after pandoc's own (the `--filter` and `--citeproc` of
`[read] options`), Lua ones in a pandoc call of their own. A Lua render filter runs in
the call that writes the output, after the Python ones, so that `FORMAT` is the
output's.

para.site's own: `lightgallery-from-dir` (read: a gallery from a folder of photos),
`lightgallery` and `mathjax-bold-ell` (render: MathJax has no bold ℓ, so
`\mathbf{\ell}` is written `\pmb{\ell}` in HTML).

pandoc's JSON filters (pandoc-crossref) and citeproc are pandoc options: put them in
`[read] options`. Without `[site] local-code = true`, `--filter` takes `pandoc-crossref`
alone, by its name, as installed outside the site. WebAssembly filters are planned.

# From other tools

Each has its own key for a document's filters; para.site reads none of them yet:

| tool | key |
|---|---|
| Quarto | `filters:`, names or paths, with `at:` for the stage |
| panflute | `panflute-filters:`, with `panflute-path:` |
| panzer | `style:`, naming a set of filters defined elsewhere |
| pandocomatic | `pandocomatic_:` |
