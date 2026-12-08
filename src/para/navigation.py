"""The site's navigation: links between sources, and the sidebar.

**Links to sources.** A relative link to another source (``../a/b.md#x``) is written as
a link to that source's output, from the site's root: ``{root}/a/b.html#x`` (as Quarto
writes them). Links to anything else are left alone.

**The sidebar** (``[navigation] sidebar``, Quarto's ``website.sidebar.contents``) is a
list of items:

- a source's path, ``"a/b.md"``, or ``{ href = "a/b.md", text = "…" }`` (the text is
  the page's title by default); an ``href`` that is not a source is a URL, kept;
- ``{ section = "…", href = "…", contents = [ … ] }``, a section, its ``href`` optional;
- ``{ auto = "a/*.md" }`` (a glob, a folder, or a list of them; ``true`` or a sidebar of
  just ``"auto"``: every source): the sources matching it as a tree of sections, as
  Quarto's ``auto`` makes it. A folder's section links to its ``index`` (else its name
  is the text, ``a-b_c`` as ``A B C``); in each, pages before sections, then by name
  (an index page's name is ``index``); the site's own index is left out. A glob
  without a ``/`` matches at any depth.

**The navbar** (``[navigation] navbar``, ``left`` and ``right``, Quarto's
``website.navbar``) is a list of links and ``{ text = "…", menu = [ … ] }``. An item
is active on its page, and the first item leading into the sidebar on every page of the
sidebar (as Quarto marks it).

An item may have an ``icon`` (Bootstrap's name) and an ``aria-label``.

A page gets them as metadata for its template, flat, since pandoc's templates cannot
recurse: ``sidebar``, a list of entries, each a link (``link``), a section's start
(``start``) or its end (``end``), all with ``href``, ``text``, ``active``, ``id``,
``depth`` (from 1) and ``expanded`` (every key set, so a template never reads one from an outer
entry); ``breadcrumbs``, the sections above the page and the page (a section without a link
leads to its first page); ``prev`` and
``next``, the links before and after it in the sidebar (``page-navigation``);
``navbar-left`` and ``navbar-right``, entries as the sidebar's (a menu is a section;
in it ``{ text = "…" }`` is a ``header``, ``{ text = "---" }`` a ``divider``; ``slug``
is the text as an identifier), and ``navbar``, true if there is one.
"""

from __future__ import annotations

import functools
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit

import panflute as pf

if TYPE_CHECKING:
    from typing import Mapping, Optional, Sequence

    from .record import Record


class NavigationError(ValueError):
    pass


def source_target(source: str, url: str, urls: Mapping[str, str]) -> Optional[tuple[str, str]]:
    """The output URL (from the site's root) and the fragment of a link from ``source``
    to another source, or None; ``urls`` maps sources to their URLs."""
    parts = urlsplit(url)
    if parts.scheme or parts.netloc or not parts.path:
        return None
    path = unquote(parts.path)
    if path.startswith("/"):
        target = posixpath.normpath(path.lstrip("/"))
    else:
        target = posixpath.normpath(posixpath.join(posixpath.dirname(source), path))
    if (res := urls.get(target)) is None:
        return None
    return res, parts.fragment


def href(root: str, url: str, fragment: str = "") -> str:
    return f"{root}/{url}" + (f"#{fragment}" if fragment else "")


def rewrite_links(ast: pf.Doc, source: str, root: str, urls: Mapping[str, str]) -> None:
    """Point ``ast``'s links to sources at their outputs, from the site's root."""

    def action(elem: pf.Element, doc: pf.Doc) -> None:
        if isinstance(elem, pf.Link) and (target := source_target(source, elem.url, urls)) is not None:
            elem.url = href(root, *target)

    ast.walk(action)


def linked_targets(record: Record, urls: Mapping[str, str]) -> list[str]:
    """The URLs of the sources ``record`` links to: what its render depends on."""
    return sorted({t[0] for url in record.links if (t := source_target(record.source, url, urls)) is not None})


@dataclass
class Item:
    """A sidebar item: a link (``url`` from the site's root for a source, else as given)
    or a section."""

    text: str
    url: str = ""
    external: bool = False
    section: bool = False
    id: int = 0
    children: list[Item] = field(default_factory=list)
    # in a menu: a heading (text, no link) or a divider ("---")
    header: bool = False
    divider: bool = False
    # an icon's name (Bootstrap's: "github"), and what a screen reader says for it
    icon: str = ""
    label: str = ""
    # a file of the site's that is not a page (a PDF): external, its URL from the root
    local: bool = False
    # an icon's tooltip: the text it was given, else its page's title (Quarto's tools)
    title: str = ""

    def to_json(self) -> Any:
        return [
            self.text, self.url, self.external, self.section, self.id,
            [c.to_json() for c in self.children], self.header, self.divider, self.icon, self.label, self.local, self.title,
        ]


