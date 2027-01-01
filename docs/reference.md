---
title: Every key
description: All that parasite.toml may say, with the defaults.
---

A key not listed here is an error. The value shown is the default, or, after
"e.g.", an example. Paths are from the site's root. In an untrusted site they
must stay inside it ([trust](trust.md)).

# The site

```toml
[site]
title = ""
url = ""                    # where it is served; the feed, the sitemap and previews need it
description = ""
lang = "en"
output = "output"
theme = "para"              # or "ink", or a folder of the site's
logo = ""                   # an image in place of the title: its address in the site
header-includes = ""        # HTML in every page's head
footer = ""                 # HTML; {years} is the page's year, or the site's years
announcement = ""           # HTML above the bar
copyright = ""              # the feed's; {years} too
newest = 10                 # posts on the front page, a tag's page and in the feed
grid = 0                    # how many of them as cards, in a theme that shows cards
feed = false
feed-file = "rss.xml"
sitemap = false             # and a robots.txt naming it
nojekyll = false            # an empty .nojekyll, for GitHub Pages
open-graph = false          # previews for social networks and messengers
toc = true                  # contents on each page, unless the page says otherwise
date-format = "D MMM YYYY"  # e.g.; without it, dates as written
page-navigation = false     # previous and next, in the sidebar's order

[site.repo]                 # links to each page's source
url = "https://github.com/me/site"  # e.g.
subdir = ""                 # the site's folder in the repository
branch = "main"
actions = ["source", "edit", "issue"]  # e.g.; it must be given
```

# Collections

```toml
[[collections]]
dir = "posts"               # must be given; "" is the whole site
out = ""                    # where its pages go
listed = false              # its pages are posts
profiles = ["html"]         # for the pages that name none
ext = [".md"]               # also ".ipynb"
exclude = []                # from dir; a name with * is a pattern
```

# Navigation

```toml
sidebar = []                # entries, as below

[[nav]]                     # an entry of the bar
text = "Guides"             # e.g.; without it, the page's title
href = "guides/index.md"    # e.g.; a source, an address in the site, or a URL
icon = "document"           # e.g.
label = false               # show the text beside the icon
menu = []                   # entries under this one

[[nav]]
auto = "notes"              # e.g.; every page under a folder

[[sidebars]]                # shown on the pages it names
contents = []
file = "contents.toml"      # e.g.; a TOML file holding `contents`, instead of them
```

# Reading

```toml
[read]
from = "markdown"
filters = []                # on every page, for every output
bibliography = "refs.bib"   # e.g.
csl = "style.csl"           # e.g.
metadata-file = "meta.yml"  # e.g.; metadata under every page's own
default-image-extension = "png"  # e.g.
include-roots = []          # e.g.; when present, turns includes on

[read.ipynb]
from = "ipynb+smart+footnotes"
output = "best"             # or "all", "none"
keep-inputs = false         # keep the code
display = false             # with output = "all": read displayed Markdown, HTML and LaTeX

[filters]                   # for the pages that name them
name = { lua = "f.lua" }    # e.g.; or { builtin = "pandoc-xref" }, { wasm = … }, { external = …, cwd = "site" or "page" }
```

# Outputs

```toml
[profiles.html]
writer = "html5"            # a pandoc writer, or "pdf"
template = "page.html"      # a file of the theme
file = "index.html"         # {stem} is the source's name
label = "Page"              # e.g.; what links to it say
css = []                    # style sheets, by their place in the built site
filters = []
include-after = ""          # HTML at the end of the body
email-obfuscation = "none"  # or "references", "javascript"
show-image = false          # the page's `image` at the top
engine = "lualatex"         # for a PDF: or "xelatex", "pdflatex", "typst"
pdf-engine-opts = []
metadata-file = "pdf.yml"   # e.g.; metadata for this output only
```

# Files and images

```toml
[files]                     # copied whole: source = place in the site
static = ""                 # e.g.

[media]                     # copied when a page names them
downloads = "downloads"     # e.g.

[images]
resize = true
avif = false
widths = [480, 800, 1200, 1600]
jpeg-quality = 80
avif-quality = 60           # for a JPEG
avif-png-quality = 80       # for a PNG
avif-speed = 6              # 0, slowest and smallest, to 10

[images.sizes]              # e.g.; for a theme of your own: how wide an image is shown
body = "46rem"
figure = "46rem"
gallery = "12rem"
card = "20rem"
```

# Search, the graph, languages

```toml
[search]
page = "search/"            # or a source of the site's, search.md

[graph]
page = "graph/"             # or a source, graph.md; "" for none
icon = true                 # its icon at the right end of the bar
directories = 0             # 0: posts, coloured by tag; n: every page, by folder n deep
colours = 7
uncoloured = []             # tags never coloured
categories = "keywords"     # e.g.; every page, coloured by this front matter list
title = "pagetitle"         # e.g.; the key a page is called by, in place of its title
exclude = []                # e.g. ["404.html"]

[translations.zh-Hans]
title = ""                  # by default the site's
nav = []                    # by default the site's
convert = "hk2s"            # e.g.; made from the pages that have no translation
from = "zh-Hant"            # e.g.; the language converted, by default the site's
```

# The rest

```toml
[mathjax]                   # MathJax's own settings, passed on
macros-file = "macros.json" # e.g.; merged into tex.macros

[listing-templates]
"cards" = "templates/cards.html"  # e.g.

[build]
jobs = 8                    # e.g.; by default every processor
```
