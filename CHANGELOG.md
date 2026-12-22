# Revision history for `para`

## v0.4.3

- **The last release of the Python para.site.** It is succeeded by a new one written in
  Rust, the command `para`, in the same repository (<https://github.com/ickc/parasite>)
  from v0.5.0. Its `parasite.toml` is not the same: a site is moved by hand. The
  `parasite` command says so, once a build, on standard error; nothing else changed.

## v0.4.2

- **Requirements:** pandoc ≥ 3.1.2 (was 3.1): PDFs are typeset by Typst by default, and
  pandoc's `--pdf-engine=typst` came in 3.1.2.
- The quarto theme: a LuaLaTeX PDF in a language no longer loads `selnolig` (Quarto's
  template does, pandoc's does not), which a TeX Live without it could not typeset; only
  a few ligatures across word parts ("shelfful") differ.

## v0.4.1

- The quarto theme: a page's `format: typst:` map (`margin: {left: …, top: …}`) reaches
  Typst's template as a map (it was its text, which Typst refused); a deck's
  `format: revealjs:` `min-scale`, `max-scale` and its own `css`.
- `[site] output` may be a symbolic link out of the site's folder when the person
  building made it: the link is the path's last part, in a git work tree that does not
  track it (as a web root's publish script makes one). v0.4.0 refused it, so a site whose
  output was linked to where it is served could not be built. A link the repository
  ships, one of a site without git, and any under `--sandbox` are still refused.

## v0.4.0

- **What a site can make a build do** (see the documentation's parasite.toml page):
  - *Content never chooses what runs or what is read outside the site.* Front matter
    `from` is one of pandoc's formats (a path was a custom reader, a program); a page's
    `pdf-engine` is one of pdflatex, xelatex, lualatex, typst; a document's
    `output-options` is not read (it gave pandoc options: only a render filter sets
    it). Every file a page names (includes, images, bibliography, citation style,
    resources, a listing's file, a notebook, a link) is read only inside the site's
    **read roots**, judged as written and with its symbolic links resolved: the site's
    folder and the folders `[site] roots` lists. A read outside is a warning naming the
    page, and the content is left out. pandoc reads each source under its `--sandbox`.
    Nothing is fetched: a notebook's remote image stays a URL, a `bibliography` or
    `csl` that is a URL is left out.
  - *A configuration without `[site] local-code = true` runs no code of the site's.*
    pandoc's options from `[read]` and the profiles pass a list of those that read and
    format (`--lua-filter`, `--filter` other than pandoc-crossref, `--defaults`,
    `--pdf-engine`, `--extract-media`, `--output` and the like are an error naming the
    key); `[read] from` and a profile's `to` are pandoc's formats, an engine one of
    the four; a theme's hooks are those of para.site's own themes; nothing is imported
    from the site's folder. `local-code` is read from the site's own `parasite.toml`,
    not a theme's.
  - *A path is judged as the system resolves it*, each symbolic link followed where
    it stands (`link/..` is the folder above the link's target), as well as by its
    text; a file is read, copied or given to pandoc by the resolved path that was
    checked. A file the configuration names inside the site that a link takes
    outside the read roots is an error naming the key (name the link's target in
    `[site] roots`); a path the configuration itself writes outside is its statement.
  - *A page's metadata is checked as it finally is*, before an output's filters run,
    whatever put a key there: `output-options` is taken out (and is refused in
    `[theme.vars]` and in `--metadata`), and the files named for citeproc are checked
    on every read and again there (a profile's `--citeproc` runs it then).
  - *pandoc's options:* `--sandbox` is para.site's own, set last on each call that
    converts (the short ones for a title or a listing's text too); a flag takes no
    value (`--toc=false`) but a script's address.
  - *A page chooses LuaLaTeX only where the profile's engine is LuaLaTeX*: pdfLaTeX,
    XeLaTeX and Typst are confined to the site's folder, and it is not.
  - A page's includes are at most 100 000 files, as well as 64 MB; a category or a
    tag with a `.` or `..` part is its page's error; a gallery's folder is inside the
    read roots; a post that fails is left out of the feed and reported at the end;
    a watch rebuild reads a page as the build does.
  - *`parasite --sandbox`* trusts neither: `local-code` counts as false, `roots` is
    ignored, every file the configuration names outside the site's folder is an
    error (the site's `[theme]` table included), a template of the site's own is not
    read (a template names files for pandoc to read as its partials), LuaLaTeX is
    refused, Typst downloads no package, a folder is pruned only if it was found
    empty, and pandoc runs with `--sandbox` on every call. It is a list of refusals,
    not a confinement: build a site you do not trust in a container or another
    account as well.
  - *The programs a build starts* read no configuration of the site's: the link
    checker and the search indexer run in an empty folder (a `lychee.toml` or a
    `pagefind.toml` of the site's folder was obeyed: it can name a file to write
    over), lychee with `--no-ignore`; an OpenCC conversion is one of OpenCC's by
    name. A report of lychee's that is not its JSON is a message, not a traceback.
  - *Citations:* `citation-style` is checked as `csl` is; a style is checked by the
    name pandoc reads (`chicago` is `chicago.csl`); a dependent style is left out
    (citeproc would fetch its parent); in a profile's options the files for citeproc
    are checked when the configuration is loaded, and `--metadata-file` does not go
    with `--citeproc` or `--filter` there. A template is named with its extension.
    The call that writes a page runs under pandoc's `--sandbox` without `local-code`.
  - *The output folder* is inside the site's folder (its links resolved) unless it is
    given on the command line (`-o`); it is never the site's folder or one holding
    the sources; nothing is written through a link leading out of it. `--prune`
    removes only in a folder a build of this site made or found empty.
  - **Breaking:** a site that includes files from above its folder needs
    `[site] roots = [".."]`; one whose `output` is a link to a folder elsewhere is
    built with `-o output`; `--prune` in a folder made before this version is refused
    until the folder has been built once from empty; an option of pandoc's that is
    abridged or not on the list is an error without `local-code`. (`python -m para`
    takes the working directory off the module path for what it imports later, but
    a `para.py` in that folder is imported before it can: run para.site by its
    command, `parasite`.)
  - What stays open: a PDF by LaTeX of content you do not trust (pdfLaTeX and XeLaTeX
    run with `openin_any=p`; LuaLaTeX cannot).
- **A failing page** is reported with its source and the reason, the rest of the site
  is built, and the build fails at its end.
- **Fixed:** a site's Lua filter and a new `_metadata.yml` are read again when they
  change; a listing below the root that names a folder; a page's front matter kept as
  written when its format's includes are taken out; several patterns that a page
  could make slow; an include that includes itself is an error, and a page's includes
  have a size limit (64 MB).
- **Themes:** how pages look is a theme, a folder with a `theme.toml` (its settings,
  merged between para.site's defaults and the site's `parasite.toml`), its templates and
  its files, named by `[site] theme`: one of para.site's, or a path to the site's own.
  bootblog4, the only one so far and the default, moved from `para/templates` and
  `para/theme` to `para/themes/bootblog4`, with the style sheets, scripts and search form
  `defaults.toml` had. Sites build byte for byte as before. A theme can also copy
  folders into the output (`[theme] files`) and give every page template variables
  (`[theme] vars`).
- **The quarto theme:** the look of a Quarto website (Quarto 1.11.9's), for sites moving
  from Quarto; its pages have the same document as Quarto's: its navigation, title
  block (dates as `date-format`, categories, keywords), Open Graph and Twitter cards,
  callouts, figures, tables, footnotes,
  mermaid cells, column layouts, numbered code lines, layout panels, equation
  cross-references, references in the appendix, notebooks, the 404 page, reveal.js
  decks (a `revealjs` profile), a page's Other Formats, raw HTML tables,
  listings (a page's `listing`, of the table, the default or a site's own type: sortable,
  filterable, with categories, `listings.json`, and descriptions and thumbnails read
  from the listed pages' output) and Quarto's `{{< include >}}`. PDFs by Typst (a
  `typst` profile) with Quarto's template: callouts, numbered equations, subfigures,
  cross-references by Typst's own numbers, tables captioned above, code in Quarto's
  highlighting style. The theme needs pandoc 3.10 or later.
- **A theme's hooks:** `[theme] site-hook`, called once a build with the site's pages,
  gives pages variables made from other pages, the site files, and a step once every
  page is written; `[theme] preprocess` changes a Markdown source's text before pandoc
  reads it.
- **Named sidebars:** `[[navigation.sidebars]]` (Quarto's `website.sidebar` as a
  list): a page has the one that lists it, and a navbar item `"sidebar:id"` is a menu
  of one.
- **`.qmd` sources** are read as Markdown; a theme's preprocess may also read a notebook
  as Markdown (the quarto theme's: Quarto's cells and outputs).
- **Media from a filter's media bag:** an image a Lua read filter leaves in pandoc's
  media bag (a notebook's figure that an include read into a Markdown page) is written
  beside the page, named by its content: only the images the page still names once its
  filters have run, and nothing is fetched.
- **A notebook's figures and tables** (the quarto theme): an image output is a file
  beside the notebook's page, the figure of its cell's `#| label: fig-…` and
  `#| fig-cap:`; an HTML output is shown as it is, a data frame's table as Quarto's.
  `[theme] preprocess` may give the media of a source with its text.
- **Citations where there is a bibliography:** `[read] citeproc = "auto"` runs citeproc
  on a source whose front matter names one, from the source's folder.
- **Excludes from the folder:** an `exclude` starting with `/` matches from the
  collection's folder only.
- **Well-formed pages:** an attribute without a value in a source's raw HTML
  (`<video controls>`) gets an empty one.
- **A notebook's linked files** are found from its folder.
- **A page's own include files:** front matter `include-in-header`,
  `include-before-body` and `include-after-body` (Quarto's keys), from its folder,
  after the profile's.
- **A theme's format links and options:** `[theme] format-links`, a page's default
  `format-links`; `[theme] format-options`, the options of `format: NAME:` the theme
  reads itself.
- **Scripts keep their characters:** a control character in a script (which XML cannot
  hold) is written as a JavaScript escape rather than dropped.
- **A theme's Lua API:** `[theme] lua-api`, run before each of the site's own Lua
  filters with the source's and the site's paths (the quarto theme's: the parts of
  Quarto's `quarto` table such filters use).
- **Navigation text as Markdown:** `[navigation] text-markdown` gives the text the
  configuration names (not the pages' titles) pandoc's smart punctuation (Quarto's).
- **Folders' metadata:** `[read] directory-metadata` names a file (Quarto's
  `_metadata.yml`) whose metadata every source below its folder has, under its own.
- **Pages are well-formed XML** in more cases: inline JavaScript with `<` or `&` is in a
  CDATA section (behind `//` comments), and void elements in a source's raw HTML are
  closed.
- **Includes from files:** a profile's `include-in-header`, `include-before-body` and
  `include-after-body` (Quarto's keys) add files' text to its parts.
- **Hooks:** `[hooks] pre-render` and `post-render`, commands run before and after the
  build. They are the site's own code, as Lua filters given by a path in the site are:
  either runs only with `[site] local-code = true`. A post-render command is told the
  pages' outputs the build wrote (`$PARASITE_OUTPUT_FILES`, one path a line).
- **Links to sources** (`../a/b.md#x`) are written to their outputs, from the site's
  root (`{root}/a/b.html#x`), as Quarto does.
- **Navigation:** `[navigation] sidebar` (Quarto's `website.sidebar.contents`: paths,
  sections, `auto`) and `navbar` reach each page's template flat, with breadcrumbs and,
  with `page-navigation`, the previous and next page. `auto` (a glob, a folder, or
  `sidebar = "auto"`) is a tree of the folders' sections, ordered and named as Quarto's;
  `[navigation] titles = "markdown"` names its pages as Quarto does. A link to a file of
  the site's that is not a page (a PDF) is written from the page's root.
  `[navigation] tools` are icons beside the sidebar's title (Quarto's sidebar tools); a
  page whose front matter says `sidebar: false` has no sidebar.
- **A source's own reader:** front matter `from: markdown+hard_line_breaks` reads the
  source with that pandoc format and extensions (Quarto's `from`).
- **Search under a path:** results linked to the site's path twice when the site was not
  at the root of its host (`/sub/path/sub/path/a.html`); they link from the site's root.
- **Resources:** `[resources] globs`, files copied as they are (Quarto's
  `project.resources`).
- **Sources are found without entering hidden folders, the output or the store**, so a
  collection may be the site's own folder (`dir = "."`); an `exclude` glob also matches
  from the collection's folder (`.pixi/**`).

## v0.3.0

Breaking: `[minify.*]` is now `[bundle.*]`, and `--watch-with` is gone.

- **No minifier:** `[minify.css]` and `[minify.js]` are now `[bundle.css]` and
  `[bundle.js]`, and are concatenated only; tdewolff's `minify` is no longer used.
  The unused `minify_html` helper and HTML-filter hook are gone.
- **Copied files share their source's blocks:** `[files]` and media are a reflink
  (XFS, Btrfs) or a hard link on the sources' filesystem, a copy on another; nothing is
  duplicated on disk. `[files]` no longer need rsync. Output files are replaced, never
  written in place.
- **Serving while watching reloads pages** without livereload: `--serve --watch` uses
  the standard library's server and a small reload script. `--watch-with` is gone.
  Watching now rebuilds a page whose source changes (it never did: a path mismatch),
  also when an editor saves by renaming.
- **Fewer dependencies:** custom-inherit, coloredlogs and livereload are dropped;
  `pandoc-para[extras]` is watchdog only. Level names are coloured on a terminal only,
  and not with `NO_COLOR`.

## v0.2.3

- **Deterministic on any filesystem:** sources are read in path order, not the
  filesystem's, so posts of the same date are listed in path order, and the search
  index is the same, wherever the site is built.

## v0.2.2

- **Links:** a link or image URL from the site's root (`/about/`) is written relative
  to the page (`../../about/`), after the read filters, so a site works under any path
  (a GitHub project site, a path on a shared server). The lightgallery filters' photo
  links are relative too.

## v0.2.1

- **Post graph:** paragraphic 0.3 (`pandoc-para[graph]`). Its viewer pairs the
  posts that share a source through an index from each source to its posts, so a
  large site's graph opens faster; the graph itself is unchanged.

## v0.2.0

A rewrite around records, output profiles and incremental builds. The package is
`para` (on PyPI as `pandoc-para`), the site generator `para.site` (`from para.site
import Config, cli`); the command is `parasite`.

- **Configuration:** a site is configured by `parasite.toml`, merged over
  `para/defaults.toml`, which documents every key. A site's `run.py` is no longer
  needed (see the docs' migration page).
- **Pipeline:** sources are read into records (URL, title, dates, category, tags,
  description, search text, links, citations, outputs, media). Listings, feeds, the
  sitemap, search and the post graph come from records, and every file goes through one
  output tree. That tree refuses two producers of one path, writes only changed bytes,
  and reports or prunes (`--prune`) what the build no longer produces.
- **Incremental builds:** a record store (`.para/store.sqlite`). A source is read again
  only when its bytes, the site's code, pandoc, config, or a file its read touched
  changed; `--full` ignores the store.
- **Output profiles:** a source has an output per profile (`format: [html, slides]`).
  Content for some outputs uses Quarto's `.content-visible`/`.content-hidden`, and an
  output can have its own metadata (`format: NAME: metadata:`) and pandoc variables.
  Also `output-file`, and `format-links` with a profile's `label`.
- **PDF output:** a `pdf` profile, Typst by default, dated by the page, so a PDF is the
  same from build to build.
- **Languages:** BCP 47 tags, with lookups from the most specific to the least.
  Translations: `x.LANG.md` beside `x.md`, or made by OpenCC
  (`pandoc-para[opencc]`), linked with `hreflang`.
- **Filters by name:** Python (`module:function`) or installed Lua filters, chosen per
  document with `filters: [name, -name]`.
- **Media:** copied by reference (`[media.folders]`): only what pages use. After the
  build, lychee checks every link offline, and the build fails on broken ones.
- **Search:** Pagefind (`pandoc-para[search]`), indexing the records in the site's
  language, with tags and categories as filters, deterministic from build to build.
- **Post graph:** `graph.json`, a local graph on each page, and `/graph/` (needs
  `pandoc-para[graph]`, paragraphic ≥ 0.2).
- **Listings:** `description` instead of teasers, falling back to `subtitle`. The front
  page shows the newest posts, with an archive by year. Categories form a tree, and
  feeds carry the newest posts. Copyright years come from the pages' own dates.
- **Removed:** parsl (now a thread pool, `--jobs`), urlpath, tipuesearch,
  previous/next links, and the retired front-matter keys (`status`, `previewimage`,
  `slug`, …; para.site warns).
- **Output:** well-formed XHTML; pandoc ≥ 3.11's `--math-method`.
- **Requirements:** Python ≥ 3.12 and pandoc ≥ 3.1.

## v0.1.0

First release and proof of concept.
