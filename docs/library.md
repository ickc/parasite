---
title: The Rust library
description: Building and previewing a site from another program.
---

The command is a thin layer over the crate `parasite`, which an editor can use
to build a site and to preview a page from unsaved text:

```rust
let mut site = Site::open(dir, Trust::Untrusted, options)?;
site.build()?;                    // everything out of date
site.update(&[changed_path])?;    // after a save
site.preview(path, text)?;        // one page's HTML from unsaved text
site.page_url(path);              // where that page is
site.resource(url);               // what an address in the page names
```

The crate is not on crates.io; take it from the repository. It is an alpha, and
its interface may change.

Its Cargo features turn parts off: `subprocess` (anything that starts a
program), `search`, `opencc` and `avif`. Without one, a site that asks for it
gets a warning, and the rest is built.

The specification, with the reasons for each decision, is
[`DESIGN.md`](https://github.com/ickc/parasite/blob/main/DESIGN.md).