def slug(text: str) -> str:
    """``text`` as an identifier: lower case, runs of other characters a hyphen."""
    import re

    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _title(record: Record) -> str:
    return record.title or posixpath.splitext(posixpath.basename(record.source))[0]


_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_FENCE_CLOSE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*$")
_ATTR_TITLE = re.compile(r"^#{1,}\s(?:(.*)\s)?\{(.*)\}$")


def _plain_title(title: str) -> str:
    """A heading's Markdown without its ``#`` and ``{attributes}`` (Quarto's parsePandocTitle)."""
    title = title.strip()
    match = _ATTR_TITLE.match(title)
    if match:
        return match.group(1) or ""
    return re.sub(r"^#{1,}\s*", "", title).strip()


def split_front_matter(text: str) -> tuple[Optional[str], list[str]]:
    """A Markdown source's front matter (None without), and its lines after it."""
    lines = text.splitlines()
    if lines and lines[0].rstrip() == "---":
        end = next((i for i in range(1, len(lines)) if lines[i].rstrip() in ("---", "...")), None)
        if end is not None:
            return "\n".join(lines[1:end]), lines[end + 1 :]
    return None, lines


def extract_heading(lines: Sequence[str]) -> tuple[Optional[str], list[str]]:
    """The first heading's Markdown (any level, anywhere, not in a code block), and the
    lines without it (Quarto's markdownWithExtractedHeading)."""
    rest: list[str] = []
    heading: Optional[str] = None
    fence: Optional[tuple[str, int]] = None
    for line in lines:
        if heading is not None:
            rest.append(line)
            continue
        if fence:
            rest.append(line)
            close = _FENCE_CLOSE.match(line)
            if close and close.group(1)[0] == fence[0] and len(close.group(1)) >= fence[1]:
                fence = None
            continue
        opening = _FENCE_OPEN.match(line)
        if opening:
            fence = (opening.group(1)[0], len(opening.group(1)))
            rest.append(line)
        elif re.match(r"^#{1,}\s", line):
            heading = _plain_title(line)
        elif re.match(r"^=+\s*$", line) or re.match(r"^-+\s*$", line):
            if rest and rest[-1]:
                heading = rest.pop()
            else:
                rest.append(line)
        else:
            rest.append(line)
    return heading, rest


def markdown_title(text: str) -> Optional[str]:
    """A source's name as Quarto's navigation gives it, from its Markdown ``text``, if it
    has no ``title`` in its front matter (its title then): its first heading's Markdown
    (any level, anywhere, not in a code block), as written."""
    front, lines = split_front_matter(text)
    if front is not None and re.search(r"^title\s*:\s*\S", front, re.M):
        return None
    return extract_heading(lines)[0] or None


# the words Quarto leaves in lower case in a title made from a file's name
_SMALL_WORDS = {"a", "an", "the", "for", "and", "nor", "but", "or", "yet", "so", "with", "at", "by", "to", "in", "from", "of", "on"}
# ICU's order of ASCII punctuation (JavaScript's localeCompare), before digits and letters
_PUNCTUATION = " _-,;:!?.'\"()[]{}@*/\\&#%`^+<=>|~$"


def title_from_path(name: str) -> str:
    """A title from a file's or folder's name, as Quarto makes one: ``1-intro_call`` is
    ``1 Intro Call``, with the small words of a title in lower case but the first and
    last; a name with a space is kept."""
    if " " in name:
        return name
    words = re.sub(r"[_\-]+", " ", name).split()
    return " ".join(
        w[:1].upper() + w[1:] if i in (0, len(words) - 1) or w not in _SMALL_WORDS else w for i, w in enumerate(words)
    )


def _name_key(name: str) -> tuple[tuple[int, Any], ...]:
    """A sort key of a name, as Quarto compares names: upper case, with localeCompare
    (punctuation first, then digits, then letters)."""
    key = []
    for c in name.upper():
        if c in _PUNCTUATION:
            key.append((0, _PUNCTUATION.index(c)))
        elif c.isdigit():
            key.append((1, c))
        else:
            key.append((2, c))
    return tuple(key)


