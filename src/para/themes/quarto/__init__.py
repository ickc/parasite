"""The quarto theme's render filter: the markup Quarto's HTML pages have that pandoc's
writer does not write.

- sections: what follows a heading, up to the next of its level or above, is a
  ``<section>`` with the heading's identifier and classes and ``levelN`` (pandoc's
  ``--section-divs``, but the heading keeps Quarto's ``anchored`` class and
  ``data-anchor-id``, from the second level down);
- tables get Bootstrap's ``table`` class and ``caption-top``, rows ``header``, ``odd``
  and ``even``, and no column widths if they hold a link (``tbl-colwidths: auto``);
- block quotes get Bootstrap's ``blockquote`` class; code blocks Quarto's copy button;
- mermaid cells (``{mermaid}``, made code blocks by :func:`preprocess`) as Quarto's;
- callouts (a div ``.callout-note``, ``-tip``, ``-warning``, ``-caution`` or
  ``-important``; ``appearance`` default, simple or minimal; ``title``, else a heading
  first in it; ``collapse``; ``icon=false``) in Quarto's markup;
- images are Bootstrap's ``img-fluid``; a figure (an image with a caption, alone in its
  paragraph) is in Quarto's markup (``fig-align``, ``fig-alt``);
- ``date`` as ``date-format`` has it (Quarto's: long, the default, full, medium, short,
  iso, or dayjs's tokens: ``YYYY-MM-DD``); ``categories`` in the title block;
- ``quarto-pagetitle``: a page without a title is called by its file name, lower case
  and without a number or date in front (``01-intro`` and ``2026-07-23-intro`` are
  ``intro``); a page's ``language: title-block-published`` is ``published-label``; ``author-heading``,
  Author or Authors; a ``date`` Quarto cannot read is "Invalid Date"; ``title-breadcrumbs``, a page below a section; ``page-layout``
  (article, the default, or full) as ``quarto-layout`` and ``quarto-column``, the
  column class of a full page's parts;
- the table of contents (unless ``toc: false``; ``toc-depth``, default 3; ``toc-title``)
  is ``quarto-toc``, for the template's margin sidebar, in Quarto's markup; without
  headings, ``quarto-margin-empty``; with ``toc: false``, ``quarto-fullcontent``.

"""

from __future__ import annotations

import functools
import html
import re
import subprocess  # nosec
from pathlib import Path
from typing import TYPE_CHECKING

import panflute as pf

if TYPE_CHECKING:
    from typing import Iterable


def _inline_html(elems: Iterable[pf.Element]) -> str:
    """Inlines as HTML, for what headings hold (links are dropped, as in a TOC)."""
    out = []
    for e in elems:
        if isinstance(e, pf.Str):
            out.append(html.escape(e.text, quote=False))
        elif isinstance(e, (pf.Space, pf.SoftBreak)):
            out.append(" ")
        elif isinstance(e, pf.LineBreak):
            out.append("<br />")
        elif isinstance(e, pf.Code):
            out.append(f"<code>{html.escape(e.text, quote=False)}</code>")
        elif isinstance(e, pf.Emph):
            out.append(f"<em>{_inline_html(e.content)}</em>")
        elif isinstance(e, pf.Strong):
            out.append(f"<strong>{_inline_html(e.content)}</strong>")
        elif isinstance(e, pf.Math):
            delim = ("\\(", "\\)") if e.format == "InlineMath" else ("\\[", "\\]")
            out.append(f'<span class="math inline">{delim[0]}{html.escape(e.text, quote=False)}{delim[1]}</span>')
        elif isinstance(e, pf.RawInline) and e.format == "html":
            out.append(e.text)
        elif isinstance(e, pf.Cite):
            ids = " ".join(c.id for c in e.citations)
            out.append(f'<span class="citation" data-cites="{html.escape(ids)}">{_inline_html(e.content)}</span>')
        elif isinstance(e, pf.Span) and (e.identifier or e.classes or e.attributes):
            out.append(f"<span{_attrs(e.identifier, list(e.classes), dict(e.attributes))}>{_inline_html(e.content)}</span>")
        elif isinstance(e, (pf.Link, pf.Span, pf.Quoted, pf.SmallCaps, pf.Strikeout, pf.Underline, pf.Superscript, pf.Subscript)):
            inner = _inline_html(e.content)
            if isinstance(e, pf.Quoted):
                inner = ("“%s”" if e.quote_type == "DoubleQuote" else "‘%s’") % inner
            out.append(inner)
        elif hasattr(e, "content"):
            out.append(_inline_html(e.content))
    return "".join(out)


def _expanded(expand: object) -> str:
    if expand is None:
        return ""
    value = 99 if expand is True else (expand if expand else -1)
    return f' data-toc-expanded="{value}"'


FORMAT_ICONS = {"revealjs": "file-slides", "pdf": "file-pdf", "docx": "file-word", "epub": "book", "ipynb": "journal-code"}


def _alternate_formats(doc: pf.Doc) -> str:
    """Quarto's Other Formats: the page's other outputs (para.site's ``output-links``)."""
    links = doc.metadata.content.get("output-links")
    if not isinstance(links, pf.MetaList) or not links.content:
        return ""
    items = []
    for link in links.content:
        if not isinstance(link, pf.MetaMap):
            continue
        href, label, name = (pf.stringify(link.content[k]) if k in link.content else "" for k in ("href", "label", "name"))
        icon = FORMAT_ICONS.get(name, "file")
        items.append(f'<li><a href="{html.escape(href)}"><i class="bi bi-{icon}"></i>{html.escape(label)}</a></li>')
    return '<div class="quarto-alternate-formats"><h2>Other Formats</h2><ul>' + "".join(items) + "</ul></div>"


