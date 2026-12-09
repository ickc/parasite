---
title: parasite.toml
description: A site's configuration, as data.
---

A site is a folder with a `parasite.toml`. `parasite` builds the site in the working
directory from it.

# Merged over the defaults

para.site has a `defaults.toml`, which documents every key: see [every key](../reference/).
The site's theme's `theme.toml` is merged over it (see [themes](#themes)), and the site's
`parasite.toml` over that:

- tables, key by key: a site writes only what differs;
- anything else (strings, numbers, lists) replaced whole;
- `[files]`, `[media.folders]`, `[bundle.css]` and `[bundle.js]` replaced whole too, as
  they list a site's own entries;
- `[filters]` in the site's order: its filters first, then the defaults it does not
  mention.

# The parts

| table | what |
|---|---|
| `[site]` | URL, title, description, author, language, time zone, logo, copyright, output folder, drafts, theme, read roots, whether the site runs code of its own |
| `[listing]` | the front page, categories, tags and the archive, or none |
| `[feeds]`, `[sitemap]`, `[search]`, `[graph]` | what else is written |
| `[[sources]]` | collections: folders of sources, their extensions, whether they are listed posts, their output profiles |
| `[read]`, `[read.EXT]` | pandoc's options for reading, for every source and per input format |
| `[filters.NAME]` | the filters a site may use (see [filters](../filters/)) |
| `[profiles.NAME]` | output profiles: writer, template, URL rule, options, filters, the page's parts (see [output profiles](../profiles/)) |
| `[files]` | folders of site files, copied whole |
| `[media.folders]` | folders of media, copied by reference: only what pages use |
| `[bundle.css]`, `[bundle.js]` | style sheets and scripts concatenated into one file each |
| `[mathjax]` | MathJax's configuration, as a table |

# Themes

How pages look is a theme: a folder with a `theme.toml`, named by `[site] theme`. It is
one of para.site's (`bootblog4`, the default; `quarto`, the look of a Quarto website,
which needs pandoc ≥ 3.10) or
a path, from the site's folder, to a folder of the site's own. A `theme.toml` has the same tables as `parasite.toml` (the
profiles' style sheets, scripts, search form, `[bundle.css]`, …), which the site's
override, and a table of its own:

```toml
[theme]
# the pandoc templates, by the names profiles give in `template`
templates = { post = "templates/post.html", index = "templates/index.html", slides = "templates/slidy.html" }

# the classes of the nav's HTML (ul-class, li-class, a-class, dropdown-li-class,
# dropdown-a-class, dropdown-a-attrs, inner-ul-class, inner-li-class, inner-a-class),
# Bootstrap 4's by default
[theme.nav]
```

A file the theme's `[bundle.css]` names is the site's when the site has one at that
path, else the theme's: a site restyles by copying one style sheet.

# In strings

`{root}` becomes the relative path from the page to the site's root (`..`, `../..`, or `.`
at the top), and `{years}` the copyright years (a post's own, from its `date` to its
`date-modified`; a page without dates has the site's). The footer also has `{author}`
and `{email}`. No other braces are touched, so scripts need no escaping.

# By language

A string can instead be a table by language, used for the page's `lang`:

```toml
[site]
lang = "zh_tw"
title = { en = "KcIc", zh_tw = "祺" }
```

# What a site can make a build do

Building a site runs no code of the site's unless its `parasite.toml` says so, and the
person building can refuse even that.

**`--sandbox` is a list of refusals, not a confinement.** para.site and the programs it
starts (pandoc, a PDF engine, the link checker, the search indexer) run as you, with
your files and your network; the rules below are what para.site checks before it reads,
writes or starts something. Three rounds of review each found a kind of route the rules
before had not covered, so the list is not claimed complete. Build a site you do not
trust in a container, or as another account that has nothing of yours, as well as with
`--sandbox`.

| | |
|---|---|
| **Content can never** (sources, front matter, the files they include, media) | run a program or a filter of its choosing; give pandoc options (`from` is a format's name with its extensions; a PDF engine one of `pdflatex`, `xelatex`, `typst`, and `lualatex` only where the profile's engine is LuaLaTeX already; `output-options` is not read, whatever put it in a page's metadata); have a file outside the site's **read roots** read into a page (an include, an image, a bibliography, a style, a listing's file, a gallery's folder, a link that leads there); have anything fetched from the network; write outside the output folder |
| **A configuration can** (`parasite.toml`, a theme's `theme.toml`) | name more read roots (`[site] roots`); name the files and folders the site is built from, wherever it writes them (`[files]`, `[media.folders]`, `[bundle.*]`, `[mathjax] macros-file`, a profile's includes, a template, a bibliography); give pandoc the options that only read and format (see below); use installed filters by name; put the output in a folder inside the site |
| **`[site] local-code = true` adds** | the site's own code: `[hooks]`, Lua and Python filters by a path in the site, a custom reader or writer, any option of pandoc's, a PDF engine by path, the hooks of a theme of the site's own, a listing's own template, and Python modules imported from the site's folder |
| **`parasite --sandbox` takes away** | all the row above, whatever `local-code` says; `[site] roots`; every file or folder the configuration names outside the site's folder, the `[theme]` table's included (an error that names the key); a template of the site's own; LuaLaTeX; a package that Typst would download; pruning a folder on the word of the store in the site's folder. And pandoc runs with its own `--sandbox`, last, on every call that converts |

The **read roots** are the site's folder and the folders `[site] roots` lists (from the
configuration's folder: `roots = [".."]` for a site in a folder of its repository). A
path is judged as it is written and as the system resolves it, each symbolic link
followed where it stands (so `link/..` is the folder above the link's target, not the
one the link is in); the file read is that resolved one. A read outside is a warning
that names the page, and the content is left out.

A file or folder the **configuration** names is the site's statement of what it is
built from, wherever the configuration writes it: `/srv/assets`, `../shared/style.css`.
But a path written inside the site that a symbolic link takes outside the read roots is
an error naming the key: the link came with the content. A site that means it names the
link's target in `[site] roots`.

`local-code` is read from the site's own `parasite.toml`: a theme cannot turn it on. It
says the site's author vouches for the code in it; whoever builds a site they did not
write, or whose `parasite.toml` they have not read, builds it with `--sandbox`.

Without `local-code`, the options a configuration gives pandoc (`[read] options`,
`[read.EXT] options`, a profile's `options`) are those that read and format: reader and
writer formats, metadata and variables, `--metadata-file`, `--bibliography`, `--csl`,
`--citeproc`, the table of contents, numbering, math, wrapping, highlighting, the
include files, a `--template` inside the read roots (named with its extension), and
`--filter` for `pandoc-crossref` as installed. The ones that run code or write files are an error at
the start that names the key and the option: `--lua-filter`, any other `--filter`,
`--defaults`, `--pdf-engine` and `--pdf-engine-opt`, `--extract-media`, `--output`,
`--log`, `--data-dir`, `--resource-path`, a custom reader or writer; and so is any
option not on the list, or written abridged. `--sandbox` is para.site's own to set, and
a flag takes no value (`--toc=false`), but for a script's address (`--mathjax=URL`).
Metadata that is para.site's own is not the configuration's to set either, by
`--metadata` or in `[theme.vars]`: `output-options`. In a profile's options, the files
named for citeproc are the site's folder's and are checked when the configuration is
loaded, and `--metadata-file` does not go with `--citeproc` or `--filter` (the file
could name what they read, unseen): those belong in `[read] options`. The call that
writes a page runs under pandoc's own `--sandbox` as the read does, so a writer that
embeds the files a page names (`--to=rtf`, `fb2`, `ipynb`) embeds none.

A page's metadata is checked as it finally is, whatever put a key there (front matter,
a metadata block, a folder's metadata file, `format: NAME: metadata:`, the theme's
variables, an option): before an output's filters run, `output-options` is taken out,
and the files it names for citeproc (`bibliography`, `csl` or `citation-style`,
`citation-abbreviations`, pandoc-crossref's `crossrefYaml`) are those a page may read,
or those the configuration itself names by a full path. A citation style is checked by
the name pandoc reads (`csl: chicago` is the file `chicago.csl`); a page's style that is
no file of the site's is left out, and so is a dependent style, one that only names
another by a URL, which citeproc would look for and fetch: name the parent style's
file.

The programs para.site starts besides pandoc read no configuration of the site's:
the link checker (lychee) and the search indexer (Pagefind) each obey a file of the
folder they run in (`lychee.toml` or a table in `pyproject.toml`, `pagefind.toml`,
`.yml`, `.json`), so they run in an empty folder; lychee is given an empty
configuration and `--no-ignore`, so no `.ignore` of the site's says which pages are
checked. `[translations] convert` is one of OpenCC's conversions by its name, and a file
of that name in the site's folder is an error. para.site is run by its command
(`parasite`): `python -m para` in a folder imports a `para.py` that is there.

The output folder is `[site] output`, which is inside the site's folder (its links
resolved); a folder elsewhere is given on the command line (`parasite -o DIR`). It is
never the site's folder, nor one that holds the sources. A folder given with `-o` that
is a symbolic link out of the site's folder is used, and the build says where it leads.
So is `[site] output` when it is a symbolic link the person building made: the last part
of its path, in a git work tree that does not track it (a publish script's link to where
the site is served, git-ignored). A link the repository ships, or any of a site without
git, is the site's, and refused; under `--sandbox`, every one.
`--prune` removes files only from a folder that a build of this site made (the store
records it) or found empty; under `--sandbox`, only from one found empty.

What stays open: files the configuration names are read wherever it writes them (use
`--sandbox`), and a template among them names files for pandoc to read as its partials,
by any path, which pandoc's own sandbox does not stop (`--sandbox` reads only
para.site's own themes' templates); the options of a site with `local-code` are
pandoc's as they are, the files they name unchecked; an installed filter (`[filters.NAME] python`, `lua`) is
trusted with whatever it does, and a Python one is imported, so its module's own code
runs, when the configuration is checked; and **a PDF of content you do not trust is
safe only as far as its engine is confined**. pdfLaTeX and XeLaTeX are confined:
para.site sets TeX's `openin_any` and `openout_any` to `p`, so TeX reads no absolute
path and none through `..`, though it follows a symbolic link in the site's folder.
**LuaLaTeX is not confined** (its Lua reads any file): only the configuration chooses
it, a page cannot, and `--sandbox` refuses it. Typst reads inside the site's folder,
links followed likewise, and downloads a package a document imports that is not on the
machine, except under `--sandbox`; under `--sandbox` a site with a link leading out of
its folder gets no PDF.

# On the command line

The settings that are fields of the build (`parasite --help`) can be overridden there,
for one build: `parasite --include-draft`, `parasite --full`, `parasite --prune`,
`parasite --sandbox` (see [above](#what-a-site-can-make-a-build-do)).
