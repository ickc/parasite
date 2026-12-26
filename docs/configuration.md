---
title: The site's configuration
description: parasite.toml, by what you want to do.
---

`parasite.toml` is at the site's root, and says everything about the site. A
key `para` does not know is an error. This page goes by task; [every key](reference.md)
is listed separately.

# Where the pages are

With no `[[collections]]`, every Markdown file of the site is a page. To say
more, name the folders:

```toml
[[collections]]
dir = "pages"
exclude = ["drafts", "*.bak.md"]

[[collections]]
dir = "blog/posts"
out = "blog"
listed = true
```

`out` is where the pages go: here `blog/posts/a.md` is at `blog/a/`. A page
belongs to the collection whose folder is nearest to it.

# How they are read

```toml
[read]
from = "pfm"
bibliography = "references.bib"
csl = "style.csl"
```

`from` is the Markdown the pages are written in:

| | |
|---|---|
| `pfm` | pandoc's Markdown on CommonMark's rules, read by [pandadown](https://github.com/ickc/pandadown). The one to choose for a new site |
| `pandadown:gfm`, `pandadown:commonmark_x` | GitHub's Markdown and pandoc's CommonMark, also by pandadown |
| `markdown`, `gfm+emoji`, … | Any Markdown reader of pandoc's, with its extensions |

Without `from`, it is pandoc's `markdown`. A page can name its own.

With a `bibliography`, citations are resolved by pandoc's citeproc.

## Including one file in another

```toml
[read]
include-roots = []
```

turns on [panclude](https://github.com/ickc/panclude)'s includes, which read
inside the site; the list names other folders they may read, for a trusted
site.

```markdown
::: {include="shared/notice.md"}
:::
```

# Navigation

The bar is `[[nav]]`, and the sidebar `sidebar`. Both hold the same entries:

```toml
sidebar = [
    { href = "index.md" },
    { text = "Guides", menu = [
        { href = "guides/start.md" },
        { href = "guides/more.md", text = "Going further" },
    ] },
    { text = "Notes", menu = [{ auto = "notes" }] },
]

[[nav]]
href = "about.md"
text = "About"

[[nav]]
icon = "github"
text = "Source"
href = "https://github.com/me/site"
```

- An `href` naming a source is that page's address, and its title is the text
  unless you give one.
- `menu` is a menu in the bar and a section in the sidebar. `text = "---"`
  is a line between entries.
- `auto` is every page under a folder; `""` is the whole site.
- `icon` is one of `document`, `edit`, `external`, `feed`, `github`, `graph`,
  `home`, `issue`, `pdf`, `person`, `slides`, `source` and `tag`. The text
  stays as the icon's name; `label = true` shows it too.

The icons without a label that the bar finishes with stand at its right end,
by the search. With a `[graph]`, its page's icon comes before them by itself: write no
entry for it. An entry of your own for that page in the bar is shown instead
(one in a menu is shown as well, and names the icon), and `icon = false` under
`[graph]` leaves it out.

`sidebar` is written above the first `[table]` of the file, as TOML asks.
Different parts of a site may have different sidebars, `[[sidebars]]`: each is
shown on the pages it names. With `page-navigation = true` under `[site]`, each
page links to the previous and the next of its sidebar.

# Mathematics

Maths is shown by MathJax. Its settings are a table, given to it as they are:

```toml
[mathjax]
macros-file = "macros.json"

[mathjax.tex]
tags = "ams"
```

# Links to the source

```toml
[site.repo]
url = "https://github.com/me/site"
subdir = "docs"
actions = ["source", "edit", "issue"]
```
