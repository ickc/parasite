---
title: References
---

# A section {#sec:a}

![A curve](curve.png){#fig:a width=40%}

![Some points](points.png){#fig:b width=40%}

[$$a = b$$]{#eq:a}

# References to them

A reference is a citation of an id. It can come before what it refers to.

| You write | You get | LaTeX gets |
| --------- | ------- | ---------- |
| `@fig:a` | @fig:a | `Figure~\ref{fig:a}` |
| `[@fig:a]` | [@fig:a] | `(Figure~\ref{fig:a})` |
| `[-@fig:a]` | [-@fig:a] | `\ref{fig:a}` |
| `[see @fig:a, left]` | [see @fig:a, left] | `(see Figure~\ref{fig:a}, left)` |
| `[@fig:a; @eq:a]` | [@fig:a; @eq:a] | `(Figure~\ref{fig:a}; Equation~\eqref{eq:a})` |
| `Figures [-@fig:a; -@fig:b]` | Figures [-@fig:a; -@fig:b] | `Figures \ref{fig:a}, \ref{fig:b}` |
| `@sec:a` | @sec:a | `Section~\ref{sec:a}` |
| `\ref{fig:a}` | \ref{fig:a} | `\ref{fig:a}` |
| `\eqref{eq:a}` | \eqref{eq:a} | `\eqref{eq:a}` |
| `\nameref{sec:a}` | \nameref{sec:a} | `\nameref{sec:a}` |

It reads as a citation of a paper does: `@` is the name in the sentence,
brackets are parentheses, and `-` leaves the name out.

`fig:` and the like are a habit, not a rule. The name comes from what the thing
is, so an id can be anything.
