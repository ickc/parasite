# bootblog4

para.site's default theme: the look of Nikola's bootblog4 theme, as parasite's sites have
carried it. `theme.toml` holds its settings (the profiles' style sheets and scripts, the
bundle, the search form) and names its templates.

- `templates/`: pandoc templates adapted from pandoc's `default.html5` to bootblog4's
  markup (`SOURCES.md`): `post.html`, `index.html` (the listings), `slidy.html`.
- `_css/`: the style sheets `[bundle.css]` bundles, used when a site has no copy of its
  own under `_css/`:
  - `bootstrap.css`: Bootstrap 4 (MIT);
  - `rst_base.css`: docutils' base style sheet, by Günter Milde (BSD-2-Clause);
  - `nikola_rst.css`, `code.css`, `theme.css`, `bootblog.css`: Nikola's (MIT);
  - `custom.css`: the sites' additions.