def _toc(headers: list[pf.Header], depth: int, title: str, expand: object = None, after: str = "") -> str:
    """Quarto's table of contents: the sections as pandoc nests them (a heading holds the
    deeper ones after it), down to level ``depth``, but those ``.unlisted``. A list
    nested ``depth - 1`` deep or more is collapsed (Quarto selects them as ``ul ul …``);
    ``expand`` is Quarto's ``toc-expand``."""
    tree: list[tuple[pf.Header, list]] = []
    stack: list[tuple[int, list]] = [(0, tree)]
    for h in headers:
        while stack[-1][0] >= h.level:
            stack.pop()
        node: tuple[pf.Header, list] = (h, [])
        stack[-1][1].append(node)
        stack.append((h.level, node[1]))
    first = [True]

    def items(nodes: list, level: int = 1) -> list[str]:
        out = []
        for h, children in nodes:
            if h.level > depth or "unlisted" in h.classes:
                continue
            if not h.identifier:
                # a heading without an identifier: its text, no link (pandoc's)
                link = _inline_html(h.content)
            else:
                cls = "nav-link active" if first[0] else "nav-link"
                first[0] = False
                link = f'<a href="#{h.identifier}" id="toc-{h.identifier}" class="{cls}" data-scroll-target="#{h.identifier}">{_inline_html(h.content)}</a>'
            inner = items(children, level + 1)
            ul = '<ul class="collapse">' if depth > 1 and level + 1 >= depth - 1 else "<ul>"
            out.append("<li>" + link + ("\n" + ul + "\n" + "\n".join(inner) + "\n</ul>" if inner else "") + "</li>")
        return out

    entries = items(tree)
    if not entries:
        return ""
    return "\n".join(
        [
            '<nav id="TOC" role="doc-toc" aria-labelledby="toc-title" class="toc-active"' + _expanded(expand) + ">",
            f'<h2 id="toc-title">{html.escape(title, quote=False)}</h2>',
            "<ul>",
            *entries,
            "</ul>" + after,
            "</nav>",
        ]
    )


def _attrs(identifier: str, classes: list[str], attributes: dict[str, str]) -> str:
    res = f' id="{html.escape(identifier)}"' if identifier else ""
    if classes:
        res += f' class="{html.escape(" ".join(classes))}"'
    for k, v in attributes.items():
        res += f' {k if k.startswith("data-") or k in ("lang", "dir", "title", "style") else "data-" + k}="{html.escape(v)}"'
    return res


def sections(blocks: list[pf.Block]) -> list[pf.Block]:
    """``blocks`` with each heading and what follows it in a section. The section's tags
    are raw HTML: pandoc's writer merges a heading's attributes into a "section" Div."""
    out: list[pf.Block] = []
    open_levels: list[int] = []
    for block in blocks:
        if isinstance(block, pf.Header):
            while open_levels and open_levels[-1] >= block.level:
                open_levels.pop()
                out.append(pf.RawBlock("</section>", format="html"))
            attrs = _attrs(block.identifier, [*block.classes, f"level{block.level}"], dict(block.attributes))
            out.append(pf.RawBlock(f"<section{attrs}>", format="html"))
            identifier = block.identifier
            kept, kept_attributes = list(block.classes), dict(block.attributes)
            block.identifier = ""
            block.classes = []
            block.attributes = {}
            if block.level >= 2:
                block.classes.append("anchored")
                block.attributes["data-anchor-id"] = identifier
            # the heading keeps its classes and attributes (the section has them too)
            block.classes += kept
            block.attributes.update(kept_attributes)
            open_levels.append(block.level)
        out.append(block)
    out += [pf.RawBlock("</section>", format="html") for _ in open_levels]
    return out


def table(elem: pf.Table) -> None:
    # Bootstrap's class (and no width, in postprocess) only on a table with rows in its
    # body: Quarto finds its tables by a body's first row (tbody > tr:first-child.odd)
    rows = any(body.content for body in elem.content)
    for cls in ("caption-top", "table") if rows else ("caption-top",):
        if cls not in elem.classes:
            elem.classes.append(cls)
    links = []
    # a link of a citation (link-citations) does not count
    elem.walk(lambda e, doc: links.append(e) if isinstance(e, pf.Link) and not isinstance(e.parent, pf.Cite) else None)
    if links:
        elem.colspec = [(align, "ColWidthDefault") for align, _ in elem.colspec]
    if elem.head is not None:
        for row in elem.head.content:
            row.classes = ["header"]
    for body in elem.content:
        for n, row in enumerate(body.content):
            row.classes = ["odd" if n % 2 == 0 else "even"]


@functools.lru_cache(maxsize=None)
def _highlights(lang: str) -> bool:
    """Whether pandoc highlights a code block of class ``lang`` (its aliases too: sh)."""
    out = subprocess.run(  # nosec
        ["pandoc", "--from=markdown", "--to=html"], input=f"```{lang}\nx\n```\n", capture_output=True, text=True, check=True
    ).stdout
    return "sourceCode" in out


# what may be Markdown in a page's name (else it is the text as it is)
_MARKDOWN = re.compile(r"[`*_\\[\]<&$~^@]")


@functools.lru_cache(maxsize=None)
def _inline_markdown(text: str) -> str:
    """``text``, Markdown, as inline HTML (as Quarto writes a breadcrumb's)."""
    out = subprocess.run(  # nosec
        ["pandoc", "--from=markdown", "--to=html", "--wrap=none"], input=text, capture_output=True, text=True, check=True
    ).stdout.strip()
    return out[3:-4] if out.startswith("<p>") and out.endswith("</p>") else html.escape(text, quote=False)


INCLUDE = re.compile(r"\{\{<\s*include\s+(\S+?)\s*>\}\}")


def _fence(text: str, char: str = "`") -> str:
    """A code fence longer than any run of ``char`` in ``text``."""
    longest = max((len(m) for m in re.findall(f"{re.escape(char)}+", text)), default=0)
    return char * max(3, longest + 1)


def notebook_markdown(text: str) -> str:
    """A notebook as the Markdown Quarto makes of it (its jupyter engine, outputs kept):
    the first raw cell's YAML its front matter, Markdown cells as they are, a code cell
    a ``.cell`` div (its id, ``execution_count``) of its code (``.cell-code``) and its
    outputs (``.cell-output-stdout``/``-stderr``, ``.cell-output-display`` for text)."""
    import json

    nb = json.loads(text)
    language = nb.get("metadata", {}).get("kernelspec", {}).get("language") or nb.get("metadata", {}).get("language_info", {}).get("name", "python")
    out = []

    def source(cell: dict) -> str:
        value = cell.get("source", "")
        return "".join(value) if isinstance(value, list) else str(value)

    cells = list(nb.get("cells", []))
    if cells and cells[0].get("cell_type") == "raw" and source(cells[0]).lstrip().startswith("---"):
        out.append(source(cells[0]).strip())
        cells = cells[1:]
    for cell in cells:
        kind = cell.get("cell_type")
        body = source(cell)
        if kind == "markdown":
            out.append(body)
        elif kind == "raw":
            out.append(body)
        elif kind == "code":
            attrs = []
            if cell.get("id"):
                attrs.append(f"#{cell['id']}")
            attrs.append(".cell")
            if cell.get("execution_count") is not None:
                attrs.append(f'execution_count="{cell["execution_count"]}"')
            parts = [f"::: {{{' '.join(attrs)}}}"]
            fence = _fence(body)
            parts.append(f"{fence} {{.{language} .cell-code}}\n{body}\n{fence}")
            # consecutive streams of one name are one output (as Jupyter merges them)
            outputs: list[dict] = []
            for o in cell.get("outputs", []):
                if o.get("output_type") == "stream":
                    stream = "".join(o["text"]) if isinstance(o.get("text"), list) else str(o.get("text", ""))
                    if outputs and outputs[-1].get("output_type") == "stream" and outputs[-1].get("name") == o.get("name"):
                        outputs[-1] = {**outputs[-1], "text": outputs[-1]["text"] + stream}
                        continue
                    o = {**o, "text": stream}
                outputs.append(o)
            for o in outputs:
                if o.get("output_type") == "stream":
                    stream = o["text"]
                    # its last newline ends the block; another is a blank line in it
                    stream = stream[:-1] if stream.endswith("\n") else stream
                    fence = _fence(stream)
                    parts.append(f"::: {{.cell-output .cell-output-{o.get('name', 'stdout')}}}\n{fence}\n{stream}\n{fence}\n:::")
                elif "text/plain" in o.get("data", {}):
                    plain = o["data"]["text/plain"]
                    plain = "".join(plain) if isinstance(plain, list) else str(plain)
                    fence = _fence(plain)
                    parts.append(f"::: {{.cell-output .cell-output-display}}\n{fence}\n{plain.rstrip(chr(10))}\n{fence}\n:::")
            parts.append(":::")
            out.append("\n\n".join(parts))
    return "\n\n".join(out) + "\n"


