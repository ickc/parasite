---
title: Front matter
description: The keys para.site reads from a document's metadata.
---

A document's metadata is pandoc's: YAML front matter in Markdown, the first raw cell of a
notebook. pandoc's own keys keep pandoc's meaning; where Quarto has the same idea,
para.site uses Quarto's name.

| key | meaning |
|---|---|
| `title`, `subtitle`, `author`, `abstract` | pandoc's |
| `lang` | the page's language, a BCP 47 tag (see [languages](../languages/)); a translation's comes from its file name |
| `date` | when it was first published; a post needs one. An ISO 8601 date or date-time, in the site's time zone unless it says otherwise |
| `date-modified` | when its content last changed, by hand. A post's copyright runs from `date` to `date-modified` |
| `description` | one or two plain sentences, for listings, `<meta name="description">` and search; shown under the title. Without one, the `subtitle` is used |
| `category` | one per post, a path (`so-uk/meetings`). It defaults to the source's folder, so it is rarely written; a category lists its subcategories' posts too |
| `tags` | a list; each tag has a page |
| `draft: true` | built only with `--include-draft`, and never listed |
| `search: false` | left out of the search index (also read under `format: html:`, where Quarto has it) |
| `image`, `image-alt` | its thumbnail in listings, from the site's root, and the thumbnail's text (else the title) |
| `format` | its output profiles (see [output profiles](../profiles/)) |
| `from` | the pandoc format the source is read as, with extensions (`markdown+hard_line_breaks`): one of pandoc's own formats, never a file |
| `bibliography`, `csl`, `citation-abbreviations` | pandoc's, files inside the site's read roots (see [parasite.toml](../configuration/#what-a-site-can-make-a-build-do)), never a URL |
| `include-in-header`, `include-before-body`, `include-after-body` | files added to the page's parts, inside the read roots |
| `format-links` | which of its other outputs an output links to, by each profile's `label`: `true` all, `false` none, or a list of profile names. Without it, slides link to the page beside them (Report) |
| `output-file` | an output's file name, in its folder, as an exception to the URL rules (without an extension, the output's is added): at the top level the first output's, under `format: NAME:` that output's |

# Keys from parasite ≤ 0.1

para.site warns about these and otherwise ignores them:

| key | instead |
|---|---|
| `<!-- more -->` (a teaser) | `description` |
| `status: draft` | `draft: true` |
| `status: featured` | nothing: the front page shows the newest posts |
| `previewimage` | `image` |
| `slug`, `pretty_url`, `url_type` | the source's path |
| `type` | nothing |
| `sidebar_toc` | `toc` |
| `temp` | nothing |
