---
title: Names
xref:
  figure:
    name: Fig.
    reference: fig.
  table: Tableau
---

A name is a word that you choose. Here the metadata has

```yaml
xref:
  figure:
    name: Fig.
    reference: fig.
  table: Tableau
```

`name` is in captions, and in references unless `reference` is another. A word
alone is the name.

![A curve](curve.png){#fig:curve width=40%}

| a | b |
| - | - |
| 1 | 2 |

: En français {#tbl:a}

In a sentence, `@fig:curve` is @fig:curve, and `@tbl:a` is @tbl:a.

# At the start of a sentence

@Fig:curve starts this sentence. It is written `@Fig:curve`: the same id with its
first letter in upper case gives the name so too.

The filter knows no language. It has no plurals: write the word, and leave out
the names, as in "tableaux [-@tbl:a]", `tableaux [-@tbl:a]`.
