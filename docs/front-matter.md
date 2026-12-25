---
title: Front matter
description: What a page's own metadata may say.
---

A page's front matter is pandoc's metadata. pandoc's own keys mean what they
mean to pandoc; `para` reads these too:

| Key | What it does |
|---|---|
| `title`, `subtitle`, `author`, `abstract` | Shown at the top of the page |
| `date`, `date-modified` | Shown; `date` (`2026-12-22`) places a post in the listings |
| `description` | Shown, and what listings, search engines and previews say of the page. Without one, a preview uses the opening of the `abstract` |
| `tags` | A post's tags, each with a page of its own |
| `image` | The page's preview, in listings that show pictures and in Open Graph |
| `draft: true` | Not built |
| `unlisted: true` | Built at its address, and mentioned nowhere: no listing, feed, sitemap or search |
| `lang` | The page's language |
| `from` | How this page is read, such as `pfm` or `markdown+emoji` |
| `format` | Its outputs: `[html, slides]` ([profiles](profiles.md)) |
| `filters` | Filters by name, from the site's `[filters]` ([filters](filters.md)) |
| `toc`, `toc-depth`, `number-sections` | pandoc's options |
| `bibliography`, `csl` | The page's own, in place of the site's; paths are from the page's folder |
| `listing` | A list of other pages, inside this one ([listings](listings.md#a-list-inside-a-page)) |
| `aliases` | Old addresses that send the reader here: `/old/address/`, or from the page's folder |
| `output-file` | The name of its file, in place of the source's |
| `body-classes` | Classes on the page's `<body>`, for the site's style sheet |

# For a whole folder

A `_metadata.yml` gives its keys to every page in its folder and below. A
deeper folder's file wins over a higher one's, and a page's own front matter
wins over both.

```yaml
# talks/_metadata.yml
author: A. Speaker
format: [html, slides]
```

# The first heading as the title

pandoc does not take a page's first heading as its title. If you write pages
that way, or for a notebook, say so in the page or its folder:

```yaml
shift-heading-level-by: -1
```

# Notebooks

A `.ipynb` file is a page when its collection includes it:

```toml
[[collections]]
dir = "notebooks"
ext = [".md", ".ipynb"]
```

It is shown as it was saved: nothing in it is run. Its front matter is a first
raw cell, as Jupytext writes it. A footnote or a link reference
(`[text][label]`) may be defined in any of its Markdown cells. Code is left out unless the site says
`keep-inputs = true` under `[read.ipynb]`.
