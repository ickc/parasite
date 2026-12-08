# quarto

The look of a Quarto website, as Quarto 1.11.9 writes it, for sites moving from Quarto:
a page built with it has the same document as Quarto's page (the same DOM, read by an
HTML5 parser), with the same scripts and style sheets.

It needs pandoc 3.10 or later (para.site itself: 3.1): it is written against the pandoc
Quarto 1.11.9 runs, and an older pandoc writes other HTML where the theme depends on it
(a table row's classes, an equation's tag). Its tests are skipped below that version.

- `theme.toml`: its settings. The `html` profile writes `{stem}.html` and runs the
  `quarto-html` render filter; `[theme.vars]` are the page's variables: the site's
  compiled Bootstrap themes (`bootstrap-css`, `bootstrap-dark-css`, which a site sets),
  the syntax highlighting, the body's class, the search box's options.
- `templates/page.html`: the page, after Quarto's (`formats/html/pandoc/` and the
  website's EJS templates): the sidebar, breadcrumbs, table of contents in the margin,
  title block and page navigation, from para.site's `[navigation]`.
- `templates/styles.html`: Quarto's copy of pandoc's style sheet, with the structural
  rules of its syntax highlighting (the colours are in `site_libs`).
- `templates/before-body.js`, `templates/after-body.js`: the scripts Quarto writes into
  every page (the colour scheme, code copying, footnotes, …), as Quarto 1.11.9 writes
  them for the options sites share (ickc/quarto-template's `_quarto.yml`).
- `__init__.py`: the render filter, the markup Quarto adds to pandoc's: sections with
  anchored headings, tables, block quotes, code blocks' copy button, callouts, figures,
  the title block, the table of contents, the page's title when it has none.
- `listing.py`: the site hook, Quarto's listings (the table type): what a page's
  `listing` shows of the pages it lists, `listings.json`, and List.js's scripts.
- `templates/revealjs.html`, `templates/revealjs-title.html`: a deck (the `revealjs`
  profile), after Quarto's output of one: its scripts and reveal.js's configuration.
- `latex/`: Quarto's LaTeX template and its partials (`formats/pdf/pandoc/`), for the
  `pdf` profile (a page's `format: pdf:`), and `quarto-header-includes.tex`, the LaTeX
  Quarto adds after a page's own header-includes; the `quarto-pdf` render filter sets
  Quarto's defaults and maps the page's options.
- `ansi.py`: terminal colours in a notebook's outputs, as Quarto shows them (ansi_up's
  classes).
- `site_libs/`: copied into every site, as Quarto writes them; `listing_libs/`,
  `diagram_libs/`, `revealjs_libs/`, into a site with a listing, a mermaid diagram or a
  deck (Quarto's `site_libs/quarto-listing`, `quarto-diagram`, `revealjs`).

## Licences

Quarto's files (the templates, scripts and `site_libs/quarto-*`) are MIT, © Posit Software,
PBC (`COPYING.quarto.md`). reveal.js and its plugins (MIT), mermaid (MIT). In `site_libs/`: Bootstrap 5.3.1 and Bootstrap Icons (MIT),
Popper 2.11.7 (MIT), Tippy.js (MIT), clipboard.js (MIT), AnchorJS (MIT), Headroom.js
(MIT), Algolia's autocomplete (MIT), Fuse.js 6.6.2 (Apache-2.0). In `listing_libs/`:
List.js (MIT).
