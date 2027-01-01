# para.site: design

para.site is a static site generator on pandoc: the crate `parasite` (the
library) and the command `para`. pandoc runs in process through libpandoc
(libpandoc-rs), or, for a site that is not trusted, inside libpandoc's
WebAssembly build. It succeeds the Python generator (this repository up to v0.4.3): a
new core built from the bottom up, for which the Python generator is a
reference for what sites need, not for how it is done. Functional
equivalence with it on the sites it built is the aim; identical bytes are
not.

This document is the specification as it stands. The code and the tests
cite its sections by name (`DESIGN, "Trust"`).

## Goals

1. **A site is a graph.** Every output is a pure function of named inputs.
   A build runs the nodes whose inputs changed and nothing else.
2. **One source, many outputs.** A source is read once and written once per
   output profile (a page, a deck, a PDF).
3. **Valid XHTML5 by default.** Every HTML page para.site writes parses as
   XML. Raw HTML a user brings is theirs.
4. **One more page costs O(1)** in reads, pandoc calls and files written.
   The rules that keep it, and the honest exceptions, are in "The graph".
5. **A directory is trusted or it is not.** One distinction, made by the
   person building, outside the site ("Trust").
6. **Programs come in two classes, behind one feature.** A tool para.site
   chooses and feeds one file it has confined, or a program the site steers;
   everything that starts a process is behind the Cargo feature
   `subprocess` ("Trust").
7. **A library first.** `para` is a thin wrapper; an editor links the same
   library to build a site and to preview a page ("The library and the
   editor").

## Principles

- **pandoc first.** A typical pandoc user is not surprised. pandoc's own
  Markdown syntax, its option names, its Lua filter API and its template
  language are preferred to anything new; templates are pandoc's, with no
  second template language; what pandoc does by default, para.site does
  too, unless a site asks otherwise. Quarto's design and API are not
  copied. What remains of Quarto's in the code is listed in "Quarto
  compatibility", as compatibility to be removed or redesigned: an API
  that filters need belongs in pandoc or libpandoc, not here.
- **A site's source may be changed** rather than a foreign behaviour
  reproduced. When a site relies on a quirk of the tool that built it
  before, the site is edited (a link closed, an attribute renamed, a hook
  run as the site's own step), and para.site stays simple.
- **Small and maintainable first.** A feature arrives when a site needs
  it, in the simplest form that serves it. When a rule needs a paragraph of
  exceptions, the rule is wrong. What is not built is in "Later" with one
  line of why; what is not built by decision, in "Decisions".
- **Measured, not guessed.** Costs are stated as the tests count them
  (reads, renders, writes) and, where it matters, as measured time and
  memory on real sites.

## Trust

Stated first, because the rest is built on it.

**Trusted, always:** the `para` binary, libpandoc, and the programs the
person building installed. The programs para.site may start are its
**declared dependencies**, listed in the repository's `pixi.toml` (with
their hashes in `pixi.lock`): that file is where a builder verifies them,
and `pixi install` provides them (TeX, too big for it, is taken from the
system's `PATH`). Trusting a program is trusting what it is, not what a
site can make it do: that is the table's "programs" row.

**A site directory is untrusted unless the person building says
otherwise.** Its content, its config and its code are one thing: whoever
can write one can write the others.

| | untrusted (the default) | trusted |
|---|---|---|
| pandoc | libpandoc's directory sandbox (pandoc whole in libpandoc.wasm), seeing the site and the theme, read-only | in process |
| reads | inside the site directory only, links resolved | wherever the config says |
| the site's filters | the built-in one, and wasm filters (given no directory) | also Lua filters and external JSON filters |
| programs | a tool (para.site chooses it and feeds it one confined file: pdf2svg) runs; a steered program (one the site names, or one whose input can make it read other files or run commands: an external filter, LaTeX, Typst) does not, and what needs one is skipped with one warning | run |
| the site's own templates | read, in the sandbox: their partials are confined with them | read |
| a listing's template | read when inside the site, and given to pandoc in the sandbox (pandoc's template language: data, no code); one outside it is left out, the listing shown as a list, one warning | read |
| output | inside the site directory, not through a link; or where the builder says on the command line | where the config says, links followed |

- **How trust is given.** `para trust [DIR]` records the directory's
  resolved path in the builder's own config (`para/trusted` in the system's
  config directory, as the `dirs` crate finds it), outside any site; `para
  untrust` removes it. `para build --sandbox` builds as untrusted whatever
  the record says. Nothing in a site can grant itself trust. The library
  takes `Trust` as an argument: an editor has its own gate.
- **Untrusted means not run, not hardened.** There is no allow-list of
  pandoc options and no per-tool confinement. In an untrusted site the
  config can set only what para.site's typed config has a field for; there
  is no pass-through of pandoc's command line.
- **One function makes every pandoc call**, so the mode holds by
  construction.
- **The sandbox.** libpandoc offers two: pandoc's own `--sandbox`, and the
  directory sandbox (`"sandbox": {"read": [...]}`), its answer for
  documents you don't trust. pandoc's own does not confine a template's
  partials (a theme's `${ ../../x() }`, a partial that is a link leading
  out); the directory sandbox does: pandoc sees only the mounts
  (`a_theme_reads_only_inside_the_site`). So an untrusted site builds in
  the directory sandbox, the site and the theme mounted read-only and
  nothing writable (para.site writes the pages, not pandoc). Its cost:
  wasmtime compiles libpandoc.wasm once per machine (about 20 s, then
  cached), each process loads it in about 0.25 s, and a small page's
  conversion takes 2.5 ms against 1.8 ms natively, in parallel as
  natively.
- **para.site's own reads** in an untrusted site (sources, config, theme)
  follow a link only when it resolves inside the site; one leading out is
  left out (a source) or an error (the config, the theme).
- **An output directory that is a symbolic link** is part of the site
  directory: a trusted site's is followed, an untrusted site's refused
  unless the builder names the output on the command line. **Below the
  output's root**, an untrusted build follows no link, wherever the root
  is. Pages are written as a new file renamed into place, never through a
  link (`an_output_that_is_a_link`, `a_link_inside_the_output`).
- **Programs are one feature.** Everything that starts a process (external
  JSON filters, a PDF engine, pdf2svg) sits behind the Cargo feature
  `subprocess` of the `parasite` library: on for `para`, off for a
  restricted build (an editor on iOS). Without it none of that code is
  compiled, and a site that asks for such a step gets one warning and the
  rest is built: the same path as an untrusted directory. One place
  decides: `engine::programs(class, trust)` answers "may this build start a
  program of this class" (a `Program::Tool` whenever the build has
  `subprocess`, untrusted too, run by its resolved path in an empty working
  directory; a `Program::Steered` for a trusted site only), and
  `engine::may_run(filter, trust)` "may it run this filter" (a built-in
  one and wasm always, Lua trusted, external a steered program).
  `Site::open` asks them once and keeps only what may run, so nothing later
  decides again. What it left out is `Site::warnings` from then on, a line
  each; and the programs among the filters of every HTML page (`[read]`'s
  and the profile `html`'s) are `Site::programs_left_out`, by name, for an
  application that shows no page without them and says why in its own words
  (`the_programs_every_page_lacks`).
- **Where programs are found** (`Options::programs`, a `Programs`: `path`,
  directories searched first, and `env`, variables set). Every program a
  build starts (an external filter, pdf2svg, a PDF engine) is started
  through `Programs::command`: a name without `/` is looked for in `path`
  first, then on the process's `PATH`; `path` is put first on the `PATH`
  the program is given (so what it starts in turn, a script's
  `#!/usr/bin/env python3` or a filter running `pandoc`, is found there
  too), and `env` is set over the process's environment. It is the
  builder's choice, as `--config` and `-o` are, never read from the site,
  and per `Site`: two sites opened in one process (an editor's worker)
  each have their own, with no process-wide `PATH` changed. `para` passes
  none, so it finds programs on its own `PATH`, as inside `pixi run`. An
  editor passes a site's own environment (Panda: the pixi environment
  beside a trusted site, found by reading files). The library knows
  nothing of pixi. What `Programs` changes is not in the build's keys (as
  the `PATH` never was): a build after another environment rebuilds only
  what changed. On Windows a program is `.com`, `.exe`, `.bat` or `.cmd`
  (the extension added where the name has none), and only the `PATH`'s
  absolute directories are searched, never the working directory, which may
  be the site. A `.bat` or `.cmd` file is run by `cmd.exe`, whose quoting
  is not the system's: it is left to Rust's `Command`, which escapes each
  argument and fails rather than pass one it cannot; para.site gives such a
  program only the output format's name or paths of its own making.
- **Search is not a program.** Pagefind is linked in as a Rust library: it
  reads no file of the site's and starts no process, so search is built
  untrusted and without `subprocess` too ("Search and the post graph"). It
  is a Cargo feature of its own, `search` (on by default); without it a
  site asking for search gets one warning.

## The graph

Nodes, each a pure function with a key (a hash of its inputs) and a value:

1. **source(path)** → the bytes' hash. Found by walking the site (the
   command) or told by the caller (an editor).
2. **read(source, reader settings)** → the document (pandoc JSON, through
   panir) and its **record**: URL(s), title, dates, tags, description, the
   local links and files it names. The record is small and serialisable.
3. **derive(records)** → what crosses documents: listings, tag pages,
   feeds, sitemap pieces, the post graph. From records only, never from
   documents.
4. **render(document, profile, site inputs)** → an output's bytes. The
   site inputs are the template, the bar (the navigation on every page) and
   the site's metadata, by hash.
5. **write(bytes, path)** → only when the bytes differ from what is there.

### Rules that keep it O(1)

