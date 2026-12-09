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
import json
import logging
import posixpath
import re
import subprocess  # nosec
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import panflute as pf

from para import trust

from . import ansi

if TYPE_CHECKING:
    from typing import Any, Callable, Iterable

logger = logging.getLogger(__name__)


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


FORMAT_ICONS = {"revealjs": "file-slides", "slidy": "file-slides", "typst": "file-pdf", "pdf": "file-pdf", "docx": "file-word", "epub": "book", "ipynb": "journal-code"}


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
    deeper ones after it), down to level ``depth``, but those ``.unlisted`` (whose own
    sections take its place: a page's heading that is its title). A list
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
            if h.level > depth:
                continue
            if "unlisted" in h.classes:
                out += items(children, level)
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


def _meta_text(doc: pf.Doc, key: str) -> str:
    """A metadata value as text (a theme variable's raw HTML as it is)."""
    value = doc.metadata.content.get(key)
    if value is None:
        return ""
    if isinstance(value, pf.MetaBool):
        return "true" if value.boolean else "false"
    if isinstance(value, pf.MetaInlines) and len(value.content) == 1 and isinstance(value.content[0], pf.RawInline):
        return value.content[0].text
    return pf.stringify(value)


REPO_ACTION_TEXT = {"source": "View source", "issue": "Report an issue", "edit": "Edit this page"}


def _repo_actions(doc: pf.Doc, footer: bool = False) -> str:
    """Quarto's repo actions of the page (its toc-actions), for its TOC or its footer
    (there on a small screen only, if the page has a TOC)."""
    url, source = _meta_text(doc, "repo-url"), _meta_text(doc, "quarto-source")
    actions = _meta_text(doc, "repo-actions").replace(",", " ").split()
    if not url or not actions or not source:
        return ""
    base = url if url.endswith("/") else url + "/"
    subdir = _meta_text(doc, "repo-subdir")
    path = (subdir if subdir.endswith("/") else subdir + "/") if subdir else ""
    branch = _meta_text(doc, "repo-branch") or "main"
    first_icon = "github" if "github.com" in base else "git"
    items = []
    for i, action in enumerate(actions):
        if action == "source":
            href = f"{base}blob/{branch}/{path}{source}"
        elif action == "issue":
            href = f"{base}issues/new"
        elif action == "edit" and not source.endswith(".ipynb"):
            href = f"{base}edit/{branch}/{path}{source}"
        elif action == "edit" and "github.com" in base:
            href = f"{base.replace('github.com', 'github.dev')}blob/{branch}/{path}{source}"
        else:
            continue
        icon = f"bi-{first_icon}" if i == 0 else "empty"
        items.append(f'<li><a href="{html.escape(href)}" class="toc-action"><i class="bi {icon}"></i>{REPO_ACTION_TEXT[action]}</a></li>')
    if not items:
        return ""
    cls = "toc-actions" + (" d-sm-block d-md-none" if footer and "quarto-toc" in doc.metadata.content else "")
    return f'<div class="{cls}"><ul>' + "".join(items) + "</ul></div>"


def _truncate(text: str, length: int = 200) -> str:
    """Quarto's truncateText at punctuation: a text of ``length`` or more cut after its
    last sentence in the first ``length`` characters, else at a space, with an ellipsis."""
    if len(text) < length:
        return text
    text = text[:length]
    if m := re.match(r"([\S\s]*)[.?!]", text):
        return m.group(0)
    cut = text[:-1]
    space = cut.rfind(" ")
    cut = cut[:space] if space > 0 else cut
    return (cut[:-1] if cut.endswith((",", "/", ":")) else cut) + "\u2026"


# a preview image by its name (Quarto's kNamedFilePattern)
_NAMED_IMAGE = re.compile(r"(.*?(?:preview|feature|cover|thumbnail).*?(?:\.png|\.gif|\.jpg|\.jpeg|\.webp|\.svg))")


def _image_size(path: Path) -> tuple[int, int] | None:
    """A PNG's, GIF's or JPEG's width and height (Quarto's og:image:width and height)."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                return None
            marker, size = data[i + 1], int.from_bytes(data[i + 2 : i + 4], "big")
            if marker in (0xC0, 0xC1, 0xC2):
                return int.from_bytes(data[i + 7 : i + 9], "big"), int.from_bytes(data[i + 5 : i + 7], "big")
            i += 2 + size
    return None


def _preview_image(doc: pf.Doc) -> pf.Image | None:
    """Quarto's preview image of a page: one of class preview-image, else one named
    like one (preview, feature, cover, thumbnail), else the first of the page's own."""
    images: list[pf.Image] = []
    doc.walk(lambda e, d: images.append(e) if isinstance(e, pf.Image) else None)
    # (not a page embedded as one: a deck in its article)
    usable = [i for i in images if not i.url.startswith("data:") and not _embedded(i.url)]
    for img in usable:
        if "preview-image" in img.classes:
            return img
    for img in usable:
        # (a file's name: the pattern is quadratic in a longer text's length)
        if len(img.url) < 2048 and _NAMED_IMAGE.match(img.url):
            return img
    return next((i for i in usable if not i.url.startswith(("http:", "https:"))), None)


def _first_paragraph(doc: pf.Doc) -> str:
    """Quarto's findDescription: the first paragraph of the page or of a section of it."""
    depth: list[int] = []
    for block in doc.content:
        if isinstance(block, pf.Header):
            while depth and depth[-1] >= block.level:
                depth.pop()
            depth.append(block.level)
        elif isinstance(block, pf.Para) and len(depth) <= 1 and (text := _page_text(block).strip()):
            return text
    return ""


def _page_text(elem: pf.Element, soft: str = " ") -> str:
    """``elem``'s text as the page shows it (pandoc's stringify, but its notes left
    out and its maths as MathJax reads it, ``\\(…\\)``)."""
    if isinstance(elem, (pf.Note, pf.RawInline)):
        return ""
    if isinstance(elem, pf.Math):
        return f"\\({elem.text}\\)" if elem.format == "InlineMath" else f"\\[{elem.text}\\]"
    if isinstance(elem, pf.Quoted):
        # (as pandoc's HTML shows them)
        left, right = ("\u201c", "\u201d") if elem.quote_type == "DoubleQuote" else ("\u2018", "\u2019")
        return left + "".join(_page_text(e, soft) for e in elem.content) + right
    if hasattr(elem, "text"):
        return elem.text
    if isinstance(elem, pf.SoftBreak):
        # (a line break of the source: a space, or kept, as Quarto keeps it in a paragraph
        # it reads a description from)
        return soft
    if isinstance(elem, (pf.Space, pf.LineBreak)):
        return " "
    content = getattr(elem, "content", None)
    return "".join(_page_text(e, soft) for e in content) if content is not None else ""


def _block_markdown(text: str) -> str:
    """Markdown as HTML blocks."""
    return subprocess.run(  # nosec
        ["pandoc", "--from=markdown", "--to=html", "--wrap=none", "--sandbox"], input=text, capture_output=True, text=True, check=True
    ).stdout.strip()


def _plain_markdown(text: str) -> str:
    """Markdown as plain text (smart quotes and all)."""
    return subprocess.run(  # nosec
        ["pandoc", "--from=markdown", "--to=plain", "--wrap=none", "--sandbox"], input=text, capture_output=True, text=True, check=True
    ).stdout.strip()


def social_meta(doc: pf.Doc, og: bool = True, twitter: bool = False, fallback: bool = True, preview: bool = True, cut: bool = False, raw: bool = False) -> str:
    """Quarto's open-graph (``og``) and twitter-card (``twitter``) meta tags of a page:
    its title (its pagetitle, else its title with the site's), its description (else the
    site's, else its first paragraph's), its image (else its preview image) by the
    site's URL, the site's name; the twitter card after the open-graph tags."""
    site = _meta_text(doc, "title-prefix")
    untitled = doc.get_metadata("shifted-title", False)
    title = _page_text(doc.metadata.content["title"]) if "title" in doc.metadata.content and not untitled else ""
    page_title = title if title == site and title else f"{title} \u2013 {site}" if title and site else title or site
    if "pagetitle" in doc.metadata.content and (own := _page_text(doc.metadata.content["pagetitle"]).strip()):
        page_title = own
    front = _front(doc) if raw else {}
    if raw and isinstance(front.get("title"), str) and not untitled:
        # (a deck's title as written, Quarto's)
        title = " ".join(front["title"].split())
        page_title = title if title == site and title else f"{title} \u2013 {site}" if title and site else title or site
    if not page_title:
        return ""
    description = ""
    for key in ("description", "abstract", "subtitle"):
        value = doc.metadata.content.get(key)
        if key == "abstract" and isinstance(value, pf.MetaBlocks) and len(value.content) > 1:
            # (an abstract of paragraphs: its first, cut short)
            if description := _truncate(_page_text(value.content[0], "\n").strip()):
                break
        elif value is not None and (description := _page_text(value).strip()):
            break
    # (Quarto writes the tag if the page has a description or a paragraph, and says the
    # site's description in it if the page has none)
    if not description and fallback and (first := _first_paragraph(doc)):
        site_description = _meta_text(doc, "site-description")
        description = _plain_markdown(site_description) if site_description else _truncate(first)
    tags: list[tuple[str, str]] = [("title", page_title)]
    if raw and isinstance(front.get("description"), str) and front["description"].strip():
        description = " ".join(front["description"].split())
    if cut and description:
        # (cut short: a slidy deck's, Quarto's)
        description = _truncate(description)
    # (a page's own open-graph: and twitter-card: description, each for its tags)
    def own(key: str) -> str:
        value = doc.metadata.content.get(key)
        if isinstance(value, pf.MetaMap) and "description" in value.content:
            return _page_text(value.content["description"]).strip()
        return ""

    og_description = own("open-graph") or description
    twitter_description = own("twitter-card") or description
    if og_description:
        tags.append(("description", og_description))
    source = _meta_text(doc, "quarto-source")
    folder = Path(source).parent.as_posix() if source else "."
    url = _meta_text(doc, "quarto-site-url")
    image = alt = ""
    size = None
    if "image" in doc.metadata.content:
        image = pf.stringify(doc.metadata.content["image"])
        # (as written: Quarto's front matter text, not Markdown)
        alt = str(_front(doc).get("image-alt") or doc.get_metadata("image-alt", "") or "")
    elif preview and (img := _preview_image(doc)):
        image = img.url
        # (its alt attribute: a figure's image has none but its fig-alt)
        in_figure = isinstance(img.parent, pf.Plain) and isinstance(img.parent.parent, pf.Figure)
        alt = img.attributes.get("fig-alt") or ("" if in_figure else pf.stringify(img))
    if image and url and not re.match(r"^[a-z][a-z0-9+.-]*:", image):
        import posixpath
        from urllib.parse import unquote

        # (a local URL's spaces as they are, as the page's own links)
        image = unquote(image)
        rel = image.lstrip("/") if image.startswith("/") else posixpath.normpath(posixpath.join(folder, image))
        size = _image_size(file) if (file := trust.inside(rel)) is not None else None
        image = url.rstrip("/") + "/" + rel
    if image:
        tags.append(("image", image))
    if site:
        tags.append(("site_name", site))
    # (an image of the page's own, image:, has its alt after its size)
    own_image = "image" in doc.metadata.content
    if alt and not own_image:
        tags.append(("image:alt", alt))
    if size:
        tags += [("image:height", str(size[1])), ("image:width", str(size[0]))]
    if alt and own_image:
        tags.append(("image:alt", alt))
    out = [f'<meta property="og:{k}" content="{html.escape(v)}" />' for k, v in tags] if og else []
    if twitter:
        cards = [("title", page_title)] + ([("description", twitter_description)] if twitter_description else [])
        cards += [("image", image)] if image else []
        cards += [("image:alt", alt)] if image and alt else []
        cards.append(("card", "summary_large_image" if image else "summary"))
        out += [f'<meta name="twitter:{k}" content="{html.escape(v)}" />' for k, v in cards]
    return "\n".join(out)


def _attrs(identifier: str, classes: list[str], attributes: dict[str, str]) -> str:
    res = f' id="{html.escape(identifier)}"' if identifier else ""
    if classes:
        res += f' class="{html.escape(" ".join(classes))}"'
    for k, v in attributes.items():
        res += f' {k if k.startswith("data-") or k in ("lang", "dir", "title", "style") else "data-" + k}="{html.escape(v)}"'
    return res


def number_sections(doc: pf.Doc) -> None:
    """pandoc's --number-sections, as Quarto's HTML has it: each heading but those
    ``.unnumbered`` numbered (1, 1.1, 0.1 under no first-level one), its number before its
    text and in its ``data-number`` (and its section's)."""
    numbers: list[int] = []

    def action(elem: pf.Element, doc: pf.Doc) -> None:
        nonlocal numbers
        if not isinstance(elem, pf.Header) or "unnumbered" in elem.classes:
            return
        level = elem.level
        if len(numbers) >= level:
            numbers = numbers[: level - 1] + [numbers[level - 1] + 1]
        else:
            numbers = numbers + [0] * (level - len(numbers) - 1) + [1]
        number = ".".join(map(str, numbers))
        elem.attributes["data-number"] = number
        elem.content = [pf.Span(pf.Str(number), classes=["header-section-number"]), pf.Space(), *elem.content]

    doc.walk(action)


def sections(blocks: list[pf.Block]) -> list[pf.Block]:
    """``blocks`` with each heading and what follows it in a section. The section's tags
    are raw HTML: pandoc's writer merges a heading's attributes into a "section" Div."""
    out: list[pf.Block] = []
    open_levels: list[int] = []
    for block in blocks:
        # a notebook's cell (pandoc's ipynb reader's) has sections of its own, as pandoc's
        if _plain_div(block):
            block.content = sections(list(block.content))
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


def _top_level(elem: pf.Element) -> bool:
    """Whether ``elem`` is in the page's top level, or in a notebook's cells there (in
    the table of contents: a callout's or a tabset's headings are not)."""
    parent = elem.parent
    # (a column's headings are in no table of contents, Quarto's)
    while _plain_div(parent) and not any(c in parent.classes for c in ("columns", "column")):
        parent = parent.parent
    return isinstance(parent, pf.Doc)


def _plain_div(elem: pf.Element) -> bool:
    """A div pandoc's reader made, not one of Quarto's (a callout, a tabset, a layout,
    which have classes): a notebook's cell, a column of columns, or one without classes."""
    return isinstance(elem, pf.Div) and (not elem.classes or any(c in elem.classes for c in ("cell", "columns", "column")))


def tabset(elem: pf.Div, count: list[int]) -> list[pf.Block]:
    """Quarto's panel-tabset: a tab for each heading of the first heading's level in the
    div, holding what follows it (tabset-N-M, N counting the page's tabsets)."""
    level = next((b.level for b in elem.content if isinstance(b, pf.Header)), None)
    if level is None:
        return [elem]
    count[0] += 1
    n = count[0]
    tabs: list[tuple[pf.Header, list[pf.Block]]] = []
    for block in elem.content:
        if isinstance(block, pf.Header) and block.level == level:
            tabs.append((block, []))
        elif tabs:
            tabs[-1][1].append(block)
    raw = functools.partial(pf.RawBlock, format="html")
    classes = " ".join(["panel-tabset", *(c for c in elem.classes if c != "panel-tabset")])
    attrs = "".join(f' data-{html.escape(k)}="{html.escape(v)}"' if k == "group" else f' {html.escape(k)}="{html.escape(v)}"' for k, v in elem.attributes.items())
    ident = f' id="{html.escape(elem.identifier)}"' if elem.identifier else ""
    items = []
    for m, (header, _) in enumerate(tabs, 1):
        tid = f"tabset-{n}-{m}"
        active = " active" if m == 1 else ""
        items.append(
            f'<li class="nav-item" role="presentation"><a class="nav-link{active}" id="{tid}-tab" data-bs-toggle="tab" '
            f'data-bs-target="#{tid}" role="tab" aria-controls="{tid}" aria-selected="{"true" if m == 1 else "false"}" href="">'
            f"{_inline_html(header.content)}</a></li>"
        )
    out: list[pf.Block] = [
        raw(f'<div class="tabset-margin-container"></div><div{ident} class="{classes}"{attrs}>\n<ul class="nav nav-tabs" role="tablist">' + "".join(items) + "</ul>\n<div class=\"tab-content\">")
    ]
    for m, (_, blocks) in enumerate(tabs, 1):
        tid = f"tabset-{n}-{m}"
        active = " active" if m == 1 else ""
        out.append(raw(f'<div id="{tid}" class="tab-pane{active}" role="tabpanel" aria-labelledby="{tid}-tab">'))
        out.extend(blocks)
        out.append(raw("</div>"))
    out.append(raw("</div>\n</div>"))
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
    # a caption's paragraph is plain (Quarto's: <caption> holds no <p>)
    if elem.caption is not None:
        elem.caption.content = [pf.Plain(*b.content) if isinstance(b, pf.Para) else b for b in elem.caption.content]
    # (a row's own classes kept, before pandoc's)
    if elem.head is not None:
        for row in elem.head.content:
            row.classes = [c for c in row.classes if c not in ("header", "odd", "even")] + ["header"]
    for body in [*elem.content, *([elem.foot] if elem.foot is not None else [])]:
        for n, row in enumerate(body.content):
            row.classes = [c for c in row.classes if c not in ("header", "odd", "even")] + ["odd" if n % 2 == 0 else "even"]


@functools.lru_cache(maxsize=None)
def _highlights(lang: str) -> bool:
    """Whether pandoc highlights a code block of class ``lang`` (its aliases too: sh)."""
    out = subprocess.run(  # nosec
        ["pandoc", "--from=markdown", "--to=html", "--sandbox"], input=f"```{lang}\nx\n```\n", capture_output=True, text=True, check=True
    ).stdout
    return "sourceCode" in out


# what may be Markdown in a page's name (else it is the text as it is)
_MARKDOWN = re.compile(r"[`*_\\[\]<&$~^@]")


@functools.lru_cache(maxsize=None)
def _inline_markdown(text: str) -> str:
    """``text``, Markdown, as inline HTML (as Quarto writes a breadcrumb's)."""
    out = subprocess.run(  # nosec
        ["pandoc", "--from=markdown", "--to=html", "--wrap=none", "--sandbox"], input=text, capture_output=True, text=True, check=True
    ).stdout.strip()
    return out[3:-4] if out.startswith("<p>") and out.endswith("</p>") else html.escape(text, quote=False)


INCLUDE = re.compile(r"\{\{<\s*include\s+(\S+?)\s*>\}\}")


def _fence(text: str, char: str = "`") -> str:
    """A code fence longer than any run of ``char`` in ``text``."""
    longest = max((len(m) for m in re.findall(f"{re.escape(char)}+", text)), default=0)
    return char * max(3, longest + 1)


# a code cell's options (Quarto's): the comment lines "#| key: value" its code starts with
CELL_OPTION = re.compile(r"#\|\s?(.*)")
# an output's image, by type in Quarto's order of preference for a page, and its file's
# extension (pandoc's, of a notebook's media)
OUTPUT_IMAGES = {"image/svg+xml": ".svg", "image/png": ".png", "image/jpeg": ".jpg"}


def _cell_options(body: str) -> tuple[dict, str]:
    """A code cell's options and its code without their lines."""
    lines = body.split("\n")
    n = 0
    while n < len(lines) and CELL_OPTION.match(lines[n]):
        n += 1
    if not n:
        return {}, body
    import yaml

    try:
        options = yaml.safe_load("\n".join(CELL_OPTION.match(line).group(1) for line in lines[:n]))
    except yaml.YAMLError:
        options = None
    return (options if isinstance(options, dict) else {}), "\n".join(lines[n:])


def _shown_as_image(data: dict) -> bool:
    """Whether an output's ``data`` is shown as its image: it has one, and neither HTML
    nor Markdown, which come first."""
    return any(kind in data for kind in OUTPUT_IMAGES) and "text/html" not in data and "text/markdown" not in data


def _output_image(data: dict) -> tuple[bytes, str] | None:
    """The image of an output's ``data`` (its bytes, its extension), if it has one."""
    import base64
    import binascii

    for kind, ext in OUTPUT_IMAGES.items():
        if kind in data:
            value = data[kind]
            value = "".join(value) if isinstance(value, list) else str(value)
            if kind == "image/svg+xml":
                return value.encode("utf-8"), ext
            try:
                return base64.b64decode(value, validate=False), ext
            except (binascii.Error, ValueError):
                return None
    return None


def notebook_markdown(text: str, media: dict[str, bytes] | None = None) -> str:
    """A notebook as the Markdown Quarto makes of it (its jupyter engine, outputs kept):
    the first raw cell's YAML its front matter, Markdown cells as they are, a code cell
    a ``.cell`` div (its id, ``execution_count``) of its code (``.cell-code``) and its
    outputs (``.cell-output-stdout``/``-stderr``, ``.cell-output-display`` for HTML, raw,
    for an image and for text, ``.cell-output-markdown`` too for Markdown). A cell's
    options (``#| label:``, ``#| fig-cap:``) leave its code: its div is ``cell-LABEL``,
    and its one image the figure LABEL with that caption. An image is named by its
    content's hash, and ``media`` is given its bytes under that name."""
    import hashlib
    import json

    nb = json.loads(text)
    language = nb.get("metadata", {}).get("kernelspec", {}).get("language") or nb.get("metadata", {}).get("language_info", {}).get("name", "python")
    out = []

    def source(cell: dict) -> str:
        value = cell.get("source", "")
        return "".join(value) if isinstance(value, list) else str(value)

    cells = list(nb.get("cells", []))
    front = ""
    if cells and cells[0].get("cell_type") == "raw" and source(cells[0]).lstrip().startswith("---"):
        front = source(cells[0]).strip()
        cells = cells[1:]
    # a notebook without a title has its first Markdown cell's first-level heading as its
    # title (Quarto's), which leaves the cell
    at = next((i for i, c in enumerate(cells) if c.get("cell_type") == "markdown"), None)
    if not re.search(r"^title\s*:", front, re.M) and at is not None:
        first = source(cells[at])
        # (the title ends at a character that is not a space: tried once for each, not
        # for each space of a long run)
        if m := re.match(r"\s*#+ +(.*?\S)\s*(?:\n|$)", first):
            title = f"title: {json.dumps(m.group(1).rstrip(' #'), ensure_ascii=False)}"
            front = re.sub(r"^---\n", "---\n" + title + "\n", front, count=1) if front else f"---\n{title}\n---"
            cells = [*cells[:at], {**cells[at], "source": first[m.end():]}, *cells[at + 1:]]
    if front:
        out.append(front)
    for cell in cells:
        kind = cell.get("cell_type")
        body = source(cell)
        if kind == "markdown":
            out.append(body)
        elif kind == "raw":
            out.append(body)
        elif kind == "code":
            options, body = _cell_options(body)
            label = options.get("label") if isinstance(options.get("label"), str) else ""
            # its one image is the figure the cell's label and caption name
            n_images = sum(1 for o in cell.get("outputs", []) if _shown_as_image(o.get("data", {})))
            attrs = []
            if label:
                attrs.append(f"#cell-{label}")
            elif cell.get("id"):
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
                # a result's count (Quarto's data-execution_count)
                count = o.get("execution_count") if isinstance(o.get("execution_count"), int) else None
                display = ".cell-output .cell-output-display" + (f' execution_count="{count}"' if count is not None else "")
                if o.get("output_type") == "stream" and ansi.has_ansi(o["text"]):
                    parts.append(f"::: {{.cell-output .cell-output-{o.get('name', 'stdout')}}}\n{ansi.block(ansi.to_html(o['text']))}\n:::")
                elif o.get("output_type") == "stream":
                    stream = ansi.strip_ansi(o["text"])
                    # its last newline ends the block; another is a blank line in it
                    stream = stream[:-1] if stream.endswith("\n") else stream
                    fence = _fence(stream)
                    parts.append(f"::: {{.cell-output .cell-output-{o.get('name', 'stdout')}}}\n{fence}\n{stream}\n{fence}\n:::")
                elif "text/html" in o.get("data", {}):
                    # HTML as it is (a data frame's table), which Quarto prefers to all else
                    raw = o["data"]["text/html"]
                    raw = ("".join(raw) if isinstance(raw, list) else str(raw)).rstrip("\n")
                    fence = _fence(raw)
                    parts.append(f"::: {{{display}}}\n{fence}{{=html}}\n{raw}\n{fence}\n:::")
                elif _shown_as_image(o.get("data", {})) and (image := _output_image(o["data"])) is not None:
                    data, ext = image
                    name = hashlib.sha1(data, usedforsecurity=False).hexdigest() + ext
                    if media is not None:
                        media[name] = data
                    figure = label.startswith("fig-") and n_images == 1
                    caption = options.get("fig-cap") if figure and isinstance(options.get("fig-cap"), str) else ""
                    parts.append(f"::: {{{display}}}\n![{caption}]({name}){'{#' + label + '}' if figure else ''}\n:::")
                elif "text/markdown" in o.get("data", {}):
                    # Markdown, read as the page's (Quarto prefers it to the text)
                    md = o["data"]["text/markdown"]
                    md = ("".join(md) if isinstance(md, list) else str(md)).rstrip("\n")
                    colons = ":" * max(3, max((len(m) for m in re.findall(r"^:{3,}", md, re.M)), default=0) + 1)
                    parts.append(f"{colons} {{{display} .cell-output-markdown}}\n{md}\n{colons}")
                elif "text/plain" in o.get("data", {}):
                    lines = o["data"]["text/plain"]
                    lines = lines if isinstance(lines, list) else [str(lines)]
                    plain = "".join(lines)
                    if ansi.has_ansi(plain):
                        # (each line on its own, as Quarto's)
                        spans = "".join(ansi.to_html(line) for line in lines)
                        parts.append(f"::: {{{display}}}\n{ansi.block(spans)}\n:::")
                        continue
                    plain = ansi.strip_ansi(plain)
                    fence = _fence(plain)
                    parts.append(f"::: {{{display}}}\n{fence}\n{plain.rstrip(chr(10))}\n{fence}\n:::")
            parts.append(":::")
            out.append("\n\n".join(parts))
    return "\n\n".join(out) + "\n"


# what a page's includes may come to, all told (characters): the largest Markdown file
# among the sites this theme was written for is under 1 MB, the largest page a third of it
INCLUDE_LIMIT = 64 * 1024 * 1024
# and how many they may be, files included by included files counted each time: small
# files that include each other a few times over are millions long before they are
# 64 MB. Measured: 100 000 includes take 3.6 s (one file of 64 MB, 1 s), and a page is
# preprocessed a few times in a build; the pages this theme was written for have three
INCLUDE_COUNT = 100_000


def preprocess(
    text: str, path: Path, depth: int = 0, main: Path | None = None, chain: tuple[Path, ...] = (), spent: list[int] | None = None
) -> str | tuple[str, str, dict[str, bytes]]:
    """Quarto's ``{{< include file >}}``: the file's text, from the including file's
    folder, else from the page's (``main``, as Quarto finds an included file's own
    includes), or ``/file`` from the site's; inside code blocks too but not inline code,
    its own includes expanded; a notebook as Quarto's Markdown (:func:`notebook_markdown`),
    with its format and its outputs' images. An included file is inside the site's read
    roots (else it is left out, with a warning); one that includes itself (``chain``, the
    files being included) or a page whose includes come to more than
    :data:`INCLUDE_LIMIT`, or are more than :data:`INCLUDE_COUNT` (``spent``, counted as
    each is read), is an error."""
    if path.suffix == ".ipynb":
        # (and its outputs' images, for the page's folder)
        media: dict[str, bytes] = {}
        return notebook_markdown(text, media), "markdown", media
    from para import deps

    page = main or path
    chain = (*chain, path.resolve())
    spent = [0, 0] if spent is None else spent

    def expand(match: re.Match[str]) -> str:
        # not in inline code (an odd number of backticks before it on its line)
        line = text[text.rfind("\n", 0, match.start()) + 1 : match.start()]
        if line.count("`") % 2 and not line.lstrip().startswith("```"):
            return match.group(0)
        name = match.group(1).strip("'\"")
        try:
            # from the project's root (the site's folder) if it starts with /; inside the
            # site's read roots, as written and by its symbolic links (para.trust)
            target = trust.readable(name.lstrip("/"), Path.cwd()) if name.startswith("/") else trust.readable(name, path.parent)
            if not target.exists() and main is not None and not name.startswith("/"):
                target = trust.readable(name, main.parent)
        except trust.Outside as e:
            logger.warning("%s: include %s: %s, left out", page, name, e)
            return ""
        if target in chain:
            raise ValueError(f"{page}: include {name}: the file includes itself (through {path})")
        spent[1] += 1
        if spent[1] > INCLUDE_COUNT:
            raise ValueError(f"{page}: it includes more than {INCLUDE_COUNT} files (those that included files include counted each time)")
        deps.touch(target)
        try:
            included = target.read_text(encoding="utf-8")
        except OSError as e:
            raise ValueError(f"{page}: include {name}: {e.strerror or e}") from e
        spent[0] += len(included)
        if spent[0] > INCLUDE_LIMIT:
            raise ValueError(f"{page}: its includes come to more than {INCLUDE_LIMIT >> 20} MB")
        return preprocess(included, target, depth + 1, page, chain, spent) if depth < 10 else included

    text = INCLUDE.sub(expand, text)
    if depth == 0:
        text = _raw_includes_out(text)
    # references the author placed (::: {#refs}) stay where they are (postprocess); not
    # a {#refs} in code
    text = _outside_code(text, lambda part: POSITIONED_REFS.sub(r'{#refs data-quarto-positioned="true"\1', part))
    # a mermaid cell, which pandoc reads as inline code: a code block for the filter
    return MERMAID_FENCE.sub(r"\1\2 {.quarto-mermaid}", text)


POSITIONED_REFS = re.compile(r"\{#refs(\s|\})")
_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})")
_CODE_SPAN = re.compile(r"(`+).*?(?<!`)\1(?!`)", re.S)


