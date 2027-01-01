---
title: Titles
---

# Acknowledgements {#sec:thanks .unnumbered}

A heading that is `.unnumbered` has no number to refer to, so a reference to it
gives its title: see @sec:thanks, or [see @sec:thanks].

# The data {#sec:data}

![The points, as measured.](points.png){#fig:points width=40%}

`\nameref` gives the title of anything that has one, with a number or not:

| You write | You get |
| --------- | ------- |
| `@sec:thanks` | @sec:thanks |
| `\nameref{sec:thanks}` | \nameref{sec:thanks} |
| `@sec:data` | @sec:data |
| `\nameref{sec:data}` | \nameref{sec:data} |
| `@sec:data, \nameref{sec:data}` | @sec:data, \nameref{sec:data} |
| `\nameref{fig:points}` | \nameref{fig:points} |

The title of a figure, a table or a listing is its caption, that of a theorem
its note. As in LaTeX, a full stop at the end is left out, and so are
footnotes.