def preprocess(text: str, path: Path, depth: int = 0) -> str | tuple[str, str]:
    """Quarto's ``{{< include file >}}``: the file's text, from the including file's
    folder (``/file`` from the site's), inside code blocks too, its own includes
    expanded; a notebook as Quarto's Markdown (:func:`notebook_markdown`)."""
    if path.suffix == ".ipynb":
        return notebook_markdown(text), "markdown"
    from para import deps

    def expand(match: re.Match[str]) -> str:
        name = match.group(1).strip("'\"")
        # from the project's root (the site's folder) if it starts with /
        target = (Path.cwd() / name.lstrip("/") if name.startswith("/") else path.parent / name).resolve()
        deps.touch(target)
        included = target.read_text(encoding="utf-8")
        return preprocess(included, target, depth + 1) if depth < 10 else included

    text = INCLUDE.sub(expand, text)
    # references the author placed (::: {#refs}) stay where they are (postprocess)
    text = POSITIONED_REFS.sub(r'{#refs data-quarto-positioned="true"\1', text)
    # a mermaid cell, which pandoc reads as inline code: a code block for the filter
    return MERMAID_FENCE.sub(r"\1\2 {.quarto-mermaid}", text)


POSITIONED_REFS = re.compile(r"\{#refs(\s|\})")
MERMAID_FENCE = re.compile(r"^([ \t]*)(`{3,}|~{3,})[ \t]*\{mermaid\}[ \t]*$", re.M)
MERMAID_CELL = (
    '<div class="cell" data-layout-align="default">\n<div class="cell-output-display">\n<div>\n'
    '<p></p><figure class="figure"><p></p>\n<div>\n<pre class="mermaid mermaid-js">{code}\n</pre>\n</div>\n'
    "<p></p></figure><p></p>\n</div>\n</div>\n</div>"
)


TABLE_WIDTH = re.compile(r'(<table\b[^>]*? class="(?:[^"]* )?table(?: [^"]*)?") style="width:100%;"')


FOOTNOTES = re.compile(
    r'<section id="footnotes" class="footnotes footnotes-end-of-document" role="doc-endnotes">\s*<hr\s*/?>\s*(.*?)</section>', re.S
)


CELL_CODE = re.compile(r'<div class="sourceCode" id="(cb\d+)"><pre class="([^"]*\bcell-code\b[^"]*)">')
LOCAL_URL = re.compile(r'(\s(?:href|src)=")((?![a-zA-Z][a-zA-Z0-9+.-]*:|//)[^"]*%20[^"]*)"')
SLIDE_HEADING = re.compile(r'(<section id="[^"]*" class="[^"]*\bslide\b[^"]*"[^>]*>\s*<h\d)([^>]*)>')
BACKGROUND_ATTR = re.compile(r'\sdata-background-[\w-]+="[^"]*"')
RAW_TABLE = re.compile(r"<table\b([^>]*)>(.*?)</table>", re.S)
TR_TAG = re.compile(r"<tr\b([^>]*)>")


def _raw_table(m: re.Match[str]) -> str:
    """A table of a source's raw HTML (pandoc's carry caption-top) as Quarto writes the
    table it reads it as: Bootstrap's classes, the rows' classes, the header cells' role."""
    attrs, inner = m.group(1), m.group(2)
    cls = CLASS_ATTR.search(attrs)
    classes = cls.group(1).split() if cls else []
    # a listing's table is placed after Quarto reads the page's tables
    if "caption-top" in classes or "quarto-listing-table" in classes:
        return m.group(0)
    new_classes = [*classes, "caption-top", "table"]
    attrs = attrs[: cls.start(1)] + " ".join(new_classes) + attrs[cls.end(1) :] if cls else f' class="{" ".join(new_classes)}"{attrs}'
    head, sep, body = inner.partition("<tbody")
    head = TR_TAG.sub(lambda t: t.group(0) if "class=" in t.group(1) else f'<tr class="header"{t.group(1)}>', head)
    head = re.sub(r"<th\b(?![^>]*data-quarto-table-cell-role)", '<th data-quarto-table-cell-role="th"', head)
    count = [0]

    def row(t: re.Match[str]) -> str:
        if "class=" in t.group(1):
            return t.group(0)
        count[0] += 1
        return f'<tr class="{"odd" if count[0] % 2 else "even"}"{t.group(1)}>'

    body = TR_TAG.sub(row, body)
    return f"<table{attrs}>{head}{sep}{body}</table>"


HEADING_TAG = re.compile(r"<h([2-6])\b([^>]*)>")


def _anchored(m: re.Match[str]) -> str:
    attrs = m.group(2)
    cls = CLASS_ATTR.search(attrs)
    classes = cls.group(1).split() if cls else []
    if "anchored" in classes or "no-anchor" in classes:
        return m.group(0)
    if cls:
        attrs = attrs[: cls.start(1)] + " ".join([*classes, "anchored"]) + attrs[cls.end(1) :]
    else:
        attrs = f' class="anchored"{attrs}'
    return f"<h{m.group(1)}{attrs}>"


