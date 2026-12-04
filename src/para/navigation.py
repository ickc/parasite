"""The site's navigation: links between sources, and the sidebar.

**Links to sources.** A relative link to another source (``../a/b.md#x``) is written as
a link to that source's output, from the site's root: ``{root}/a/b.html#x`` (as Quarto
writes them). Links to anything else are left alone.

**The sidebar** (``[navigation] sidebar``, Quarto's ``website.sidebar.contents``) is a
list of items:

- a source's path, ``"a/b.md"``, or ``{ href = "a/b.md", text = "…" }`` (the text is
  the page's title by default); an ``href`` that is not a source is a URL, kept;
- ``{ section = "…", href = "…", contents = [ … ] }``, a section, its ``href`` optional;
- ``{ auto = "a/*.md" }``: the sources matching a glob, in path order.

A page gets it as metadata for its template, flat, since pandoc's templates cannot
recurse: ``sidebar``, a list of entries, each a link (``link``), a section's start
(``start``) or its end (``end``), all with ``href``, ``text``, ``active``, ``id``,
``depth`` (from 1) and ``expanded`` (every key set, so a template never reads one from an outer
entry); ``breadcrumbs``, the sections above the page and the page (a section without a link
leads to its first page); ``prev`` and
``next``, the links before and after it in the sidebar (``page-navigation``).
"""

from __future__ import annotations

import fnmatch
import posixpath
from dataclasses import dataclass, field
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

    def to_json(self) -> Any:
        return [self.text, self.url, self.external, self.section, self.id, [c.to_json() for c in self.children]]


def _title(record: Record) -> str:
    return record.title or posixpath.splitext(posixpath.basename(record.source))[0]


def resolve(spec: Sequence[Any], records: Mapping[str, Record]) -> list[Item]:
    """The sidebar's items from ``[navigation] sidebar``; ``records`` by source."""
    counter = [0]

    def link(value: Any, text: str = "") -> Item:
        record = records.get(posixpath.normpath(value))
        if record is not None:
            return Item(text=text or _title(record), url=record.url)
        return Item(text=text or value, url=value, external=True)

    def items(values: Sequence[Any]) -> list[Item]:
        res: list[Item] = []
        for value in values:
            if isinstance(value, str):
                res.append(link(value))
            elif not isinstance(value, dict):
                raise NavigationError(f"[navigation] sidebar: {value!r} is not a path or a table")
            elif "auto" in value:
                globs = value["auto"] if isinstance(value["auto"], list) else [value["auto"]]
                for source in sorted(records):
                    if any(fnmatch.fnmatchcase(source, g) for g in globs):
                        res.append(link(source))
            elif "section" in value or "contents" in value:
                counter[0] += 1
                item = Item(text=str(value.get("section", "")), section=True, id=counter[0])
                if "href" in value:
                    item.url = link(value["href"]).url
                item.children = items(value.get("contents", []))
                res.append(item)
            elif "href" in value:
                res.append(link(value["href"], str(value.get("text", ""))))
            else:
                raise NavigationError(f"[navigation] sidebar: {value!r} has no href, section or auto")
        return res

    return items(spec)


def _meta(value: Any) -> pf.MetaValue:
    if isinstance(value, bool):
        return pf.MetaBool(value)
    if isinstance(value, dict):
        return pf.MetaMap(**{k: _meta(v) for k, v in value.items()})
    if isinstance(value, list):
        return pf.MetaList(*(_meta(v) for v in value))
    return pf.MetaString(str(value))


def page_metadata(items: Sequence[Item], url: str, root: str, collapse_level: int = 2) -> dict[str, Any]:
    """A page's navigation, as data for its template (see the module's docstring)."""

    def target(item: Item) -> str:
        return item.url if item.external or not item.url else href(root, item.url)

    def contains(item: Item) -> bool:
        return (not item.external and item.url == url) or any(contains(c) for c in item.children)

    entries: list[dict[str, Any]] = []
    links: list[Item] = []
    trail: list[Item] = []

    def entry(item: Item, depth: int, kind: str) -> dict[str, Any]:
        active = kind != "end" and not item.external and bool(item.url) and item.url == url
        return {
            "link": kind == "link",
            "start": kind == "start",
            "end": kind == "end",
            "href": target(item),
            "text": item.text,
            "active": active,
            "external": item.external,
            "id": str(item.id),
            "depth": str(depth),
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
