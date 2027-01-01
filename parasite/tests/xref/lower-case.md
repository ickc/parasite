---
title: References in lower case
xref:
  figure: {reference: figure}
  table: {reference: table}
  equation: {reference: equation}
  listing: {reference: listing}
  section: {reference: section}
  chapter: {reference: chapter}
---

A reference is a name and a number, and the name is the caption's, "Figure 1",
also in the middle of a sentence. If you would rather have "figure 1" there, copy
these settings, as this document has them:

```yaml
xref:
  figure: {reference: figure}
  table: {reference: table}
  equation: {reference: equation}
  listing: {reference: listing}
  section: {reference: section}
  chapter: {reference: chapter}
```

Both are widely used. LaTeX's packages differ too: hyperref's `\autoref` has a
capital there, and cleveref's `\cref` has none.

# The fit {#sec:fit}

![A curve](curve.png){#fig:curve width=40%}

[$$y = a x + b$$]{#eq:line}

| You write | You get |
| --------- | ------- |
| `as @fig:curve shows` | as @fig:curve shows |
| `by @eq:line` | by @eq:line |
| `in @sec:fit` | in @sec:fit |
| `[see @fig:curve]` | [see @fig:curve] |
| `@Fig:curve shows` | @Fig:curve shows |

The last is for the start of a sentence: the same id, with its first letter in
upper case. The caption is as it was, "Figure 1".

The name can be any other: `{reference: fig.}` gives "fig. 1" and "Fig. 1". More
on that is in [Names](names.md).
