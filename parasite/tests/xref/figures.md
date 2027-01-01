---
title: Figures
---

An image alone in a paragraph is a figure, and its text is the caption. The id
is for references to it, such as @fig:curve.

![A curve](curve.png){#fig:curve width=50%}

As in LaTeX, a figure with a caption has a number, whether or not it has an id:

![Points, with no id](points.png){width=50%}

The class `unnumbered` takes the number away, and the next one goes on from the
last:

![Not counted](points.png){.unnumbered width=50%}

# Subfigures

A div with the class `figure` is a figure too. It ends with its caption, a
paragraph. The images in it are subfigures, and a paragraph of images is a row:

::: {#fig:both .figure}
![The points](points.png){#fig:points width=45%}
![The curve](curve.png){#fig:line width=45%}

The points, and the curve through them.
:::

@fig:both is the whole, and @fig:points a part of it.
