---
title: Tables, listings and others
xref:
  algorithm:
    name: Algorithm
---

The id of a table is in its caption:

| Method | Error |
| ------ | ----: |
| First  |   0.2 |
| Second |   0.1 |

: Two methods {#tbl:methods}

A listing is a div with the class `listing`, which ends with its caption:

::: {#lst:sort .listing}
```python
sorted(x)
```

Sorting, by default.
:::

Any other class can be a kind of its own. This document has in its metadata

```yaml
xref:
  algorithm:
    name: Algorithm
```

and so a div with the class `algorithm` is numbered in the same way:

::: {#alg:euclid .algorithm}
1.  If $b = 0$, the answer is $a$.
2.  Replace $(a, b)$ by $(b, a \bmod b)$, and go to 1.

The greatest common divisor of $a$ and $b$.
:::

By @tbl:methods, use the second; @lst:sort and @alg:euclid are not in it.