def _outside_code(text: str, change: Callable[[str], str]) -> str:
    """``text`` with ``change`` made to its parts outside code blocks and inline code."""
    out, fence = [], ""
    for line in text.splitlines(keepends=True):
        m = _FENCE.match(line)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line[m.end() :].strip():
                fence = ""
            out.append(line)
        elif m:
            fence = m.group(1)
            out.append(line)
        else:
            pos, parts = 0, []
            for span in _CODE_SPAN.finditer(line):
                parts += [change(line[pos : span.start()]), span.group(0)]
                pos = span.end()
            out.append("".join(parts) + change(line[pos:]))
    return "".join(out)
MERMAID_FENCE = re.compile(r"^([ \t]*)(`{3,}|~{3,})[ \t]*\{mermaid\}[ \t]*$", re.M)
MERMAID_CELL = (
    '<div class="cell" data-layout-align="default">\n<div class="cell-output-display">\n<div>\n'
    '<p></p><figure class="figure"><p></p>\n<div>\n<pre class="mermaid mermaid-js">{code}\n</pre>\n</div>\n'
    "<p></p></figure><p></p>\n</div>\n</div>\n</div>"
)


TABLE_WIDTH = re.compile(r'(<table\b[^>]*? class="(?:[^"]* )?table(?: [^"]*)?") style="[^"]*"')


