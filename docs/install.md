---
title: Install
description: The installer, a site's own task, GitHub Actions, and building from source.
---

For Linux on x86-64 (glibc 2.35 or later) and macOS on Apple silicon:

```sh
curl -fsSL https://raw.githubusercontent.com/ickc/parasite/main/scripts/install | sh
~/.local/opt/para/bin/para --version
```

Put `~/.local/opt/para/bin` on your `PATH`, or link `para` from a folder that
is. Run the same line again to update. To install somewhere else, name the
folder: `… | sh -s -- DIR`; it must be absent, empty, or an earlier install.

The download, about 75 MB, holds everything `para` needs, pandoc included. It
is the newest build of the main branch (`continuous`); there are no numbered
releases yet.

# Programs a site may want

None is needed for a plain site. `para` finds these on `PATH` when a site asks
for them:

| Program | For |
|---|---|
| LaTeX, or Typst | [PDFs](profiles.md#pdfs) |
| `pdf2svg` | showing a PDF figure on a page |
| pandoc-crossref, or any JSON filter | [external filters](filters.md) |

A filter written in Haskell, such as pandoc-crossref, must be built for the
same pandoc `para` holds.

# With pixi

One install serves every site on a machine. A site's `pixi.toml` can install
it and call it:

```toml
[tasks]
para-install = "curl -fsSL https://raw.githubusercontent.com/ickc/parasite/main/scripts/install | sh"
build = "$HOME/.local/opt/para/bin/para build"
```

# In GitHub Actions

```yaml
- uses: actions/cache@v4
  with:
    path: |
      ~/.cache/para
      ~/.cache/wasmtime
    key: para-${{ runner.os }}-${{ github.sha }}
    restore-keys: para-${{ runner.os }}-
- run: |
    curl -fsSL https://raw.githubusercontent.com/ickc/parasite/main/scripts/install | sh
    echo "$HOME/.local/opt/para/bin" >> "$GITHUB_PATH"
- run: para trust .        # only for a site that runs its own filters or programs
- run: para build
```

The cache is what lets a run build only what changed since the last.

# Checking a download

The installer compares the download with the release's checksums, which catches
one cut short. To check that it was built by this repository, from the commit
it names:

```sh
gh attestation verify para-linux-64.tar.gz -R ickc/parasite
```

# From source

This needs Rust 1.97 or later and [libpandoc](https://github.com/ickc/libpandoc)
1.20 or later; the repository's README says how it is found.
