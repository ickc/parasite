---
title: Trust
description: What a site may do on your computer, and who decides.
---

Building someone's site can mean running their code: a Lua filter, a script,
LaTeX. So `para` builds a site as *untrusted* until you say otherwise. A site
cannot say it for itself.

```sh
para trust            # this folder, from now on
para untrust          # no longer
para build --sandbox  # as untrusted, this once
```

| | Untrusted | Trusted |
|---|---|---|
| pandoc | In a sandbox that sees only the site and its theme | Directly |
| Files read | Inside the site | Wherever the configuration says |
| Filters | the built-in one and wasm | also Lua and programs |
| LaTeX, Typst | Not run | Run |
| Where it writes | Inside the site, or where you say with `-o` | Where the configuration says |

What an untrusted site may not do is left out, with one warning, and the rest
is built. A site that uses only Markdown, a theme and search needs no trust.

An untrusted build's first run on a machine takes about 20 seconds longer,
once, while the sandbox is prepared. That step needs several gigabytes of
memory.