NUMBERED_LINE = re.compile(r'<span id="(cb\d+-(\d+))"><a href="#\1">')
TOKEN = re.compile(
    r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<(script|style)\b[^>]*>.*?</\1\s*>|<(/?)([A-Za-z][\w:-]*)((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>",
    re.S | re.I,
)
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
CLASS_ATTR = re.compile(r'\sclass="([^"]*)"')
ID_ATTR = re.compile(r'\sid="([^"]*)"')


def _column(tag: str, attrs: str) -> bool:
    """Whether an element is one of Quarto's column layouts (kColumnSelector)."""
    m = CLASS_ATTR.search(attrs)
    classes = m.group(1) if m else ""
    if classes.startswith("column-") or " column-" in classes or "margin-caption" in classes or "margin-ref" in classes:
        return True
    return tag == "aside" and not ({"footnotes", "sidebar"} & set(classes.split()))


def column_grid(html: str) -> str:
    """Quarto's grid for column layouts (processColumnElements): every element around
    one (up to #quarto-content) is ``page-columns page-full``."""
    if "column-" not in html and "margin-" not in html and "<aside" not in html:
        return html
    # only in Quarto's article layout (a full page's columns are the template's)
    if "page-layout-article" not in html:
        return html
    stack: list[tuple[str, int, bool]] = []
    marked: set[int] = set()
    starts: dict[int, tuple[int, int, str]] = {}
    for n, m in enumerate(TOKEN.finditer(html)):
        if m.group(3) is None:
            continue
        closing, tag, attrs = m.group(2) == "/", m.group(3).lower(), m.group(4)
        if closing:
            while stack:
                name, _, _ = stack.pop()
                if name == tag:
                    break
            continue
        if _column(tag, attrs):
            for name, index, stop in reversed(stack):
                if stop:
                    break
                marked.add(index)
        if tag in VOID_TAGS or attrs.rstrip().endswith("/"):
            continue
        ident = ID_ATTR.search(attrs)
        stop = tag == "body" or (tag == "div" and ident is not None and ident.group(1) == "quarto-content")
        stack.append((tag, n, stop))
        starts[n] = (m.start(4), m.end(4), attrs)
    if not marked:
        return html
    out, last = [], 0
    for n in sorted(marked):
        begin, end, attrs = starts[n]
        cls = CLASS_ATTR.search(attrs)
        classes = cls.group(1).split() if cls else []
        add = [c for c in ("page-columns", "page-full") if c not in classes and not (c == "page-columns" and "quarto-layout-row" in classes)]
        if cls:
            new = attrs[: cls.start(1)] + " ".join(classes + add) + attrs[cls.end(1) :]
        else:
            new = f'{attrs} class="{" ".join(add)}"'
        out += [html[last:begin], new]
        last = end
    out.append(html[last:])
    return "".join(out)


def postprocess(html: str) -> str:
    """What Quarto does to pandoc's HTML that a filter cannot: no ``width:100%`` on a
    table (one of Bootstrap's ``table``) whose columns' widths do not add up; the
    footnotes in the appendix, under a heading; the grid around column layouts; the
    numbered code lines' labels."""
    html = appendix(column_grid(TABLE_WIDTH.sub(r"\1", html)))
    # a deck's slide has its heading's classes and background, the heading not (pandoc's
    # reveal.js writer puts them on both)
    html = SLIDE_HEADING.sub(lambda m: m.group(1) + CLASS_ATTR.sub("", BACKGROUND_ATTR.sub("", m.group(2))) + ">", html)
    # a raw HTML table is a table to Quarto too (its html-table-processing)
    html = RAW_TABLE.sub(_raw_table, html)
    # every heading in the content is anchored (Quarto's anchors), raw HTML's too
    start, end = html.find("<main"), html.rfind("</main>")
    if 0 <= start < end:
        html = html[:start] + HEADING_TAG.sub(_anchored, html[start:end]) + html[end:]
    # a notebook's code cell: cell-code on the div, as Quarto writes it
    html = CELL_CODE.sub(lambda m: f'<div class="sourceCode cell-code" id="{m.group(1)}"><pre class="{" ".join(c for c in m.group(2).split() if c != "cell-code")}">', html)
    # a local URL's spaces as they are (pandoc writes %20)
    html = LOCAL_URL.sub(lambda m: m.group(1) + m.group(2).replace("%20", " ") + '"', html)
    # a numbered code block's line links are labelled with their numbers
    html = NUMBERED_LINE.sub(r'<span id="\1"><a href="#\1" aria-label="\2">', html)
    return html


REFS = re.compile(r'<div id="refs" class="references csl-bib-body[^"]*"[^>]*>')
DIV_TAG = re.compile(r"<(/?)div\b[^>]*>")


def _balanced_div(html: str, start: int) -> int:
    """The end of the div starting at ``start``."""
    depth = 0
    for m in DIV_TAG.finditer(html, start):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return m.end()
    return len(html)


def appendix(html: str) -> str:
    """Quarto's appendix (processDocumentAppendix): the references (pandoc's ``#refs``)
    under References, then the footnotes under Footnotes, at the end of the content."""
    parts, at = [], None
    m = REFS.search(html)
    if m is not None and 'data-quarto-positioned="true"' in m.group(0):
        html = html[: m.start()] + m.group(0).replace(' data-quarto-positioned="true"', "").replace(' data-entry-spacing="0"', "") + html[m.end() :]
        m = None
    if m is not None:
        end = _balanced_div(html, m.start())
        refs = html[m.start() : end].replace(' data-entry-spacing="0"', "")
        parts.append(
            '<section class="quarto-appendix-contents" role="doc-bibliography" id="quarto-bibliography">'
            '<h2 class="anchored quarto-appendix-heading">References</h2>' + refs + "</section>"
        )
        at = m.start()
        html = html[: m.start()] + html[end:]
    if (f := FOOTNOTES.search(html)) is not None:
        parts.append(
            '<section id="footnotes" class="footnotes footnotes-end-of-document" role="doc-endnotes">'
            '<h2 class="anchored quarto-appendix-heading">Footnotes</h2>\n\n' + f.group(1) + "</section>"
        )
        at = f.start() if at is None else min(at, f.start())
        html = html[: f.start()] + html[f.end() :]
    if not parts:
        return html
    # at the end of the page's content (Quarto's main), after any section
    end = html.find("</main>", at)
    at = end if end >= 0 else at
    return html[:at] + '<div id="quarto-appendix" class="default">' + "".join(parts) + "</div>\n" + html[at:]


def _date_ok(value) -> bool:
    """Whether Quarto reads ``value`` as a date (ISO 8601, or its words for now)."""
    from datetime import datetime

    text = str(value).strip()
    if text in ("today", "now", "last-modified"):
        return True
    try:
        datetime.fromisoformat(text)
    except ValueError:
        return False
    return True


CALLOUT_TYPES = {"note": "Note", "tip": "Tip", "warning": "Warning", "caution": "Caution", "important": "Important"}


def callout(elem: pf.Div, number: list[int], headers: list[pf.Header]) -> list[pf.Block] | None:
    """A callout div in Quarto's markup; ``number`` counts the callouts with a header
    (their collapse's identifiers); a heading that is the title is not in ``headers``."""
    kind = next((c[len("callout-") :] for c in elem.classes if c.startswith("callout-") and c[len("callout-") :] in CALLOUT_TYPES), None)
    if kind is None:
        return None
    attrs = dict(elem.attributes)
    appearance = attrs.get("appearance", "default")
    collapse = attrs.get("collapse")
    icon = attrs.get("icon", "true") != "false" and appearance != "minimal"
    body = list(elem.content)
    title: list[pf.Inline] | None = None
    if "title" in attrs:
        smart = _MARKDOWN.search(attrs["title"]) or re.search(r"['\"]|--|\.\.\.", attrs["title"])
        title = [pf.RawInline(_inline_markdown(attrs["title"]) if smart else html.escape(attrs["title"], quote=False), format="html")]
    elif body and isinstance(body[0], pf.Header):
        heading = body.pop(0)
        headers[:] = [h for h in headers if h is not heading]
        title = list(heading.content)
    titled = title is not None or appearance == "default" or collapse is not None
    style = "simple" if appearance in ("simple", "minimal") else "default"
    extra = [c for c in elem.classes if c != f"callout-{kind}"]
    classes = ["callout", f"callout-style-{style}", f"callout-{kind}", *extra]
    if not icon:
        classes.append("no-icon")
    if titled:
        classes.append("callout-titled")
    ident = f' id="{html.escape(elem.identifier)}"' if elem.identifier else ""
    open_div = f'<div{ident} class="{" ".join(classes)}">'
    icon_html = f'<div class="callout-icon-container">\n<i class="callout-icon{"" if icon else " no-icon"}"></i>\n</div>'
    raw = functools.partial(pf.RawBlock, format="html")
    if not titled:
        return [
            raw(f'{open_div}\n<div class="callout-body d-flex">\n{icon_html}\n<div class="callout-body-container">'),
            *body,
            raw("</div>\n</div>\n</div>"),
        ]
    number[0] += 1
    n = number[0]
    toggle = ""
    if collapse is not None:
        closed = collapse == "true"
        toggle = (
            f'{" collapsed" if closed else ""}" data-bs-toggle="collapse" data-bs-target=".callout-{n}-contents" '
            f'aria-controls="callout-{n}" aria-expanded="{"false" if closed else "true"}" aria-label="Toggle callout'
        )
    header = f'{open_div}\n<div class="callout-header d-flex align-content-center{toggle}">\n{icon_html}\n<div class="callout-title-container flex-fill">'
    name = CALLOUT_TYPES[kind]
    title_inlines = [pf.RawInline(f'<span class="screen-reader-only">{name}</span>', format="html"), *title] if title else [pf.Str(name)]
    after = "</div>"
    if collapse is not None:
        after += '\n<div class="callout-btn-toggle d-inline-block border-0 py-1 ps-1 pe-0 float-end"><i class="callout-toggle"></i></div>'
    after += "\n</div>"
    if collapse is not None:
        after += f'\n<div id="callout-{n}" class="callout-{n}-contents callout-collapse collapse{"" if collapse == "true" else " show"}">'
    after += '\n<div class="callout-body-container callout-body">'
    end = "</div>\n</div>" + ("\n</div>" if collapse is not None else "")
    return [raw(header), pf.Plain(*title_inlines), raw(after), *body, raw(end)]


def _embedded(url: str) -> bool:
    """Whether pandoc writes the image as an embed (a page, a PDF): no image classes."""
    return url.split("#")[0].split("?")[0].lower().endswith((".html", ".htm", ".pdf"))


def figure(elem: pf.Figure) -> list[pf.Block] | None:
    """A figure of one image (or a linked image) in Quarto's markup."""
    if len(elem.content) != 1 or not isinstance(elem.content[0], pf.Plain) or len(elem.content[0].content) != 1:
        return None
    inner = elem.content[0].content[0]
    image = inner.content[0] if isinstance(inner, pf.Link) and len(inner.content) == 1 else inner
    if not isinstance(image, pf.Image) or elem.identifier.startswith("fig-"):
        return None
    align = image.attributes.pop("fig-align", "center")
    alt = image.attributes.pop("fig-alt", None)
    image.content = [pf.Str(alt)] if alt else []
    if not _embedded(image.url):
        image.classes.append("figure-img")
    caption = [i for b in elem.caption.content for i in (b.content if isinstance(b, (pf.Plain, pf.Para)) else [])]
    raw = functools.partial(pf.RawBlock, format="html")
    return [
        raw(f'<div class="quarto-figure quarto-figure-{html.escape(align)}">\n<figure class="figure">'),
        pf.Para(inner),
        pf.Plain(pf.RawInline("<figcaption>", format="html"), *caption, pf.RawInline("</figcaption>", format="html")),
        raw("</figure>\n</div>"),
    ]


MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DATE_FORMATS = {"full": "dddd, MMMM D, YYYY", "long": "MMMM D, YYYY", "medium": "MMM D, YYYY", "short": "M/D/YY", "iso": "YYYY-MM-DD"}
DATE_TOKENS = re.compile(r"\[([^\]]*)\]|YYYY|YY|MMMM|MMM|MM|M|DD|Do|D|dddd|ddd|dd|d|HH|H|hh|h|mm|m|ss|s|A|a")


def _ordinal(n: int) -> str:
    """dayjs's Do: 1st, 2nd, 3rd, 4th, 11th, 21st."""
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def format_date(value: str, fmt: str) -> str | None:
    """``value``, a date Quarto reads, as ``fmt`` (Quarto's names, or dayjs's tokens),
    in English; None if it is not a date."""
    from datetime import datetime

    try:
        when = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    fmt = DATE_FORMATS.get(fmt, fmt)
    hour12 = when.hour % 12 or 12

    def token(match: re.Match[str]) -> str:
        t = match.group(0)
        if match.group(1) is not None:
            return match.group(1)
        return {
            "YYYY": f"{when.year:04d}", "YY": f"{when.year % 100:02d}",
            "MMMM": MONTHS[when.month - 1], "MMM": MONTHS[when.month - 1][:3], "MM": f"{when.month:02d}", "M": str(when.month),
            "DD": f"{when.day:02d}", "Do": _ordinal(when.day), "D": str(when.day),
            "dddd": DAYS[when.weekday()], "ddd": DAYS[when.weekday()][:3], "dd": DAYS[when.weekday()][:2], "d": str((when.weekday() + 1) % 7),
            "HH": f"{when.hour:02d}", "H": str(when.hour), "hh": f"{hour12:02d}", "h": str(hour12),
            "mm": f"{when.minute:02d}", "m": str(when.minute), "ss": f"{when.second:02d}", "s": str(when.second),
            "A": "AM" if when.hour < 12 else "PM", "a": "am" if when.hour < 12 else "pm",
        }[t]

    return DATE_TOKENS.sub(token, fmt)


COPY_BUTTON = '<button title="Copy to Clipboard" class="code-copy-button"><i class="bi"></i></button></div>'


def _raw_text(value: pf.MetaValue | None) -> str:
    """A site hook's string (raw HTML in MetaInlines)."""
    if isinstance(value, pf.MetaInlines) and value.content and isinstance(value.content[0], pf.RawInline):
        return value.content[0].text
    return pf.stringify(value) if value is not None else ""


def layout_panel(elem: pf.Div, headers: list[pf.Header]) -> list[pf.Block] | None:
    """A div with ``layout-ncol`` as Quarto's layout panel: rows of cells, each a block
    of the div (a div's content); a cell starting with a heading is its section. Its
    headings are not in the table of contents."""
    ncol = elem.attributes.get("layout-ncol")
    if not ncol or not str(ncol).isdigit() or int(ncol) < 1:
        return None
    n = int(ncol)
    raw = functools.partial(pf.RawBlock, format="html")
    style = f"flex-basis: {100 / n:.1f}%;justify-content: flex-start;"
    attrs = {k: v for k, v in elem.attributes.items() if k != "layout-ncol"}
    out = [raw(f"<div{_attrs(elem.identifier, ['quarto-layout-panel', *elem.classes], {**attrs, 'data-layout-ncol': str(n)})}>")]
    cells = list(elem.content)
    for start in range(0, len(cells), n):
        out.append(raw('<div class="quarto-layout-row">'))
        for cell in cells[start : start + n]:
            content = list(cell.content) if isinstance(cell, pf.Div) else [cell]
            first = content[0] if content else None
            if isinstance(first, pf.Header):
                headers[:] = [h for h in headers if h is not first]
                section = _attrs(first.identifier, [*first.classes, f"level{first.level}", "quarto-layout-cell"], {**first.attributes, "style": style})
                # the heading as raw tags around its text: a top-level heading would be
                # made a section of its own (sections())
                level = first.level
                heading = [
                    pf.Plain(
                        pf.RawInline(f'<h{level} class="anchored" data-anchor-id="{html.escape(first.identifier)}">', format="html"),
                        *first.content,
                        pf.RawInline(f"</h{level}>", format="html"),
                    )
                ]
                out += [raw(f"<section{section}>"), *heading, *content[1:], raw("</section>")]
            else:
                out += [raw(f'<div class="quarto-layout-cell" style="{style}">'), *content, raw("</div>")]
        out.append(raw("</div>"))
    out.append(raw("</div>"))
    return out


def listing_div(listing_id: str, listing: pf.MetaMap, div: pf.Div | None) -> pf.RawBlock:
    """A listing's HTML in its div (the page's own ``::: {#id}``, else a new one), as
    Quarto places it: ``listing-id``, ``quarto-listing`` and its type's class."""
    kind = _raw_text(listing.content.get("type"))
    classes = [*(div.classes if div is not None else []), "quarto-listing", f"quarto-listing-container-{kind}"]
    attrs = "".join(f' {k}="{html.escape(v)}"' for k, v in (div.attributes.items() if div is not None else []))
    inner = _raw_text(listing.content.get("html"))
    return pf.RawBlock(f'<div id="listing-{html.escape(listing_id)}" class="{" ".join(classes)}"{attrs}>\n{inner}</div>', format="html")


EQ_LABEL = re.compile(r"^\{#(eq-[\w:.-]+)\}$")


def equations(doc: pf.Doc) -> None:
    """Quarto's equation cross-references: a display equation followed by ``{#eq-x}`` is
    numbered (``\\tag{n}``) in a span of that id, and ``@eq-x`` is a link, Equation n."""
    numbers: dict[str, int] = {}

    def label(elem: pf.Element, doc: pf.Doc) -> None:
        if not isinstance(elem, (pf.Para, pf.Plain)):
            return
        content = list(elem.content)
        out: list[pf.Inline] = []
        i = 0
        while i < len(content):
            e = content[i]
            if isinstance(e, pf.Math) and e.format == "DisplayMath":
                j = i + 1
                while j < len(content) and isinstance(content[j], (pf.Space, pf.SoftBreak)):
                    j += 1
                if j < len(content) and isinstance(content[j], pf.Str) and (m := EQ_LABEL.match(content[j].text)):
                    numbers[m.group(1)] = n = len(numbers) + 1
                    out.append(pf.Span(pf.Math(f"{e.text}\\tag{{{n}}}", format="DisplayMath"), identifier=m.group(1)))
                    i = j + 1
                    continue
            out.append(e)
            i += 1
        if len(out) != len(content):
            elem.content = out

    doc.walk(label)
    if not numbers:
        return

    def ref(elem: pf.Element, doc: pf.Doc):
        if isinstance(elem, pf.Cite) and len(elem.citations) == 1 and elem.citations[0].id in numbers:
            key = elem.citations[0].id
            # -@eq-x: the number alone
            words = str(numbers[key]) if elem.citations[0].mode == "SuppressAuthor" else f"Equation&#160;{numbers[key]}"
            return pf.RawInline(f'<a href="#{key}" class="quarto-xref">{words}</a>', format="html")
        return None

    doc.walk(ref)


def html_filter(doc: pf.Doc) -> pf.Doc:
    format_includes(doc, "html")
    headers: list[pf.Header] = []
    callouts = [0]
    equations(doc)
    listings_meta = doc.metadata.content.get("quarto-listings")
    listings = dict(listings_meta.content) if isinstance(listings_meta, pf.MetaMap) else {}

    def action(elem: pf.Element, doc: pf.Doc):
        if isinstance(elem, pf.Header):
            headers.append(elem)
        elif isinstance(elem, pf.Div):
            if elem.identifier in listings:
                return listing_div(elem.identifier, listings.pop(elem.identifier), elem)
            if "layout-ncol" in elem.attributes:
                return layout_panel(elem, headers)
            return callout(elem, callouts, headers)
        elif isinstance(elem, pf.Image) and _embedded(elem.url):
            pass
        elif isinstance(elem, pf.Image):
            if "img-fluid" not in elem.classes:
                elem.classes.insert(0, "img-fluid")
            # outside a figure (whose own alt figure() sets)
            if not isinstance(elem.parent, pf.Plain | pf.Link) and (alt := elem.attributes.pop("fig-alt", None)) is not None:
                elem.content = [pf.Str(alt)]
        elif isinstance(elem, pf.Figure):
            return figure(elem)
        elif isinstance(elem, pf.Table):
            table(elem)
        elif isinstance(elem, pf.BlockQuote):
            return [pf.RawBlock('<blockquote class="blockquote">', format="html"), *elem.content, pf.RawBlock("</blockquote>", format="html")]
        elif isinstance(elem, pf.CodeBlock) and "quarto-mermaid" in elem.classes:
            # Quarto's mermaid cell (its scripts in the head: quarto-mermaid)
            doc.metadata["quarto-mermaid"] = pf.MetaBool(True)
            return pf.RawBlock(MERMAID_CELL.format(code=html.escape(elem.text, quote=False)), format="html")
        elif isinstance(elem, pf.CodeBlock) and elem.classes and _highlights(elem.classes[0]):
            # Quarto's copy button is on what pandoc highlights (pre.sourceCode)
            elem.classes.append("code-with-copy")
            return [pf.RawBlock('<div class="code-copy-outer-scaffold">', format="html"), elem, pf.RawBlock(COPY_BUTTON, format="html")]
        return None

    doc.walk(action)
    stem = str(doc.get_metadata("page-stem", ""))
    if stem == "404" and str(doc.get_metadata("root-prefix", "")) == "":
        # Quarto's 404 page links from the site's root: it is served at any URL
        doc.metadata["root-prefix"] = pf.MetaString("/")
        doc.metadata["root-slash"] = pf.MetaString("/")

        def from_root(elem: pf.Element, doc: pf.Doc) -> None:
            if isinstance(elem, (pf.Link, pf.Image)) and elem.url.startswith("./"):
                elem.url = "/" + (elem.url[2:] or ".")

        doc.walk(from_root)

        def nav_from_root(value: pf.MetaValue) -> None:
            if isinstance(value, pf.MetaList):
                for v in value.content:
                    nav_from_root(v)
            elif isinstance(value, pf.MetaMap):
                href = value.content.get("href")
                if isinstance(href, pf.MetaString) and href.text.startswith("./"):
                    value.content["href"] = pf.MetaString("/" + (href.text[2:] or "."))
                for v in value.content.values():
                    nav_from_root(v)

        for key in ("navbar-left", "navbar-right", "sidebar", "breadcrumbs", "prev", "next"):
            if key in doc.metadata.content:
                nav_from_root(doc.metadata.content[key])
    doc.metadata["quarto-pagetitle"] = pf.MetaString(re.sub(r"^(\d{4}-\d{2}-\d{2}-|\d+-)", "", stem).lower())
    # the page's own words for the title block (Quarto's language: title-block-published)
    language = doc.get_metadata("language", {})
    if isinstance(language, dict) and language.get("title-block-published"):
        doc.metadata["published-label"] = pf.MetaString(str(language["title-block-published"]))
    if isinstance(language, dict) and language.get("title-block-modified"):
        doc.metadata["modified-label"] = pf.MetaString(str(language["title-block-modified"]))
    authors = doc.metadata.content.get("author")
    plural = isinstance(authors, pf.MetaList) and len(authors.content) > 1
    doc.metadata["author-heading"] = pf.MetaString("Authors" if plural else "Author")
    layout = str(doc.get_metadata("page-layout", "article"))
    doc.metadata["quarto-layout"] = pf.MetaString(layout)
    if layout == "full":
        # beside a sidebar, the page's right part; else all of it
        sidebar = doc.metadata.content.get("sidebar")
        if isinstance(sidebar, pf.MetaList) and sidebar.content:
            column = "column-page-right"
        elif "quarto-listing-margin" in doc.metadata.content:
            # beside the margin's categories
            column = "column-page-left"
        else:
            column = "column-page"
        doc.metadata["quarto-column"] = pf.MetaString(column)
    # a page called as the site is not "Title – Title"
    title, site = doc.get_metadata("title"), doc.get_metadata("title-prefix")
    # nor is the home page without a title of its own (Quarto calls it as the site)
    home = stem == "index" and str(doc.get_metadata("root-prefix", "")) == ""
    if home and title and not doc.get_metadata("source-title", False):
        doc.metadata["quarto-title-suffix"] = pf.MetaBool(False)
    else:
        doc.metadata["quarto-title-suffix"] = pf.MetaBool(bool(site) and pf.stringify(doc.metadata["title"]) != str(site) if title else bool(site))
    if "date" in doc.metadata.content:
        date = str(doc.get_metadata("date"))
        if not _date_ok(date):
            # what Quarto shows for a date it cannot read
            doc.metadata["date"] = pf.MetaString("Invalid Date")
        elif (shown := format_date(date, str(doc.get_metadata("date-format", "long")))) is not None:
            doc.metadata["date"] = pf.MetaString(shown)
    if "date-modified" in doc.metadata.content:
        modified = str(doc.get_metadata("date-modified"))
        if not _date_ok(modified):
            doc.metadata["date-modified"] = pf.MetaString("Invalid Date")
        elif (shown := format_date(modified, str(doc.get_metadata("date-format", "long")))) is not None:
            doc.metadata["date-modified"] = pf.MetaString(shown)
    # a page with a sidebar: its classes on the body (sidebar-class: a site of several
    # sidebars, where pages without one have none)
    sidebar_meta = doc.metadata.content.get("sidebar")
    if (classes := _raw_text(doc.metadata.content.get("sidebar-class"))) and isinstance(sidebar_meta, pf.MetaList) and sidebar_meta.content:
        doc.metadata["quarto-sidebar-class"] = pf.MetaString(classes)
    # the title block, for any of what it shows
    doc.metadata["quarto-title-block"] = pf.MetaBool(any(k in doc.metadata.content for k in ("title", "subtitle", "author", "date", "categories")))
    crumbs = doc.metadata.content.get("breadcrumbs")
    sidebar = doc.metadata.content.get("sidebar")
    if isinstance(sidebar, pf.MetaList) and sidebar.content and not (isinstance(crumbs, pf.MetaList) and crumbs.content) and title:
        # a page the sidebar does not list is its own breadcrumb
        crumbs = pf.MetaList(pf.MetaMap(text=doc.metadata["title"], href=pf.MetaString("")))
        doc.metadata["breadcrumbs"] = crumbs
    doc.metadata["title-breadcrumbs"] = pf.MetaBool(isinstance(crumbs, pf.MetaList) and len(crumbs.content) > 1)
    if isinstance(crumbs, pf.MetaList):
        # a page's name in the breadcrumbs is Markdown (the sidebar shows it as it is)
        for crumb in crumbs.content:
            text = crumb.content.get("text") if isinstance(crumb, pf.MetaMap) else None
            if isinstance(text, pf.MetaString) and _MARKDOWN.search(text.text):
                crumb.content["text"] = pf.MetaInlines(pf.RawInline(_inline_markdown(text.text), format="html"))
    headers[:] = [h for h in headers if isinstance(h.parent, pf.Doc)]
    toc = doc.get_metadata("toc", True)
    # a listing's categories are in the margin too
    margin = "quarto-listing-margin" in doc.metadata.content
    if toc and toc not in ("false", "no"):
        depth = int(doc.get_metadata("toc-depth", 3))
        title = str(doc.get_metadata("toc-title", "On this page"))
        if markup := _toc(headers, depth, title, doc.get_metadata("toc-expand", None), _alternate_formats(doc)):
            doc.metadata["quarto-toc"] = pf.MetaBlocks(pf.RawBlock(markup, format="html"))
            margin = True
        elif not margin:
            # a table of contents without headings: Quarto's empty margin
            doc.metadata["quarto-margin-empty"] = pf.MetaBool(True)
    elif layout == "article":
        doc.metadata["quarto-fullcontent"] = pf.MetaBool(True)
    doc.metadata["quarto-margin"] = pf.MetaBool(margin)
    doc.content = sections(list(doc.content))
    if "quarto-listing" in doc.metadata.content:
        # a listing page has Quarto's maths scripts, maths or not: pandoc writes them
        # for maths anywhere, metadata too
        doc.metadata["quarto-listing-math"] = pf.MetaInlines(pf.Math("x", format="InlineMath"))
    # a listing without a div of its own: at the end of the page
    for listing_id, listing in listings.items():
        doc.content.append(listing_div(listing_id, listing, None))
    return doc


def _format_options(doc: pf.Doc, name: str) -> dict:
    """The page's own options of format ``name`` (its front matter's ``format: NAME:``)."""
    formats = doc.get_metadata("format", {})
    options = formats.get(name) if isinstance(formats, dict) else None
    return options if isinstance(options, dict) else {}


def format_includes(doc: pf.Doc, name: str) -> None:
    """A format's ``include-in-header`` (``text:`` entries) from the page's front matter
    (``format: NAME:``), after the profile's header includes."""
    entries = _format_options(doc, name).get("include-in-header")
    entries = entries if isinstance(entries, list) else [entries] if entries else []
    texts = [e["text"] for e in entries if isinstance(e, dict) and isinstance(e.get("text"), str)]
    if not texts:
        return
    blocks = [pf.RawBlock(t.rstrip("\n"), format="html") for t in texts]
    current = doc.metadata.content.get("header-includes")
    if isinstance(current, pf.MetaList):
        current.content.extend(pf.MetaBlocks(b) for b in blocks)
    elif current is not None:
        doc.metadata["header-includes"] = pf.MetaList(current, *(pf.MetaBlocks(b) for b in blocks))
    else:
        doc.metadata["header-includes"] = pf.MetaList(*(pf.MetaBlocks(b) for b in blocks))


def _haskell_double(value: float) -> str:
    """A number as pandoc writes one into a template (Haskell's show): 0.1, 5.0e-2."""
    if value == int(value) and abs(value) < 1e7:
        return f"{value:.1f}"
    if 0.1 <= abs(value) < 1e7:
        return repr(value)
    mantissa, exponent = f"{value:e}".split("e")
    mantissa = mantissa.rstrip("0")
    mantissa = mantissa + "0" if mantissa.endswith(".") else mantissa
    return f"{mantissa}e{int(exponent)}"


NOTES_STYLE = """<style type="text/css">
        span.MJX_Assistive_MathML {
          position:absolute!important;
          clip: rect(1px, 1px, 1px, 1px);
          padding: 1px 0 0 0!important;
          border: 0!important;
          height: 1px!important;
          width: 1px!important;
          overflow: hidden!important;
          display:block!important;
      }</style>"""


def revealjs_filter(doc: pf.Doc) -> pf.Doc:
    """A deck as Quarto writes it (the revealjs profile): its options (``format:
    revealjs:``), its date as ``date-format``, a section's title slide centred, the
    notes' style for MathJax, tables' classes."""
    options = _format_options(doc, "revealjs")
    for key, var in (("width", "revealjs-width"), ("height", "revealjs-height")):
        if key in options:
            doc.metadata[var] = pf.MetaString(str(options[key]))
    if "margin" in options:
        doc.metadata["revealjs-margin"] = pf.MetaString(_haskell_double(float(options["margin"])))
    for key in ("center", "hash"):
        if key in options:
            doc.metadata[f"revealjs-{key}"] = pf.MetaString("true" if options[key] in (True, "true") else "false")
    if "slide-number" in options:
        value = options["slide-number"]
        doc.metadata["revealjs-slide-number"] = pf.MetaString("'c/t'" if value in (True, "true") else "false" if value in (False, "false") else f"'{value}'")
    if "transition" in options:
        doc.metadata["revealjs-transition"] = pf.MetaString(str(options["transition"]))
    format_includes(doc, "revealjs")
    if "date" in doc.metadata.content:
        date = str(doc.get_metadata("date"))
        if (shown := format_date(date, str(doc.get_metadata("date-format", "long")))) is not None:
            doc.metadata["date"] = pf.MetaString(shown)
    level = int(options.get("slide-level", 2))

    def action(elem: pf.Element, doc: pf.Doc):
        if isinstance(elem, pf.Header) and elem.level < level and "center" not in elem.classes:
            elem.classes.append("center")
        elif isinstance(elem, pf.Table):
            elem.classes.append("caption-top") if "caption-top" not in elem.classes else None
            if elem.head is not None:
                for row in elem.head.content:
                    row.classes = ["header"]
            for body in elem.content:
                for n, row in enumerate(body.content):
                    row.classes = ["odd" if n % 2 == 0 else "even"]
        elif isinstance(elem, pf.Div) and "notes" in elem.classes:
            elem.content.append(pf.RawBlock(NOTES_STYLE, format="html"))
        return None

    doc.walk(action)
    return doc
