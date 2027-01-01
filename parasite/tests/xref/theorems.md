---
title: Theorems
xref: true
amsthm:
  plain:
    - Theorem:
        - Lemma
        - Corollary
    - Proposition:
        - Conjecture
  definition:
    - Definition
  remark:
    - Case
---

With an `amsthm:` map in the metadata, the filter also does what
[pandoc-amsthm](https://ickc.github.io/pandoc-amsthm/) does, with the same
syntax and options. Use one or the other, not both. `xref: true` is for the
rest, figures and all; without it, a document that has `amsthm:` gets theorems
alone.

::: {#def:even .Definition}
A number is *even* if it is twice another.
:::

::: {#thm:sum .Theorem}
[Sums]{.info} The sum of two even numbers is even:

[$$2a + 2b = 2(a + b).$$]{#eq:sum}
:::

::: proof
It is @eq:sum.
:::

::: {#lem:square .Lemma}
The square of an even number is even.
:::

By @def:even and @thm:sum, whose title is "\nameref{thm:sum}", and then
@lem:square, ...

pandoc-amsthm has [examples](https://ickc.github.io/pandoc-amsthm/examples.html)
of all that its theorems can do.
