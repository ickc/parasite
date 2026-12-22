---
title: Languages
description: Translations beside a page, written or converted.
---

A site has one language and may have others:

```toml
[site]
lang = "en"

[translations.fr]
title = "Mon site"
```

`about.fr.md` beside `about.md` is that page in French. Each version links to
the others. Listings, the feed and search show a page once; the sitemap has
every version. A `about.fr.md` with no `about.md` is a page in French.

A language may have its own navigation bar, under
`[[translations.fr.nav]]`.

# Traditional to Simplified Chinese

```toml
[site]
lang = "zh-Hant"

[translations.zh-Hans]
convert = "hk2s"
```

makes the Simplified version of each page that has none written, by OpenCC's
conversions from Traditional. Code, addresses and identifiers are left alone.
