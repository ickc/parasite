---
title: How it builds
description: The command, what a build redoes, and what it costs.
---

```sh
para build [DIR] [-o OUTPUT] [-j N] [--sandbox] [--config FILE]
para check [DIR]              # is every page valid XHTML?
para preview PAGE [DIR]       # one page's HTML, building nothing
```

`DIR` is the site's folder, the current one by default.

# What is redone

A build reads the sources that changed, renders the pages they affect, and
writes the files that differ. With nothing changed it does nothing. A new post
in a blog of 1,000 costs what it costs in a blog of 10: the post itself, and
the few pages that list it.

Some changes do affect every page:

- the configuration, or the theme;
- how pages are read (`[read]`), and a new version of `para` or pandoc;
- the title of a page the bar names without giving a `text`.

Search is indexed again as a whole after any change to a page, from what the
build already holds.

# The cache

What was read and rendered is kept outside the site, in `~/.cache/para` on
Linux, `~/Library/Caches/para` on macOS and `%LOCALAPPDATA%\para` on Windows. Deleting it is always safe; the
next build is a whole one.

A page that is gone is removed from the output. A file `para` did not write is
left alone, always.

# Steps of your own

`para` runs no commands before or after a build. Run them yourself, for
instance as tasks that `build` depends on.
