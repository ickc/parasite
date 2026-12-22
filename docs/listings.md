---
title: Blogs and listings
description: Posts, tags, a feed, and lists of pages inside a page.
---

# A blog

The pages of a collection that is `listed` are posts:

```toml
[site]
title = "My blog"
url = "https://example.org"
feed = true
sitemap = true
newest = 10

[[collections]]
dir = "posts"
listed = true
```

A post has a `date`, and may have `tags`; the folder it is in, below `posts`,
is its category. `para` then makes:

| Address | What is there |
|---|---|
| `/` | The newest posts, unless the site has an `index.md` |
| `archive/`, `archive/2026/` | Every post, by year |
| `tags/`, `tags/NAME/` | Every tag, and one tag's posts |
| `categories/`, `categories/NAME/` | The same for categories |
| `rss.xml` | The feed, with `feed = true` |
| `sitemap.xml` | The sitemap, with `sitemap = true` |

The feed and the sitemap need the site's `url`.

# A list inside a page

A page can list others in its front matter:

```yaml
listing:
  contents: ["*.md", "!notes.md"]
  sort: "date desc"
```

`contents` holds patterns from the page's folder: `*` within a name, `**`
through folders, a leading `!` to leave out, a leading `/` from the site's
root. Without it, every page below this one is listed. It may also be a YAML
file of entries, each with a `path`.

| Key | What it does |
|---|---|
| `type` | `table` for a table; otherwise a list |
| `fields` | A table's columns: `title`, `subtitle`, `date`, `author`, `description`, `categories` |
| `sort` | `title`, `"date desc"`, or a list of them; `false` keeps the order of `contents`. By default the newest is first |
| `id` | The div the list goes in; without one, it is after the text |
| `template` | A pandoc template of the site's, named in `[listing-templates]` |

With a template of your own, the site maps the name to a file, and the
template is given `items`, each a page's front matter and its `path`:

```toml
[listing-templates]
"cards" = "templates/cards.html"
```

# Search

```toml
[search]
```

puts a search box on every page, and a results page at `search/`. The index is
part of the site, so nothing is sent elsewhere.

# A graph of the posts

```toml
[graph]
```

draws the links between posts at `graph/`, and each page's neighbours beside
it. The drawing's script comes from a public network (cdnjs).
