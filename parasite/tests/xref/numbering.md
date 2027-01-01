---
title: Numbering
xref:
  within: section
  table:
    within: none
---

A `within` for every kind, and one for tables alone, are in the metadata of this
document:

```yaml
xref:
  within: section
  table:
    within: none
```

So everything is numbered within its section, "2.1", but tables are numbered
through the document, "2". Without `within`, numbers are as LaTeX's class has them:
through an article, and within the chapters of a book.

Number the sections, with `--number-sections`: a section's own number is
pandoc's.

# First

![Of the first section](curve.png){#fig:first width=40%}

| a | b |
| - | - |
| 1 | 2 |

: A table {#tbl:first}

# Second

![Of the second section](points.png){#fig:second width=40%}

| a | b |
| - | - |
| 3 | 4 |

: Another table {#tbl:second}

[$$a = b$$]{#eq:second}

Here are @fig:first, @fig:second and @eq:second; and @tbl:first and @tbl:second.