- A page's render depends on its own document, its profile and the site
  inputs; on another page only through the **record fields it uses** (a
  link to a page needs that page's URL, nothing else). A change that leaves
  those fields alone stops there: a node whose value did not change does
  not wake its dependants (`a_change_stops_where_its_value_does`).
- **Listings are buckets anchored at the oldest page**, and a front page
  that shows the newest K (a site's own front page is in its place:
  `a_blog_with_a_front_page_of_its_own`). The buckets are **years**: a
  post's year, which no other post moves, so a backdated post changes its year's bucket alone.
  The archive is `archive/` and `archive/YYYY/`; a category's and a tag's
  page shows its newest K and links to its years (`tags/x/YYYY/`). The
  overview of the categories and of the tags (`categories/`, `tags/`) lists
  each term, linked to its page, and under it all its posts, newest first
  (date and title, as a year's page), so a reader reaches every post from
  one page: a post added to a term, or retitled, renders it again, one
  render whatever the site's size (its bytes are an exception below). Feeds
  carry the newest K. The sitemap's pieces are years too
  (`sitemap-YYYY.xml`, `sitemap-undated.xml`, which holds the front page
  the listings make; `404.html` is in none) behind `sitemap.xml`, which
  `robots.txt` names (`Sitemap:`) unless the site has its own among its
  static files.
- **The years are shown in place by script, from the pages that exist.**
  `assets/listing.js` (written for every theme; a page that has it says
  `listing-js`, which a site's own template turns into the script tag)
  works where a `div.listing-js` is: under a front page, a category's or
  a tag's page, a button fetches the next year's page (`archive/YYYY/`, as
  written, the posts already shown left out) and shows its lists under
  the posts; scrolling shows three years and then waits for the button,
  so that the footer stays reachable and a reader with a keyboard is
  not trapped. The archive is that and a filter: a box that loads the
  years it has not shown and narrows every line by words (all of them, any
  case, as a substring, so that Chinese works) of the line and of what the
  line carries as `data-q` (subtitle, description, category, tags); the
  categories' and the tags' overviews have the filter alone (they hold
  every post). `?q=` fills it. No new output, no new input of any page: a
  year's page is the one that already exists, so a build costs what it
  did (a post's description changes its year page and the overviews, as
  its title does). Without script a page is its lists and its links.
  Content search is Pagefind's, not this. Tested in WebKit by
  `scripts/listing/run` (not in CI: it needs podman).
- **Nothing stamped on a page comes from the clock.** One value comes from
  the whole site, its years (`{years}`: a dated page's year, else the
  first to the last year of the site's dates); it is one derived value, a
  key of each page showing it, so a post inside the range changes nothing
  that shows it, and a post in a new year renders those pages again
  (`the_site_years_are_one_value`).
- **What a directory fills in the navigation is fetched**, not written into
  every page: a sidebar, and a menu of the bar holding an `auto` entry, are
  each a file of their own ("The navigation").

### Keys

- **A read:** para.site's and pandoc's versions, the trust mode, the
  reader, the source's path and its bytes' hash; the reads' settings (the
  filters this build runs, a built-in one by its version and commit, a wasm
  or Lua filter by its bytes, a program by its name; citeproc's bibliography and style by their bytes;
  `metadata-file`'s bytes; the include roots; and every setting the read
  consults, `[read]` and `[read.ipynb]` whole, `[media]` and `[files]`).
  The index records the settings: when they differ, every source is read
  again (`a_read_setting_changed_reads_every_page`), as a source whose
  bytes did not change is not hashed again. Included files
  and folder metadata are a page's own inputs (their bytes in its key,
  their size and time in its cache entry).
- **The site inputs:** those versions and mode, the config's bytes, and
  every file of the theme (its partials among them).
- **A render:** the site inputs, the graph page's URL, the read key, the
  profile, the page's URL and its other profiles' URLs, and for each source
  it links to, that source's URL; what its listings show of each page they
  list; which sidebar it shows and its previous and next.
- A page's URL, category and whether it is a post come from its path and
  its collection, set again each build from the records (no read). A
  derived page is built from the records each build (O(N) in memory, no
  reads) and keyed by the site inputs, its URL and that document; a feed's
  or a sitemap piece's key is its bytes. A static file's copy is keyed by
  its path, size and modification time.
- **An output is skipped** when its key is unchanged and the file there is
  the one para.site left: the index records each written file's size and
  modification time, and a build compares them (one `stat` per output, no
  read). So a build into another directory (holding another generator's
  files, or an older build's), or a file put in place of one of para.site's,
  writes it again; recording the output directory instead would cover the
  first case only. An output no longer made is removed only while the file
  there is still the one para.site left: a file it did not write is never
  removed (`another_output_is_written_whole`). On the blog of 1,000 pages
  (2,051 outputs, 8 MB) a build with nothing changed takes 12.7 ms against
  12.3 ms before (the `stat` was made before too, as an existence test);
  reading and hashing every output instead would add 7 ms there, growing
  with the output's bytes.

### Costs, as the tests count them

In a blog of 10 and of 1,000 pages (one tag, one category, a feed, a
sitemap, the newest 5 shown, the post graph and search):

- one more post: 1 read, 12 renders, 12 writes (the post, the front page,
  the archive's year, the tag's page and year, the category's page and
  year, the overviews of the tags and of the categories, the feed, the
  sitemap's piece, `graph.json`), and the search step's few files
  (`one_more_post_costs_the_same`); naming a new image, one write more
  (`one_more_post_naming_an_image_costs_the_same`); in two profiles, one
  render and write more;
- an older post retitled (not among the newest K): 1 read, 7 renders, 7
  writes (the post, the three year pages listing it, the two overviews,
  `graph.json`);
- a post in a new year: `3y + 16` renders in a blog of `y` years
  (`the_site_years_are_one_value`);
- an included file changed: its page alone, 1, 1, 1
  (`an_included_file_is_a_dependency`);
- a page added to an `auto` sidebar: the page and the sidebar's file
  (1, 2, 2); with `page-navigation`, its two neighbours too (1, 4, 4)
  (`a_sidebar_is_a_file_of_its_own`);
- a page added under a fetched bar menu and a sidebar of the same
  directory: 1, 3, 3; with `page-navigation`, 1, 5, 5
  (`a_bar_menu_a_directory_fills_is_a_file_of_its_own`);
- a page a listing names, or a new value it shows: one render and write
  more per listing page (`listings_and_sidebars`).

A second build with nothing changed runs nothing
(`nothing_changed_runs_nothing`). A draft (`draft: true`) keeps its read
and record and makes no node. An unlisted page (`unlisted: true`) is built
at its URL and shown nowhere else: in no listing, feed, sitemap, search or
post graph (`a_blog`).

### Honest exceptions

- The command finds what changed by walking the tree and comparing size
  and modification time, and checks each output is the file it left: O(N)
  `stat`, no reads. An editor passes the changed path and skips the walk
  and the outputs' check.
- A change to a site input (the template, the config, the bar as the
  config writes it out) renders every page: it is a change to every page.
  An entry of the bar named by a page's title (an entry without `text`)
  renders every page when that title changes.
- Search sees the whole site. Pagefind has no incremental indexing, so
  when any page it indexes changed (its URL, read key, title, tags or
  category) it indexes all N pages again, their text from the cached
  documents (O(N) cache reads, no source read), and writes only the files
  whose bytes differ. On a site of about 100 pages the step takes 0.2 s.
- `graph.json` is one whole-site file, as the feed is one: one more post
  rewrites it (O(N) bytes, from the records in memory). Its viewer reads it
  whole, so it is not split.
- The overview of the tags and of the categories lists every post under
  each of its terms, so its bytes grow with the site (O(N) per post's
  terms): one render still, a page of 100 KB for the tags of the blog of
  1,000 posts, whose retitled post builds in 0.13 s, search included. A
  reader who wants every post on one page is what it is for; split by
  year if a site grows past what a page should hold.
- The cache's index is written whole each build (O(N) bytes, small at
  1,000 pages).

### Outsourced, and the cache

Parallel execution is `rayon`, hashing `blake3`, config `serde` and
`toml`. The graph's shape is fixed (sources, reads, then renders and
writes, the derived pages among the renders), so its order is the code's:
a graph library and an incremental framework (salsa, which keeps nothing
between runs, the case the command needs) were weighed and left. The
cache is para.site's own and small: the documents read, by key
(`docs/<key>.json`, with the files a page put beside it), and one index
file (each source's size, time, read key and record; each output's render
key); kept in the builder's cache directory (`para/<hash of the site's
path>`, from `dirs`), never in the site. Deleting it is always safe.

## Paths

A site means the same on every system, and builds the same bytes.

- **What a site and its output name is `/`-separated**: links, cache keys,
  the sitemap, the search index, the graph. What is given to the system is
  the system's; a resolved path is used without the `\\?\` Windows'
  `canonicalize` puts in front, which pandoc and the programs a site starts
  would not take.
- **A name from a site may mean more on Windows** than a file in a folder:
  `\` separates; `C:x` is another drive; `\\server\share` is a server,
  which is sent the user's credentials when a file there is opened; `nul`,
  `con` and `com1.txt` are devices; `a.md:x` is a stream of `a.md`; a dot or
  a space at the end is dropped. A path of an untrusted site's that is on
  another drive or share than the site, or holds such a name, is left out
  before the system is asked about it, and then, as everywhere, it must
  resolve inside the site. A junction is a link (a walk follows none; an
  untrusted build writes through none).
- **A tag, a category, an alias or a source that Windows cannot give a
  file** (`a:b`, `etc.`) is an error there naming it, not another URL: the
  site would otherwise differ by the system that built it.
- **The sandbox's names.** libpandoc.wasm sees `C:\a` as `/c/a` (what
  libpandoc-rs mounts): the paths para.site gives it in an untrusted build
  (the template, the bibliography, the include roots) are given so.
- **A write** is a new file renamed over the old. Windows refuses while
  another program holds the old one open without sharing its deletion (a
  virus scanner, an indexer): tried again for about a second.
- **Names differing only in case** are one file on Windows and macOS (by
  default) and two on Linux: a site should not have both.

## Engine

A trait, so that the core does not name pandoc's binding:

```rust
trait Engine: Send + Sync {
    fn read(&self, source: &[u8], from: &Reader, trust: Trust) -> Result<Document>;
    fn write(&self, doc: &Document, to: &Writer, trust: Trust) -> Result<Vec<u8>>;
    fn version(&self) -> String; // in every key: a new pandoc rebuilds all
}
```

libpandoc-rs is the first and `para`'s own. A lighter engine (pandadown, for
a phone) is not built.

**libpandoc.wasm in a web view** (`webview.rs`, the `webview` feature) is for
an application that must not carry pandoc: para stays in its process and
each read or write is a call to a page, through a `Broker`, a queue the
host's page takes calls from and answers into.

- **One call at a time**, the next once the page answered, though the page
  asks for more meanwhile (it has to, to hear that a call is given up): a
  call's limit then counts its own run, and the order is the broker's.
- **What someone waits for goes first.** A build puts a call a thread in the
  queue, and a preview is two calls at least. The host runs a preview, or a
  site's opening, in `Broker::first`: its calls go before all others, which
  wait until it ends, so a build delays it by the one call that runs. That
  one is not stopped. Between two of these a waiting call has its turn, so
  that a build ends however often someone types
  (`what_someone_waits_for_goes_first`). `first` goes by the calling thread:
  `Site::preview` and `Site::open` call the engine on it alone.
- **No page** is said when none took or answered a call for `start`, not when
  a call waited that long: behind a big build's others it may
  (`a_long_queue_is_no_page_gone`).

## Profiles, templates, themes

### Profiles

- A **profile** is a writer, a template, typed options, filters and a URL
  rule. `[profiles.NAME]` has `writer` (pandoc's; default `html5`),
  `template` (a file of the theme; `page.html`), `file` (its name in the
  page's directory; `index.html`), `label` (what links to it say), `css`
  (style sheets after the theme's, as URLs from the output's root, not
  the site's: each is made relative to the page, and one with a scheme or
  starting with `/` is kept as written; `css` neither reads nor copies
  the file, which reaches the output by `[files]`, so a site's own sheet
  is named where `[files]` puts it: `static/x.css` under `static = ""` is
  `x.css`), `filters`, `include-after` (raw HTML at the end
  of the body), `email-obfuscation` (pandoc's), `show-image`,
  `metadata-file` (pandoc's `--metadata-file` for that profile's outputs
  alone, under each page's own; a site input: `a_profile_metadata_file`),
  and for a PDF `engine` and `pdf-engine-opts` (pandoc's
  `--pdf-engine-opt`, after the engine's own). `html` exists unless the
  site sets it, and makes the derived pages.
- A page names its profiles in its front matter (`format: [html, slides]`,
  or a map whose keys are the names; `format: {NAME: {...}}` sets metadata
  for that profile, and `format` itself is gone from that output's metadata,
  so another profile's raw header is no citation to citeproc), else takes
  its collection's `profiles` (`["html"]`).
  Each output links to the page's others (`output-links`).
- **URLs.** The page's directory and the profile's file (`x/index.html`).
  `file = "{stem}.html"` makes the page the file `a/b.html` instead of the
  directory `a/b/` (the first profile of a page decides; `pages_at_stem_html`);
  `{stem}` takes any suffix (`{stem}-slides.html`, `{stem}.pdf`). A page's
  `output-file` names its file in its directory instead of its source's; a
  profile's own (`format: {NAME: {output-file}}`) names that profile's file
  alone, and is the page's URL when it is the first profile's. Both are in
  the record, so the URL is still set each build without a read. A page at
  a file's URL (`404.html`) has its `index.html` profile only; `404.html`,
  which a server shows at any depth, makes its links from the site's path
  (`/`, or `url`'s path), where every other page's links are relative.
- **Writing a URL.** One rule for every URL para.site writes from a path
  (a page's, a term's, a file's): a space, a control character and
  `"<>\^`{|}` are percent-encoded (a tag `a b` is at `tags/a%20b/`; `%`,
  `?` and `#` are kept, so a URL the config writes keeps its query and
  fragment), and a relative one whose first segment holds a `:` starts
  `./`, else a browser reads `AB:CD/` as a URL of scheme `ab`
  (`a_name_holding_a_colon_is_no_scheme`). Read back, a URL has a scheme
  when its first segment holds a `:`: the same rule.
- **Aliases.** A page's `aliases` (from its directory, or from the root
  with `/`) are derived pages that send the reader to it (a refresh and a
  line of script keeping the query and fragment), where no page is. A site
  with no front page whose sidebar names one gets an `index.html` that
  redirects to it.
- **Content per profile**, a transform built in, run at the render: a div
  of class `content-visible` is kept, unwrapped, when its `when-format` is
  the profile's name (or its `unless-format` is not); `content-hidden` the
  other way round, and alone hides always. Profile names only. So the rule
  stays one read per source and one render per profile: the read, its
  filters and the record see every profile's content (a key a little wider
  than needed, never narrower).