FOOTNOTES = re.compile(
    r'<section id="footnotes" class="footnotes footnotes-end-of-document" role="doc-endnotes">\s*<hr\s*/?>\s*(.*?)</section>', re.S
)


CELL_CODE = re.compile(r'<div class="sourceCode" id="(cb\d+)"><pre class="([^"]*\bcell-code\b[^"]*)">')
LOCAL_URL = re.compile(r'(\s(?:href|src)=")((?![a-zA-Z][a-zA-Z0-9+.-]*:|//)[^"]*%20[^"]*)"')
SLIDE_HEADING = re.compile(r'(<section id="[^"]*" class="(?:[^"]* )?slide(?: [^"]*)?"[^>]*>\s*<h\d)([^>]*)>')
BACKGROUND_ATTR = re.compile(r'\sdata-background-[\w-]+="[^"]*"')
RAW_TABLE = re.compile(r"<table\b([^>]*)>(.*?)</table>", re.S)
TR_TAG = re.compile(r"<tr\b([^>]*)>")


# a raw table Quarto leaves as it is (made by a filter on a page whose source has none)
RAW_TABLE_KEEP = " data-quarto-keep-table"


# a raw table in a notebook's cell (Quarto's "computational" table: small and striped)
RAW_TABLE_CELL = " data-quarto-cell-table"
# a data frame's style sheet, before its table (pandas'), which Quarto drops
DATAFRAME_STYLE = re.compile(r'<style\b[^>]*>(?:(?!</style>).)*</style>\s*(?=<table\b[^>]*\sclass="(?:[^"]*\s)?dataframe[\s"])', re.S)
STYLE_ATTR = re.compile(r'\sstyle="[^"]*"')


def _raw_table(m: re.Match[str], plain: bool = False) -> str:
    """A table of a source's raw HTML (pandoc's carry caption-top) as Quarto writes the
    table it reads it as: Bootstrap's classes (a notebook cell's and a data frame's small
    and striped), the rows' classes, the header cells' role, the attributes HTML no longer
    has as data (``border``, a cell's ``valign``), a data frame's rows without their
    styles; ``plain``, pandoc's classes alone (a slidy deck's)."""
    attrs, inner = m.group(1), m.group(2)
    if RAW_TABLE_KEEP in attrs:
        return m.group(0).replace(RAW_TABLE_KEEP, "", 1)
    in_cell = RAW_TABLE_CELL in attrs
    attrs = attrs.replace(RAW_TABLE_CELL, "", 1)
    cls = CLASS_ATTR.search(attrs)
    classes = cls.group(1).split() if cls else []
    # a listing's table is placed after Quarto reads the page's tables
    if "caption-top" in classes or "quarto-listing-table" in classes:
        return f"<table{attrs}>{inner}</table>"
    dataframe = "dataframe" in classes and not plain
    new_classes = [*classes, "caption-top"] + ([] if plain else ["table"])
    if not plain and (in_cell or dataframe):
        new_classes += ["table-sm", "table-striped", "small"]
    attrs = attrs[: cls.start(1)] + " ".join(new_classes) + attrs[cls.end(1) :] if cls else f' class="{" ".join(new_classes)}"{attrs}'
    if not plain:
        attrs = re.sub(r"\sborder=", " data-border=", attrs)
        inner = re.sub(r"(<t[hd]\b[^>]*?\s)valign=", r"\1data-valign=", inner)
        if dataframe:
            inner = TR_TAG.sub(lambda t: f"<tr{STYLE_ATTR.sub('', t.group(1))}>", inner)
    head, sep, body = inner.partition("<tbody")
    rows = [0]

    def head_row(t: re.Match[str]) -> str:
        if "class=" in t.group(1):
            return t.group(0)
        rows[0] += 1
        # (the first is the header; pandoc counts on from it)
        name = "header" if plain or rows[0] == 1 else "odd" if rows[0] % 2 else "even"
        return f'<tr class="{name}"{t.group(1)}>'

    head = TR_TAG.sub(head_row, head)
    count = [0]

    def row(t: re.Match[str]) -> str:
        if "class=" in t.group(1):
            return t.group(0)
        count[0] += 1
        return f'<tr class="{"odd" if count[0] % 2 else "even"}"{t.group(1)}>'

    body = TR_TAG.sub(row, body)
    if not plain:
        # (a header cell of the body too: a data frame's index)
        head, body = (re.sub(r"<th\b(?![^>]*data-quarto-table-cell-role)", '<th data-quarto-table-cell-role="th"', part) for part in (head, body))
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
    """What Quarto does to pandoc's HTML that a filter cannot: no style (pandoc's width)
    on a table (one of Bootstrap's ``table``); the
    footnotes in the appendix, under a heading; the grid around column layouts; the
    numbered code lines' labels."""
    slidy = "Slidy2/scripts/slidy.js" in html
    html = column_grid(TABLE_WIDTH.sub(r"\1", html))
    # (a slidy deck has its references where citeproc put them, Quarto's)
    html = html if slidy else appendix(html)
    # a deck's slide has its heading's classes and background, the heading not (pandoc's
    # reveal.js writer puts them on both)
    html = SLIDE_HEADING.sub(lambda m: m.group(1) + CLASS_ATTR.sub("", BACKGROUND_ATTR.sub("", m.group(2))) + ">", html)
    # a raw HTML table is a table to Quarto too (its html-table-processing), but in a
    # slidy deck, which Quarto writes as pandoc does
    html = RAW_TABLE.sub(functools.partial(_raw_table, plain=slidy), html if slidy else DATAFRAME_STYLE.sub("", html))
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
    if '<div class="reveal">' in html:
        # (a deck's lines are numbers, not links, and its blocks not numberLines: Quarto's)
        html = DECK_LINE.sub(r'<a aria-label="\1">', html)
        html = DECK_PRE.sub(lambda m: m.group(0).replace(" numberLines", "").replace("numberLines ", ""), html)
    # a URL from the site's root (raw HTML's, an include's) from the page's (Quarto's
    # offset), so the site works under a path too; the 404 page's offset is the root
    if (offset := OFFSET_META.search(html)) and offset.group(1) != "/":
        root = offset.group(1)
        html = ROOT_URL.sub(lambda m: f'{m.group(1)}{root}{m.group(2)}"', html)
    return html


DECK_LINE = re.compile(r'<a href="#cb\d+-\d+" aria-label="(\d+)">')
DECK_PRE = re.compile(r'<pre class="[^"]*\bnumberLines\b[^"]*"')
OFFSET_META = re.compile(r'<meta name="quarto:offset" content="([^"]*)"')
ROOT_URL = re.compile(r'(\s(?:href|src)=")/(?!/)([^"]*)"')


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


