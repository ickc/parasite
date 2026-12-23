---
title: Images and files
description: Sizes for the reader's screen, galleries, and what is copied.
---

# Sizes

A photograph or a screenshot at least 800 pixels wide (JPEG or PNG) gets
smaller copies, and the reader's browser takes the one that fits its screen.
There is nothing to write but the image:

```markdown
![A harbour at dawn](harbour.jpg)
```

Copies are made once and kept, so the first build with many photographs is the
slow one. To turn them off, or to choose their widths:

```toml
[images]
resize = true
widths = [480, 800, 1200, 1600]
```

AVIF copies are much smaller and much slower to make. They need the libraries
libavif and libaom where the site is built; without them there is one warning,
and the JPEG and PNG copies alone.

```toml
[images]
avif = true
```

In a pixi environment, the libraries are the packages `libavif` and `aom`; on
Alpine, `apk add libavif`.

# A gallery

```markdown
::: {gallery="photos/2026"}
:::
```

shows the folder's pictures as a grid, in the order of their names, each
opening over the page. A picture's name is its description: `beach_at-noon.jpg`
is "beach at noon".

# Files

An image a page names is copied with the page. Other files are copied when the
site says where they are:

```toml
[files]                  # copied whole: a folder, or a file
static = ""              # to the site's root
"data/table.csv" = "table.csv"

[media]                  # copied only when a page names them
downloads = "downloads"
```

# Links between pages

Link to the source, and the page's address is written:

```markdown
See [the notes](../notes/today.md#later).
```