- **Site settings** in `[site]`: `title`, `url`, `description`, `lang`,
  `output`, `theme`, `header-includes`, `footer`, `announcement` (raw HTML
  above the bar on every page of the `para` theme, a site input), `newest`,
  `grid`, `feed` (and `feed-file`, `rss.xml` unless named: where a moved
  site's readers subscribe, as a feed reader follows no page's redirect;
  every page of both themes links it, none while no post makes one:
  whether it is written is a derived value in each render's key, as the
  years are;
  `feed_file`), `sitemap`, `copyright` (`{years}`), `logo`, `nojekyll`,
  `open-graph`, `toc`, `date-format`, `repo` (links to view, edit and
  report an issue on each page's source), `page-navigation`.
- A page's `toc` (and `toc-depth`), `number-sections`,
  `top-level-division`, `fontsize`, `from` (the page read again with that
  reader: `markdown...`, `pfm...`, or one with its engine named,
  `pandadown:gfm`) are pandoc's. Dates are shown as written, or by `[site]
  date-format` (tokens `YYYY`, `MMMM`, `MMM`, `MM`, `M`, `DD`, `D`, `Do`);
  listings sort by the date as written.
- **Control characters.** A Markdown source's characters below U+0020 but
  tab, line feed and carriage return (XML forbids them; pandoc writes them
  as they are) are dropped before the read, and a terminal's escape
  sequences (`ESC [ … m`) whole.

### Maths

MathJax, on every HTML profile (pages and decks): pandoc's `mathjax` method
leaves the TeX in `\(...\)` spans (valid XML) and the theme loads MathJax.
Not MathML: it would make texmath a dependency of every page with maths (a
lite engine has none), and MathJax's fonts are wanted. Its config is one
table, `[mathjax]` (`window.MathJax`; `macros-file`, a JSON file of the
site's, merged into `tex.macros`), written to `assets/js/mathjax-config.js`
and loaded before MathJax: a file, so no script in a page has to be
XML-safe. No choice of engines until a site needs one.

### Themes

Themes are data (pandoc templates, CSS, a little script), embedded in the
binary. A theme is one pandoc template, `page.html`, for pages and
listings alike (a listing sets `listing` and gives its posts as `index`),
and the partials it names. `[site] theme` names a built-in theme
(`para`, the default; `ink`) or a directory of the site's,
committed with it. A site's own theme is `page.html` and the partials it
names, and an `assets/` directory (style sheets, scripts, fonts) written to
the output's `assets/` as a `[files]` entry would be, so it is a site input
like any file (a change is written again). Every theme turns pandoc's own
document style off (`document-css`); a site's own may turn it on again by
`document-css: true`. The lightbox of a gallery is written to
`assets/photoswipe/` for any theme, for its template to link. The built-in
partials (`og.html`, `slidy.html`) are not shared with a site's theme: it
copies the ones it uses. The theme is read inside the site like any file of
an untrusted site (the directory sandbox sees the site and the theme only).

- **para** (`theme/para/`, its README): a small theme with no framework.
  One template and its partials, one hand-written style sheet with custom
  properties (light and dark by `light-dark()`, the system's mode or a
  toggle's, remembered), one small script (`para.js`: the toggle, copy
  buttons on code, folds, tabs, fetched navigation). Its pages: an
  announcement, the bar (`[[nav]]`), a sidebar, the content, the table of
  contents (pandoc's, on unless `toc: false` or `[site] toc = false`),
  repository links (`[site.repo]`), previous and next (with
  `page-navigation`), the footer. On a narrow screen the contents are a
  fold above the content. A page without a title is called by its file's
  name. The title block shows `date-modified`, `institute` and `abstract`
  as pandoc's own template does. A page's `body-classes` are its `<body>`'s
  classes, for a site's style. A `.panel-tabset` div's headings are left out
  of the contents and become tabs (buttons of role `tab` in a `tablist`,
  arrow keys, Home and End; without script the panels follow one another
  under their headings). Callouts (`.callout-note`, `-tip`, `-warning`,
  `-important`, `-caution`) get a title from a transform built in (their
  `title`, a heading first in them, or their kind; none for
  `appearance="minimal"` or `"simple"` without one), and `collapse` makes
  them a `<details>`. A code block of class `mermaid` is a `<pre
  class="mermaid">` for mermaid's script, which the site loads. A block that
  scrolls sideways (code, a table) is focusable.

**Open Graph.** With `[site] open-graph`, every page and deck of both
themes (a partial, `og.html`) has Open Graph's `og:title`,
`og:description`, `og:site_name` and `og:image` (the page's `image`,
else its first image that is a file of the site or a URL: not a figure
a filter fills; `open_graph_image`). A page's description (`og:description`
and `<meta name="description">`, Open Graph or not) is its `description`,
whole, else its `abstract`'s opening sentences, else none: no tag. The
abstract's plain text is cut (`listing::opening`): its first paragraph
only; whole sentences from the start while they stay within 200
characters (counted as characters, not bytes), at least the first; a
first sentence over 200 cut at a space with "…" (at a character, if it
has no space). A sentence ends at `.`, `?` or `!`, with any closing quotes
or brackets after it, before a space or the end, or at `。`, `？` or `！`
with no space; a single capital's dot ("J. Smith", "U.S.") is no end,
and a dot inside a number ("3.5") has no space after it. Other
abbreviations ("e.g.", "Dr.") are taken as a sentence's end. 200 is what
previews show: X cuts a card's description at 200, Facebook's and
LinkedIn's cards show about two lines of it, search results about 160.
Only the front page (the
root, `index.html`, a source's or the derived listing's) falls back to the
site's `description`; a page made of the site's lists (the archive, a
year, a category or tag and their overviews, the search page) has none.
The feed's channel is described by the site's, its items only by their
own.

### The navigation

- `[[nav]]` (the bar) and `sidebar` are lists of the same entries: `href`
  (from the root, a URL, or a source, `a.md`, meaning its page's URL),
  `text` (without it, a source's title, else its first heading), `menu` (a
  menu in the bar, a section in the sidebar; inside it an entry without
  `href` is a header, `text = "---"` a separator; a top-level one without
  `href`, a disabled entry), and `auto` (`{ auto = "dir" }`, `""` the whole
  site): the pages under that directory, pages before sections, names
  compared in upper case, a directory a section linked to its index, the
  site's own index left out. A section may have an `href` and may hold
  sections (the template's levels alternate between `item.html`, key
  `menu`, and `item2.html`, key `items`: in pandoc's templates, iterating
  `it.menu` binds the entry's own `menu` to the entry, so one partial would
  recurse forever). Entries are resolved once a build from the records.
- **No partial calls itself.** pandoc expands a template's partials when
  it compiles the template, at every page, a partial calling itself (or
  two calling each other) up to its limit of 50 levels, each read from
  its file and parsed again, however shallow the navigation: that was
  about 20 ms of every page natively and 70 to 80 ms in the directory
  sandbox, most of a small page's time. So the build's theme has one
  entry partial a level, made from the two above, each calling the next
  (`item.html`, `item2.html`, ... `item8.html`), the last calling none;
  a navigation deeper than 8 levels (`NAV_DEPTH`; the deepest of the
  sites cut over is 5 levels) is an error at `open` and at a build, which says
  how deep: never cut short. Every page is the same as before, byte for
  byte.
- `[[sidebars]]`, each with its `contents`, is shown on the pages it names,
  a page showing the first naming it; `sidebar`, if set, on the others; a
  page neither names has none. A sidebar's `file` (from the site's root,
  inside it when untrusted) is a TOML file holding its `contents` instead,
  for a book's contents a script of the site writes; read when the site is
  opened, as the config is (an editor opens the site again). It is not a
  site input: what it holds reaches a page as every sidebar's entries do,
  through the sidebar's file and which sidebar the page shows, so a page
  added to it costs that file and that page (`a_sidebar_from_a_file`). It
  holds entries only: no general include of another config.
- **The bar** is on every page, its page's entry marked current, and is a
  site input by its key.
- **A sidebar is a file of its own**: `assets/sidebar.html` (`sidebar`),
  `assets/sidebar-N.html` (the `N`th of `[[sidebars]]`), written by the
  theme's `sidebar.html` with links from there, none current, keyed by its
  entries. It is a small XHTML page (the site's name linking home, the
  list, `noindex`), checked as every page. A page carries only a fold,
  closed (`<details class="side" data-src="…">`, its summary "Pages"),
  holding a link to that file: what a reader without script gets, the list
  one click further.
- **A menu of the bar that a directory fills** (one holding an `auto`
  entry at any depth, without an `href` of its own) is a file of its own by
  the same mechanism: `assets/menu-N.html` (a language's own bar's
  `assets/menu-LANG-N.html`), by the same template. The page carries the
  menu's fold, closed (`<details name="menu" data-src="…">`), holding the
  menu's text linking to the file. A menu written out by hand stays in the
  page. The rule: what `auto` fills is fetched, what the config writes out
  stays in the page.
- **Fetching.** `para.js` treats every fold with a `data-src` alike: once
  the page is loaded (not when the fold is opened, so the list is in place
  before the reader opens it, and the browser keeps one file for every
  page) it fetches the file (same origin, no other request), parses it with
  `DOMParser` (never `innerHTML`), takes the file's first element of the
  kind of the fold's last (`nav` for a sidebar, the list for a menu), makes
  its links absolute from the file's URL, marks the page's own entry
  `aria-current="page"` (URLs compared without a query, a fragment,
  `index.html` or `.html`), typesets its maths with the page's MathJax if
  the page loads it, and puts it in place of the link; a reader whose focus
  was on the link is moved to the page's entry, else the first. A fetch
  that fails (a page opened from a file) leaves the link. Escape and a
  click elsewhere close a menu.
- **The sidebar is remembered open for the visit**: opened, it is open on
  the next page until the reader closes it (`sessionStorage`, set on its
  fold's `toggle`); `para.js`, in the head, opens it as soon as the parser
  has made it (a `MutationObserver`, else at `DOMContentLoaded`), so it is
  never drawn closed first, and hides its link until its list is in place.
  Without storage it starts closed.
- **Previous and next** are behind `[site] page-navigation` (off by
  default: no links, nor `rel="prev"`/`"next"`): the page's neighbours in
  its sidebar's order, in its render key.
- Costs are in "The graph". On a real site of about 60 pages with an `auto`
  sidebar, one page added went from every page rendered (65 renders, 1.0 s
  and 826 MB trusted) to 5 (0.14 s and 231 MB); the sidebar's file is
  5.3 KB (1.5 KB compressed).

### Decks

A deck's template is not part of the site's theme. A profile's `template`
names a file of the theme, else a built-in deck template (`slidy.html`,
`revealjs.html`), so a site's own theme needs no copy of either; with no
`template`, a `slidy` or `revealjs` writer takes its own, any other the
theme's `page.html`. The built-in ones are written to the build's cache
and that directory is one more the engine may read.

- **slidy**: pandoc's writer and template (`theme/slides/slidy.html`, with a bar linking home and the page's other outputs), whichever the theme.
- **reveal.js**: a profile whose writer is `revealjs` is pandoc's writer
  with `theme/slides/revealjs.html`, pandoc's own template with its
  void elements closed (so a deck is XHTML), reveal.js from the site
  (`assets/revealjs/`), and in place of a reveal.js theme one small style
  sheet, `assets/para-reveal.css` (the `para` theme's type and colours,
  light, and a `.smaller` class). reveal.js is a pinned copy (6.0.2, the
  version pandoc's template is written for; `theme/revealjs/README.md`),
  embedded in the binary and written only into a site with a deck: nothing
  is fetched at the build, and a deck needs no network but for the fonts
  and MathJax (reveal.js's MathJax 4 plugin, with the site's `[mathjax]`
  settings and pandoc's delimiters only).
  A page's options for the profile are pandoc's variables; `slide-level`
  is pandoc's option. One more deck beside its article costs its read and
  its two outputs (`a_deck_beside_its_article`); reveal.js's files are
  written once.

### PDF profiles

A profile whose writer is `pdf` has a typed `engine` (`lualatex`, the
default; `xelatex`, `pdflatex`, `typst`); a page's `pdf-engine` picks
another. pandoc writes LaTeX or Typst with its own template and none of
the theme's variables; the engine runs as a steered program (a trusted
site, `subprocess`), in a fresh scratch directory holding that file and
the pictures it names that are the site's files (each where the document
names it, its place in the output), LaTeX again while its log says "Rerun"
(three runs at most). The PDF's
bytes go through the write node like any output; a failure is the page's
error with the log's last lines. pandoc's LaTeX reaches the engine as
pandoc writes it (under LuaTeX in a language its template loads
`selnolig`, which the TeX must have). Untrusted, or without `subprocess`,
a PDF profile is skipped with one warning. Cost: one more render and write
per page that asks for it (`folder_metadata_and_page_filters`).

### Fonts

The `para` theme is set in serif, in the fonts of font.kolen.dev: the head
links its `faces.css` (with preconnects), and `para.css` names the families
it declares, with fallbacks that hold if it is unreachable: TeX Gyre Schola
for the text (about 17 px, lines at 1.45), JetBrains Mono for code,
Gentium for `lang="el"`. The sidebar and the contents keep lines at 1.55,
so that each link is a 24 px target (WCAG 2.2). A site's style sheet may
set `--font-body`, `--font-mono` and `--measure`.

### Accessibility

Every built-in theme is tested for accessibility, and a theme with a
failure does not ship. `scripts/a11y/run` builds the fixture
(`scripts/a11y/site`: the combinations that go wrong in practice, code
inside a heading, a link, a callout or a table, links inside each, each
syntax-highlighting token on its background, a listing's cards, the tags' overview, a post's
tags, a wide code block, listings as a list, a table and by a template, an
announcement, an abstract, a bibliography, a notebook's coloured output,
a gallery, the post graph) with each built-in theme, and runs axe-core (WCAG 2 A and AA) in
Playwright's Chromium, in its container with no network, in light and in
dark, and Tabs through every focus stop checking for an outline or a
shadow; more built pages may be given as arguments.

- The pages are served to the browser over localhost inside the container
  (a small server in `axe.cjs`, reading `target/` only), as a fetched
  sidebar needs.
- The pages are checked in their real fonts: the run fetches
  font.kolen.dev's `faces.css` and the files it names once
  (`target/a11y/fonts`) and serves them in its place; a page linking it
  that did not load its body face fails.
- On a page with a sidebar the run opens it with its file held back, puts
  the focus on its link, then lets the file through: the list must arrive
  and the focus be on the page's entry. A fetched bar menu is opened the
  same way, closed by Escape (the focus back on its label), and opened
  again for axe. The sidebar opened on one page must be open on the next
  and never drawn closed there (checked before each frame), and closed
  there, closed on the first. The sidebar's and the menu's own files are
  checked as pages.
- A page with a gallery: every picture's link is reached by Tab; the
  lightbox opens on Enter, goes to the next picture by the arrow key,
  passes axe while open, and closes on Escape with the focus back in the
  gallery.
- A page with the graph's card: axe with its lists open, in the margin and
  at the end of the article, and in its dialog; no dot is a Tab stop (the
  lists are the same posts), pointing at one names it and a click opens its
  post; the enlarge button works while the card is folded, and the focus
  comes back to it. The graph's page is checked as a page.
- A deck is not in the fixture; it is checked as a built page given to the run.
- Not in `scripts/ci-local` nor in CI: it needs podman, Playwright's image
  and the network once.

### XHTML5

Every HTML output is parsed as XML (`quick-xml`) in the tests and by `para
check`; a page that fails names its first error
(`the_fixture_builds_valid_xhtml`). `para check` reads the HTML files the
last build wrote, as the cache's index records them, so a file another
step put in the output (another tool's API docs) is not checked; with no
build recorded (a new or deleted cache) it says so and checks nothing.
`--all` reads every HTML file in the output but the site's static files
(`check_reads_what_the_build_wrote`). Its last line says how many files it
read, and how many have a fault, as a build says its counts.

## Filters

In order of preference: a transform built into para.site (Rust, on panir),
pandoc-xref among them, the one a site asks for by name; a wasm filter; a
Lua filter (trusted sites); an external JSON filter (trusted sites,
`subprocess`; it cannot ship in an editor on iOS, so nothing of para.site's
own depends on one). Each filter left out is one warning, and the rest is
built.

- `[read] filters` run at the read, on every profile; `[profiles.NAME]
  filters` at that profile's render. Each is a list of `{ builtin =
  "pandoc-xref" }`, `{ wasm = "f.wasm" }`, `{ lua = "f.lua" }` (paths from
  the site's root) and `{ external = "program" }` (a name without `/` on
  `PATH`, else a path in the site), run in that order within the one pandoc
  call of the read or the render.
- **citeproc** runs at the render, after the profile's filters, when
  `[read] bibliography` (with `csl`) is set, or a page names its own
  `bibliography` (from its directory, in place of the site's; its files are
  the page's inputs). A page's `csl` (from its directory, its profiles' too)
  is its style in place of the site's, an input as its bibliography is
  (`a_template_listing_and_a_page_bibliography`). So a filter that must see one profile's content alone
  (pandoc-crossref) is a profile's filter and still runs before citeproc.
- **The built-in filter** is [pandoc-xref](https://github.com/ickc/pandoc-xref),
  numbers and cross-references, linked in as a library at a pinned commit
  (`Cargo.toml`). It changes the document it is given, and opens no file,
  reads no variable and starts nothing, so every site's is run, in every
  engine and in a build without `subprocess`
  (`a_built_in_filter`, `the_built_in_xref_is_the_program`,
  `the_built_in_filter_as_libpandoc`). Any other name is the config's
  error. `{ external = "pandoc-xref" }` and `{ wasm = "pandoc-xref" }` stay
  what they say, never replaced by it: a site may pin another version.
  - **It is told what every other filter is**: the output format's name and
    the writer's options, so that the built-in filter, the wasm one and the
    program make the same page. pandoc gives the options to Lua filters
    alone; libpandoc gives them to every filter, a program by
    `PANDOC_WRITER_OPTIONS`, and so does para, which starts its programs
    itself. pandoc-xref goes by them: with `number-sections` off it numbers
    a theorem within a section 0.1, as LaTeX does, with a warning.
  - **A read's filter is told the page's `number-sections` and
    `top-level-division`**, which pandoc's readers do not look at: the
    page's own, else its site's metadata file's, else its folder's. Only a
    page (or that file) that has one of the words is read twice, the first
    time without filters, to learn it before a filter runs: run first and
    corrected after, a filter would have warned of what is not so. What one
    profile alone says (`format: {html: {number-sections: true}}`) is not
    known at the read: a filter that must see it is a profile's
    (`a_filter_is_told_the_numbering`).
  - **It costs no pass through JSON of its own.** A render gives pandoc the
    document as JSON and a read takes it from pandoc so: a built-in filter
    before any other at a render, or after every other at a read, runs on
    the document before or after that, as the theme's transforms do. Between
    others it runs inside the call, sharing one pass with a wasm or an
    external filter or the theme's transforms beside it; only with none of
    these beside it is there a pass more.
  - **What it costs**, against pandoc-xref 0.3.0 as the other kinds: a
    whole build from nothing of a made-up site of 300 pages, each with six
    figures, tables, equations and sections and 30 references to them, the
    filter the HTML profile's; 12 threads, the fastest of 16 runs in turn
    (other work ran on the machine) and the median peak of memory. The
    pages of the three are the same bytes, in either trust.

    | filter | trusted | | untrusted | |
    |---|---:|---:|---:|---:|
    | none | 0.80 s | 490 MB | 2.79 s | 1,260 MB |
    | `builtin` | 0.82 s | 500 MB | 2.80 s | 1,250 MB |
    | `wasm` | 1.00 s | 640 MB | 3.15 s | 1,480 MB |
    | `external` | 0.95 s | 490 MB | not run | |

- **Filters a page names.** `[filters]` maps the names pages give in their
  front matter's `filters:` to filters, gated as every filter; a page's run
  before its profile's, in its order. A name `[filters]` lacks is not run,
  one warning counting its pages.
- **An installed filter** is named without its path (`{ wasm =
  "pandoc-xref" }`, `{ lua = "amsthm.lua" }`): the site's own file, else
  `filters/` of pandoc's data directories, so a package needs one place for
  pandoc and para (`an_installed_filter_by_its_name`). The directories are
  the builder's environment ([`Programs`]), never the site's word.
- **A wasm filter** is given no directory and no variable.
- **An external filter** is run by para.site, not by pandoc (pandoc would
  run it in the process's working directory, which a library does not
  choose), with the output format as its argument and `PANDOC_VERSION`, as
  pandoc does; and, as pandoc does, a file that is no program (on Windows
  no script is one) is run by the interpreter of its extension (`.py`
  `python`, `.pl`, `.rb`, `.php`, `.js`, `.hs`, `.r`). Where it runs: `cwd = "site"` (the site's root) or `cwd =
  "page"` (its source's directory, at the read too), wherever it is
  configured; without `cwd`, a filter a page names runs in the page's
  directory, the read's and the profiles' in the site's.
- `{ lua = … }` is pandoc's Lua filter, nothing added. The page's source is
  `PANDOC_STATE.input_files[1]`, its absolute path (libpandoc's
  `input-name`, as para.site gives pandoc a source's bytes); a page with
  no source (a listing the build makes) has `-`, as pandoc's standard input.
- `[read] metadata-file` is pandoc's `--metadata-file`, from the site's
  root: its keys under each page's own; its bytes are in the reads'
  settings.
- The theme's own transforms (callouts and the rest) run after the page's
  filters.
- What a filter reads by itself (a CSV file) is not in any key: through
  the include step it is.

### The include step

`[read] include-roots = [...]` turns on libpandoc's include step
(panclude) for a div or code block with an `include` attribute, paths from
the including source's directory, or from the site's root when they start
with `/`. The roots are the site and the directories listed; one outside
the site is kept for a trusted site only, else left out with a warning,
and its includes stay empty divs. An included file is a dependency of its
page: its bytes in the page's read key, its size and time in the cache
entry, so a change to it reads that page again and nothing else
(`an_included_file_is_a_dependency`). That holds in every form, raw ones
too (a code block with `raw`, an include inside a raw block, a page's
`include-after-body` and the like): the step leaves a raw include a raw block with no
attribute, so the paths are recorded in the document's metadata before
the step runs (`a_file_included_raw_is_a_dependency`). The step's image
form, an image alone in its paragraph carrying `include` (a figure from a
notebook, `![caption](#label){include="nb.ipynb"}`), is read as a div's;
the images of an included notebook's outputs (pandoc's media, which a
read to JSON does not keep) are put beside the including page as beside
a notebook's own (`a_figure_from_an_included_notebook`). Choosing the
cell and the output the label names is a filter's, after the step
(pannb's `pannb-figure.lua`, a Lua filter: a trusted site's); without
one the whole notebook follows the image. A file included by an included
file is not tracked. Every path the step made absolute is made relative
to the page again, so no path of the builder's disk is written.

## Collections, media, notebooks

### Collections

`[[collections]]` has `dir`, `out`, `listed`, `profiles`, `ext` (default
`[".md"]`; `.ipynb` is read as a notebook, any other as Markdown) and `exclude` (files and directories from `dir`; an entry with
`*` is a glob, a name alone at any depth). A source belongs to the
collection, of those with its extension, whose directory is the longest
that holds it, so several directories feed one listing and one directory
two collections. A URL is the path without its extension. Discovery skips
hidden entries and enters no directory that is a link. `[files]` (the
site's path → the output's) names files and directories copied whole.

### Media

`[media]` (as `[files]`) names directories whose files are copied only
when a page names them: an image, a link, raw HTML's `src="…"` or
`href="…"`. At the read, each local URL (percent-decoded) is looked for
from the source's directory, then the site's root, then the page's place
in the output (`/x`: the root only); found in a `[media]` or `[files]`
directory it is at its place in the output; an image found elsewhere is
copied beside its page, named by the SHA-1 of its bytes. The render makes
each URL relative to the page. The record lists these files, and each is
a copy node keyed as a static file, so a file named by many pages is
copied once. Untrusted, a file is read inside the site only. A PDF image
is also shown as SVG, by pdf2svg (a tool); without `subprocess` the page
shows the PDF, one warning counting the pages. A link to a source
(`.md`, `.qmd`, `.ipynb`), from the source's directory or, starting with
`/`, from the site's root, is a link to its page, its fragment kept (`#sec:x`).

### Notebooks

Read by pandoc's ipynb reader as stored: nothing in them runs.
`[read.ipynb]` has `from` (the reader with extensions; default
`ipynb+smart+footnotes`, as pandoc's `ipynb` reader has off the two
extensions its Markdown has on: curly quotes and footnotes), `output`
(`--ipynb-output`), `keep-inputs` and `display`. pandoc's `best` chooses
an output's form by the output format, and the read, one for every
profile, is to JSON, for which an output's plain text
(`<IPython.core.display.HTML object>`) beats its HTML: so `best` is read
as `all` and chosen as pandoc chooses for HTML (its HTML, an image, the
plain text; escapes left out). A LaTeX or Typst profile shows nothing of
an output kept as HTML, as a raw block for another format; a result's
HTML read as below is shown everywhere. Built in, after the read's
filters: jupytext's front matter (a first raw cell) is the metadata, over
the reader's (`metadata-file`'s keys reach a notebook); a
code cell's result without an image is read from its Markdown, HTML or
LaTeX form (with `display`, a displayed output too); Python code is dropped
unless `keep-inputs`; code cells lose their classes `cell` and `code`. The
outputs' images are decoded and put beside the page under the names
pandoc's reader gives them. With `output = "all"`, an output's ANSI SGR
colours (the eight and their bright forms) and bold become spans (`<pre
class="ansi">`, classes `ansi-red`…, tested for contrast in both modes);
every other escape is left out. A notebook's title is its front matter's
`title`: pandoc makes no title of a first heading, so a notebook wanting
it says `shift-heading-level-by: -1` (pandoc's option, "Folder
metadata"), in its front matter or its folder's `_metadata.yml`.

**One document for footnotes and link references.** pandoc's reader reads
each Markdown cell alone, so a note or a link defined in another cell would
stay text. Before the read each cell is given, at its end, the definitions
it uses from other cells, in the notebook's text in memory
(`notebook::one_document`; the file is never written); pandoc then resolves
them as in one cell.

- **Where they are** is pandadown's to say (its source spans, the cells its
  fragments), with the extensions `from` gives the cells: what is in code is
  no definition, and with footnotes off there are no notes. Nothing is done
  for a `from` that is not `ipynb`, or with `raw_markdown`. It is the
  pandadown libpandoc-rs has, named here because a build without
  libpandoc-rs (the web view's engine) needs it too.
- **As one document** (`as_one_document`, which compares the two): a label
  defined twice has its last definition, as in pandoc's Markdown, over a
  cell's own too; a link's label is matched in any case and spacing, a
  note's as it is; a note's text finds its links in any cell.
- **Not as one document, on purpose**: the cells' blocks stay apart (a list
  or a fence left open ends with its cell). Headings as references, example
  numbers and identifiers are each cell's, as pandoc has them.
- **Where pandadown reads otherwise than pandoc** a definition is not
  carried: a destination with spaces and no `<…>`, which CommonMark does not
  take for one.
- A notebook that another page includes is read by the include step, its
  cells alone.
- **At most 64 MB is added**, about what libpandoc.wasm can read at all; with
  more, the notebook is read as it is. The step is outside the sandbox's
  memory, and a long note used by many cells is copied into each: a notebook
  of 610 KB, a note of 500 KB used 2,000 times, took 3.3 GB (0.45 GB read as
  it is; the same as one Markdown page runs libpandoc.wasm out of its 4 GiB).
- The step is before the engine, so the same in every one; what it does is
  in the reads' keys by para.site's version and `CACHE`. Of a notebook only
  its cells' sources are parsed, and nothing when it holds no `]:`:
  4 ms on a made-up notebook of 21 MB without one, 9 ms where only its code
  has it, 15 ms with 1,000 Markdown cells each using three definitions of
  others.

### Galleries

A div naming a folder, `::: {gallery=FOLDER}`, is a gallery: a transform
built in, at the read (`src/gallery.rs`), gives it the class `gallery`,
drops the attribute and puts after what it holds (a caption, say) a list
of the folder's pictures (`.avif`, `.gif`, `.jpeg`, `.jpg`, `.png`,
`.svg`, `.webp`; not a hidden file), in name order (byte order: number
names with leading zeros). The folder is found as a file a page names is
(from the source's directory, then the site's root; `/x` from the root
only; untrusted, inside the site); not there, it is the page's error.