REFS_HEADING = re.compile(r'<section id="([^"]*)" class="unnumbered (level\d)">\s*<h\d class="[^"]*\bunnumbered\b[^"]*"[^>]*>.*?</h\d>\s*$', re.S)
CITATION_RE = re.compile(r'<section class="quarto-appendix-contents" id="quarto-citation">.*?</section>\n?', re.S)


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
        before = html[: m.start()]
        # the heading citeproc put the references under (a last section's, unnumbered) goes:
        # the appendix has its own; its section stays, empty
        if (h := REFS_HEADING.search(before)) is not None:
            before = before[: h.start()] + f'<section id="{h.group(1)}" class="{h.group(2)}">\n'
            at = len(before)
        html = before + html[end:]
    if (f := FOOTNOTES.search(html)) is not None:
        parts.append(
            '<section id="footnotes" class="footnotes footnotes-end-of-document" role="doc-endnotes">'
            '<h2 class="anchored quarto-appendix-heading">Footnotes</h2>\n\n' + f.group(1) + "</section>"
        )
        at = f.start() if at is None else min(at, f.start())
        html = html[: f.start()] + html[f.end() :]
    # the page's citation (citation_appendix), last
    if (c := CITATION_RE.search(html)) is not None:
        parts.append(c.group(0).rstrip("\n"))
        at = c.start() if at is None else min(at, c.start())
        html = html[: c.start()] + html[c.end() :]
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


