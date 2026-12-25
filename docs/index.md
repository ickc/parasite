---
title: para
subtitle: A static site generator on pandoc
---

`para` builds a website from Markdown and Jupyter notebooks. The documents,
their metadata, the templates and the filters are pandoc's own; `para` adds
what a site needs around them: navigation, listings, tags, a feed, a sitemap,
search, slides and PDFs beside a page, and builds that redo only what changed.

# A site in a minute

[Install `para`](install.md), then make a folder with a `parasite.toml`:

```toml
[site]
title = "My site"

[read]
from = "pfm"
```

and a page, `index.md`:

```markdown
---
title: Hello
---

The first page, with *pandoc's* Markdown.
```

Then, in that folder:

```sh
para serve
```

and open the address it prints. Edit the page, save it, and the browser shows
the change ([more](builds.md)). When the site is ready to be published,

```sh
para build
```

writes it to `output/`. Every Markdown file in the folder is a page, at the
address its path gives: `notes/today.md` is at `notes/today/`.

For a blog, put the posts in a folder of their own and say that it is listed:

```toml
[[collections]]
dir = "posts"
listed = true

[[collections]]
dir = "pages"
```

The posts are then on the front page, in an archive by year, and under their
tags and categories ([listings](listings.md)).

# What to expect

- **pandoc first.** A source is a pandoc document. There is no second template
  language and no shortcode to learn.
- **One file describes the site.** `parasite.toml` is data, and a key `para`
  does not know is an error, not a silence ([every key](reference.md)).
- **One more page costs the same** in a site of 10 pages as in one of 1,000. A
  build with nothing changed runs nothing ([how it builds](builds.md)).
- **A site you have not trusted is safe to build.** pandoc then runs in a
  sandbox that sees only the site, and no program is started
  ([trust](trust.md)).
- **Every page is valid XHTML**, and `para check` says where one is not. With
  `--links` it also names the links that lead nowhere in the site.

`para` is an alpha: what this documentation describes works, and is used for
real sites, but a release before 1.0 may change it.

The Python generator this one succeeds, `pandoc-para` on PyPI, ended at 0.4.3
([migrating](migrating.md)).
