---
title: Every key
description: para.site's defaults.toml, which a site's parasite.toml is merged over.
---

<!-- written by docs/makefile from src/para/defaults.toml and src/para/themes/bootblog4/theme.toml: do not edit -->

A site's `parasite.toml` is merged over the theme's `theme.toml`, merged over this file (see [parasite.toml](../configuration/)).

```toml
# para.site's defaults. The site's theme's theme.toml is merged over this, and the site's
# parasite.toml over that: tables key by key, everything else (strings, numbers, lists)
# replaced whole, and so are [files] and [bundle.*], which list the site's own entries.
# In strings, {root} becomes the relative path from the page to the site's root, and
# {years} the copyright years; in a profile's css, {prefix} is the root as a path's
# prefix ("" at the top, "../" below).

[site]
# drafts (front matter draft: true): "gone", not built; "unlinked", built but in no
# listing, feed, search, graph or sitemap (Quarto's draft-mode); "visible", as any page
# (also --include-draft)
draft-mode = "gone"
url = ""
# a string, or a table by language: { en = "…", zh-Hant = "…" }
title = ""
description = ""
author = ""
email = ""
# the site's language, a BCP 47 tag: "en", "zh-Hant" (Traditional Chinese), "zh-Hans"
# (Simplified); a page sets its own with `lang`
lang = "en"
timezone = "America/Los_Angeles"
logo = ""
copyright = "Contents © {years} {author}"
# the output folder, inside the site's folder (its links resolved, but for a link
# the builder made: configuration.md); one elsewhere is given on the command line (-o)
output = "output"
date-format = "%Y-%m-%d"
drafts = false
# how pages look: one of para.site's themes (bootblog4, quarto), or a path to a folder with a
# theme.toml (see para.themes), whose settings are merged between these and the site's
theme = "bootblog4"
# the site runs code of its own: [hooks], Lua and Python filters by a path in the site
# (lua = "filters/x.lua"), a custom reader or writer, any option of pandoc's, a PDF
# engine by path, its own theme's hooks; off, a site runs only what is installed. Read
# from the site's own parasite.toml only (not a theme's), and counted as off by
# `parasite --sandbox`
local-code = false
# the folders, besides the site's, that a page may have files read from (an include, an
# image, a bibliography), from this file's folder: [".."] for a site in a folder of its
# repository. A read outside them is a warning, and the content is left out
roots = []

# the site's other languages, a table each: [translations.zh-Hans]. A source
# x.zh-Hans.md is the translation of x.md, written beside it (x/index.zh-hans.html, its
# front matter falling back to x.md's), or a page in that language if there is no x.md.
# The versions of a page link to each other; listings and feeds show the primary.
#   name = "简体中文"   the language's own name (default: known for common languages)
#   convert = "hk2s"   made from each page in `from` without one: an OpenCC conversion
#                      (hk2s, t2s, tw2s, s2t, s2hk, s2tw, …; needs pandoc-para[opencc])
#   from = "zh-Hant"   the language converted from (default: the site's)
[translations]

[listing]
# the listings of posts: the front page, categories, tags, the archive (a site without
# posts has none; without listings, a page index.md is the front page)
enabled = true
# the front page: the newest `index-length` posts, the first `jumbotron` large, the next
# `grid` in a grid; older posts are in the archive
index-length = 10
jumbotron = 1
grid = 2
include-jumbotron = true
tag-cloud = [70, 280]
# the output profile of the derived pages (listings, the archive, the graph)
profile = "html"

[feeds]
rss = true
atom = true
length = 10

[sitemap]
enabled = true

# search (Pagefind, needs pagefind[bin]; without it, a warning): an index of the pages, and a
# search page
[search]
enabled = true
# the search page, a folder ("search/") or a file ("search.html")
page = "search/"

# links checked after the build with lychee (https://lychee.cli.rs), offline: every link
# and media reference from the site's files to its files must resolve, else the build
# fails (after writing the output). Without lychee installed, a warning
[check]
links = true
# regular expressions of links not to check: a site's file is a file:// URL
exclude = []
# regular expressions of the output's files not to read
exclude-path = []

[graph]
enabled = false
uncoloured = []
colours = 7

[media]
# convert PDF media embedded in sources (e.g. notebook outputs) to SVG
convert-pdf = true

# files copied as they are, to the same path: globs from the site's folder (Quarto's
# project.resources); one starting with "!" leaves out what it matches
[resources]
globs = []

# the site's navigation, for a theme that shows it. `sidebar`: a list of a source's path,
# { href, text } (a source or a URL; the text is the page's title by default),
# { section, href, contents = [ … ] } and { auto = "glob" } (sources, in path order), as
# Quarto's website.sidebar.contents; links to a source are written to its output.
# `page-navigation`: links to the previous and next page of the sidebar.
# `collapse-level`: the sections shown open, by depth (and the one holding the page)
# A page whose front matter says `sidebar: false` has none (Quarto's).
[navigation]
# the pages' links: a list of items, or "auto" (every page, as a tree of its folders),
# or a YAML file of them (a site's generated sidebar: website: sidebar: contents)
sidebar = []
# named sidebars, Quarto's: [[navigation.sidebars]] with id, title, contents (as
# `sidebar`'s) and collapse-level; a page has the one that lists it, and a navbar item
# "sidebar:id" is a menu of it (with `sidebar` set, every page has that one)
sidebars = []
# what names a page `auto` lists: "page", its title; "markdown", its front matter's
# title, else its first heading's Markdown as written (as Quarto's auto names it)
titles = "page"
# the text the configuration gives (an item's `text`, a section's name) is Markdown:
# smart punctuation, as Quarto writes it
text-markdown = false
page-navigation = false
collapse-level = 2
# the navbar: links and { text, menu = [ … ] }, at its left and right (Quarto's
# website.navbar)
navbar = { left = [], right = [] }
# icons beside the sidebar's title (Quarto's sidebar tools): { href, icon, aria-label,
# text } as the sidebar's links
tools = []
# a site without an index page: index.html redirects to the sidebar's first page
index-redirect = false

# commands run before the build (pre-render) and after it (post-render), in the site's
# folder: lists of arguments (no shell), "{output}" in them the output folder (also
# $PARASITE_OUTPUT_DIR). After the build, $PARASITE_OUTPUT_FILES lists the pages' outputs
# it wrote, one path a line. They are the site's own code: they run only with
# [site] local-code = true
[hooks]
pre-render = []
post-render = []

# folders of media, copied by reference: only the files pages use (their images, links,
# raw HTML, `image`, and what those files reference); source folder = output folder
[media.folders]
media = "media"

# folders of site files, copied whole (robots.txt, favicons, …): source folder = output folder
[files]
files = ""

# concatenated into the output: output path = [source files]; a source file the site does
# not have is the theme's
[bundle.css]

[bundle.js]

# window.MathJax, as a table; `macros-file` (a JSON file) is merged into tex.macros
[mathjax]

# What is built: each collection is a folder of sources with given extensions, built into
# `out` (a folder of the output) in the output profiles of `format`. Posts are `listed`:
# dated, and in the listings and feeds. `exclude`: globs of sources that are not,
# matching from the right (README.md: any) or from the folder; one starting with /,
# from the folder only (/README.md: the folder's own).
[[sources]]
dir = "posts"
ext = [".md", ".ipynb"]
listed = true
format = ["html"]
exclude = [".ipynb_checkpoints/**"]

[[sources]]
dir = "pages"
ext = [".md", ".ipynb"]
format = ["html"]
exclude = [".ipynb_checkpoints/**"]

[[sources]]
dir = "posts"
ext = [".markdown"]
format = ["slides"]

# Reading: pandoc's options, for every source and per input format (appended).
[read]
options = []
# a file of metadata in a folder that every source below it has, under its own front
# matter (Quarto's _metadata.yml): its name, or "" for none
directory-metadata = ""
# "auto": citeproc runs on a source whose front matter names a bibliography (Quarto's);
# "": as the options say (--citeproc)
citeproc = ""
# the reader of the Markdown sources, with its extensions ("markdown+mark", the project's
# `from` in Quarto); a source's front matter `from` is its own; "": markdown
from = ""

# The filters a site may use, in the order they run (a site's [filters] table sets the
# order: its filters first, in its order, then the defaults it does not mention). `python` is an importable
# "module:function" taking and returning a panflute Doc; `at` is "read" (after reading,
# for every output), "render" (named by a profile, for its output only) or "pre-render"
# (the same, before the other render filters, seeing the output's FORMAT); `inputs`
# limits a read filter to some input formats; `default` runs it on every document.
[filters.lightgallery-from-dir]
python = "para.panflute_filters:lightgallery_from_dir_filter"
default = true

[filters.lightgallery]
python = "para.panflute_filters:lightgallery_filter"
at = "render"

[filters.mathjax-bold-ell]
python = "para.panflute_filters:mathjax_bold_ell_filter"
at = "render"

# Output profiles: the writer (`to`), the template (a name of the theme's: post, index,
# slides; or a path), the URL of a source's output ({stem} is its name; "{stem}/" is
# {stem}/index.html), pandoc's options, the render filters, and the page's parts.
[profiles.html]
to = "html"
# what links from a page's other outputs to this one say (format-links)
label = "Report"
template = "post"
url = "{stem}/"
options = ["--mathjax", "--wrap=none"]
filters = ["lightgallery", "mathjax-bold-ell"]
show-image = true
# the page's parts (the theme's, unless the site sets them): style sheets and scripts
# (URLs), raw HTML in the head, at the start and end of the body, and a script after the
# scripts; the nav, the footer and the search form
css = []
js = []
header-includes = ""
include-before = ""
include-after = ""
script-include-after = ""
# files whose text is added to header-includes, include-before and include-after
# (Quarto's keys), in order
include-in-header = []
include-before-body = []
include-after-body = []
# a list of { text, href } and { text, menu = [ … ] }, or a table of them by language
nav = [
    { text = "Home", href = "{root}/index.html" },
    { text = "About", href = "{root}/about/" },
    { text = "Archive", menu = [
        { text = "Categories", href = "{root}/categories/" },
        { text = "Archive", href = "{root}/archive/" },
    ] },
]
footer = 'Contents © {years}         <a href="mailto:{email}">{author}</a>'
search-form = ""

[profiles.slides]
to = "slidy"
label = "Slides"
template = "slides"
url = "{stem}/present.html"
options = ["--mathjax", "--wrap=none"]
filters = ["lightgallery", "mathjax-bold-ell"]
show-image = true
css = []
js = []
header-includes = ""
include-before = ""
include-after = ""
script-include-after = ""
nav = []
footer = ""
search-form = ""

# a PDF: one engine per profile (`engine`: typst, the default, or a LaTeX engine), its
# template pandoc's for that engine unless `template` names a file; a document's
# `format: pdf: variables:` sets pandoc's variables (fonts, paper, …). A PDF is dated
# by its page's date (SOURCE_DATE_EPOCH), so it is the same from build to build
[profiles.pdf]
to = "pdf"
engine = "typst"
label = "PDF"
template = ""
url = "{stem}/index.pdf"
options = []
filters = []
show-image = false
css = []
js = []
header-includes = ""
include-before = ""
include-after = ""
script-include-after = ""
nav = []
footer = ""
search-form = ""
```

