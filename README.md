# para.site

> **Deprecated.** v0.4.3 is the last release of para.site in Python (`pandoc-para`). It
> is succeeded by a new one in Rust, the command `para`, developed in the same
> repository, <https://github.com/ickc/parasite>, from v0.5.0. The new one's
> `parasite.toml` is not the same, so a site is moved by hand. This version keeps
> working as it is, and gets no fixes.

A pandoc-first static site generator: websites from documents pandoc can read, with
listings, categories and tags, feeds, a sitemap, search, a graph of how the pages link,
and builds that redo only what changed. A site is configured by one file,
`parasite.toml`.

The Python package is `para` (on PyPI as `pandoc-para` for now: `pip install
pandoc-para`), the site generator its module `para.site`, and the command `parasite`:

```python
from para import site
```

Documentation: <https://ickc.github.io/parasite/> (its source is `docs/`, built with
para.site).

## Develop

```sh
pixi run test
make docs
```

## Licence

BSD-3-Clause.
