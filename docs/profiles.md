---
title: Pages, slides and PDFs
description: Several outputs from one source, by profiles.
---

A *profile* is one kind of output: a pandoc writer, a file name, and settings.
`html` is always there. A site adds others by name:

```toml
[profiles.slides]
writer = "revealjs"
file = "slides.html"
label = "Slides"

[profiles.pdf]
writer = "pdf"
file = "article.pdf"
label = "PDF"
```

A page asks for them in its front matter, and each output links to the others:

```yaml
format: [html, slides]
```

Or a whole collection does, for the pages that do not say:

```toml
[[collections]]
dir = "talks"
profiles = ["html", "slides"]
```

# What differs between them

Settings for one output only go under its name:

```yaml
format:
  html: {}
  slides:
    title: A shorter title
    slide-level: 2
```

And text for one output only goes in a div:

```markdown
::: {.content-visible when-format="slides"}
Only on the slides.
:::

::: {.content-hidden when-format="slides"}
Everywhere else.
:::
```

`unless-format` is the opposite of `when-format`. The names are the profiles'
names, not pandoc's writers.

# Slides

`revealjs` and `slidy` are pandoc's writers, and their options are pandoc's
variables. reveal.js is written into the site, so a deck does not depend on a
service elsewhere.

# PDFs

A `pdf` profile runs LaTeX or Typst, so the site must be
[trusted](trust.md); in one that is not, the PDF is left out with a warning.

```toml
[profiles.pdf]
writer = "pdf"
file = "{stem}.pdf"
engine = "typst"             # or lualatex (the default), xelatex, pdflatex
pdf-engine-opts = ["--pdf-standard=a-2b"]
metadata-file = "pdf.yml"    # paper, fonts: for this profile only
```

A page may choose another engine with `pdf-engine`.

# Addresses

A page `a/b.md` is at `a/b/`, in the file `index.html`. For `a/b.html` instead:

```toml
[profiles.html]
file = "{stem}.html"
```