def _glob_regex(glob: str) -> re.Pattern[str]:
    """``glob`` as a regular expression of a source's path: ``*`` within a folder,
    ``**`` across folders; without a ``/``, at any depth."""
    if "/" not in glob.rstrip("/"):
        glob = "**/" + glob
    out = []
    i = 0
    while i < len(glob):
        if glob.startswith("**/", i):
            # (once for a run of them, which means the same and is not tried 2^n ways)
            if not out or out[-1] != "(?:.*/)?":
                out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        elif glob[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def auto_contents(auto: Any, records: Mapping[str, Record], titles: Mapping[str, str] = {}) -> list[dict[str, Any]]:
    """The sidebar contents (items as ``[navigation] sidebar`` has them) of an ``auto``
    item: Quarto's sidebarItemsFromAuto, over the sources; ``titles``, by source, the
    names to give them (else their titles)."""
    sources = sorted(records)
    folders = {posixpath.dirname(s) for s in sources}
    folders |= {f for d in list(folders) for f in _parents(d)}
    is_index = re.compile(r"^index\.\w+$")

    def title(source: str) -> str:
        record = records[source]
        return titles.get(source) or record.title or title_from_path(posixpath.splitext(posixpath.basename(source))[0])

    def entries(root: str, nodes: dict[str, Any]) -> list[dict[str, Any]]:
        res = []
        for name, children in nodes.items():
            if is_index.match(name):
                continue
            path = root + name
            if path in records:
                res.append({"basename": posixpath.splitext(name)[0], "href": path, "title": title(path)})
                continue
            index = next((n for n in children if is_index.match(n)), None)
            rest = {n: c for n, c in children.items() if n != index}
            entry: dict[str, Any] = {"basename": "index", "href": path + "/" + index, "title": title(path + "/" + index)} if index else {
                "basename": name,
                "title": title_from_path(name),
            }
            if rest or not index:
                entry["children"] = entries(path + "/", rest)
            res.append(entry)
        return sorted(res, key=_entry_key)

    globs = [auto] if isinstance(auto, (str, bool)) else list(auto)
    result: list[dict[str, Any]] = []
    for glob in globs:
        if glob is True:
            glob = "*"
        elif glob is False:
            continue
        glob = str(glob).strip("/")
        is_dir = "*" not in glob and glob in folders
        if is_dir:
            glob += "/**"
        pattern = _glob_regex(glob)
        match = re.match(r"(.*?)/\*.*$", glob)
        directory = match.group(1) if match and match.group(1) in folders else ""
        tree: dict[str, Any] = {}
        for source in sources:
            if pattern.match(source) and not is_index.match(source):
                node = tree
                for part in source.split("/"):
                    node = node.setdefault(part, {})
        for part in directory.split("/") if directory else ():
            tree = tree.get(part, {})
        root = directory + "/" if directory else ""
        if is_dir:
            # the folder itself, a section
            parent, _, name = directory.rpartition("/")
            root, tree = (parent + "/" if parent else ""), {name: tree}
        result.extend(entries(root, tree))
    return [_contents(e) for e in sorted(result, key=_entry_key)]


def _parents(folder: str) -> list[str]:
    parts = folder.split("/") if folder else []
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


def _entry_key(entry: Mapping[str, Any]) -> tuple[int, tuple[tuple[int, Any], ...]]:
    return (1 if "children" in entry else 0, _name_key(entry["basename"]))


def _contents(entry: Mapping[str, Any]) -> dict[str, Any]:
    if "children" in entry:
        res = {"section": entry["title"], "contents": [_contents(e) for e in entry["children"]]}
        if "href" in entry:
            res["href"] = entry["href"]
        return res
    return {"href": entry["href"], "text": entry["title"]}


class Html(str):
    """Text that is inline HTML (a template writes it as it is)."""


@functools.lru_cache(maxsize=None)
def smart(text: str) -> str:
    """``text`` read as Markdown (Quarto's navigation text): inline HTML (:class:`Html`)
    if it has any Markdown, with pandoc's smart punctuation; else as it is."""
    import subprocess  # nosec

    if not re.search(r"['\"`*_\[\]<&\\$~^]|--|\.\.\.", text):
        return text
    out = subprocess.run(  # nosec
        ["pandoc", "--from=markdown", "--to=html", "--wrap=none", "--sandbox"], input=text, capture_output=True, text=True, check=True
    ).stdout.strip()
    if out.startswith("<p>") and out.endswith("</p>"):
        return Html(out[3:-4])
    return text


def plain(text: str) -> str:
    """``text`` without its HTML's tags, if it is HTML."""
    if isinstance(text, Html):
        import html as html_module

        return html_module.unescape(re.sub(r"<[^>]*>", "", text))
    return text


def sidebar_file(path: Path) -> list[Any]:
    """A sidebar's contents from a YAML file (as a site generates one: Quarto's
    metadata-files): its ``website: sidebar: contents``, ``sidebar: contents`` or list."""
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    for key in ("website", "sidebar", "contents"):
        if isinstance(data, dict) and key in data:
            data = data[key]
    return data if isinstance(data, list) else []


def resolve(spec: Any, records: Mapping[str, Record], titles: Mapping[str, str] = {}, markdown: bool = False) -> list[Item]:
    """The sidebar's items from ``[navigation] sidebar``; ``records`` by source;
    ``titles``, by source, the names ``auto`` gives them (else their titles); with
    ``markdown``, the text the configuration gives has smart punctuation (Quarto's)."""
    counter = [0]
    given = smart if markdown else (lambda text: text)
    if isinstance(spec, str) and spec.endswith((".yml", ".yaml")) and Path(spec).is_file():
        spec = sidebar_file(Path(spec))
    if isinstance(spec, str):
        spec = [{"auto": True if spec == "auto" else spec}]

    def link(value: Any, text: str = "", as_given: Any = given) -> Item:
        text = as_given(text) if text else text
        source = posixpath.normpath(value)
        record = records.get(source)
        if record is not None:
            # its title, else its first heading's (Quarto's), else its file's name
            return Item(text=text or record.title or titles.get(source) or _title(record), url=record.url)
        # a relative path is a file of the site's, written from the page's root
        local = not urlsplit(value).scheme and not value.startswith(("/", "#"))
        return Item(text=text or value, url=value, external=True, local=local)

    def items(values: Sequence[Any], raw: bool = False) -> list[Item]:
        # what auto makes is named as it is (its pages' names, not the configuration's)
        as_given = (lambda text: text) if raw else given
        res: list[Item] = []
        for value in values:
            if isinstance(value, str):
                res.append(link(value, as_given=as_given))
            elif not isinstance(value, dict):
                raise NavigationError(f"[navigation] sidebar: {value!r} is not a path or a table")
            elif "auto" in value:
                res.extend(items(auto_contents(value["auto"], records, titles), raw=True))
            elif "section" in value or "contents" in value or "menu" in value:
                counter[0] += 1
                item = Item(text=as_given(str(value.get("section", value.get("text", "")))), section=True, id=counter[0])
                if "href" in value:
                    item.url = link(value["href"]).url
                item.children = items(value.get("contents", value.get("menu", [])), raw)
                res.append(item)
            elif "href" in value:
                item = link(value["href"], str(value.get("text", "")), as_given)
                if "icon" in value:
                    item.icon = str(value["icon"])
                    # an icon alone has no text; its tooltip is its page's title
                    item.text = as_given(str(value.get("text", "")))
                    item.title = item.text or ("" if item.external else link(value["href"]).text)
                item.label = str(value.get("aria-label", ""))
                res.append(item)
            elif str(value.get("text", "")).strip() == "---":
                res.append(Item(text="", divider=True))
            elif "text" in value:
                res.append(Item(text=as_given(str(value["text"])), header=True))
            else:
                raise NavigationError(f"[navigation] sidebar: {value!r} has no href, section or auto")
        return res

    return items(spec)


def sidebar_menu(items: Sequence[Item], title: str) -> Item:
    """A navbar's menu of a sidebar (``"sidebar:id"``, Quarto's resolveSidebarRef): a
    section's name a heading, then its pages (a section in it: its first page)."""
    menu: list[Item] = []
    for item in items:
        if item.section and item.children:
            if menu:
                menu.append(Item(text="", divider=True))
            menu.append(Item(text=item.text, header=True))
            for sub in item.children:
                target = (sub.children[0] if not sub.children[0].children else None) if sub.children else sub
                if target is not None and target.url:
                    menu.append(Item(text=sub.text, url=target.url, external=target.external, local=target.local))
        elif item.url:
            menu.append(Item(text=item.text, url=item.url, external=item.external, local=item.local))
    return Item(text=title, section=True, children=menu)


def _meta(value: Any) -> pf.MetaValue:
    if isinstance(value, bool):
        return pf.MetaBool(value)
    if isinstance(value, Html):
        return pf.MetaInlines(pf.RawInline(str(value), format="html"))
    if isinstance(value, dict):
        return pf.MetaMap(**{k: _meta(v) for k, v in value.items()})
    if isinstance(value, list):
        return pf.MetaList(*(_meta(v) for v in value))
    return pf.MetaString(str(value))


def _urls(items: Sequence[Item]) -> list[str]:
    res = []
    for item in items:
        if item.url and not item.external:
            res.append(item.url)
        res += _urls(item.children)
    return res


def page_metadata(
    items: Sequence[Item],
    url: str,
    root: str,
    collapse_level: int = 2,
    navbar: Optional[Mapping[str, Sequence[Item]]] = None,
    tools: Sequence[Item] = (),
) -> dict[str, Any]:
    """A page's navigation, as data for its template (see the module's docstring);
    ``tools``, the icons beside the sidebar's title (Quarto's sidebar tools)."""

    def target(item: Item) -> str:
        return item.url if (item.external and not item.local) or not item.url else href(root, item.url)

    def contains(item: Item) -> bool:
        return (not item.external and item.url == url) or any(contains(c) for c in item.children)

    entries: list[dict[str, Any]] = []
    links: list[Item] = []
    trail: list[Item] = []

    def entry(item: Item, depth: int, kind: str) -> dict[str, Any]:
        active = kind != "end" and not item.external and bool(item.url) and item.url == url
        return {
            "link": kind == "link" and not (item.header or item.divider),
            "start": kind == "start",
            "end": kind == "end",
            "header": item.header,
            "divider": item.divider,
            "href": target(item),
            "text": item.text,
            "slug": slug(plain(item.text)),
            "active": active,
            "external": item.external,
            "icon": item.icon,
            "label": item.label,
            "title": item.title,
            # a section with a link of its own, and one with nothing in it
            "linked": item.section and bool(item.url),
            "empty": item.section and not item.children,
            "id": str(item.id),
            "depth": str(depth),
            "top": depth == 1,
            "expanded": item.section and (depth < collapse_level or contains(item)),
        }

    def walk(values: Sequence[Item], depth: int, above: list[Item]) -> None:
        for item in values:
            if item.url:
                links.append(item)
                if not item.external and item.url == url and not trail:
                    trail.extend([*above, item])
            if item.section:
                entries.append(entry(item, depth, "start"))
                walk(item.children, depth + 1, [*above, item])
                entries.append(entry(item, depth, "end"))
            else:
                entries.append(entry(item, depth, "link"))

    walk(items, 1, [])
    res: dict[str, Any] = {"sidebar": entries}
    if tools:
        res["sidebar-tools"] = [entry(item, 1, "link") for item in tools]
    if navbar:
        in_sidebar = set(_urls(items))
        leads = next((u for side in ("left", "right") for u in _urls(navbar.get(side, [])) if u in in_sidebar), None)
        # every page shows the sidebar (Quarto's single sidebar), its own page or not
        here = leads if items and leads else url

        def bar(values: Sequence[Item], depth: int) -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            for item in values:
                if item.section:
                    out.append({**entry(item, depth, "start"), "active": False})
                    out += bar(item.children, depth + 1)
                    out.append(entry(item, depth, "end"))
                else:
                    e = entry(item, depth, "link")
                    e["active"] = not item.external and item.url == here
                    out.append(e)
            return out

        res["navbar"] = True
        for side in ("left", "right"):
            res[f"navbar-{side}"] = bar(navbar.get(side, []), 1)
    def first(item: Item) -> Optional[Item]:
        """A section's first link (where a section without its own link leads)."""
        for c in item.children:
            if c.url and not c.section:
                return c
            if (f := first(c) if c.section else None) is not None:
                return f
        return None

    def crumb(item: Item) -> dict[str, str]:
        to = item if item.url else first(item)
        return {"text": item.text, "href": target(to) if to is not None else ""}

    res["breadcrumbs"] = [crumb(i) for i in trail]
    pages = [i for i in links if not i.external]
    here = [n for n, i in enumerate(pages) if i.url == url]
    if here:
        n = here[0]
        # the same page twice in a row (a section and its first page) counts once
        before = [i for i in pages[:n] if i.url != url]
        after = [i for i in pages[n + 1 :] if i.url != url]
        if before:
            res["prev"] = {"text": before[-1].text, "href": target(before[-1])}
        if after:
            res["next"] = {"text": after[0].text, "href": target(after[0])}
    return res


def annotate(ast: pf.Doc, metadata: Mapping[str, Any]) -> None:
    """Set a page's navigation metadata."""
    for key, value in metadata.items():
        ast.metadata[key] = _meta(value)


def page_urls(items: Sequence[Item]) -> list[str]:
    """The URLs of the sidebar's pages, in order."""
    return _urls(items)


def redirect_page(url: str) -> str:
    """A page that sends the reader to ``url`` (as Quarto writes a site's missing
    index.html), well-formed XML."""
    return (
        '<html xmlns="http://www.w3.org/1999/xhtml">\n<head>\n'
        f"<title>Redirect to {url}</title>\n"
        f"<meta http-equiv=\"refresh\" content=\"0;URL='{url}'\" />\n"
        "</head>\n<body>\n</body>\n</html>\n"
    )