- **Each picture** is a link to it holding it: `alt` its file's name made
  readable (no extension, `-` and `_` as spaces: `2024-05_beach.jpg` is
  "2024 05 beach"), `loading="lazy"`, and on the link its size
  as shown (`data-pswp-width`, `-height`, read from its header by
  `pixels::size`, as the picture's own `width` and `height` are: "Images")
  for the lightbox. No caption file is read: no site
  has needed one ("Later").
- **The pictures are copied as media are** ("Media"): in a `[media]`
  directory at their place, once however many pages show them; in a
  `[files]` one, copied whole; elsewhere, beside the page by their hash,
  the link too.
- **Without script** it is a grid of pictures, each a link to its file:
  complete. Each theme's style sheet makes the grid (squares about 9rem
  wide, the picture cut to fit by `object-fit: cover`).
- **With script**, a lightbox: PhotoSwipe 5.4.4 (MIT), a pinned copy as
  reveal.js is (`theme/photoswipe/README.md`: version, source and
  checksum), with para.site's few lines starting it (`gallery.js`), written
  to `assets/photoswipe/` in a site with a gallery and a built-in theme,
  and loaded (its style sheet and a module) only by the pages showing one.
  A picture opens over the page; arrows go through the gallery, Escape
  closes it, the focus back on its link. 14 KB of script and 7 KB of style
  on such a page, and 53 KB more when a picture is first opened.
