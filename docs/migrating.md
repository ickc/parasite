---
title: Migrating
description: From para.site in Python, and from Quarto.
---

# From para.site in Python

Up to 0.4.3 this was a Python package, `pandoc-para` on PyPI, whose command was
`parasite`. It gets no more releases. Its
[last version](https://github.com/ickc/parasite/tree/v0.4.3) and its
documentation stay in the repository's history.

The sources stay as they are. `parasite.toml` keeps its name and is written
again, as its keys differ:

| Python | Now |
|---|---|
| `[[sources]]` | `[[collections]]` |
| `[feeds]`, `[sitemap] enabled` | `[site]` `feed` (RSS only), `sitemap` |
| `[listing] index-length`, `grid` | `[site]` `newest`, `grid` |
| `[navigation] navbar`, `sidebar`, `sidebars` | `[[nav]]`, `sidebar`, `[[sidebars]]` |
| `[resources]`, `[files]`, `[media.folders]` | `[files]`, `[media]` |
| `roots` | `[read] include-roots` |
| `local-code = true` | `para trust`, on your computer rather than in the site |
| `[hooks]` | Commands of your own, before or after `para build` |
| `parasite serve` | `para serve`, which leaves the output alone |
| `[check] links` | `para check --links`, for the links inside the site; a link checker of your own for the rest |
| Python filters by name | `{ external = "…" }`, a program reading pandoc's JSON |
| `themes`: `bootblog4`, `quarto` | `para`, `ink`, or a theme of your own |

Dates in the configuration use `YYYY-MM-DD` tokens rather than Python's `%Y`.

# From Quarto

`para` runs no code, and has its own configuration. Many pages need no change,
as these spellings of Quarto's are read:

- callouts, `.panel-tabset`, `.content-visible` and `.content-hidden` with
  `when-format`;
- `{{< include file.md >}}`, with `include-roots` set;
- ```` ```{mermaid} ````, `fig-alt`, equations and `@eq-` references;
- `format`, `listing`, `aliases`, `output-file` and `_metadata.yml`, for the keys
  in [front matter](front-matter.md);
- `.qmd` files, with `ext = [".qmd"]`.

They are there to make moving easier, and a release before 1.0 may drop any of
them, saying what to write instead.

Other cross-references (`@fig-`, `@tbl-`) are pandoc-xref's, which is
[built in](filters.md) and spells them `@fig:` and `@tbl:`, and other shortcodes have no counterpart.
