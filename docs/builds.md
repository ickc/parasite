---
title: How it builds
description: The command, what a build redoes, and what it costs.
---

```sh
para build [DIR] [-o OUTPUT] [-j N] [--sandbox] [--config FILE]
para serve [DIR] [--port N]   # see it in a browser while you write
para check [DIR] [--links]    # is every page valid XHTML, and do its links lead somewhere?
para preview PAGE [DIR]       # one page's HTML, building nothing
```

`DIR` is the site's folder, the current one by default.

# Seeing it while you write

```sh
para serve
```

builds the site, prints an address such as `http://127.0.0.1:8000/`, and
waits. Open the address in a browser. When you save a file, the site is built
again and the page reloads by itself, where you were on it. Ctrl-C ends it.

- **Your `output/` is not touched.** The pages go to a folder of `para`'s own, so
  nothing you are trying is published. Run `para build` when it is ready. The
  first `para serve` of a site builds all of it, as that folder starts empty.
- **A mistake does not stop it.** The message is on the terminal and at the
  bottom of the page, and goes when it is mended.
- **Only your computer can open it.** To see a site served on another machine you
  work on by SSH, bring the port over, with the same number on both sides:
  `ssh -L 8000:127.0.0.1:8000 machine`.
- **The port** is 8000, or the next one free. `--port 8123` asks for that one.
- With a `url` such as `https://example.org/base` the site is at `/base/`, as it
  will be, so links that start with `/` work.

An [untrusted](trust.md) site is built as one, but its own scripts run in your
browser, as they would on the web.

On a machine short of memory, use `-j 4` for an untrusted site, in `para serve` and
`para build`: each thread keeps a sandboxed pandoc of its own. With 32 threads, that is
1.5 GB in place of 2.3 GB, and an edit is shown as fast.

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

# Checking the links

```sh
para build
para check --links
```

names each link of a page that leads nowhere in the site: the file is not there,
or the page has no such heading (`id`). Links to other sites are not tried, as
that needs the network; [lychee](https://lychee.cli.rs) does that. A heading or an
address that a script makes when the page is opened is not known to it.

# The cache

What was read and rendered is kept outside the site, in `~/.cache/para` on
Linux, `~/Library/Caches/para` on macOS and `%LOCALAPPDATA%\para` on Windows. Deleting it is always safe; the
next build is a whole one.

A page that is gone is removed from the output. A file `para` did not write is
left alone, always.

# Steps of your own

`para` runs no commands before or after a build. Run them yourself, for
instance as tasks that `build` depends on.