The default theme's, bootblog4's:

```toml
# bootblog4: the look of Nikola's bootblog4 theme (Bootstrap 4), para.site's default
# theme (README.md). Merged over para.site's defaults.toml, and under a site's
# parasite.toml, which overrides any of it.

[theme]
# the pandoc templates, by the names profiles give in `template`
templates = { post = "templates/post.html", index = "templates/index.html", slides = "templates/slidy.html" }

# the classes of the nav's HTML: para.helpers.nav's defaults, which are Bootstrap 4's
[theme.nav]

[bundle.css]
"assets/css/all-nocdn.css" = [
    "_css/bootstrap.css",
    "_css/rst_base.css",
    "_css/nikola_rst.css",
    "_css/code.css",
    "_css/theme.css",
    "_css/bootblog.css",
    "_css/custom.css",
]

[profiles.html]
css = [
    "{root}/assets/css/all-nocdn.css",
    "https://fonts.googleapis.com/css?family=Playfair+Display:700,900",
]
js = [
    "https://cdn.jsdelivr.net/npm/jquery@3/dist/jquery.min.js",
    "https://cdn.jsdelivr.net/npm/bootstrap@4/dist/js/bootstrap.bundle.min.js",
    "https://cdn.jsdelivr.net/npm/tocbot@4/dist/tocbot.min.js",
    "https://cdn.jsdelivr.net/npm/lightgallery@2/lightgallery.umd.js",
    "https://cdn.jsdelivr.net/npm/lightgallery@2/plugins/thumbnail/lg-thumbnail.umd.js",
    "https://cdn.jsdelivr.net/npm/justifiedGallery@3/dist/js/jquery.justifiedGallery.min.js",
]
script-include-after = """tocbot.init({
  tocSelector: '.js-toc',
  contentSelector: '.entry-content',
  headingSelector: 'h1, h2, h3, h4, h5, h6',
  collapseDepth: 1,
});"""
search-form = """<form class="navbar-form navbar-left" action="{root}/search/" role="search">
    <div class="form-group">
        <input type="text" class="form-control" name="q" placeholder="Search" autocomplete="off" />
    </div>
</form>"""
```