def figure(elem: pf.Figure, number: int | None = None) -> list[pf.Block] | None:
    """A figure of one image (or a linked image) in Quarto's markup; one with a
    cross-reference's identifier (``fig-``) is Quarto's float, numbered ``number``."""
    if len(elem.content) != 1 or not isinstance(elem.content[0], pf.Plain) or len(elem.content[0].content) != 1:
        return None
    inner = elem.content[0].content[0]
    image = inner.content[0] if isinstance(inner, pf.Link) and len(inner.content) == 1 else inner
    if not isinstance(image, pf.Image):
        return None
    if elem.identifier.startswith("fig-"):
        return None if number is None else _figure_float(elem, image, number)
    align = image.attributes.pop("fig-align", "center")
    alt = image.attributes.pop("fig-alt", None)
    image.content = [pf.Str(alt)] if alt else []
    if not _embedded(image.url):
        image.classes.append("figure-img")
    caption = [i for b in elem.caption.content for i in (b.content if isinstance(b, (pf.Plain, pf.Para)) else [])]
    raw = functools.partial(pf.RawBlock, format="html")
    return [
        # (its identifier, not a cross-reference's fig-, classes and attributes on the
        # figure, as pandoc's)
        raw(f'<div class="quarto-figure quarto-figure-{html.escape(align)}">\n<figure{_attrs(elem.identifier, ["figure", *elem.classes], dict(elem.attributes))}>'),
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


def layout_panel(elem: pf.Div, headers: list[pf.Header], number: int | str | None = None) -> list[pf.Block] | None:
    """A div with ``layout-ncol`` as Quarto's layout panel: rows of cells, each a block
    of the div (a div's content); a cell starting with a heading is its section. Its
    headings are not in the table of contents. With a figure's identifier (``fig-``,
    numbered ``number``), Quarto's float: its last paragraph the caption."""
    ncol = elem.attributes.get("layout-ncol")
    if not ncol or not str(ncol).isdigit() or int(ncol) < 1:
        return None
    n = int(ncol)
    raw = functools.partial(pf.RawBlock, format="html")
    style = f"flex-basis: {100 / n:.1f}%;justify-content: flex-start;"
    attrs = {k: v for k, v in elem.attributes.items() if k != "layout-ncol"}
    cells = list(elem.content)
    caption: list[pf.Inline] | None = None
    if elem.identifier.startswith("fig-") and number is not None and len(cells) > 1 and isinstance(cells[-1], pf.Para):
        caption = list(cells.pop().content)
        caption_id = f"{elem.identifier}-caption-{FLOAT_CAPTION_UUID}"
        out = [
            raw(f"<div{_attrs(elem.identifier, ['quarto-layout-panel', *elem.classes], attrs)}>\n"
                f'<figure class="quarto-float quarto-float-fig figure">\n<div aria-describedby="{caption_id}">')
        ]
    else:
        out = [raw(f"<div{_attrs(elem.identifier, ['quarto-layout-panel', *elem.classes], {**attrs, 'data-layout-ncol': str(n)})}>")]
    # (a figure figure() made, its raw tags and their content, is one cell)
    grouped: list[list[pf.Block]] = []
    depth = 0
    for block in cells:
        opens = isinstance(block, pf.RawBlock) and block.text.startswith(("<div class=\"quarto-figure", "<div id=")) and "<figure" in block.text
        if depth:
            grouped[-1].append(block)
            if isinstance(block, pf.RawBlock) and block.text.endswith("</figure>\n</div>"):
                depth = 0
        elif opens:
            grouped.append([block])
            depth = 1
        else:
            grouped.append(list(block.content) if isinstance(block, pf.Div) else [block])
    for start in range(0, len(grouped), n):
        out.append(raw('<div class="quarto-layout-row">'))
        for content in grouped[start : start + n]:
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
    if caption is not None:
        out += [
            raw("</div>"),
            pf.Plain(
                pf.RawInline(f'<figcaption class="quarto-float-caption-bottom quarto-float-caption quarto-float-fig" id="{caption_id}">\n', format="html"),
                pf.Str(f"Figure\u00a0{number}:"), pf.Space(), *caption,
                pf.RawInline("\n</figcaption>", format="html"),
            ),
            raw("</figure>"),
        ]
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
                    out.append(pf.Span(pf.Math(f"{e.text} \\tag{{{n}}}", format="DisplayMath"), identifier=m.group(1)))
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
            words = str(numbers[key]) if elem.citations[0].mode == "SuppressAuthor" else f"{_xref_prefix(doc, 'eq')}&#160;{numbers[key]}"
            return pf.RawInline(f'<a href="#{key}" class="quarto-xref">{words}</a>', format="html")
        return None

    doc.walk(ref)


# Quarto's escaped engines (its engine-escape.lua): `{{python}} x` is shown as `{python} x`,
# a block's ```{{python}} as ```{python}; an escaped shortcode is left alone
_ENGINE_ESCAPE = r"\{(\{+[^<}]+\}+)\}"
_SHORTCODE = re.compile(r"\{\{+<[^>]+>\}+\}")


def engine_escape(doc: pf.Doc) -> None:
    """Quarto's engine-escape filter on the page's code."""

    def action(elem: pf.Element, doc: pf.Doc) -> None:
        if isinstance(elem, pf.Code) and "{{" in elem.text:
            if _SHORTCODE.match(elem.text):
                return
            text = re.sub("^" + _ENGINE_ESCAPE, r"\1", elem.text, count=1)
            elem.text = re.sub("^(`+)" + _ENGINE_ESCAPE, r"\1\2", text, count=1)
        elif isinstance(elem, pf.CodeBlock) and "{" in elem.text + "".join(elem.classes):
            classes = elem.classes
            if len(classes) == 1 or (len(classes) == 2 and classes[1] == "code-annotation-code"):
                if m := re.search(_ENGINE_ESCAPE, classes[0]):
                    elem.text = f"```{m.group(1)}\n{elem.text}\n```"
                    classes[0] = "markdown"
                    return

            def fence(m: re.Match) -> str:
                if not classes or not _highlights(classes[0]):
                    classes.insert(0, "markdown")
                return "```" + m.group(1)

            elem.text = re.sub("```" + _ENGINE_ESCAPE, fence, elem.text)
            if "{{" in elem.text:
                elem.text = "".join(
                    re.sub(r"([^`\n]+`+)" + _ENGINE_ESCAPE, r"\1\2", line) if "`" in line and "{{" in line else line
                    for line in elem.text.splitlines(keepends=True)
                )

    doc.walk(action)


# a page's own options of the html format that are its metadata in Quarto (format: html: toc:)
FORMAT_METADATA = ("toc", "toc-depth", "toc-title", "toc-expand")


def html_filter(doc: pf.Doc) -> pf.Doc:
    # the page's own header-includes (a filter's) before Quarto's search options, the
    # profile's after them
    own = int(str(doc.get_metadata("own-header-includes", "0")) or 0)
    includes = doc.metadata.content.get("header-includes")
    if own and isinstance(includes, pf.MetaList):
        doc.metadata["quarto-page-header-includes"] = pf.MetaList(*includes.content[:own])
        rest = includes.content[own:]
        if rest:
            doc.metadata["header-includes"] = pf.MetaList(*rest)
        else:
            del doc.metadata["header-includes"]
    format_includes(doc, "html")
    engine_escape(doc)
    numbered = doc.get_metadata("number-sections", False)
    if numbered and numbered not in ("false", "no"):
        number_sections(doc)
    # (of the page as written: its images before figures are made)
    og = _meta_text(doc, "open-graph") not in ("", "false")
    twitter = _meta_text(doc, "twitter-card") not in ("", "false")
    tags = social_meta(doc, og, twitter) if og or twitter else ""
    # a listing's feed, linked before them
    if feed := _meta_text(doc, "quarto-feed-link"):
        tags = feed + ("\n" + tags if tags else "")
    if tags:
        doc.metadata["quarto-open-graph"] = pf.MetaBlocks(pf.RawBlock(tags, format="html"))
    # Quarto's sidebar tools wrap below its title when there are more than two icons
    # (the dark-mode toggle's among them)
    tools = doc.metadata.content.get("sidebar-tools")
    if isinstance(tools, pf.MetaList) and len(tools.content) + 1 > 2:
        doc.metadata["sidebar-tools-wide"] = pf.MetaBool(True)
    fmt = doc.metadata.content.get("format")
    options = fmt.content.get("html") if isinstance(fmt, pf.MetaMap) else None
    if isinstance(options, pf.MetaMap):
        for key in FORMAT_METADATA:
            if key in options.content:
                doc.metadata[key] = options.content[key]
    headers: list[pf.Header] = []
    callouts = [0]
    tabsets = [0]
    equations(doc)
    xrefs = crossrefs(doc, "html")
    listings_meta = doc.metadata.content.get("quarto-listings")
    listings = dict(listings_meta.content) if isinstance(listings_meta, pf.MetaMap) else {}

    drafts = set(doc.get_metadata("quarto-drafts", []) or [])
    here = posixpath.dirname(str(doc.get_metadata("quarto-page-url", "") or ""))

    def action(elem: pf.Element, doc: pf.Doc):
        if drafts and isinstance(elem, pf.Link) and not re.match(r"^(?:[a-zA-Z][a-zA-Z0-9+.-]*:|/|#)", elem.url):
            # a link to a draft is its text alone (draft-mode unlinked, Quarto's)
            if posixpath.normpath(posixpath.join(here, elem.url.split("#")[0])) in drafts:
                return list(elem.content)
        if isinstance(elem, pf.Header):
            headers.append(elem)
        elif isinstance(elem, pf.Div):
            if elem.identifier in listings:
                return listing_div(elem.identifier, listings.pop(elem.identifier), elem)
            if "layout-ncol" in elem.attributes:
                return layout_panel(elem, headers, xrefs.get(elem.identifier, (None, None))[1])
            if elem.identifier.startswith("tbl-") and elem.identifier in xrefs and (made := _table_float(elem, xrefs[elem.identifier][1])) is not None:
                return made
            if "panel-tabset" in elem.classes:
                return tabset(elem, tabsets)
            if "column-margin" in elem.classes and not any(c.startswith("callout") for c in elem.classes):
                # a margin note, in Quarto's container
                rest = [c for c in elem.classes if c != "column-margin"]
                raw = functools.partial(pf.RawBlock, format="html")
                outer = _attrs(elem.identifier, ["no-row-height", "column-margin", "column-container", *rest], dict(elem.attributes))
                return [raw(f'<div{outer}><div class="">'), *elem.content, raw("</div></div>")]
            return callout(elem, callouts, headers)
        elif isinstance(elem, pf.Image) and _embedded(elem.url):
            pass
        elif isinstance(elem, pf.Image):
            # (an image of a given height is that size: Quarto's has no img-fluid)
            if "img-fluid" not in elem.classes and "height" not in elem.attributes:
                elem.classes.insert(0, "img-fluid")
            # outside a figure (whose own alt figure() sets)
            if not isinstance(elem.parent, pf.Plain | pf.Link) and (alt := elem.attributes.pop("fig-alt", None)) is not None:
                elem.content = [pf.Str(alt)]
        elif isinstance(elem, pf.Figure):
            if (made := figure(elem, xrefs.get(elem.identifier, (None, None))[1])) is not None:
                return made
            # any other figure is Bootstrap's too (Quarto's)
            if "figure" not in elem.classes:
                elem.classes.insert(0, "figure")
            return None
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
            # (the page's own links keep their ./, as Quarto's: /./index.html, and /. for
            # the root's)
            if isinstance(elem, (pf.Link, pf.Image)) and elem.url.startswith("./"):
                elem.url = "/" + (elem.url if elem.url != "./" else ".")
            # and a link to a page of the site's written as its output's path
            elif isinstance(elem, (pf.Link, pf.Image)) and elem.url and not re.match(r"^(?:[a-zA-Z][a-zA-Z0-9+.-]*:|/|#)", elem.url):
                elem.url = "/" + elem.url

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
    items = authors.content if isinstance(authors, pf.MetaList) else [authors] if authors is not None else []
    institute = doc.metadata.content.get("institute")
    if items and (institute is not None or any(isinstance(a, pf.MetaMap) for a in items)):
        # authors with affiliations: Quarto's grid of them above the title's metadata, and
        # their names in the head
        by = []
        for a in items:
            name = a.content.get("name") if isinstance(a, pf.MetaMap) else a
            aff = (a.content.get("affiliation") or a.content.get("affiliations")) if isinstance(a, pf.MetaMap) else institute
            affs = aff.content if isinstance(aff, pf.MetaList) else [aff] if aff is not None else []
            entry = pf.MetaMap(name=name if name is not None else pf.MetaString(""), affiliations=pf.MetaList(*affs))
            if isinstance(a, pf.MetaMap) and "url" in a.content:
                entry["url"] = pf.MetaString(_page_text(a.content["url"]))
            by.append(entry)
        doc.metadata["quarto-by-affiliation"] = pf.MetaList(*by)
        doc.metadata["author-meta"] = pf.MetaList(*(pf.MetaString(_page_text(b.content["name"])) for b in by))
        del doc.metadata["author"]
        authors = None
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
    if doc.get_metadata("shifted-title", False):
        # a title from the first heading (shift-heading-level-by): to Quarto the page has
        # none but in its title block; the home page is called as the site
        if home:
            doc.metadata["quarto-pagetitle"] = pf.MetaString(str(site or ""))
        doc.metadata["quarto-untitled"] = pf.MetaBool(True)
        doc.metadata["quarto-title-suffix"] = pf.MetaBool(bool(site) and not home)
    elif home and title and not doc.get_metadata("source-title", False):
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
    body_classes = _raw_text(doc.metadata.content.get("body-class")).split()
    # the page's own body-classes, before the colour scheme's
    if own := str(doc.get_metadata("body-classes", "") or "").split():
        at = body_classes.index("quarto-light") if "quarto-light" in body_classes else len(body_classes)
        body_classes[at:at] = own
    if body_classes:
        doc.metadata["body-class"] = pf.MetaString(" ".join(body_classes))
    # a page with a sidebar: its classes on the body (sidebar-class: a site of several
    # sidebars, where pages without one have none)
    sidebar_meta = doc.metadata.content.get("sidebar")
    if (classes := _raw_text(doc.metadata.content.get("sidebar-class"))) and isinstance(sidebar_meta, pf.MetaList) and sidebar_meta.content:
        doc.metadata["quarto-sidebar-class"] = pf.MetaString(classes)
    # the title block, for any of what it shows
    doc.metadata["quarto-title-block"] = pf.MetaBool(any(k in doc.metadata.content for k in ("title", "subtitle", "author", "quarto-by-affiliation", "date", "categories")))
    crumbs = doc.metadata.content.get("breadcrumbs")
    sidebar = doc.metadata.content.get("sidebar")
    if isinstance(sidebar, pf.MetaList) and sidebar.content and not (isinstance(crumbs, pf.MetaList) and crumbs.content) and title:
        # a page the sidebar does not list is its own breadcrumb
        crumbs = pf.MetaList(pf.MetaMap(text=doc.metadata["title"], href=pf.MetaString("")))
        doc.metadata["breadcrumbs"] = crumbs
    doc.metadata["title-breadcrumbs"] = pf.MetaBool(isinstance(crumbs, pf.MetaList) and len(crumbs.content) > 1)
    if isinstance(crumbs, pf.MetaList) and doc.get_metadata("navigation-markdown", True):
        # a page's name in the breadcrumbs is Markdown (the sidebar shows it as it is)
        for crumb in crumbs.content:
            text = crumb.content.get("text") if isinstance(crumb, pf.MetaMap) else None
            if isinstance(text, pf.MetaString) and _MARKDOWN.search(text.text):
                crumb.content["text"] = pf.MetaInlines(pf.RawInline(_inline_markdown(text.text), format="html"))
    headers[:] = [h for h in headers if _top_level(h)]
    toc = doc.get_metadata("toc", True)
    # a listing's categories are in the margin too
    margin = "quarto-listing-margin" in doc.metadata.content
    if toc and toc not in ("false", "no"):
        depth = int(doc.get_metadata("toc-depth", 3))
        title = str(doc.get_metadata("toc-title", "On this page"))
        after = _repo_actions(doc) + _alternate_formats(doc) + _other_links(doc)
        # (without a table of contents, the margin has the page's other links alone)
        if markup := _toc(headers, depth, title, doc.get_metadata("toc-expand", None), after) or _other_links(doc):
            doc.metadata["quarto-toc"] = pf.MetaBlocks(pf.RawBlock(markup, format="html"))
            margin = True
        elif not margin:
            # a table of contents without headings: Quarto's empty margin
            doc.metadata["quarto-margin-empty"] = pf.MetaBool(True)
    elif layout == "article":
        doc.metadata["quarto-fullcontent"] = pf.MetaBool(True)
    doc.metadata["quarto-margin"] = pf.MetaBool(margin)
    # Quarto's about page (about: template, image, links): no margin, the page's entity
    # beside its contents
    about = _front(doc).get("about")
    if isinstance(about, dict):
        doc.metadata["quarto-about"] = pf.MetaString(str(about.get("template", "jolla")))
        if image := about.get("image"):
            shape = str(about.get("image-shape", "round"))
            width = f' style="width: {html.escape(str(about["image-width"]))};"' if about.get("image-width") else ""
            doc.metadata["quarto-about-image"] = pf.MetaBlocks(pf.RawBlock(f'<img src="{html.escape(str(image))}" class="about-image {html.escape(shape)}"{width} />', format="html"))
        links = [
            f'<a href="{html.escape(str(link.get("href", "")))}" class="about-link" rel="" target="">\n<i class="bi bi-{html.escape(str(link.get("icon", "")))}"></i>\n '
            f'<span class="about-link-text">{html.escape(str(link.get("text", "")), quote=False)}</span>\n</a>'
            for link in about.get("links") or [] if isinstance(link, dict)
        ]
        if links:
            doc.metadata["quarto-about-links"] = pf.MetaBlocks(pf.RawBlock('<div class="about-links">\n' + "\n".join(links) + "\n</div>", format="html"))
        doc.metadata["quarto-fullcontent"] = pf.MetaBool(True)
        doc.metadata["quarto-margin"] = pf.MetaBool(False)
        for key in ("quarto-margin-empty", "quarto-toc"):
            if key in doc.metadata.content:
                del doc.metadata[key]
    # the repo actions in the footer too: only on a small screen if in the TOC
    if announcement := _meta_text(doc, "announcement"):
        import hashlib

        icon = _meta_text(doc, "announcement-icon")
        position = _meta_text(doc, "announcement-position") or "above-navbar"
        markup = (
            f'<div id="quarto-announcement" data-announcement-id="{hashlib.md5(announcement.encode("utf-8")).hexdigest()}" '  # nosec
            f'class="alert alert-{html.escape(_meta_text(doc, "announcement-type") or "primary")} hidden">'
            + (f'<i class="bi bi-{html.escape(icon)} quarto-announcement-icon"></i>' if icon else "")
            + f'<div class="quarto-announcement-content">\n{_block_markdown(announcement)}\n</div>'
            + ('<i class="bi bi-x-lg quarto-announcement-action"></i>' if _meta_text(doc, "announcement-dismissable") != "false" else "")
            + "</div>"
        )
        key = "quarto-announcement-below" if position == "below-navbar" else "quarto-announcement-above"
        doc.metadata[key] = pf.MetaBlocks(pf.RawBlock(markup, format="html"))
    # a draft (built, linked nowhere: [site] draft-mode = "unlinked") says so, as Quarto's
    if doc.get_metadata("draft", False) in (True, "true"):
        doc.metadata["quarto-draft"] = pf.MetaBool(True)
        status = pf.MetaBlocks(pf.RawBlock('<meta name="quarto:status" content="draft" />', format="html"))
        current = doc.metadata.content.get("header-includes")
        if isinstance(current, pf.MetaList):
            current.content.append(status)
        elif current is not None:
            doc.metadata["header-includes"] = pf.MetaList(current, status)
        else:
            doc.metadata["header-includes"] = pf.MetaList(status)
    # Quarto's citation of the page (its citation:), in the appendix (postprocess)
    if (cite := citation_appendix(doc)) is not None:
        doc.content.append(pf.RawBlock(cite, format="html"))
    # Quarto's comments: giscus, unless the page says comments: false
    if (markup := giscus(doc)) is not None:
        doc.metadata["quarto-giscus"] = pf.MetaBlocks(pf.RawBlock(markup, format="html"))
    # Quarto's header: of a page with a navbar, a sidebar or an announcement
    sidebar_entries = doc.metadata.content.get("sidebar")
    if (
        doc.get_metadata("navbar", False)
        or (isinstance(sidebar_entries, pf.MetaList) and sidebar_entries.content)
        or "quarto-announcement-above" in doc.metadata.content
        or "quarto-announcement-below" in doc.metadata.content
    ):
        doc.metadata["quarto-header"] = pf.MetaBool(True)
    if not doc.get_metadata("quarto-raw-tables", False):
        # (no raw table in the source: Quarto reads none, a filter's included)
        def keep(elem: pf.Element, doc: pf.Doc) -> None:
            if isinstance(elem, pf.RawBlock) and elem.format == "html" and "<table" in elem.text.lower():
                elem.text = re.sub(r"<table\b", "<table" + RAW_TABLE_KEEP, elem.text, flags=re.I)

        doc.walk(keep)
    else:
        # a raw table in a notebook's cell is small and striped (Quarto's tables of a
        # computation: in a .cell that is not .plain)
        def in_cell(elem: pf.Element, doc: pf.Doc) -> None:
            if isinstance(elem, pf.RawBlock) and elem.format == "html" and "<table" in elem.text.lower():
                parent = elem.parent
                while parent is not None and not (isinstance(parent, pf.Div) and "cell" in parent.classes and "plain" not in parent.classes):
                    parent = parent.parent
                if parent is not None:
                    elem.text = re.sub(r"<table\b", "<table" + RAW_TABLE_CELL, elem.text, flags=re.I)

        doc.walk(in_cell)
    if actions := _repo_actions(doc, footer=True):
        doc.metadata["quarto-repo-footer"] = pf.MetaBlocks(pf.RawBlock(actions, format="html"))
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
    """The page's own options of format ``name`` (its front matter's ``format: NAME:``),
    as written (Quarto reads them so: a text include is not Markdown)."""
    front = doc.metadata.content.get("source-front-matter")
    if isinstance(front, pf.MetaString):
        import yaml

        try:
            data = yaml.safe_load(front.text)
        except yaml.YAMLError:
            data = None
        formats = data.get("format") if isinstance(data, dict) else None
        if isinstance(formats, dict) and isinstance(formats.get(name), dict):
            return formats[name]
    formats = doc.get_metadata("format", {})
    options = formats.get(name) if isinstance(formats, dict) else None
    return options if isinstance(options, dict) else {}


# Quarto's colours of a PDF's links (its defaults over pandoc's)
PDF_LINK_COLOURS = {"linkcolor": "blue", "filecolor": "Maroon", "citecolor": "Blue", "urlcolor": "Blue"}
PDF_HEADER_INCLUDES = Path(__file__).parent / "latex" / "quarto-header-includes.tex"


def pdf_filter(doc: pf.Doc) -> pf.Doc:
    """A PDF as Quarto typesets it: its defaults (KOMA-Script's scrartcl, letter paper,
    its link colours, a table of contents two levels deep), the page's ``format: pdf:``
    options (pdf-engine, documentclass, top-level-division, toc, …), number-sections, and
    the LaTeX Quarto adds after the page's header-includes."""
    options = _format_options(doc, "pdf")
    meta = doc.metadata

    def set_default(key: str, value: pf.MetaValue) -> None:
        if key not in meta.content:
            meta[key] = value

    # the site's language, as Quarto's (babel's, in the class's options)
    if "lang" not in meta.content and (lang := doc.get_metadata("page-lang", "")):
        meta["lang"] = pf.MetaString(str(lang))
    documentclass = str(options.get("documentclass") or doc.get_metadata("documentclass", "scrartcl"))
    meta["documentclass"] = pf.MetaString(documentclass)
    koma = documentclass.startswith("scr")
    if "classoption" in options:
        value = options["classoption"]
        meta["classoption"] = pf.MetaList(*(pf.MetaString(str(v)) for v in (value if isinstance(value, list) else [value])))
    elif koma:
        set_default("classoption", pf.MetaList(pf.MetaString("DIV=11"), pf.MetaString("numbers=noendperiod")))
    set_default("papersize", pf.MetaString(str(options.get("papersize", "letter"))))
    set_default("colorlinks", pf.MetaBool(True))
    for key, value in PDF_LINK_COLOURS.items():
        set_default(key, pf.MetaString(value))
    for key in ("toc", "toc-depth", "toc-title"):
        if key in options:
            value = options[key]
            meta[key] = pf.MetaBool(value) if isinstance(value, bool) else pf.MetaString(str(value))
    set_default("toc-depth", pf.MetaString("2"))
    set_default("toc-title", pf.MetaString("Table of contents"))
    extra = []
    if engine := options.get("pdf-engine"):
        # a page chooses among the engines by name: a path would be a program of its own
        try:
            extra.append(f"--pdf-engine={trust.engine_name(engine)}")
        except trust.Refused as e:
            logger.warning("%s: format: pdf: pdf-engine: %s: the profile's engine is used", _meta_text(doc, "quarto-source") or "a page", e)
    if (division := options.get("top-level-division")) in ("default", "section", "chapter", "part"):
        extra.append(f"--top-level-division={division}")
    numbered = options.get("number-sections", doc.get_metadata("number-sections", False))
    if numbered and numbered not in ("false", "no"):
        extra.append("--number-sections")
    if extra:
        meta["output-options"] = pf.MetaList(*(pf.MetaString(e) for e in extra))
    text = PDF_HEADER_INCLUDES.read_text(encoding="utf-8").rstrip("\n")
    if not koma:
        text = text.replace("\\KOMAoption{captions}{tableheading}\n", "")
    block = pf.MetaBlocks(pf.RawBlock(text, format="latex"))
    current = meta.content.get("header-includes")
    if isinstance(current, pf.MetaList):
        current.content.append(block)
    elif current is not None:
        meta["header-includes"] = pf.MetaList(current, block)
    else:
        meta["header-includes"] = pf.MetaList(block)
    return doc


def format_includes(doc: pf.Doc, name: str, raw: str = "html") -> None:
    """A format's ``include-in-header``, ``include-before-body`` and
    ``include-after-body`` (``text:`` entries) from the page's front matter (``format:
    NAME:``), after the profile's, raw ``raw`` (the output's)."""
    options = _format_options(doc, name)
    # (an HTML page's after-body text is after its footer, as Quarto writes it)
    after = "quarto-after-footer" if name == "html" else "include-after"
    for key, var in (("include-in-header", "header-includes"), ("include-before-body", "include-before"), ("include-after-body", after)):
        entries = options.get(key)
        entries = entries if isinstance(entries, list) else [entries] if entries else []
        texts = [e["text"] for e in entries if isinstance(e, dict) and isinstance(e.get("text"), str)]
        if not texts:
            continue
        blocks = [pf.MetaBlocks(pf.RawBlock(t.rstrip("\n"), format=raw)) for t in texts]
        current = doc.metadata.content.get(var)
        if isinstance(current, pf.MetaList):
            current.content.extend(blocks)
        elif current is not None:
            doc.metadata[var] = pf.MetaList(current, *blocks)
        else:
            doc.metadata[var] = pf.MetaList(*blocks)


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
    if "min-scale" in options or "max-scale" in options:
        # reveal.js's bounds of the scale (both, or reveal.js's default for the other), as
        # JavaScript writes a number (Quarto's: 2, not 2.0)
        for key, default in (("min-scale", 0.2), ("max-scale", 2.0)):
            value = float(options.get(key, default))
            doc.metadata[f"revealjs-{key}"] = pf.MetaString(str(int(value)) if value.is_integer() else repr(value))
    if "css" in options:
        # the page's own stylesheets, after the profile's, as the page names them (from
        # its folder: the site copies the file, by its [resources])
        own = options["css"] if isinstance(options["css"], list) else [options["css"]]
        current = doc.metadata.content.get("css")
        before = list(current.content) if isinstance(current, pf.MetaList) else [current] if current is not None else []
        doc.metadata["css"] = pf.MetaList(*before, *(pf.MetaString(str(c)) for c in own))
    _format_document(doc, "revealjs")
    format_includes(doc, "revealjs")
    if "date" in doc.metadata.content:
        date = str(doc.get_metadata("date"))
        if (shown := format_date(date, str(doc.get_metadata("date-format", "long")))) is not None:
            doc.metadata["date"] = pf.MetaString(shown)
    level = int(options.get("slide-level", 2))
    og = _meta_text(doc, "open-graph") not in ("", "false")
    twitter = _meta_text(doc, "twitter-card") not in ("", "false")
    # (a deck has no preview image of its slides', Quarto's)
    if (og or twitter) and (tags := social_meta(doc, og, twitter, preview=False, raw=True)):
        doc.metadata["quarto-open-graph"] = pf.MetaBlocks(pf.RawBlock(tags, format="html"))
    suppress = options.get("suppress-bibliography") in (True, "true")
    # code in Quarto's highlighting style (its arrow-light); slides at the page's level,
    # Quarto's 2 by default (pandoc would guess it)
    doc.metadata["output-options"] = pf.MetaList(pf.MetaString(f"--highlight-style={ARROW_LIGHT}"), pf.MetaString(f"--slide-level={level}"))

    def action(elem: pf.Element, doc: pf.Doc):
        # a deck's citations are not linked (Quarto's), and its bibliography is not there
        # with suppress-bibliography
        if isinstance(elem, pf.Link) and elem.url.startswith("#ref-"):
            return list(elem.content)
        if suppress and isinstance(elem, pf.Div) and elem.identifier == "refs":
            return []
        if isinstance(elem, pf.Figure) and (made := _deck_figure(elem)) is not None:
            return made
        if isinstance(elem, pf.CodeBlock) and elem.classes and doc.get_metadata("code-line-numbers", True) not in (False, "false"):
            # Quarto's deck numbers its code lines, with a copy button
            elem.classes += [c for c in ("numberLines", "number-lines", "code-with-copy") if c not in elem.classes]
            return [pf.RawBlock('<div class="code-copy-outer-scaffold">', format="html"), elem, pf.RawBlock(COPY_BUTTON, format="html")]
        in_figure = isinstance(elem, pf.Image) and isinstance(elem.parent, pf.Plain) and isinstance(elem.parent.parent, pf.Figure)
        if isinstance(elem, pf.Image) and not in_figure and (alt := elem.attributes.pop("fig-alt", None)) is not None:
            # an image's fig-alt is its alt (a figure's, _deck_figure)
            elem.content = [pf.Str(alt)]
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


# Quarto's default highlighting style (arrow-light, its pandoc/highlight-styles)
ARROW_LIGHT = Path(__file__).parent / "arrow-light.theme"


# a format's own document metadata (format: NAME: author: …), over the page's
FORMAT_DOCUMENT_KEYS = ("title", "subtitle", "author", "date", "institute", "description")


def _format_document(doc: pf.Doc, name: str) -> None:
    """The page's ``format: NAME:`` values of its document's metadata (author, subtitle,
    …: Quarto's merge of a format's metadata over the page's), as Markdown."""
    formats = doc.metadata.content.get("format")
    own = formats.content.get(name) if isinstance(formats, pf.MetaMap) else None
    if not isinstance(own, pf.MetaMap):
        return
    for key in FORMAT_DOCUMENT_KEYS:
        if key in own.content:
            value = own.content[key]
            # (a line block, its lines with breaks between them: Quarto's)
            if isinstance(value, pf.MetaBlocks) and len(value.content) == 1 and isinstance(value.content[0], pf.LineBlock):
                lines = [list(line.content) for line in value.content[0].content]
                inlines: list[pf.Inline] = []
                for n, line in enumerate(lines):
                    inlines += ([pf.LineBreak()] if n else []) + line
                value = pf.MetaInlines(*inlines)
            doc.metadata[key] = value


def slidy_filter(doc: pf.Doc) -> pf.Doc:
    """A slidy deck as Quarto writes it (the slidy profile): pandoc's, with the page's
    own includes (``format: slidy:``), its date as ``date-format``, and Quarto's
    open-graph and twitter-card tags."""
    _format_document(doc, "slidy")
    format_includes(doc, "slidy")
    if "date" in doc.metadata.content:
        date = str(doc.get_metadata("date"))
        if (shown := format_date(date, str(doc.get_metadata("date-format", "long")))) is not None:
            doc.metadata["date"] = pf.MetaString(shown)
    og = _meta_text(doc, "open-graph") not in ("", "false")
    twitter = _meta_text(doc, "twitter-card") not in ("", "false")
    doc.metadata["output-options"] = pf.MetaList(pf.MetaString(f"--highlight-style={ARROW_LIGHT}"))
    # (a deck's description is its own only: Quarto reads no paragraph, nor an image, of a
    # slidy deck)
    if (og or twitter) and (tags := social_meta(doc, og, twitter, fallback=False, preview=False, cut=True, raw=True)):
        doc.metadata["quarto-open-graph"] = pf.MetaBlocks(pf.RawBlock(tags, format="html"))

    def action(elem: pf.Element, doc: pf.Doc):
        if isinstance(elem, pf.Figure):
            return _deck_figure(elem)
        if isinstance(elem, pf.Table):
            # (a table with links has no column widths, Quarto's)
            links = []
            elem.walk(lambda e, d: links.append(e) if isinstance(e, pf.Link) and not isinstance(e.parent, pf.Cite) else None)
            if links:
                elem.colspec = [(align, "ColWidthDefault") for align, _ in elem.colspec]
            return None
        # a deck's citations are not linked (Quarto's)
        if isinstance(elem, pf.Link) and elem.url.startswith("#ref-"):
            return list(elem.content)
        return None

    doc.walk(action)
    # the heading citeproc put the references under is not unnumbered in Quarto's deck
    blocks = list(doc.content)
    for before, block in zip(blocks, blocks[1:]):
        if isinstance(block, pf.Div) and block.identifier == "refs" and isinstance(before, pf.Header) and "unnumbered" in before.classes:
            before.classes = [c for c in before.classes if c != "unnumbered"]
    return doc


# Quarto's callouts in Typst (its modules/callouts.lua): background, icon colour, icon
TYPST_CALLOUTS = {
    "note": ("dae6fb", "0758E5", "fa-info"),
    "warning": ("fcefdc", "EB9113", "fa-exclamation-triangle"),
    "important": ("f7dddc", "CC1914", "fa-exclamation"),
    "caution": ("ffe5d0", "FC5300", "fa-fire"),
    "tip": ("ccf1e3", "00A047", "fa-lightbulb"),
}
# the Typst packages Quarto's template and callouts import (Quarto's, typst/packages)
TYPST_PACKAGES = Path(__file__).parent / "typst" / "packages"
# a page's typst options the theme reads itself (Quarto's format: typst:)
TYPST_OPTIONS = ("toc", "toc-depth", "toc-title", "papersize", "fontsize", "margin", "mainfont", "mathfont", "codefont",
                 "linkcolor", "section-numbering", "page-numbering", "columns")


def _typst_callout(elem: pf.Div) -> list[pf.Block] | None:
    kind = next((c[len("callout-"):] for c in elem.classes if c.startswith("callout-")), None)
    if kind is None:
        return None
    background, color, icon = TYPST_CALLOUTS.get(kind, ("e6e6e6", "909090", "fa-info"))
    title: list[pf.Inline] = []
    body = list(elem.content)
    if "title" in elem.attributes:
        title = list(pf.convert_text(elem.attributes["title"], input_format="markdown", extra_args=["--sandbox"])[0].content) if elem.attributes["title"] else []
    elif body and isinstance(body[0], pf.Header):
        title = list(body.pop(0).content)
    if not title:
        title = [pf.Str(kind.capitalize())]
    show_icon = elem.attributes.get("icon", "true") != "false"
    raw = functools.partial(pf.RawBlock, format="typst")
    return [
        raw("#block[\n#callout(\nbody: \n["),
        *body,
        raw("]\n, \ntitle: \n["),
        pf.Plain(*title),
        raw(
            f']\n, \nbackground_color: \nrgb("#{background}")\n, \nicon_color: \nrgb("#{color}")\n, \nicon: \n'
            f'{icon + "()" if show_icon else "none"}\n, \nbody_background_color: \nwhite\n)\n]'
        ),
    ]


def _meta_value(value) -> pf.MetaValue:
    """A front-matter value as metadata a template reads: a map's keys and a list's items
    as its own (``margin: {left: 1in}``, whose ``$for(margin/pairs)$`` the Typst template
    reads), a boolean as one, anything else as its text."""
    if isinstance(value, bool):
        return pf.MetaBool(value)
    if isinstance(value, dict):
        return pf.MetaMap(*((str(k), _meta_value(v)) for k, v in value.items()))
    if isinstance(value, list):
        return pf.MetaList(*(_meta_value(v) for v in value))
    return pf.MetaString(str(value))


def typst_filter(doc: pf.Doc) -> pf.Doc:
    """A PDF as Quarto typesets it by Typst (the typst profile): the page's ``format:
    typst:`` options, its date as ``date-format``, its authors (and ``institute``) as
    Quarto's ``by-author``, Quarto's defaults (a table of contents three levels deep,
    numbered pages), callouts as its ``#callout``, and Typst's options: Quarto's packages,
    the page's PDF standard."""
    options = _format_options(doc, "typst")
    meta = doc.metadata
    for key in TYPST_OPTIONS:
        if key in options:
            meta[key] = _meta_value(options[key])
    format_includes(doc, "typst", "typst")
    if "date" in meta.content:
        date = str(doc.get_metadata("date"))
        if (shown := format_date(date, str(doc.get_metadata("date-format", "long")))) is not None:
            meta["date"] = pf.MetaString(shown)
    authors = meta.content.get("author")
    items = authors.content if isinstance(authors, pf.MetaList) else [authors] if authors is not None else []
    institute = meta.content.get("institute")
    by_author = []
    for author in items:
        if isinstance(author, pf.MetaMap):
            name = author.content.get("name")
            affiliation = author.content.get("affiliation") or author.content.get("affiliations")
        else:
            name, affiliation = author, institute
        affiliations = affiliation.content if isinstance(affiliation, pf.MetaList) else [affiliation] if affiliation is not None else []
        by_author.append(
            pf.MetaMap(
                name=pf.MetaMap(literal=name if name is not None else pf.MetaString("")),
                affiliations=pf.MetaList(*(a if isinstance(a, pf.MetaMap) else pf.MetaMap(name=a) for a in affiliations)),
            )
        )
    if by_author:
        meta["by-author"] = pf.MetaList(*by_author)
    meta["labels"] = pf.MetaMap(abstract=pf.MetaString("Abstract"))
    if "toc-title" not in meta.content:
        meta["toc-title"] = pf.MetaString("Table of contents")
    if "toc-depth" not in meta.content:
        meta["toc-depth"] = pf.MetaString("3")
    if "page-numbering" not in meta.content:
        meta["page-numbering"] = pf.MetaString("1")
    callouts = [False]

    def action(elem: pf.Element, doc: pf.Doc):
        if isinstance(elem, pf.Div) and (made := _typst_callout(elem)) is not None:
            callouts[0] = True
            return made
        return None

    doc.walk(action)
    labelled = typst_floats(doc)
    crossrefs(doc, "typst", typst_equations(doc), labelled)
    # (the walks give the document new metadata)
    meta = doc.metadata
    if callouts[0]:
        block = pf.MetaBlocks(pf.RawBlock('#import "@preview/fontawesome:0.5.0": *', format="typst"))
        current = meta.content.get("header-includes")
        if isinstance(current, pf.MetaList):
            current.content.append(block)
        elif current is not None:
            meta["header-includes"] = pf.MetaList(current, block)
        else:
            meta["header-includes"] = pf.MetaList(block)
    # code in Quarto's highlighting style (its arrow-light), as its PDFs have it
    extra = [f"--pdf-engine-opt=--package-path={TYPST_PACKAGES}", f"--highlight-style={ARROW_LIGHT}"]
    if re.fullmatch(r"[A-Za-z0-9.-]+", standard := str(doc.get_metadata("pdf-standard", "") or "")):
        extra.append(f"--pdf-engine-opt=--pdf-standard={standard}")
    meta["output-options"] = pf.MetaList(*(pf.MetaString(e) for e in extra))
    return doc


def typst_floats(doc: pf.Doc) -> set[str]:
    """Quarto's floats written as a div, for Typst: a table in a div ``#tbl-x`` is the
    table labelled ``tbl-x`` (its caption the table's, else the div's last paragraph); a
    div ``#fig-x`` of several figures and a last paragraph is one figure with that
    caption, its figures in a grid (``layout-ncol``, ``layout-nrow``; else one column)
    captioned (a), (b), … (Quarto's ``quarto_super``, in the template); an image's
    ``fig-alt`` is its alternative text. The identifiers of the figures made: Typst
    numbers them, and a reference to one is Typst's."""
    made: set[str] = set()
    raw = functools.partial(pf.RawBlock, format="typst")

    def action(elem: pf.Element, doc: pf.Doc):
        if isinstance(elem, pf.Image) and "fig-alt" in elem.attributes:
            # (pandoc's alt is the image's text: the caption, unless the page gives one)
            elem.content = [pf.Str(elem.attributes.pop("fig-alt"))]
        if not isinstance(elem, pf.Div):
            return None
        kind = elem.identifier.split("-", 1)[0] if "-" in elem.identifier else ""
        blocks = list(elem.content)
        if kind == "tbl":
            tables = [b for b in blocks if isinstance(b, pf.Table)]
            if len(tables) != 1:
                return None
            table = tables[0]
            if not pf.stringify(table.caption) and isinstance(blocks[-1], pf.Para):
                table.caption = pf.Caption(pf.Plain(*blocks.pop().content))
                elem.content = blocks
            table.identifier, elem.identifier = elem.identifier, ""
            return None
        figures = [b for b in blocks if isinstance(b, pf.Figure)]
        if kind != "fig" or len(figures) < 2 or len(blocks) != len(figures) + 1 or not isinstance(blocks[-1], pf.Para):
            return None
        ncol, nrow = elem.attributes.get("layout-ncol", ""), elem.attributes.get("layout-nrow", "")
        columns = int(ncol) if ncol.isdigit() and int(ncol) else -(-len(figures) // int(nrow)) if nrow.isdigit() and int(nrow) else 1
        made.add(elem.identifier)
        out = [
            raw("#quarto_super(\nkind: image,\ncaption: ["),
            pf.Plain(*blocks[-1].content),
            raw(f'],\nlabel: <{elem.identifier}>,\nposition: bottom,\nsupplement: auto,\nsubcapnumbering: "(a)",\n[\n#grid(columns: {columns}, gutter: 2em,'),
        ]
        for figure in figures:
            out += [raw("["), figure, raw("],")]
        return [*out, raw(")\n]\n)")]

    doc.walk(action)
    return made


# Quarto's floats' captions: their identifier, then this (its figcaption_uuid, a constant)
FLOAT_CAPTION_UUID = "0ceaefa1-69ba-4598-a22c-09a6ac19f8ca"
# the words of a cross-reference, and of a float's caption (Quarto's defaults)
XREF_PREFIXES = {"fig": "Figure", "tbl": "Table", "sec": "Section", "eq": "Equation"}


def _xref_prefix(doc: pf.Doc, kind: str) -> str:
    """A reference's word: the page's ``crossref: KIND-prefix``, else Quarto's."""
    crossref = doc.get_metadata("crossref", {}) or {}
    value = crossref.get(f"{kind}-prefix") if isinstance(crossref, dict) else None
    return str(value) if value else XREF_PREFIXES[kind]


def crossrefs(
    doc: pf.Doc, fmt: str, equations: dict[str, int] | None = None, labelled: set[str] | None = None
) -> dict[str, tuple[str, int | str]]:
    """Quarto's cross-references to figures (``fig-``), tables (``tbl-``) and sections
    (``sec-``, by their numbers): each numbered in the page's order, and a citation of one
    (``@fig-x``; citeproc leaves it alone) a link in the output's format ``fmt`` (html,
    typst) with its word (``crossref: fig-prefix``) and number. The numbers, by
    identifier, for the floats' captions. In Typst the number is Typst's own (``#ref``),
    the one its caption or heading shows, where Typst numbers the target: an equation, a
    figure, a table, a figure of ``labelled`` (typst_floats), a heading when the page
    numbers its sections; else the link has this count, or a section's title."""
    numbers: dict[str, tuple[str, int | str]] = {key: ("eq", n) for key, n in (equations or {}).items()}
    counts = {"fig": 0, "tbl": 0}
    native = set(numbers) | set(labelled or ())
    sections = bool(doc.get_metadata("section-numbering", ""))

    def number(elem: pf.Element, doc: pf.Doc) -> None:
        ident = getattr(elem, "identifier", "")
        kind = ident.split("-", 1)[0] if "-" in ident else ""
        if kind in counts and isinstance(elem, (pf.Figure, pf.Table, pf.Div)) and ident not in numbers:
            counts[kind] += 1
            numbers[ident] = (kind, counts[kind])
            if not isinstance(elem, pf.Div):
                native.add(ident)
        elif kind == "sec" and isinstance(elem, pf.Header):
            numbers[ident] = ("sec", str(elem.attributes.get("data-number", "")) or pf.stringify(elem))
            if sections and "unnumbered" not in elem.classes:
                native.add(ident)

    doc.walk(number)
    for ident in labelled or ():
        numbers.setdefault(ident, ("fig", 0))
    if not numbers:
        return numbers

    def ref(elem: pf.Element, doc: pf.Doc):
        if not (isinstance(elem, pf.Cite) and len(elem.citations) == 1 and elem.citations[0].id in numbers):
            return None
        key = elem.citations[0].id
        kind, n = numbers[key]
        bare = elem.citations[0].mode == "SuppressAuthor"
        if fmt == "typst" and key in native:
            return pf.RawInline(f"#ref(<{key}>, supplement: [{'' if bare else _xref_prefix(doc, kind)}])", format="typst")
        words = str(n) if bare else f"{_xref_prefix(doc, kind)}\u00a0{n}"
        if fmt == "typst":
            return pf.RawInline(f"#link(<{key}>)[{words}]", format="typst")
        return pf.RawInline(f'<a href="#{key}" class="quarto-xref">{html.escape(words, quote=False)}</a>', format="html")

    doc.walk(ref)
    return numbers


def _figure_float(elem: pf.Figure, image: pf.Image, number: int | str) -> list[pf.Block]:
    """A figure with a cross-reference's identifier as Quarto's float: its number and
    caption below it, the image's alt (fig-alt) on the float too."""
    ident = elem.identifier
    caption_id = f"{ident}-caption-{FLOAT_CAPTION_UUID}"
    alt = image.attributes.pop("fig-alt", None)
    image.content = [pf.Str(alt)] if alt else []
    if not _embedded(image.url):
        image.classes.append("figure-img")
    attrs = dict(elem.attributes)
    for key in ("fig-pos",):
        if key in image.attributes:
            attrs[f"data-{key}"] = image.attributes[key]
    # (Quarto's float has the image's alt as its own attribute)
    alt_attr = f' alt="{html.escape(alt)}"' if alt else ""
    caption = [i for b in elem.caption.content for i in (b.content if isinstance(b, (pf.Plain, pf.Para)) else [])]
    raw = functools.partial(pf.RawBlock, format="html")
    inner = elem.content[0].content[0]
    return [
        raw(f'<div{_attrs(ident, ["quarto-float", "quarto-figure", "quarto-figure-center", "anchored", *elem.classes], attrs)}{alt_attr}>\n'
            f'<figure class="quarto-float quarto-float-fig figure">\n<div aria-describedby="{caption_id}">'),
        pf.Plain(inner),
        raw("</div>"),
        pf.Plain(
            pf.RawInline(f'<figcaption class="quarto-float-caption-bottom quarto-float-caption quarto-float-fig" id="{caption_id}">\n', format="html"),
            pf.Str(f"Figure\u00a0{number}:"), pf.Space(), *caption,
            pf.RawInline("\n</figcaption>", format="html"),
        ),
        raw("</figure>\n</div>"),
    ]


def typst_equations(doc: pf.Doc) -> dict[str, int]:
    """Quarto's equation cross-references in Typst: a display equation followed by
    ``{#eq-x}`` numbered as Quarto's template numbers them (``equation-numbering``),
    labelled ``<eq-x>``; the numbers, by identifier."""
    numbers: dict[str, int] = {}

    def label(elem: pf.Element, doc: pf.Doc) -> None:
        if not isinstance(elem, (pf.Para, pf.Plain)):
            return
        content = list(elem.content)
        out: list[pf.Inline] = []
        changed = False
        i = 0
        while i < len(content):
            e = content[i]
            if isinstance(e, pf.Math) and e.format == "DisplayMath":
                j = i + 1
                while j < len(content) and isinstance(content[j], (pf.Space, pf.SoftBreak)):
                    j += 1
                if j < len(content) and isinstance(content[j], pf.Str) and (m := EQ_LABEL.match(content[j].text)):
                    numbers[m.group(1)] = len(numbers) + 1
                    changed = True
                    out += [
                        pf.RawInline("#math.equation(block: true, numbering: equation-numbering, [", format="typst"),
                        e,
                        pf.RawInline(f"]) <{m.group(1)}>", format="typst"),
                    ]
                    i = j + 1
                    continue
            out.append(e)
            i += 1
        if changed:
            elem.content = out

    doc.walk(label)
    return numbers


GISCUS = """<input type="hidden" id="giscus-base-theme" value="{light}">
<input type="hidden" id="giscus-alt-theme" value="{dark}">
<script>
  function loadGiscus() {{
    // Function to get the theme based on body class
    const getTheme = () => {{
      let baseTheme = document.getElementById('giscus-base-theme').value;
      let altTheme = document.getElementById('giscus-alt-theme').value;
      if (authorPrefersDark) {{
          [baseTheme, altTheme] = [altTheme, baseTheme];
      }}
      return document.body.classList.contains('quarto-dark') ? altTheme : baseTheme;
    }};
    const script = document.createElement("script");
    script.src = "https://giscus.app/client.js";
    script.async = true;
{dataset}    script.dataset.theme = getTheme();
    script.dataset.lang = "{lang}";
    script.crossOrigin = "anonymous";
    // Append the script to the desired div instead of at the end of the body
    document.getElementById("quarto-content").appendChild(script);
  }}
  loadGiscus();
</script>"""


def giscus(doc: pf.Doc) -> str | None:
    """Quarto's giscus comments (the theme variable ``giscus``, its ``comments: giscus:``:
    repo, repo-id, category, category-id, mapping, reactions-enabled, theme, input-position,
    language), unless the page says ``comments: false``."""
    options = doc.get_metadata("giscus", None)
    if not isinstance(options, dict) or not options.get("repo") or doc.get_metadata("comments", True) in (False, "false"):
        return None

    def flag(value: object) -> str:
        return "1" if value in (True, "true", "1") else "0"

    theme = options.get("theme", "light")
    light, dark = (theme.get("light", "light"), theme.get("dark", "dark")) if isinstance(theme, dict) else (str(theme), str(theme))
    data = [
        ("repo", options.get("repo")),
        ("repoId", options.get("repo-id")),
        ("category", options.get("category")),
        ("categoryId", options.get("category-id")),
        ("mapping", options.get("mapping", "title")),
        ("reactionsEnabled", flag(options.get("reactions-enabled", True))),
        ("emitMetadata", "0"),
        ("inputPosition", options.get("input-position", "top")),
    ]
    dataset = "".join(f'    script.dataset.{key} = "{value}";\n' for key, value in data if value is not None)
    return GISCUS.format(light=light, dark=dark, dataset=dataset, lang=options.get("language", "en"))


def _front(doc: pf.Doc) -> dict:
    """The page's front matter as written (para.site's ``source-front-matter``), else {}."""
    front = doc.metadata.content.get("source-front-matter")
    if not isinstance(front, pf.MetaString):
        return {}
    import yaml

    try:
        data = yaml.safe_load(front.text)
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def _other_links(doc: pf.Doc) -> str:
    """Quarto's Other Links: the page's ``other-links`` (text, href, icon) in its margin."""
    links = _front(doc).get("other-links")
    if not isinstance(links, list) or not links:
        return ""
    items = []
    for link in links:
        if not isinstance(link, dict) or "href" not in link:
            continue
        href = re.sub(r"\.(md|qmd)(?=$|#)", ".html", str(link["href"]))
        icon = str(link.get("icon", "link-45deg"))
        items.append(f'<li><a href="{html.escape(href)}"><i class="bi bi-{html.escape(icon)}"></i>{html.escape(str(link.get("text", href)), quote=False)}</a></li>')
    return '<div class="quarto-other-links"><h2>Other Links</h2><ul>' + "".join(items) + "</ul></div>" if items else ""


def _csl_name(name: str) -> dict:
    """A name as CSL's: its last word the family name."""
    given, _, family = name.strip().rpartition(" ")
    return {"family": family, "given": given} if given else {"literal": family}


def citation_appendix(doc: pf.Doc) -> str | None:
    """Quarto's Citation in a page's appendix (its front matter ``citation:``): its BibTeX
    and how to cite it, by the page's CSL style (``csl``), as pandoc writes them, for a
    CSL item of the page (its title, authors, date, language and URL, the citation's
    fields over them)."""
    spec = _front(doc).get("citation")
    if not spec:
        return None
    spec = spec if isinstance(spec, dict) else {}
    title = str(spec.get("title") or (_page_text(doc.metadata.content["title"]) if "title" in doc.metadata.content else ""))
    authors = spec.get("author")
    if authors is None:
        authors = [_page_text(a.content.get("name")) if isinstance(a, pf.MetaMap) else _page_text(a) for a in (
            doc.metadata.content["author"].content if isinstance(doc.metadata.content.get("author"), pf.MetaList)
            else [doc.metadata.content["author"]] if "author" in doc.metadata.content else [])]
    authors = authors if isinstance(authors, list) else [authors]
    names = [_csl_name(str(a)) for a in authors if a]
    item: dict = {"type": str(spec.get("type", "webpage")), "author": names, "title": title}
    # (as written: the page's date is shown formatted by now)
    date_text = str(_front(doc).get("date") or doc.get_metadata("date", "") or "")
    if m := re.match(r"(\d{4})-(\d{2})-(\d{2})", date_text):
        item["issued"] = {"date-parts": [[int(m.group(1)), int(m.group(2)), int(m.group(3))]]}
    year = m.group(1) if m else ""
    family = (names[0].get("family") or names[0].get("literal", "")) if names else "item"
    item["id"] = str(spec.get("id") or re.sub(r"\W", "", family.lower()) + year)
    site, source = _meta_text(doc, "quarto-site-url"), _meta_text(doc, "quarto-source")
    if spec.get("url"):
        item["URL"] = str(spec["url"])
    elif site and source:
        folder = posixpath.dirname(source)
        item["URL"] = site.rstrip("/") + "/" + posixpath.join(folder, _meta_text(doc, "page-stem") + ".html")
    for key, value in spec.items():
        if key not in ("type", "author", "title", "url", "id"):
            item[key] = value
    if lang := str(doc.get_metadata("lang", "") or ""):
        item["language"] = lang
    # (as written, Markdown and all, as Quarto gives it)
    if abstract := str(_front(doc).get("abstract") or "").strip():
        item["abstract"] = abstract
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "item.json"
        data.write_text(json.dumps([item], ensure_ascii=False), encoding="utf-8")
        bibtex = subprocess.run(  # nosec
            ["pandoc", "-f", "csljson", "-t", "biblatex", str(data), "--sandbox"], capture_output=True, text=True, check=True
        ).stdout
        csl = str(doc.get_metadata("csl", "") or "")
        # (the page's style: a file inside the site's read roots, never fetched; read by
        # the path that was checked)
        if csl and (trust.remote(csl) or (file := trust.inside(csl)) is None):
            logger.warning("%s: csl: %s is a URL or outside the site's read roots: pandoc's own style is used", _meta_text(doc, "quarto-source") or "a page", csl)
            csl = ""
        elif csl and file.exists():
            csl = str(file)
        args = ["pandoc", "-f", "markdown", "-t", "html", "--citeproc", f"--bibliography={data}"] + ([f"--csl={csl}"] if csl else []) + ["--sandbox"]
        made = subprocess.run(args, input='---\nnocite: "@*"\n---\n', capture_output=True, text=True, check=True).stdout  # nosec
    entry = re.search(r'<div id="ref-[^"]*" class="csl-entry" role="listitem">\n?(.*?)</div>', made, re.S)
    cite = entry.group(1) if entry else ""
    return (
        '<section class="quarto-appendix-contents" id="quarto-citation"><h2 class="anchored quarto-appendix-heading">Citation</h2>'
        '<div><div class="quarto-appendix-secondary-label">BibTeX citation:</div><div class="code-copy-outer-scaffold">'
        f'<pre class="sourceCode quarto-appendix-bibtex code-with-copy"><code class="sourceCode bibtex">{html.escape(bibtex, quote=False)}</code></pre>'
        '<button title="Copy to Clipboard" class="code-copy-button"><i class="bi"></i></button></div>'
        '<div class="quarto-appendix-secondary-label">For attribution, please cite this work as:</div>'
        f'<div id="ref-{html.escape(item["id"])}" class="csl-entry quarto-appendix-citeas" role="listitem">\n{cite}</div></div></section>'
    )


def _deck_figure(elem: pf.Figure) -> list[pf.Block] | None:
    """A figure of one image in a deck, as Quarto writes it: centred, its image's alt its
    fig-alt (else none), its caption."""
    if len(elem.content) != 1 or not isinstance(elem.content[0], pf.Plain) or len(elem.content[0].content) != 1:
        return None
    inner = elem.content[0].content[0]
    image = inner.content[0] if isinstance(inner, pf.Link) and len(inner.content) == 1 else inner
    if not isinstance(image, pf.Image) or elem.identifier:
        return None
    align = image.attributes.pop("fig-align", "center")
    alt = image.attributes.pop("fig-alt", None)
    image.content = [pf.Str(alt)] if alt else []
    caption = [i for b in elem.caption.content for i in (b.content if isinstance(b, (pf.Plain, pf.Para)) else [])]
    raw = functools.partial(pf.RawBlock, format="html")
    return [
        raw(f'<div class="quarto-figure quarto-figure-{html.escape(align)}">\n<figure>'),
        pf.Para(inner),
        pf.Plain(pf.RawInline("<figcaption>", format="html"), *caption, pf.RawInline("</figcaption>", format="html")),
        raw("</figure>\n</div>"),
    ]


INCLUDE_KEYS = ("include-in-header", "include-before-body", "include-after-body")


def _raw_includes_out(text: str) -> str:
    """``text`` without its front matter's ``format: NAME:`` text includes, which Quarto
    reads as written (the theme reads them from para.site's ``source-front-matter``), so
    that pandoc reads no Markdown in them (``@preview/…`` a citation)."""
    from para.data import front_matter_text

    front = front_matter_text(text)
    if front is None or not any(k in front for k in INCLUDE_KEYS):
        return text
    import yaml

    try:
        root = yaml.compose(front, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        return text

    def entry(node: Any, key: str) -> Any:
        """The (key, value) nodes of ``key`` in the mapping ``node``, if it is one."""
        if isinstance(node, yaml.MappingNode):
            return next(((k, v) for k, v in node.value if isinstance(k, yaml.ScalarNode) and k.value == key), None)
        return None

    formats = entry(root, "format")
    if formats is None or not isinstance(formats[1], yaml.MappingNode):
        return text
    # the lines of each include taken out of the text, which is otherwise as written
    # (read and written again by a YAML library, its other values would change: 1.10, Yes)
    cuts: list[tuple[int, int, str]] = []
    for _, options in formats[1].value:
        found = [pair for key in INCLUDE_KEYS if (pair := entry(options, key)) is not None]
        if not found:
            continue
        if options.flow_style or formats[1].flow_style or root.flow_style:
            # (written on one line, {…}: only the whole can be written again)
            return _raw_includes_dumped(text, front)
        for key, value in found:
            start = front.rfind("\n", 0, key.start_mark.index) + 1
            # (a value of several lines ends where the next thing starts, on a later line;
            # one on its key's line, at that line's end)
            end = front.rfind("\n", 0, value.end_mark.index) + 1
            if front[end : value.end_mark.index].strip():
                end = front.find("\n", value.end_mark.index) + 1 or len(front)
            # (a mapping left without a key is an empty one)
            cuts.append((start, end, " " * key.start_mark.column + "{}\n" if len(found) == len(options.value) and key is found[0][0] else ""))
    if not cuts:
        return text
    new = front
    for start, end, left in sorted(cuts, reverse=True):
        new = new[:start] + left + new[end:]
    at = text.index(front)
    return text[:at] + new + text[at + len(front) :]


def _raw_includes_dumped(text: str, front: str) -> str:
    """:func:`_raw_includes_out` for a front matter whose ``format`` is written in flow
    style: the whole read and written again."""
    import yaml

    data = yaml.safe_load(front)
    for options in data["format"].values():
        if isinstance(options, dict):
            for key in INCLUDE_KEYS:
                options.pop(key, None)
    body = text[text.index(front) + len(front):]
    return "---\n" + yaml.safe_dump(data, allow_unicode=True, sort_keys=False) + body


def _table_float(elem: pf.Div, number: int | str) -> list[pf.Block] | None:
    """A div of one captioned table with a cross-reference's identifier (``tbl-``) as
    Quarto's float: its number and caption above the table."""
    tables = [b for b in elem.content if isinstance(b, pf.Table)]
    if len(tables) != 1 or len(elem.content) != 1:
        return None
    table = tables[0]
    caption = [i for b in table.caption.content for i in (b.content if isinstance(b, (pf.Plain, pf.Para)) else [])]
    if not caption:
        return None
    table.caption = pf.Caption()
    ident = elem.identifier
    caption_id = f"{ident}-caption-{FLOAT_CAPTION_UUID}"
    raw = functools.partial(pf.RawBlock, format="html")
    return [
        raw(f'<div{_attrs(ident, [*elem.classes, "quarto-float", "quarto-figure", "quarto-figure-center", "anchored"], dict(elem.attributes))}>\n'
            '<figure class="quarto-float quarto-float-tbl figure">'),
        pf.Plain(
            pf.RawInline(f'<figcaption class="quarto-float-caption-top quarto-float-caption quarto-float-tbl" id="{caption_id}">\n', format="html"),
            pf.Str(f"Table\u00a0{number}:"), pf.Space(), *caption,
            pf.RawInline("\n</figcaption>", format="html"),
        ),
        raw(f'<div aria-describedby="{caption_id}">'),
        table,
        raw("</div>\n</figure>\n</div>"),
    ]
