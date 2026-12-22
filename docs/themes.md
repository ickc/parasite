---
title: Themes
description: The two built-in themes, a style sheet of your own, and a theme of your own.
---

```toml
[site]
theme = "para"
```

`para`, the default, is made for documentation, notes and books, in light and
dark. `ink` is the same page in black and white. Both are tested for
accessibility (WCAG 2, AA). They load their fonts from `font.kolen.dev`.

# A style sheet of your own

```toml
[profiles.html]
css = ["site.css"]

[files]
static = ""
```

`css` names the sheet by its place in the built site: here the source is
`static/site.css`. It comes after the theme's, and can set the theme's
variables:

```css
:root {
  --font-body: Georgia, serif;
  --font-mono: ui-monospace, monospace;
  --measure: 40rem;
}
```

# Notes and tabs

```markdown
::: {.callout-tip title="A tip"}
Also `callout-note`, `-warning`, `-important` and `-caution`.
:::

::: {.panel-tabset}
## Linux
…

## macOS
…
:::
```

`collapse="true"` on a callout folds it.

# A theme of your own

```toml
[site]
theme = "theme"
```

is a folder of the site's holding `page.html`, a
[pandoc template](https://pandoc.org/MANUAL.html#templates), any partials it
names, and an `assets/` folder written to the site's `assets/`. The template
is given pandoc's variables for the page, and among others:

| Variable | What it holds |
|---|---|
| `root` | The way back to the site's root, `../../`; empty at the root |
| `site-title`, `footer`, `logo` | The site's |
| `nav` | The bar's entries: `text`, `href`, `menu` |
| `sidebar` | The address of the sidebar's file |
| `listing`, `grid`, `index` | On a page of posts: that it is one, the posts to show as cards, and the rest, each with `url`, `title`, `date`, `description`, `image` |
| `output-links`, `translations` | The page's other outputs, and languages |
| `prev`, `next` | Its neighbours |
| `table-of-contents`, `body` | pandoc's |

The built-in `para` theme, in the repository under
`parasite/src/theme/para/`, is the example to start from.