- **Thumbnails** are the pictures' smaller copies ("Images"): a
  gallery's `sizes` is a column's share (`para`: 12rem), so a reader's
  browser takes the 480 px copy of a photograph, lazily, not the picture;
  the lightbox opens the picture itself. Without resizing, 100 phone
  photographs of 3 MB are 300 MB scrolled to the end.
- **The graph.** The folder is one of the page's inputs, as an included
  file is: its stat is checked with them each build, and its listing
  (its entries' names) is in the page's read key. So a picture added or
  removed reads, renders and writes that page and copies the picture, 1,
  1, 2 (removed, 1, 1, 1), in a blog of 10 and of 1,000 posts
  (`a_gallery_from_a_folder`); an editor's `update` given a picture finds
  the pages showing its folder.
- **Another generator's attribute** (`::: {OLD=FOLDER}`) is not read: the
  site's sources are edited (one substitution), or a trusted site keeps
  them with a one-line Lua filter of its own in `[read] filters`:
  `function Div(d) if d.attributes.OLD then d.attributes.gallery, d.attributes.OLD = d.attributes.OLD, nil; return d end end`.

### Folder metadata

A `_metadata.yml` applies to the pages of its folder and those below: its
top-level keys, a deeper file's first, the page's own front matter before
both. Each is an input of those pages alone (stat'd present or not): a
change, a new file or one removed reads, renders and writes its folder's
pages and nothing else (`folder_metadata_and_page_filters`).
`shift-heading-level-by` (negative) then makes the first heading at that
level the title and lifts the rest.

## Images

A page's images are sized for the reader's screen: smaller copies
(derivatives) in a `srcset`, made once and kept in the cache. The config
is `[images]` and `[build] jobs` (README, "Images"); the code is
`src/images.rs` (the plan, the HTML, the stage), `src/pixels.rs` (decode,
resize, encode) and `src/avif.rs` (libavif, loaded at run time).

**What is resized.** A Markdown image (`Inline::Image`, so also a
gallery's pictures and a figure's) of a local, still JPEG or PNG that is
at least the ladder's second width (800 by default) wide. Its rungs are
the ladder's widths below its own width, never larger, with the image
itself last; an author's width in pixels (`{width=300px}`) stops the
ladder at the first width of at least twice that. Every local raster image
a Markdown page shows gets `width` and `height` (as shown: EXIF
orientations 5 to 8 swap them; not when the author gave either) and
`loading="lazy"`. GIFs (an animated one would lose its frames), animated
PNGs, SVGs, remote images and raw HTML's `<img>` are left as they are.

**The plan reads headers only.** At each build, before the pages, every
image a page shows is stat'd; a changed one (size or time) is read once
for its header (size, orientation, animation) and its hash (BLAKE3), kept
in the index (`Index.images`). A page's render key holds how each of its
images is shown (the rungs, the hash), so a changed image renders the
pages showing it and nothing else. The pages never wait on pixels.

**The HTML** (HTML profiles only, as pandoc 3.15 writes them: its figure,
caption and alt kept). `srcset` lists the rungs by width (`w`); `sizes`
says how wide the image is shown, from the theme by where it is: in the
text, in a figure, in a gallery (`para`: `(max-width: 48rem) calc(100vw -
2rem), 46rem`, a gallery's `(max-width: 48rem) 50vw, 12rem`; `ink`'s by
its 38rem column; a site's own theme `100vw` unless `[images.sizes]` says);
an author's pixel width is its own `sizes`. With AVIF, the `<img>` is
wrapped in `<picture>` with a `<source type="image/avif">` of the same
widths and the image's own size in AVIF last. A page's preview image
(`image:`: listings, Open Graph) is its 1200 px rung where there is one,
never AVIF.

**A listing's cards.** A listing's `grid` item carries, besides its
`image` (the preview), the card's `image-srcset` (the rungs up to 1200 px,
the preview on top; or, for an image narrower than that, its rungs and
itself), `image-avif` (the same widths in AVIF, made with the page's),
`image-sizes` (`[images.sizes] card`) and `image-width`/`image-height`
(as shown), for a site's own template to write its card's `<img>` and
`<picture>` with (README has the markup). Variables, not a finished
`<img>`: the template keeps its class, `alt` and wrapping, and pandoc
escapes them as any other. `para` and `ink` show no cards ("Decisions":
no jumbotron); their `card` default is their column's `sizes` (a card in
the column is no wider), a site's own theme's `100vw`. A page in no HTML
profile has its card's set made for the listings (no more of its image).
Open Graph's image and the feed's keep the one URL. In an editor's
`update`, a card names a set only where all of it is made, as a page
does.

**Names.** A derivative is beside its image in the output,
`photo.800w.1a2b3c4d5e.jpg`: the width and ten hex digits of its cache
key, so a new image or setting is a new URL (no stale browser cache).

**The stage**, after the pages are written: one task per (image, width,
format) not already in the output (by key and stamp) or the cache,
largest image first (the longest tasks start first, the small ones fill
in), each on one thread of the build's pool (`[build] jobs`, `-j`, by
default `available_parallelism`, which reads the CPU affinity and, on
Linux, a cgroup's CPU quota: `taskset -c 0-3` gives 4), with no threads of
its own (libaom is told one thread). A task decodes the image, resizes in
its stored orientation (Lanczos3, `fast_image_resize`, no sharpening),
applies the orientation, converts an ICC profile to sRGB (qcms; skipped
when it is sRGB already), and encodes: JPEG (`jpeg-encoder`, quality 80,
progressive, optimised Huffman tables), PNG (the `image` crate's default
compression and adaptive filters; transparency kept), or AVIF. No
metadata is written. A JPEG or PNG rung that would weigh more than the
image is the image's bytes (a flat screenshot: Lanczos's soft edges
compress worse than its hard ones). A derivative is written into the cache
(`cache/images/xx/`) whole, then copied into the output; a rebuild with
nothing changed decodes nothing (`images_have_rungs_made_once`), and a
derivative deleted from the output is copied again. The cache key holds
the image's hash, the width, the format, its quality (and AVIF's speed),
the algorithm's version (`pixels::ALGORITHM`), and for AVIF libavif's and
libaom's versions. Derivatives no longer wanted are removed from the
output, and from the cache by a build that resizes (AVIF ones kept while
AVIF is off, so turning it back on costs nothing).

**Caps, measured** (below). An image over 200 million pixels is not
decoded: an error each build names it, and its page shows it as it is.
The decoder's allocation limit is 8 bytes a pixel of that. A budget of
400 million decoded pixels in flight at once makes a task wait for its
image's share (one larger image takes it all, alone).

