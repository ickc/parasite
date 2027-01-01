---
title: Equations
---

An equation has a number if it has an id, which a span around it gives:

[$$E = mc^2$$]{#eq:energy}

One with no id has none:

$$p = mv$$

A reference has the number in parentheses, as LaTeX's `\eqref`: @eq:energy, or
[-@eq:energy] without the name.

# More than one row

An `align` with an id has one number:

[$$\begin{align}
a &= b + c \\
  &= d
\end{align}$$]{#eq:whole}

To number its rows, give them labels, as in LaTeX. `\notag` leaves one out:

$$\begin{align}
x &= r \cos\theta \label{eq:x} \\
r^2 &= x^2 + y^2 \notag \\
y &= r \sin\theta \label{eq:y}
\end{align}$$

These are [-@eq:x] and [-@eq:y], and the one before them is @eq:whole.

# A number of your own

`\tag` is the number of its equation, and is not counted:

[$$a^2 + b^2 = c^2 \tag{P}$$]{#eq:pythagoras}

By @eq:pythagoras, ...
