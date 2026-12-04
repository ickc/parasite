"""The quarto theme's render filter: the markup Quarto's HTML pages have that pandoc's
writer does not write.

- sections: what follows a heading, up to the next of its level or above, is a
  ``<section>`` with the heading's identifier and classes and ``levelN`` (pandoc's
  ``--section-divs``, but the heading keeps Quarto's ``anchored`` class and
  ``data-anchor-id``, from the second level down);
- tables get Bootstrap's ``table`` class and ``caption-top``, rows ``header``, ``odd``
  and ``even``, and no column widths if they hold a link (``tbl-colwidths: auto``);
- block quotes get Bootstrap's ``blockquote`` class; code blocks Quarto's copy button;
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


def _toc(headers: list[pf.Header], depth: int, title: str, expand: object = None) -> str:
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
            if not h.identifier or h.level > depth or "unlisted" in h.classes:
                continue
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
            "</ul>",
            "</nav>",
        ]
    )


def _attrs(identifier: str, classes: list[str], attributes: dict[str, str]) -> str:
    res = f' id="{html.escape(identifier)}"' if identifier else ""
    if classes:
        res += f' class="{html.escape(" ".join(classes))}"'
    for k, v in attributes.items():
        res += f' {k if k.startswith("data-") or k in ("lang", "dir", "title") else "data-" + k}="{html.escape(v)}"'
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
            block.identifier = ""
            block.classes = []
            block.attributes = {}
            if block.level >= 2 and identifier:
                block.classes.append("anchored")
                block.attributes["data-anchor-id"] = identifier
            open_levels.append(block.level)
        out.append(block)
    out += [pf.RawBlock("</section>", format="html") for _ in open_levels]
    return out


def table(elem: pf.Table) -> None:
    for cls in ("caption-top", "table"):
        if cls not in elem.classes:
            elem.classes.append(cls)
    links = []
    elem.walk(lambda e, doc: links.append(e) if isinstance(e, pf.Link) else None)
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


TABLE_WIDTH = re.compile(r'(<table\b[^>]*?) style="width:100%;"')


def postprocess(html: str) -> str:
    """What Quarto does to pandoc's HTML that a filter cannot: no ``width:100%`` on a
    table whose columns' widths do not add up."""
    return TABLE_WIDTH.sub(r"\1", html)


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


COPY_BUTTON = '<button title="Copy to Clipboard" class="code-copy-button"><i class="bi"></i></button></div>'


def html_filter(doc: pf.Doc) -> pf.Doc:
    headers: list[pf.Header] = []

    def action(elem: pf.Element, doc: pf.Doc):
        if isinstance(elem, pf.Header):
            headers.append(elem)
        elif isinstance(elem, pf.Table):
            table(elem)
        elif isinstance(elem, pf.BlockQuote):
            return [pf.RawBlock('<blockquote class="blockquote">', format="html"), *elem.content, pf.RawBlock("</blockquote>", format="html")]
        elif isinstance(elem, pf.CodeBlock) and elem.classes and _highlights(elem.classes[0]):
            # Quarto's copy button is on what pandoc highlights (pre.sourceCode)
            elem.classes.append("code-with-copy")
            return [pf.RawBlock('<div class="code-copy-outer-scaffold">', format="html"), elem, pf.RawBlock(COPY_BUTTON, format="html")]
        return None

    doc.walk(action)
    stem = str(doc.get_metadata("page-stem", ""))
    doc.metadata["quarto-pagetitle"] = pf.MetaString(re.sub(r"^(\d{4}-\d{2}-\d{2}-|\d+-)", "", stem).lower())
    # the page's own words for the title block (Quarto's language: title-block-published)
    language = doc.get_metadata("language", {})
    if isinstance(language, dict) and language.get("title-block-published"):
        doc.metadata["published-label"] = pf.MetaString(str(language["title-block-published"]))
    authors = doc.metadata.content.get("author")
    plural = isinstance(authors, pf.MetaList) and len(authors.content) > 1
    doc.metadata["author-heading"] = pf.MetaString("Authors" if plural else "Author")
    layout = str(doc.get_metadata("page-layout", "article"))
    doc.metadata["quarto-layout"] = pf.MetaString(layout)
    if layout == "full":
        # beside a sidebar, the page's right part; else all of it
        sidebar = doc.metadata.content.get("sidebar")
        column = "column-page-right" if isinstance(sidebar, pf.MetaList) and sidebar.content else "column-page"
        doc.metadata["quarto-column"] = pf.MetaString(column)
    # a page called as the site is not "Title – Title"
    title, site = doc.get_metadata("title"), doc.get_metadata("title-prefix")
    doc.metadata["quarto-title-suffix"] = pf.MetaBool(bool(site) and pf.stringify(doc.metadata["title"]) != str(site) if title else bool(site))
    if "date" in doc.metadata.content and not _date_ok(doc.get_metadata("date")):
        # what Quarto shows for a date it cannot read
        doc.metadata["date"] = pf.MetaString("Invalid Date")
    crumbs = doc.metadata.content.get("breadcrumbs")
    doc.metadata["title-breadcrumbs"] = pf.MetaBool(isinstance(crumbs, pf.MetaList) and len(crumbs.content) > 1)
    toc = doc.get_metadata("toc", True)
    if toc and toc not in ("false", "no"):
        depth = int(doc.get_metadata("toc-depth", 3))
        title = str(doc.get_metadata("toc-title", "On this page"))
        if markup := _toc(headers, depth, title, doc.get_metadata("toc-expand", None)):
            doc.metadata["quarto-toc"] = pf.MetaBlocks(pf.RawBlock(markup, format="html"))
        else:
            # a table of contents without headings: Quarto's empty margin
            doc.metadata["quarto-margin-empty"] = pf.MetaBool(True)
    elif layout == "article":
        doc.metadata["quarto-fullcontent"] = pf.MetaBool(True)
    doc.content = sections(list(doc.content))
    return doc