**AVIF** is libavif's C API through our own few declarations
(`src/avif.rs`), the library loaded with `libloading` when a build with
`avif = true` starts: on Linux `libavif.so.16`, from the system's library
path, then `$CONDA_PREFIX/lib` (on Alpine the system's, from `apk add
libavif`, which brings libaom: conda's are built for glibc and do not load
there); on macOS `libavif.16.dylib`, in
`$DYLD_LIBRARY_PATH`, `$CONDA_PREFIX/lib`, `/opt/homebrew/lib` or
`/usr/local/lib`; on Windows `avif.dll` (or `libavif.dll`,
`libavif-16.dll`), in `%CONDA_PREFIX%\Library\bin` or on the `PATH`. Never
from the site: macOS and Windows look for a name alone in the working
directory too, so there only full paths are loaded. Version 1.x is required, and
the AOM encoder is asked for by name (conda-forge's libavif also links
rav1e and SVT-AV1). Missing either library: one warning, JPEG and PNG
alone. No `-sys` crate (nothing to build) and no program started. libavif
sees only pixels para.site decoded, never a site's bytes. 8-bit, full
range, BT.709 primaries, sRGB transfer, BT.601 matrix. A JPEG's AVIF is
YUV 4:2:0 at `avif-quality` (60). A PNG's (a plot, a screenshot, a
drawing) keeps its PNG rungs as the fallback, lossless, and has AVIF too:
YUV 4:4:4, as a subsampled chroma blurs thin coloured
lines and coloured text, at its own `avif-png-quality` (80, measured
below), and its alpha, where any pixel is not opaque, in libavif's alpha
plane (RGBA given to `avifImageRGBToYUV`, straight alpha:
`alphaPremultiplied` false on both images; an alpha all opaque is
dropped first), at the same quality. The cache key and name of a PNG's
AVIF hold its quality and `444`, so a JPEG's AVIFs were not made again.

**Trust.** An image is read inside the site only (as any media file) and
decoded in-process by safe Rust crates (`image`, `zune-jpeg`, `png`)
under the caps above, trusted or not: decoding is not sandboxed.

**The editor.** `update` reads no image and makes nothing: a page names
the rungs the last build made (all of an image's, or none), so an update
renders no page a build would not. A `preview` shows the images as
written. `para build` makes them.

**Measured** (2026-12-21, Ryzen 9 9950X, 16 cores, 32 threads, 60 GB, the
load average 1 to 10 from other work; release build; `/usr/bin/time`'s
peak resident size; generated photo-like JPEGs, quality 92, of 4000 × 3000
(one with EXIF orientation 6) and 1000 × 750, and flat PNG screenshots of
2560 × 1600). A page-only build of the same set (resizing off) took 0.08
s and 258 MB, so the differences are the stage's.

The set of 8 + 8 + 4 images (64 derivatives, 128 with AVIF), cold:

| jobs | JPEG/PNG | peak  | with AVIF | peak   |
|-----:|---------:|------:|----------:|-------:|
|    1 |   1.84 s | 258 MB |   51.4 s | 452 MB |
|    8 |   0.35 s | 739 MB |    6.9 s | 2.2 GB |
|   16 |   0.28 s | 1.2 GB |    5.6 s | 2.6 GB |
|   32 |   0.29 s | 2.0 GB |    5.8 s | 3.2 GB |

The warm rebuild: 0.01 s, 70 MB, no image decoded. With AVIF, 16 jobs or
more wait on the longest task, a 4000 × 3000 AVIF (about 5 s on one
thread). With more work, 32 photos of 4000 × 3000 with AVIF (288
derivatives): 13.3 s on 16 jobs (4.1 GB), 10.1 s on 32 (7.8 GB): SMT gives
libaom a third more, so the default is the logical processors, not the
cores. The budget at 200 million pixels made 32 jobs 15.7 s (it held them
to 16 tasks, spread over SMT siblings); at 100 million, 27.8 s; at 400
million it never waits for these.

One image alone (jobs 1):

| pixels | JPEG rungs | peak   | with AVIF | peak   |
|-------:|-----------:|-------:|----------:|-------:|
|  25 M  |    0.41 s  | 309 MB |   11.6 s  | 696 MB |
|  50 M  |    0.77 s  | 414 MB |   22.7 s  | 1.2 GB |
| 100 M  |    1.46 s  | 605 MB |   45.0 s  | 2.2 GB |
| 200 M  |    2.88 s  | 985 MB |   90.0 s  | 4.1 GB |

So the whole-image AVIF costs some 19 bytes a pixel and a JPEG rung some
3.5; 200 million pixels (a phone's largest photo) is the cap: 4 GB and 90
s, slow but done. The budget's worst case, four 100-million-pixel AVIFs
at once, is about 7.6 GB; a smaller machine gives fewer `--jobs`.

Sizes: a 6 MB photo's rungs are 12, 37, 103 and 224 KB as JPEG, and 5,
13, 47 and 133 KB as AVIF; its whole AVIF 2.6 MB (the generated photos'
noise makes these larger than a camera's). PNG compression was measured
on a screenshot: `Fast` 17 to 50% larger than `Default`, `Best` 1 to 2%
larger and slower, so `Default`.

**A PNG's AVIF** (measured 2026-12-21, the same machine, libavif 1.4.2
with libaom 3.15.3, speed 6). Two sets: 9 generated images (matplotlib at
300 dpi, 3720 × 2100: thin lines, the same on a transparent background,
4000-point scatter, bars with labels and hatching, a noisy heatmap with
contours, 12 small panels with maths, overlapping histograms on a
transparent background; and two 2560 × 1600 mock screenshots, light and
dark, text and flat panels), and 24 real deck plots (matplotlib, about
3800 px wide, 100 to 1650 KB, mostly few colours). Each AVIF was decoded
by libavif and scored by SSIMULACRA 2 (the `ssimulacra2` crate) against
the lossless PNG rung of its width, a transparent one composited on white
and on black (the lower kept). SSIMULACRA 2's scale: 70 high quality, 80
not told apart side by side at 1:1, 85 not told apart flipping at 1:1, 90
not even from close. Bytes are against what the page serves at that
width: the PNG rung, or the image when the rung weighs more.

| quality | lowest score | median | AVIF/PNG bytes, 800 px | 1600 px | whole |
|--------:|-------------:|-------:|-----------------------:|--------:|------:|
| 50 | 65.6 | 78.8 | 0.12 / 0.23 | 0.13 / 0.42 | — |
| 60 | 75.6 | 84.7 | 0.15 / 0.29 | 0.16 / 0.52 | — |
| 70 | 81.8 | 87.8 | 0.18 / 0.34 | 0.20 / 0.62 | 0.24 / 0.74 |
| 75 | 83.7 | 88.5 | 0.20 / 0.37 | 0.21 / 0.66 | — |
| **80** | **85.4** | 89.3 | 0.22 / 0.41 | 0.24 / 0.73 | 0.29 / 0.84 |
| 85 | 86.8 | 89.8 | 0.24 / 0.44 | 0.26 / 0.79 | — |
| 90 | 88.3 | 91.2 | 0.29 / 0.53 | 0.31 / 0.95 | — |

(Scores over both sets and both widths; bytes as the sums' ratio,
generated / real.) 80 is the lowest quality whose every image scores 85 or
more: no loss seen flipping at 1:1, thin lines and small text included
(checked by eye on crops at 2×, where 60 too looked the same). Per image
at 80, the real plots' AVIF is 0.17 to 0.31 of the PNG at 480 px, 0.22 to
0.55 at 800, 0.23 to 0.94 at 1200, 0.23 to 1.33 at 1600 (16 of 24
heavier) and 0.28 to 1.43 for the whole image (18 of 24 heavier): a plot
of few colours at 3800 px is some 140 KB as PNG, and its 1600 px AVIF
150 to 180 KB. The generated set's never weighs more (0.11 to 0.63). At
70 the heavier ones are 8 of 24 at 1600 px and 18 of 24 whole, for a
lowest score of 81.8. An AVIF is listed whatever it weighs: the pages are
written before the pixels, and which AVIF loses is known only once made.
Encoding at 80 took about 0.2 s (480 px) to 2 s (the whole 3800 px
image) a task on 32 busy threads; a JPEG's AVIF of the same size costs
about as much.

## Listings

The blog's listings (front page, archive, categories, tags) are derived
pages ("The graph"). A page can also hold listings of its own.

### Listings in a page

A page's `listing` (a type, a map, or a list of maps) shows the pages its
`contents` name: globs from its source's directory (`*` within a name, `**`
any directories; a name alone, on a page below the root, at any depth below
it, as in a `.gitignore`; none: every page below it; `!` leaves out; `/`
from the site's root), but itself, drafts and written versions; or a YAML
file of items (a list of maps, each with a `path`), read at the page's read
and so one of its inputs. Sorted by `sort` (`title`, `date desc`, a list;
default the date, newest first, then the title; `false`: in the order of
`contents`), case-sensitive, a missing value last when ascending, first
when descending. `type: table` is a table of `fields` (`title`, linked,
`subtitle`, `date`, `author`, `description`, `categories`); any other type
a list (the title, linked, and its date; under it the subtitle and the
description). A page without a `description` is described by the beginning of
its first paragraph, cut at a space before 175 characters with "…". It is a
block made at the render (a `div.listing` holding a list or pandoc's
table, so every theme and writer shows it), in the div whose id is its
`id`, else after the content. Globs are read as written (pandoc reads
`*/*.md` in metadata as emphasis; the stars are put back). Matching is
O(N) per listing page a build, in memory, from the records. A page's own
`listing` is taken out of what the template sees. In a site that is not
trusted a page has 100 listings at most, a table's `fields` each counted as
one, 100 galleries, 100 `tags` and 100 `categories` (each one's page shows
all of them): more is the page's error (5,000 listings, 20 KB of front matter, took half a minute and
2.8 GB in a site of 200 pages). A glob is matched in a time that is its length
by the name's, however many stars it has.

### A listing by a template partial

A listing naming a `template` is shown by the pandoc template the config
maps that name to, `[listing-templates] "name" = "path"` (from the site's
root; outside it, a trusted site only): pandoc's HTML writer renders an
empty document with the metadata `items`, each listed page's front matter
(its text values and lists of them, kept in its record as `meta`: `title`,
`subtitle`, `date`, `description` and the rest as written) with its
`path`, then the YAML file's items, sorted, and the result is the
listing's `div`. The template is a site input; a listed page's front
matter is in the listing page's render key
(`a_template_listing_and_a_page_bibliography`).

## Translations

- `[translations.LANG]` names the site's other languages. A source
  `x.LANG.md` beside `x.md` is that page's version in LANG, written by
  hand: its output is beside the page's (`a/x/index.LANG.html`); alone, it
  is a page in LANG at `x`'s place. A page's language is its file name's,
  else its front matter's `lang`, else the site's.
- `convert = "hk2s"` makes a version in LANG by OpenCC of each page in
  `from` (default the site's language) that has none written: at the
  render, from the page's document, its text and metadata's strings
  converted (code, URLs, identifiers, raw HTML left); one more render per
  output, no read (`translations`). OpenCC is a library, `ferrous-opencc`
  (pure Rust, its dictionaries embedded, Traditional to Simplified only),
  behind the Cargo feature `opencc` (on by default): without it, one
  warning and no converted page.
- Each version links to the others (`translations`: language, name, the
  file beside, the absolute URL for `hreflang`) and to itself
  (`self-href`). The site's `title` and `nav` are the language's if
  `[translations.LANG]` sets them, else the site's, converted in a
  converted version.
- Listings, the feed, search and the post graph show each page once
  (written versions are left out); the sitemap has every version. The
  versions are set each build from the paths and records, and are in each
  page's render key.

## Search and the post graph

- **The post graph.** `[graph]` writes `graph.json` in paragraphic's
  format (version 1): the posts are the nodes, by their first output's
  file; a post's links to another post are the edges, counted (a page's
  listings' pages and items count as its links); its tags are its
  categories (`colours`, default 7; `uncoloured`, tags never coloured); its
  citations (the keys it cites that a bibliography has, `nocite: '@*'`
  all) and its external links (scheme and host in lower case, no
  fragment) are the sources two posts share, an external link to a cited
  work's URL being that work. The record carries `urls` and `cites`, from
  what the page's first profile shows. The bibliography's entries come from
  citeproc itself, once at open, so any bibliography format works; with no
  bibliography of the site's, the works its pages' bibliographies list
  (citeproc's `ref-KEY` entries, kept in the record) are what is cited.
  `directories = n` makes every page a node, coloured by its directory `n`
  deep (the folder its source is in, as the output places it: `a/b.md`
  at `a/b/` is in `a`), a group named by the title of that directory's
  index page (`a/index.html`) when it has one, else by its path;
  `categories` every page a node coloured by the front matter's list
  of that name; `title` names the field a node is called by; `exclude`
  names pages never nodes.
- **Its page.** paragraphic's viewer (`paragraphic.js`,
  `paragraphic-local.js`, `paragraphic.css`) is copied unchanged as data
  (`theme/paragraphic/`). `[graph] page` is where the whole graph is drawn
  (d3 from cdnjs): a URL (default `graph/`; `graph.html`) is para.site's
  own page there, holding the viewer alone; a source of the site's (a path
  with a collection's extension, `graph.md`) is rendered as any page, with
  the viewer after its content (after, not in a div the page marks: one
  place, nothing to learn), and is not itself a node; `""` is none. Every
  page of the built-in themes loads its local graph, whose "whole graph"
  links to that page (its URL is in every render's key). A source named
  that the site lacks (or a draft) is one warning, and no page
  (`the_graph_page_is_a_page_of_the_site`).
- **Its icon** is at the bar's right end, before the icons alone the bar
  finishes with, as the search is there by `[search]`: a site writes no entry
  for it. An entry of the bar itself for that page is shown instead; one in a
  menu is shown as well, and names the icon (so each language's does).
  `[graph] icon = false`: none (`the_graph_s_icon`).
- **Search.** `[search]` (`page`, default `search/`) indexes every page
  that is built, at its first output's URL, with Pagefind linked in (its
  indexing API returns the files in memory, which go through the write
  node): its title, its text (pandoc's `stringify`, a line a block) and its
  tags as words, its tags and category as filters, one index in the site's
  language. A page's text is that of all its versions, the written ones
  (`x.en.md`) and the converted ones, so that a search in any of them finds
  the page, once, at its own URL. Pagefind's `extended` build (ICU's word
  segmentation) is linked: without it Chinese and Japanese text is not split
  into words, and a word of a sentence is not found. Pagefind's files, its UI's among them, are in `pagefind/`. The
  search page and the form in every page's header are the themes'. The
  search page is derived (`search/`) unless `page` names a source of the
  site's (`page = "search.md"`): then its text, its written translations
  (`search.en.md`) and its converted ones are the site's own, with the search
  box after the text, as the graph's page. Chosen
  over running the `pagefind` program: no program gate, no file of the
  site's reaches it. Its cost: about 50 crates more and about 45 s more of
  a clean build.

## The library and the editor

```rust
let mut site = Site::open(dir, Trust::Untrusted, options)?;
site.build()?;                    // everything out of date
site.update(&[changed_path])?;    // after a save
site.preview(path, text)?;        // one page's HTML from unsaved text
site.page_url(path);              // where that page is, from the output's root
site.resource(url);               // what a URL the page names is, with no build
```

`open` reads the config and the theme: after a change to either, open the
site again. The config is the site's `parasite.toml`, or a file the
builder names (`--config`, `Options::config`), read wherever it is, as
`-o` is written wherever it is: the builder's choice; so is
`Options::programs`, where the programs the build starts are found
first and what environment they are given ("Trust", "Where programs are
found"). Opening makes no output directory (a build does). `update` pays the search step after
each save.

A site may be opened and built again on the cache of one in use, whose
previews go on (`previews_while_the_site_is_opened_and_built`): an editor
that keeps the whole site built opens it anew for each build and puts it in
the old one's place, so that no preview waits for a build.

**An editor's preview** builds nothing and writes nothing into the site
or its output: it opens the site once (`Site` is `Send + Sync`: one site,
previews from any thread; `a_site_is_send_and_sync`) and asks for the
page on screen. `para preview PAGE` is the same call from the command
line.

- **`preview(path, text)`** reads `text` as a build reads the source
  `path` (one function: includes, folder metadata, galleries, notebooks,
  the files it names) and renders it in the profile `html` with the site
  inputs in memory, the other pages as the last build's records in the
  cache recorded them (links, listings, the navigation, the years, the
  feed's link), and a page linked that no build has placed by its path.
  What only a whole build makes (listings' and tags' pages, search, the
  post graph's data, a sidebar's file) is not made: a listing in the page
  shows the last build's records, the rest is missing (latency over
  freshness). Untrusted, it runs what a build runs
  (wasm filters, the tool pdf2svg), nothing more
  (`an_untrusted_preview_runs_nothing`). It writes only into the cache:
  the images it puts beside its page, by their hash, in `preview/`
  (written under a name of their own, then renamed: previews at once share
  it; `previews_at_once`), where a build keeps them with the document.
  A path that is no source is an error; so is a notebook's text that is
  not its JSON (an editor holding a notebook in another form, Jupytext's
  Markdown, previews the file as saved). On the accessibility fixture's
  page (4 KB: citations, listings, an include, a tabset), a preview takes
  about 60 ms trusted and 240 ms untrusted (pandoc in wasm), the first
  one twice that.
- **`page_url(source)`** is the URL of its page from the output's root
  (`a/b/`, `a/b.html`, `""`), as the last build placed it, else by its
  path: a preview's frame shows the page there, so that its relative links
  resolve. A link from the site's root (`/x`) needs the frame at its
  origin's root.
- **`resource(url)`** answers what the page then asks for, a path from the
  output's root: a page of the site is its source
  (`Resource::Page`, for the editor to open); a built-in theme's asset
  (reveal.js and the lightbox included) and the MathJax config are bytes;
  a static file and a `[media]` file (any in the folder, not only those
  a page names) are the site's file
  (`Resource::File`), found by the build's own rules (`files::walked_file`
  is `walk`'s rule for one path; a link leading out of an untrusted site
  is not followed); an image a preview put beside its page is the cache's.
  Everything else is none: the front page's and the tags' listings, the
  feed, the sitemap, `graph.json`, search's files, a sidebar's and a
  menu's file, other profiles' outputs, aliases. A page degrades without
  them as it does opened from a file: the sidebar's fold keeps its link,
  the local graph is not drawn, the search form finds nothing; the
  browser logs each missing file as a failed request, and the scripts
  catch each failed fetch (`what_a_preview_asks_for`). A few microseconds
  a URL.

## Serving

`para serve [DIR] [--port N]` builds the site, shows it to this computer's
browsers, builds it again when a file changes, and the open page reloads
itself, until Ctrl-C. For a person writing a site; not a server to publish
one with. The library helps with what is the site's (`Site::watched`,
`Site::base`, `served`, `cache_dir`: `parasite/src/serving.rs`); the server
and the watcher are the command's (`para/src/serve.rs`), and the library has
neither.

- **Never the site's output**, which may be the folder that is live: a draft
  is not published by looking at it. The pages go to `serve/` in the site's
  cache directory, with an index, documents and image copies of their own
  there (`serve/cache`): an index describes one output, so a build sharing
  it would make the next `para build` write everything again. So serving
  changes nothing `para build` knows (`the_output_is_left_alone`), at the
  cost of a first serve that builds the whole site and of a second copy of
  it in the cache. A later one starts from it. One `para serve` a site at a
  time (a lock on `serve/lock`). The config's `output` is no source of a
  build into another place (`the_config_s_output_is_never_a_source`). What
  another program puts in the output after a build is not served.
- **Only this computer**: 127.0.0.1, with no option for another address;
  port 8000, else the next free one of a hundred; `--port N` is N or an
  error.
- **Any page of the internet can send a request to it**, so a request is
  hostile until read (`hostile_requests`, `slow_clients`). Its `Host` must be
  `localhost`, `127.0.0.1` or `[::1]` with the port, else 403: a page whose
  name was made to point here (DNS rebinding) would read a private site.
  Every answer says `Cross-Origin-Resource-Policy: same-origin`, so that one
  cannot load a file of the site as a script or an image. GET and HEAD only;
  a request's head is 32 KB and 10 s at most; a thread a connection, 256 at
  most, one request each.
- **A URL's path is found by the paths' own rules** (`served`; "Paths"):
  each name decoded alone, no `..`, no separator or NUL in a name, on Windows
  no device, drive or stream, and in an untrusted site no link that leads out
  of the folder (no build makes one). A name is matched as written, also
  where the system would not mind its case, as the site's server will. `a/`
  is `a/index.html`, `a` is sent on to it, and what is not there is the
  site's `404.html`, with status 404.
- **Under the site's path**: with `url = "https://example.org/base"` the site
  is at `/base/`, and `/` leads there.
- **The reload** is a script put into an HTML answer that has a `</body>`,
  never into a file, itself at `/.para/serve.js` (no output is hidden there).
  It listens to `/.para/events` (`EventSource`) while the page is seen, as a
  browser gives a site six connections and each tab would hold one; the first
  message is the state now, so a tab brought to the front has missed nothing.
  It reloads after a build that wrote something; the browser keeps the
  place. `Cache-Control: no-store` on everything. A page without script is
  as it is.
- **What starts a build** is a change below the site's directory, but of a
  hidden file, the output or the cache; of the config, wherever it is; and,
  outside the site, of the theme, the `[files]` and `[media]`, the
  bibliography, and the files the last build's pages included
  (`Site::watched`). It waits for 200 ms without a change (3 s of changes at
  most); what changes during a build starts one more after it. Each opens the
  site anew, as the config and the theme are read then. On Linux each
  directory is watched by itself, so that `.git` and `.pixi` are not; macOS
  and Windows watch the tree.
- **A failed build ends nothing.** What it could not make stays as it was
  (a source that cannot be read keeps its last read, its page and its place
  in the listings: in `para build` too, `a_page_that_cannot_be_read_stays`);
  the rest is written and shown. The error is on the terminal and in a strip
  on the open page, as text, until a build succeeds (`a_failed_build`). Only
  a site that cannot be opened at the start (its config) ends the command.
- **Trust is `build`'s**: untrusted unless recorded; `--sandbox`. An
  untrusted site's own scripts run in the browser, as they do when it is
  live. They reach what the browser gives a page of `127.0.0.1` at that port,
  another site served there before included (its storage).
- **The server is by hand**, 400 lines on the standard library: `tiny_http`
  had its last release in 2022 and bounds neither a request's head nor its
  time, and the maintained ones bring an async runtime. `notify` watches.
- **Memory.** An untrusted site keeps one sandboxed pandoc ready per thread:
  on 32 threads, a site of 30 pages after 100 edits took 2.3 GB, 1.5 GB with
  `-j 4` and 0.5 GB with `-j 1`, an edit as fast in all three (one page is
  rendered); trusted, 0.5 GB. It levels off.
- **Tested in browsers** by `scripts/serve/run` (WebKit and Chromium; not in
  CI: it needs podman).

## The link check

`para check --links` (`Site::check_links`, `parasite/src/links.rs`) reads
the HTML files `check` reads, and says which of their links lead nowhere in
the site: no such file in the output, or no such `id` in the page named. One
line a fault: the page, the link as written, what is missing. The exit status
is `check`'s. It is asked for, not a part of plain `check`, until it has been
used on enough sites.

- **Nothing is fetched.** A link to another host is not looked at (lychee
  does that well), nor one to a path of the site's own host outside the
  site's; the site's own `url` in a link counts as the site. A `file:` URL is
  a fault: it names a file of the author's computer.
- **What is a link**: `href`, `xlink:href`, `src`, `srcset`, `imagesrcset`,
  `poster`, an `object`'s `data`; `<base>` respected. The tags are read as a
  browser reads any HTML (`html5gum`), as raw HTML in a page need not be XML,
  and URLs resolved as one does (`url`).
- **What is there** is what `para serve` would send (`served`): `a` for the
  folder `a/` is right, a folder without an `index.html` is not, and a name
  is matched with its case on every system.
- **An `id`** is looked for in an HTML page alone, the static ones too. `#top`,
  a text to find (`#:~:text=`) and a fragment starting with `/` (a slide, a
  script's own) are not ids. One that a script makes when the page is opened
  is not known, and said to be missing.
- **Linear in the output**: a page is read once, each of its links looked at
  once, and each path of the site asked of the system once
  (`a_check_of_links`).

## Distribution

`para` is one tarball per platform (Linux x86_64 and aarch64, each for glibc
and for musl, macOS x86_64 and arm64, Windows x86_64) on this repository's
GitHub releases, made by CI's `package` and `publish` jobs: the binary built with its default
features, and the libpandoc it was built against beside it, its shared
library and `libpandoc.wasm`, so that the two always match and nothing else
is installed. The binary is `bin/para`. It finds the library by a relative
rpath (`$ORIGIN/../lib`, libpandoc-rs's `LIBPANDOC_RPATH`; Windows looks
beside the program, where `pandoc.dll` is), and the module by its own place
(`../share/libpandoc/libpandoc.wasm` from the `bin` it is in, links
resolved; on Windows, from a conda environment's `Library\bin`, also the
environment's `share`, where a noarch package installs; only places of the
installation, as the module is the sandbox), which it gives libpandoc-rs in place of the path built in;
`LIBPANDOC_WASM` still names another. The programs a site may start
(`pixi.toml`) are not in it: they are the builder's ("Trust").

- **Linux** has two builds for each processor, both made in the containers
  libpandoc's releases are made in, pinned by digest:
  - `linux-64`, `linux-aarch64`: in `manylinux_2_28`, so that they need glibc
    2.28 at most (CI checks the highest `GLIBC_` symbol of every file). An old
    floor costs nothing at run time: the program uses the system's glibc. On
    aarch64 the linker is told `--allow-shlib-undefined`: libpandoc.so names
    a symbol of GCC 13's libstdc++ with no relocation (the mark `<iostream>`
    leaves), which no loader looks for and that linker does.
  - `linux-64-musl`, `linux-aarch64-musl`: in `musllinux_1_2`, with
    libpandoc's musl build, for Alpine and the like alone. Dynamic
    (`-crt-static` off, `.cargo/config.toml`): libpandoc is a shared library,
    with GHC's beside it, which a static program cannot load. So it is not
    one file for any Linux. The command's allocator is mimalloc: musl's makes
    threads wait for one another, and a build runs a page a thread. The
    library chooses none.
  - `win-64`: mimalloc too, for the first untrusted build: with Windows' own
    allocator the threads that compile libpandoc.wasm wait for one another
    (208 s, 65 s with mimalloc, on 4 processors; later builds alike).

  The tarball carries GHC's libraries and libffi; the system has zlib, GMP,
  libstdc++ and libgcc (glibc systems do; Alpine wants `apk add gmp
  libstdc++`). No OpenSSL.
- **macOS**: 15 or later, what libpandoc's release is built for (`para`
  itself asks less).
- **Windows**: the C runtime is linked into `para.exe` (`crt-static`), and
  `pandoc.dll` uses only the system's. No installer: the tarball is
  unpacked by hand (README, "Install").
- **What CI checks**: clippy and the tests on each platform (the Intel Mac
  leaves clippy and the tests without features to the Apple silicon one,
  whose code is the same, being slow; musl's are run once, on x86_64); the
  tarball unpacked elsewhere and building the accessibility fixture and
  `docs/`, Linux's in plain containers (AlmaLinux 8 and 9, Debian 12,
  Ubuntu 24.04; Alpine) and installed there by `scripts/install`; those the
  same bytes on every platform as on Linux x86_64; the library
  compiling for iOS and Android with the web view's engine.

- **Numbered releases** (`RELEASING.md`) are the installer's default, by
  GitHub's `releases/latest`, which passes over pre-releases; a site may pin
  one. None is ever replaced.
- **`continuous`**, a pre-release, is replaced on every push to `main` once CI
  has passed; its tag follows the commit built, and `para --version` names
  it. It is for trying a change before its release.
- **Checked, not signed by us.** `SHA256SUMS` is made where the tarballs
  are built and published with them, with a build provenance attestation
  (`gh attestation verify`). `scripts/install` checks the checksum, which
  catches a download cut short or a release half-replaced, not a release
  replaced on purpose: the attestation does that.
- **No release tooling.** Two jobs and one script are smaller than
  cargo-dist's generated workflow, and the tarball's shape (a library and
  a module beside the binary) is not one it makes.
- A conda package (pandoc-forge) would serve pixi users better, from a
  tagged release: "Later".

## Quarto compatibility

para.site's first sites were built with Quarto or with the Python
generator's Quarto-like theme, so some of Quarto's surface is understood.
It is compatibility, not design, and no promise: any of it may go in a
release before 1.0, whose notes then name what to write instead. Each item
is to be removed once the sites no longer need it, or redesigned in pandoc's terms, and an API that
filters need belongs in pandoc or libpandoc, not here. It lives mostly in
`src/quarto.rs`, `src/callout.rs` and `src/listing.rs`.

- **Includes.** A paragraph or a code block holding only `{{< include FILE
  >}}` is an include of the step ("Filters"); a paragraph's is unwrapped
  after the step, so filters see the file's blocks among the page's as a
  textual include leaves them, their paths as the file wrote them. A page's
  `include-in-header`, `include-before-body` and `include-after-body`
  (pandoc's options as front matter, in a page's or a profile's
  `format:` metadata, a profile's after the page's; `[read] metadata-file`
  gives them to every page), alike: each a file, a text (`text:`), or a
  list of them; in the head (after pandoc's `header-includes`), at the
  start and at the end of the content. A file is the include step's
  (raw, in the format its extension names: `.tex` LaTeX, `.typ` Typst,
  else HTML), so a dependency of the page, and needs `[read]
  include-roots`; a text is read by pandoc as Markdown, and in a PDF's
  writer is raw LaTeX or Typst, written back from what pandoc read. A file
  where the step cannot read it (a profile's metadata file, a site without
  the step), or an entry neither form, is the page's error.
- **Cross-references to equations.** `$$…$$ {#eq-x}` numbered (`\tag{n}`
  in a span with the id) and `@eq-x` a link, "Equation n" (`[-@eq-x]`:
  "n"). The other kinds are pandoc-xref's, built in, in its own spelling
  ("Filters").
- **Spellings in the source.** The ```` ```{mermaid} ```` fence (read as
  ```` ```mermaid ````, a line rewrite before the read); an image's
  `fig-alt`; `.panel-tabset`; the callout classes and their `appearance`,
  `collapse` and `title`; `content-visible`/`content-hidden` with
  `when-format`/`unless-format`; `.qmd` sources and links to them.
- **Front-matter keys.** `format` (as profiles), `filters`, `output-file`,
  `aliases`, `listing` (`contents`, `sort`, `type`, `fields`, `id`,
  `template`; the description's 175-character rule; the sort's order),
  `body-classes`, `date-modified`, `institute`, `pdf-engine`,
  `shift-heading-level-by`, and in a reveal.js profile `slide-number: true`
  (reveal.js's `c/t`), `min-scale`, `max-scale`; `_metadata.yml` folder
  metadata.
- **Config names.** `page-navigation`, `date-format` (dayjs's tokens),
  `announcement`, `repo` (`repo-actions`), `[[sidebars]]`, the `auto`
  order of the navigation and its section names (`1-intro_call` → "1 Intro
  Call"), a page without a title called by its file's name, the
  `[listing-templates]` keys (the names of Quarto's EJS templates, mapped
  to pandoc templates), and the `.smaller` class of `para-reveal.css`.

## Later

What is not built yet, one line each, with why it waits.

- A page's URL from its front matter beyond `output-file` (a slug): the path and the collection give it.
- Readers besides Markdown and notebooks: a reader that includes files relative to the document (LaTeX's `\input`) will need the document given by path, as the sandbox's working directory is not the document's.
- pandoc's warnings in the build's report: dropped; wants a report type when a site needs it.
- Time and memory limits for the sandbox: none set; to be set by measuring when documents from the internet are built.
- The files a copied HTML, SVG or CSS file names in turn: no site's media names a local one.
- A file copied beside its page by its hash and changed alone keeps its old name until the page is read again: the read hashed it.
- A link to a draft is left pointing where the page would be; links to sources with percent-encoded names are left as written.
- A page or a term whose name holds `#`, `?` or `%` gets a link that cuts it there (those are kept as written, for the config's URLs): no site has one.
- paragraphic's viewer makes a post's link by `new URL(id, graph.json)`, so a post whose path starts with a segment holding `:` is read as a URL of that scheme: to be fixed there, as its markup.
- A PDF's files other than pictures (an included file the engine reads): the scratch directory holds the document and its pictures alone.
- A feed of full posts: the feed is derived from records, as every derived output is; the full text would make it depend on documents.
- Category pages for parent categories, a tag cloud's sizes: no decision yet.
- Folder metadata merges top-level keys only (a page's `format` replaces the folder's whole).
- ANSI background colours, 256 and RGB colours, italics and underline: left out until an output uses them.
- An include inside an included file: not a dependency of the page.
- `content-visible`/`content-hidden` spans, and matching writer names: divs and profile names suffice so far.
- The cache's index written whole each build: split it if profiling says.
- Directories emptied when their pages go stay in the output; so do search's and the graph's files when they are turned off.
- Files in the output that para.site did not write, or wrote in a build into another directory, stay: there is no clean step (delete the output for a clean build).
- Serving: a file that a link in the site leads to outside it, and a folder of `include-roots` before a page includes a file of it, are not watched (the link's own change is); a build without serving after each change (`watch`) until somebody needs it.
- Trust is recorded per directory, exactly: no parent trusting the sites below it until someone asks.
- Search after any change indexes all pages again: measure an editor's saves on a big site before doing more.
- `search: false` in a page's front matter; a search index of its own for each language of a multilingual site (one index, in the site's language, holding every version's text).
- A written translation is made in its first profile only; the `para` theme shows no links between a page's versions.
- OpenCC's dictionaries are `ferrous-opencc`'s, a little older than the C library's (3 characters in 141,000 differ on one site's text).
- The `para` theme: a listing's grid and its images, its sort and filter controls, `max-items`, a category box; `auto` by glob; collapse levels; breadcrumbs; a margin column (shown inline); callouts' `icon`; a page's own date format.
- reveal.js beyond pandoc's writer: Quarto's menu, chalkboard, footer and logo; a deck's own theme (a profile's `css` instead).
- A page's bibliography heading: pandoc's list has none (a pandoc default kept).
- Windows: a link inside a site pointing to a server (`\\server\share`) is contacted when it is resolved, before it is refused; only a checkout made with symbolic links on could hold one.
- Windows and Android: the library is not built into an app there; CI only checks that it compiles for Android and iOS.
- A conda package of `para` on pandoc-forge (its libpandoc and the programs as dependencies): from a tagged release, by the channel's owner.
- Hooks (a program a site runs before or after a build) are not run: see "Decisions".
- A gallery's captions from a file in its folder: no site has one; the file's name is the `alt`.
- A preview's images in the cache (`preview/`) are never pruned: one file per distinct image previewed; deleting the cache is safe.
- A preview's sidebar and fetched menus: none (`resource` gives no `assets/sidebar.html`); one render each from the last build's records would make them, when an editor wants them.
- A preview is the profile `html` alone: a deck or another profile of the page is seen after a build.
- A notebook previewed from Jupytext's Markdown: needs that conversion in Rust; until then an editor previews the saved notebook.
- `resource` finds a page in another language (`x/index.fr.html`) only once a build placed it.
- `open` writes a built-in theme's templates to the cache again: an editor opening a site while `para build` uses the same cache may fail that build once (an editor may give its own cache, `Options::cache`, at the cost of the last build's records).
- A PNG's AVIF rung that weighs more than its PNG (a plot of few colours at 1600 px and over, "Images") is still listed: leaving it out needs its size before the page is written, so either the pixels before the pages or a page fixed after the stage.
- A page's preview at the top of its content (`show-image`) is the one 1200 px image, with no `srcset`: the cards have one; the same variables would serve it.
- Slidy (HTML4) decks' images and a notebook's output images have no `srcset`: a deck's images are pandoc's slidy markup, a notebook's outputs are not Markdown images.
- A gallery's picture replaced under the same name keeps the size the page read until the page is read again (the folder's listing did not change).

## Decisions

Not built, or built one way, by decision; each a rule with its reason.

- **Untrusted by default, trust given outside the site** (`para trust`): a
  site cannot grant itself trust, and building a site from the internet is
  safe without reading it first.
- **pandoc's template language is the only one**: no second language to
  learn, sandbox or maintain.
- **Maths is MathJax**, not MathML or a choice of engines: one engine, its
  fonts, no texmath in every page.
- **Search is Pagefind linked in, not run**: no program gate, works
  untrusted and on iOS.
- **OpenCC is a pure-Rust library** behind a feature: no C dependency, a
  lite build without it.
- **RSS only**: one feed format.
- **No jumbotron**: the grid (`[site] grid = n`, for a template that shows it: a site's own theme; `para` and `ink` do not) is the one way a listing shows a picture.
- **No Twitter cards**: Open Graph covers them.
- **A page without a description of its own has none**, not the site's
  (only the front page has the site's): "I'd rather it have no
  description than to use the site's as the page's."
- **A preview's description from an abstract is its opening sentence or
  two**, within 200 characters (see "Open Graph"), as the previous
  generator showed: a whole abstract of several paragraphs is more than
  any preview shows. A `description` the author wrote is used whole, and
  the abstract on the page and in listings is untouched.
- **Decks are each page's choice of pandoc's writers**: slidy as pandoc
  gives it; reveal.js as pandoc's own writer, a pinned copy, one small
  style sheet following the theme, none of Quarto's layer unless a deck
  uses a piece.
- **PDFs by both Typst and LaTeX**, each a steered program.
- **pandoc-xref is built in, and the only filter that is**: no plugin
  interface, and no switch to leave it out (it adds 0.7 MB to the 46.7 MB
  of `para`).
- **pandoc-crossref stays a program**, an external filter of trusted sites
  (`pixi.toml`). pandoc-xref does its work on panir, in another spelling.
- **A pandoc default is kept** unless a site asks otherwise: so pandoc's
  LaTeX reaches the engine unchanged, and LuaLaTeX in a language needs
  `selnolig` in the TeX.
- **Tabsets stay tabs** (`.panel-tabset`, as the `para` theme builds them).
- **A site's hooks are the site's own step, run before `para`** (for
  instance a pixi task of the site), never by `para`: they start programs
  para.site did not choose, and what is on disk is what is built.
- **The graph's page may be a page of the site** (`[graph] page =
  "graph.md"`), para.site placing the viewer after its words: a site writes
  only its words, and how the viewer is loaded stays para.site's.
- **What `auto` fills in the navigation is a fetched file; what the config
  writes out stays in the page.** A sidebar is one file, not in every page:
  a page carries a fold, closed by default to hide the latency, with a
  plain link for a reader without script. One more page costs the page and
  the file, not every page.
- **The sidebar is remembered open for the visit** (`sessionStorage`,
  opened before the page is drawn): a reader who opened it wants it on the
  next page; without storage it starts closed.
- **Previous and next links are behind `page-navigation`, off by
  default**: they make a page's neighbours part of its key, so a page added
  renders its two neighbours.
- **The `para` theme is set in serif, in font.kolen.dev's fonts**: a change
  that would make this simpler belongs in font.kolen.dev, not worked round
  here.
- **The editor's preview builds only the page on screen**: latency over
  fresh listings, search and graph.
- **`para serve` writes to its own folder and never to the output**
  ("Serving"): several sites' output is the folder that is live.
- **`para serve` is for this computer alone**, with no option for another
  address: a draft, or a private site, is not to be reached from the network
  by a flag forgotten; a tunnel (`ssh -L`) is the reader's own act.
- **No graph library, no incremental framework**: the graph's shape is
  fixed, and the command needs what persists between runs.
