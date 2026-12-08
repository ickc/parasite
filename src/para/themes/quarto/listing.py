"""Quarto's listings: a page's ``listing`` (its front matter's, as Quarto reads it) made
into Quarto's markup, from the pages it lists.

The site hook (``[theme] site-hook``) reads each page's front matter; for a page with a
listing it gives the page the variables its template and the theme's filter place:

- ``quarto-listings``: each listing's HTML by its id (the filter puts it in the page's
  ``div`` of that id, else at the end of the page);
- ``quarto-listing-script``: the script that makes them sortable and filterable (List.js);
- ``quarto-listing-margin``: the categories, for the margin (``categories: true``);
- ``quarto-listing``: true, for List.js's scripts in the head.

And it writes ``listings.json`` (each listing page's items) and Quarto's scripts
(``site_libs/quarto-listing``). The table type is Quarto's (``fields``, ``sort``,
``sort-ui``, ``filter-ui``, ``page-size``, ``date-format``, ``categories``); the default
type, grid and custom templates are not.
"""

from __future__ import annotations

import base64
import functools
import hashlib
import html
import json
import mimetypes
import posixpath
import re
import subprocess  # nosec
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import quote

import logging

from ... import trust
from ...navigation import _glob_regex, extract_heading, split_front_matter
from . import format_date

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from typing import Mapping, Sequence

HERE = Path(__file__).parent
LIBS = HERE / "listing_libs"
DIAGRAM_LIBS = HERE / "diagram_libs"
REVEALJS_LIBS = HERE / "revealjs_libs"
# a page's format: revealjs (format: revealjs, or a format: table with a revealjs: key)
REVEALJS = re.compile(r"^format\s*:\s*revealjs\s*$|^\s+revealjs\s*:", re.M)
MERMAID = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*\{mermaid\}[ \t]*$", re.M)

# Quarto's words (its _language.yml, English)
LANGUAGE = {
    "order-by": "Order By",
    "order-by-default": "Default",
    "date-asc": "Oldest",
    "date-desc": "Newest",
    "number-desc": "High to Low",
    "number-asc": "Low to High",
    "filter": "Filter",
    "no-matches": "No matching items",
    "category-all": "All",
    "minutes-compact": "{0} min",
    "words": "{0} words",
}
DISPLAY_NAMES = {
    "image": " ",
    "date": "Date",
    "title": "Title",
    "description": "Description",
    "author": "Author",
    "filename": "File Name",
    "date-modified": "Modified",
    "file-modified": "Modified",
    "subtitle": "Subtitle",
    "reading-time": "Reading Time",
    "word-count": "Word Count",
    "categories": "Categories",
}
FIELD_TYPES = {"date": "date", "file-modified": "date", "date-modified": "date", "reading-time": "minutes", "word-count": "number"}
DEFAULT_FIELDS = {
    "table": ["date", "title", "author"],
    "grid": ["title", "author", "date", "image", "description"],
    "default": ["date", "title", "author", "subtitle", "image", "description"],
}
DEFAULT_SORT_FIELDS = ["title", "date", "author", "filename", "file-modified"]
PAGE_SIZE = {"table": 30, "grid": 18, "default": 25}
WORDS_PER_MINUTE = 200


# an item's description to be read from its page's output (:func:`finish`)
PLACEHOLDER = object()


@dataclass
class Item:
    """A listed page: its front matter's values, and what Quarto adds."""

    values: dict[str, Any]
    # its output, from the site's root (a YAML item's: its path, as it is)
    url: str
    # an item of a YAML file, not a page of the site's
    external: bool = False
    # a file of the site's that is not a page (not in listings.json)
    raw: bool = False


@dataclass
class Listing:
    id: str
    type: str
    spec: dict[str, Any]
    items: list[Item] = field(default_factory=list)
    fields: list[str] = field(default_factory=list)
    sort_fields: list[str] = field(default_factory=list)
    filter_fields: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    page_size: int = 25
    sort_ui: bool = False
    filter_ui: bool = False
    display: dict[str, str] = field(default_factory=dict)


def _yaml(text: Optional[str]) -> dict[str, Any]:
    import yaml

    if not text:
        return {}
    try:
        value = yaml.safe_load(text)
    except yaml.YAMLError:
        return {}
    return value if isinstance(value, dict) else {}


def _when(value: Any) -> Optional[tuple[datetime, int]]:
    """A date of the front matter, as Quarto reads it: the time shown (local) and its
    milliseconds since the epoch; a date is midnight local time."""
    if isinstance(value, datetime):
        return value, int(value.timestamp() * 1000)
    if isinstance(value, date):
        when = datetime(value.year, value.month, value.day)
        return when, int(time.mktime(when.timetuple()) * 1000)
    if isinstance(value, str):
        try:
            when = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
        return when, int(time.mktime(when.timetuple()) * 1000) if when.tzinfo is None else int(when.timestamp() * 1000)
    return None


def _js_string(value: Any) -> str:
    """``value`` as JavaScript's String() writes it."""
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def read_item(page: Any, site_dir: Path) -> Optional[Item]:
    """A page as an item of a listing (Quarto's listItemFromFile)."""
    text = page.path.read_text(encoding="utf-8")
    if page.path.suffix == ".ipynb":
        # a notebook's front matter is its first raw cell (Quarto's Markdown of it)
        from . import notebook_markdown

        text = notebook_markdown(text)
    front, lines = split_front_matter(text)
    meta = _yaml(front)
    if meta.get("draft"):
        return None
    heading, rest = extract_heading(lines)
    values: dict[str, Any] = dict(meta)
    values["path"] = "/" + page.source
    values["outputHref"] = page.url
    title = meta.get("title")
    title = re.sub(r"\s*\{.*\}$", "", title) if isinstance(title, str) else heading
    values["title"] = title
    if "date" in meta:
        values["date"] = _when(meta["date"])
        values["date-modified"] = _when(meta.get("date-modified"))
    else:
        values.pop("date", None)
    author = meta.get("author")
    authors = author if isinstance(author, list) else [author] if author else []
    values["author"] = [a.get("name") if isinstance(a, dict) else str(a) for a in authors if a is not None]
    categories = meta.get("categories")
    if categories is not None:
        values["categories"] = [str(c) for c in (categories if isinstance(categories, list) else [categories])]
    description = meta.get("description", meta.get("abstract"))
    # without one, the page's first paragraph, after the build (Quarto's placeholder)
    values["description"] = description if description is not None else PLACEHOLDER
    values["filename"] = posixpath.basename(page.source)
    mtime = page.path.stat().st_mtime_ns // 1_000_000
    values["file-modified"] = (datetime.fromtimestamp(mtime / 1000), mtime)
    if page.path.suffix == ".ipynb":
        # a notebook's words: its Markdown cells' (Quarto's partitioned Markdown of it)
        import json

        cells = json.loads(page.path.read_text(encoding="utf-8")).get("cells", [])
        markdown = "\n\n".join("".join(c["source"]) if isinstance(c.get("source"), list) else str(c.get("source", "")) for c in cells if c.get("cell_type") == "markdown")
        rest = extract_heading(markdown.splitlines())[1]
    words = "\n".join(rest).count(" ") + 1
    values["word-count"] = words
    values["reading-time"] = -(-words // WORDS_PER_MINUTE)
    return Item(values=values, url=page.url)


def _listings(spec: Any) -> list[dict[str, Any]]:
    """A page's listings, each a table with its id (Quarto's readDehydratedListings)."""
    if isinstance(spec, str):
        return [{"id": "listing", "type": spec}]
    if isinstance(spec, list):
        out, count = [], 0
        for one in spec:
            if isinstance(one, dict):
                if not one.get("id"):
                    count += 1
                    one = {**one, "id": f"listing-{count}"}
                out.append(one)
        return out
    if isinstance(spec, dict):
        return [{**spec, "id": spec.get("id") or "listing"}]
    if spec:
        return [{"id": "listing", "type": "default"}]
    return []


def _sort(raw: Any) -> Optional[list[tuple[str, str]]]:
    """Quarto's computeListingSort: None for its default, else (field, direction)s."""

    def one(value: Any) -> Optional[tuple[str, str]]:
        if not isinstance(value, str):
            return None
        parts = value.split(" ")
        return (parts[0], "asc" if len(parts) != 2 or parts[1] == "asc" else "desc")

    if raw is None or raw is True:
        return None
    if raw is False:
        return []
    if isinstance(raw, list):
        return [s for v in raw if (s := one(v)) is not None]
    s = one(raw)
    return [s] if s else None


def _contents(page: Any, spec: dict[str, Any], by_source: Mapping[str, Any]) -> list[Any]:
    """The pages a listing's ``contents`` names, from the listing page's folder; a
    folder is all below it; ``!`` excludes. In the order of the globs (Quarto's, which
    ``sort: false`` keeps), each one's in its sources' order."""
    contents = spec.get("contents", "*")
    globs = contents if isinstance(contents, list) else [contents]
    here = posixpath.dirname(page.source)
    include, exclude = [], []
    for glob in globs:
        if not isinstance(glob, str):
            continue
        negate = glob.startswith("!")
        glob = glob[1:] if negate else glob
        if glob.startswith("/"):
            path = glob.lstrip("/")
        elif here and any(s.startswith(posixpath.join(here, glob.rstrip("/")) + "/") for s in by_source):
            # a folder of the page's folder: all below it
            path = posixpath.join(here, glob.rstrip("/"))
        elif "/" not in glob.rstrip("/"):
            # as a .gitignore's: at any depth below the page's folder
            path = posixpath.join(here, "**", glob) if here else glob
        else:
            path = posixpath.normpath(posixpath.join(here, glob))
        if any(s.startswith(path + "/") for s in by_source):
            path += "/**"
        (exclude if negate else include).append(_glob_regex(path if "/" in path else "./" + path))
    out, seen = [], set()
    for regex in include:
        for source in sorted(by_source):
            if source == page.source or source in seen:
                continue
            candidate = source if "/" in source else "./" + source
            if regex.match(candidate) and not any(r.match(candidate) for r in exclude):
                seen.add(source)
                out.append(by_source[source])
    return out


def raw_items(page: Any, spec: dict[str, Any], by_source: Mapping[str, Any], resources: Sequence[str]) -> list[Item]:
    """The site's files (its resources, not pages) a listing's ``contents`` names, as
    Quarto lists a raw file: a link to it, its name and modification time."""
    fake = {r: None for r in resources if r not in by_source and not r.endswith((".yml", ".yaml"))}
    out = []
    contents = spec.get("contents", "*")
    globs = contents if isinstance(contents, list) else [contents]
    matched = _contents(page, {"contents": globs}, {r: r for r in fake})
    for rel in matched:
        path = Path(rel)
        mtime = path.stat().st_mtime_ns // 1_000_000
        values = {"path": "/" + rel, "filename": path.name, "file-modified": (datetime.fromtimestamp(mtime / 1000), mtime)}
        out.append(Item(values=values, url=rel, raw=True))
    return out


def yaml_items(page: Any, spec: dict[str, Any]) -> list[Item]:
    """The items of the YAML files a listing's ``contents`` names (Quarto's
    listItemFromMeta): each an entry of the file, its ``path`` a link as it is."""
    contents = spec.get("contents", [])
    globs = contents if isinstance(contents, list) else [contents]
    out = []
    for glob in globs:
        if not isinstance(glob, str) or glob.startswith("!") or not glob.endswith((".yml", ".yaml")):
            continue
        try:
            # inside the site's read roots, as every file a page names (para.trust)
            path = trust.readable(glob, page.path.parent)
        except trust.Outside as e:
            logger.warning("%s: listing: contents: %s: %s, left out", page.path, glob, e)
            continue
        if not path.is_file():
            continue
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        for meta in data if isinstance(data, list) else [data]:
            if not isinstance(meta, dict):
                continue
            values = dict(meta)
            if "author" in values and not isinstance(values["author"], list):
                values["author"] = [values["author"]]
            if "date" in values:
                values["date"] = _when(values["date"])
            out.append(Item(values=values, url=str(meta.get("path", "")), external=True))
    return out


def _order(items: list[Item], sort: list[tuple[str, str]]) -> list[Item]:
    """lodash's orderBy: by each field in turn, an item without the field last (first
    when descending), else stable."""

    def key_value(item: Item, name: str) -> Any:
        value = item.values.get(name)
        if isinstance(value, tuple):
            return value[1]
        return value

    out = list(items)
    for name, direction in reversed(sort):
        present = [i for i in out if key_value(i, name) is not None]
        missing = [i for i in out if key_value(i, name) is None]
        present.sort(key=lambda i: key_value(i, name), reverse=direction == "desc")
        out = (missing + present) if direction == "desc" else (present + missing)
    return out


def hydrate(listing: Listing) -> None:
    """Quarto's hydrateListing: the fields, the sort and filter fields, the page size."""
    spec, items, kind = listing.spec, listing.items, listing.type
    item_fields = [k for k in dict.fromkeys(k for i in items for k, v in i.values.items() if v is not None)]
    suggested = DEFAULT_FIELDS.get(kind, item_fields)
    fields = [f for f in suggested if f == "image" or f in item_fields] or item_fields
    if spec.get("categories") and kind in ("grid", "default") and "categories" not in fields:
        fields.append("categories")
    listing.fields = list(spec.get("fields", fields))
    listing.sort_fields = list(spec.get("sort-fields", suggested if kind in ("table", "custom") else DEFAULT_SORT_FIELDS))
    listing.display = {**DISPLAY_NAMES, **{str(k): str(v) for k, v in (spec.get("field-display-names") or {}).items()}}
    listing.filter_fields = list(spec.get("filter-fields", fields))
    listing.links = list(spec.get("field-links", ["title", "filename"] if kind == "table" else []))
    listing.page_size = int(spec.get("page-size", PAGE_SIZE.get(kind, 25)))
    sort_ui = spec.get("sort-ui", kind == "table")
    filter_ui = spec.get("filter-ui", kind == "table")
    if isinstance(sort_ui, list):
        listing.sort_fields = list(sort_ui)
    if isinstance(filter_ui, list):
        listing.filter_fields = list(filter_ui)
    listing.sort_ui, listing.filter_ui = bool(sort_ui), bool(filter_ui)
    sort = _sort(spec.get("sort"))
    if sort is None and "title" in fields:
        sort = [("order", "asc"), ("title", "asc")]
    if sort:
        listing.items = _order(items, sort)


def _use_sort_target(listing: Listing, name: str) -> bool:
    return name in listing.links or FIELD_TYPES.get(name) in ("date", "number", "minutes")


def _sortable(listing: Listing) -> list[tuple[str, str, str]]:
    """The sort menu's options: (data attribute, direction, words)."""
    out = []
    for name in listing.sort_fields:
        if name not in listing.fields:
            continue
        shown = listing.display.get(name, name)
        kind = FIELD_TYPES.get(name)
        if kind == "date":
            out += [(f"listing-{name}-sort", "asc", f"{shown} - {LANGUAGE['date-asc']}"), (f"listing-{name}-sort", "desc", f"{shown} - {LANGUAGE['date-desc']}")]
        elif kind in ("number", "minutes"):
            out += [(f"listing-{name}-sort", "asc", f"{shown} ({LANGUAGE['number-asc']})"), (f"listing-{name}-sort", "desc", f"{shown} ({LANGUAGE['number-desc']})")]
        else:
            out.append((f"listing-{name}-sort" if _use_sort_target(listing, name) else f"listing-{name}", "asc", shown))
    return out


def _b64(text: str) -> str:
    """Quarto's b64EncodeUnicode: btoa(encodeURIComponent(text))."""
    return base64.b64encode(quote(text, safe="-_.!~*'()").encode("ascii")).decode("ascii")


def _attrs(listing: Listing, item: Item, index: int) -> str:
    attrs = {"index": str(index)}
    if "categories" in item.values:
        attrs["categories"] = _b64(",".join(item.values["categories"]))
    for name in FIELD_TYPES:
        if name in item.values:
            value = item.values[name]
            if _use_sort_target(listing, name):
                attrs[f"listing-{name}-sort"] = "NaN" if value is None else str(value[1]) if isinstance(value, tuple) else _js_string(value)
    for name in listing.links:
        value = item.values.get(name)
        if value is not None and _use_sort_target(listing, name):
            attrs[f"listing-{name}-sort"] = html.escape(_js_string(value))
    return " ".join(f"data-{k}='{v}'" for k, v in attrs.items())


def _shown(listing: Listing, item: Item, name: str, date_format: Optional[str]) -> Any:
    """A field's value as the listing shows it (Quarto's reshaped record)."""
    value = item.values.get(name)
    kind = FIELD_TYPES.get(name)
    if kind == "date" and isinstance(value, tuple):
        when = value[0]
        fmt = date_format or ("M/D/YY, h:mm:ss A" if name == "file-modified" else "medium")
        return format_date(when.isoformat(), fmt)
    if kind == "minutes" and value:
        return LANGUAGE["minutes-compact"].format(int(value))
    if name == "word-count" and value is not None:
        return LANGUAGE["words"].format(f"{int(value):,}")
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return value


def _cell(listing: Listing, item: Item, name: str, href: str, date_format: Optional[str]) -> str:
    value = _shown(listing, item, name, date_format)
    if name == "description":
        text = _description(listing, item)
    else:
        # as Markdown, unescaped (as Quarto's templates write a value)
        text = _js_string(value) if value not in (None, "") else "&nbsp;"
    if name in listing.links:
        return f'<a href="{href}" class="{name} listing-{name}">{text}</a>'
    return f'<span class="listing-{name}">{text}</span>'


def custom_markdown(listing: Listing, root: str, date_format: Optional[str], render: Any) -> str:
    """A listing of a site's own template (``template``), as Quarto writes it: the
    filter and sort bar, the template's Markdown (``render``, the site's port of its EJS:
    items, metadataAttrs, b64encode), the pagination."""
    counter = iter(range(len(listing.items)))
    by_id = {}
    records = []
    for item in listing.items:
        record = dict(item.values)
        record["path"] = item.url if item.external else f"{root}/{item.url}"
        for name in FIELD_TYPES:
            if FIELD_TYPES[name] == "date" and isinstance(record.get(name), tuple):
                record[name] = _shown(listing, item, name, date_format)
        if isinstance(record.get("author"), list):
            record["author"] = ", ".join(str(a) for a in record["author"]) or None
        if "description" in record or not item.external:
            record["description"] = _description(listing, item) if item.values.get("description") is not None else None
        record = {k: v for k, v in record.items() if v is not None}
        by_id[id(record)] = item
        records.append(record)
    attrs = lambda record: _attrs(listing, by_id[id(record)], next(counter))
    body = render(records, attrs, _b64)
    body = re.sub(r"(\r\n|\r|\n){2,}", lambda m: m.group(1) * 2, body)
    filter_bar = filter_markdown(listing)
    end = f'```{{=html}}\n<div class="listing-no-matching d-none">{LANGUAGE["no-matches"]}</div>'
    if listing.page_size < len(listing.items):
        end += f'\n<nav id="{listing.id}-pagination" class="listing-pagination" aria-label="Page Navigation">\n<ul class="pagination"></ul>\n</nav>'
    return "\n".join([filter_bar, body, end + "\n```"])


def filter_markdown(listing: Listing) -> str:
    """Quarto's _filter.ejs.md: the sort menu and the filter box."""
    out = []
    sortable = _sortable(listing)
    if listing.sort_ui or listing.filter_ui:
        out.append("```{=html}\n<div class=\"listing-actions-group\">")
        if listing.sort_ui and sortable:
            out.append(
                '<div class="input-group input-group-sm quarto-listing-sort">\n<span class="input-group-text"><i class="bi bi-sort-down"></i></span>\n'
                f'<select id="listing-{listing.id}-sort" class="form-select" aria-label="{LANGUAGE["order-by"]}" '
                f"onChange=\"window['quarto-listings']['listing-{listing.id}'].sort(this.options[this.selectedIndex].value, {{ order: this.options[this.selectedIndex].getAttribute('data-direction')}})\">\n"
                f'<option value="" disabled="" selected="" hidden="">{LANGUAGE["order-by"]}</option>\n'
                f'<option value="index" data-direction="asc">{LANGUAGE["order-by-default"]}</option>'
            )
            for target, direction, words in sortable:
                out.append(f'<option value="{target}" data-direction="{direction}">\n{html.escape(words)}\n</option>')
            out.append("</select>\n</div>")
        if listing.filter_ui:
            out.append(
                '<div class="input-group input-group-sm quarto-listing-filter">\n<span class="input-group-text"><i class="bi bi-search"></i></span>\n'
                f'<input type="text" class="search form-control" placeholder="{LANGUAGE["filter"]}" />\n</div>'
            )
        out.append("</div>\n```\n")
    return "\n".join(out)


def _filter_actions(listing: Listing) -> list[str]:
    """The listing's filter box (filter-ui), as Quarto's _filter.ejs.md writes it."""
    if not listing.filter_ui:
        return []
    return [
        "```{=html}\n<div class=\"listing-actions-group\">",
        '<div class="input-group input-group-sm quarto-listing-filter">\n<span class="input-group-text"><i class="bi bi-search"></i></span>\n'
        f'<input type="text" class="search form-control" placeholder="{LANGUAGE["filter"]}" />\n</div>',
        "</div>\n```\n",
    ]


def table_markdown(listing: Listing, root: str, date_format: Optional[str]) -> str:
    """The table listing's Markdown, as Quarto's templates write it (_filter.ejs.md,
    listing-table.ejs.md, _pagination.ejs.md)."""
    out = []
    sortable = _sortable(listing)
    if listing.sort_ui or listing.filter_ui:
        out.append("```{=html}\n<div class=\"listing-actions-group\">")
        if listing.sort_ui and sortable:
            out.append(
                '<div class="input-group input-group-sm quarto-listing-sort">\n<span class="input-group-text"><i class="bi bi-sort-down"></i></span>\n'
                f'<select id="listing-{listing.id}-sort" class="form-select" aria-label="{LANGUAGE["order-by"]}" '
                f"onChange=\"window['quarto-listings']['listing-{listing.id}'].sort(this.options[this.selectedIndex].value, {{ order: this.options[this.selectedIndex].getAttribute('data-direction')}})\">\n"
                f'<option value="" disabled="" selected="" hidden="">{LANGUAGE["order-by"]}</option>\n'
                f'<option value="index" data-direction="asc">{LANGUAGE["order-by-default"]}</option>'
            )
            for target, direction, words in sortable:
                out.append(f'<option value="{target}" data-direction="{direction}">\n{html.escape(words)}\n</option>')
            out.append("</select>\n</div>")
        if listing.filter_ui:
            out.append(
                '<div class="input-group input-group-sm quarto-listing-filter">\n<span class="input-group-text"><i class="bi bi-search"></i></span>\n'
                f'<input type="text" class="search form-control" placeholder="{LANGUAGE["filter"]}" />\n</div>'
            )
        out.append("</div>\n```\n")
    sort_targets = {t for t, _, _ in sortable}
    head = []
    for name in listing.fields:
        shown = html.escape(listing.display.get(name, name))
        target = f"listing-{name}-sort" if _use_sort_target(listing, name) else f"listing-{name}"
        # Quarto's hasSort: the field, or its listing-name(-sort), among the sort menu's
        if listing.sort_ui and ({name, f"listing-{name}", f"listing-{name}-sort"} & sort_targets):
            head.append(
                f'<th>\n<a class="sort" data-sort="{target}" onclick="if (this.classList.contains(\'sort-asc\')) {{ this.classList.add(\'sort-desc\'); '
                f"this.classList.remove('sort-asc') }} else {{ this.classList.add('sort-asc'); this.classList.remove('sort-desc')}} return false;\">{shown}</a>\n</th>"
            )
        else:
            head.append(f"<th>\n{shown}\n</th>")
    html_block = ['<table class="quarto-listing-table table">\n<thead>\n<tr>\n' + "\n".join(head) + '\n</tr>\n</thead>\n<tbody class="list">']
    for n, item in enumerate(listing.items):
        href = f"{root}/{item.url}"
        html_block.append(f"<tr {_attrs(listing, item, n)}>\n```\n")
        cells = [f"<td>{_cell(listing, item, name, href, date_format)}</td>" for name in listing.fields]
        html_block.append("\n\n".join(cells) + "\n\n```{=html}\n</tr>")
    html_block.append("</tbody>\n</table>\n```")
    out.append("```{=html}\n" + "\n".join(html_block))
    out.append(f'```{{=html}}\n<div class="listing-no-matching d-none">{LANGUAGE["no-matches"]}</div>')
    if listing.page_size < len(listing.items):
        out.append(f'<nav id="{listing.id}-pagination" class="listing-pagination" aria-label="Page Navigation">\n<ul class="pagination"></ul>\n</nav>')
    out.append("```")
    return "\n".join(out)


DESCRIPTION = "<!-- desc(5A0113B34292)[max={max}]:{file} -->"
IMAGE = "<!-- img(9CEB782EFEE6)[progressive={progressive}, height={height}, lazy={lazy}]:{id}:{file} -->"
DESCRIPTION_RE = re.compile(r"<!-- desc\(5A0113B34292\)\[max=(.*?)\]:(.*?) -->")
IMAGE_RE = re.compile(r"<!-- img\(9CEB782EFEE6\)\[progressive=(.*?), height=(.*?), lazy=(.*?)\]:(.*?):(.*?) -->")
MAX_DESCRIPTION = 175


def _description(listing: Listing, item: Item) -> str:
    """An item's description, escaped, else Quarto's placeholder for the first
    paragraph of its page (filled in after the build: :func:`finish`)."""
    value = item.values.get("description")
    if value is not None and value is not PLACEHOLDER:
        return _js_string(value)
    return DESCRIPTION.format(max=int(listing.spec.get("max-description-length", MAX_DESCRIPTION)), file=item.url)


# a Markdown link (not an image's): its text
MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\([^)]*\)")


def default_markdown(listing: Listing, root: str, date_format: Optional[str]) -> str:
    """The default listing's Markdown, as Quarto's templates write it
    (listing-default.ejs.md, item-default.ejs.md, _pagination.ejs.md)."""
    fields = listing.fields
    align = str(listing.spec.get("image-align", "right"))
    known = {"title", "image", "image-alt", "date", "author", "subtitle", "description", "reading-time", "categories"}
    other = [f for f in fields if f not in known]
    out = [*_filter_actions(listing), "::: {.list .quarto-listing-default}\n"]
    for n, item in enumerate(listing.items):
        href = f"{root}/{item.url}"

        def text(value: Any) -> bool:
            return bool(value) and str(_js_string(value) if not isinstance(value, list) else ", ".join(value)).strip() != ""

        shown = {f: _shown(listing, item, f, date_format) for f in fields}
        has_meta = (
            ("date" in fields and text(shown.get("date")))
            or ("author" in fields and text(shown.get("author")))
            or ("reading-time" in fields and text(shown.get("reading-time")))
            or any(text(shown.get(f)) for f in other)
        )
        out.append(f"::: {{.quarto-post .image-{align} {_attrs(listing, item, n)}}}\n")
        if "image" in fields:
            image = item.values.get("image")
            if image:
                inner = f"<img loading='lazy' src=\"{html.escape(str(image))}\" class=\"thumbnail-image\"  >"
            else:
                inner = IMAGE.format(progressive="true" if n + 1 > listing.page_size else "false", height=listing.spec.get("image-height", ""), lazy="false" if listing.spec.get("image-lazy-loading") is False else "true", id=listing.id, file=item.url)
            out.append(f'```{{=html}}\n<div class="thumbnail"><a href="{href}" class="no-external-icon">\n{inner}\n</a></div>\n```\n')
        out.append("::: {.body}\n")
        if "title" in fields:
            out.append(f'<h3 class="no-anchor listing-title"><a href="{href}" class="no-external-icon">{_js_string(item.values.get("title") or "")}</a></h3>')
            if "subtitle" in fields and text(item.values.get("subtitle")):
                out.append(f'<div class="listing-subtitle"><a href="{href}" class="no-external-icon">{_js_string(item.values["subtitle"])}</a></div>')
            out.append("")
        if "categories" in fields and item.values.get("categories"):
            cats = "\n".join(
                f"<div class=\"listing-category\" onclick=\"window.quartoListingCategory('{_b64(c)}'); return false;\">{html.escape(c)}</div>" for c in item.values["categories"]
            )
            out.append(f'```{{=html}}\n<div class="listing-categories">\n{cats}\n</div>\n```\n')
        if "description" in fields:
            # (its own links are spans: it is a link itself, Quarto's)
            described = MD_LINK_RE.sub(r"[\1]{}", _description(listing, item))
            out.append(f'::: {{.listing-description}}\n\n```{{=html}}\n<a href="{href}" class="no-external-icon">\n```\n\n{described}\n\n```{{=html}}\n</a>\n```\n\n:::\n')
        out.append(":::\n\n::: {.metadata}\n")
        if has_meta:
            out.append(f'```{{=html}}\n<a href="{href}" class="no-external-icon">\n```\n')
        if "date" in fields and shown.get("date"):
            out.append(f'<div class="listing-date">{shown["date"]}</div>\n')
        if "author" in fields and shown.get("author"):
            out.append(f'<div class="listing-author">{shown["author"]}</div>\n')
        if "reading-time" in fields and shown.get("reading-time"):
            out.append(f'```{{=html}}\n<div class="listing-reading-time">{html.escape(str(shown["reading-time"]))}</div>\n```\n')
        for f in other:
            if shown.get(f) is not None:
                out.append(f'<div class="metadata-value listing-{f}">{_js_string(shown[f])}</div>\n')
        if has_meta:
            out.append("```{=html}\n</a>\n```\n")
        out.append(":::\n\n:::\n")
    out.append(":::\n")
    out.append(f'```{{=html}}\n<div class="listing-no-matching d-none">{LANGUAGE["no-matches"]}</div>')
    if listing.page_size < len(listing.items):
        out.append(f'<nav id="{listing.id}-pagination" class="listing-pagination" aria-label="Page Navigation">\n<ul class="pagination"></ul>\n</nav>')
    out.append("```")
    return "\n".join(out)


@functools.lru_cache(maxsize=None)
def _to_html(markdown: str) -> str:
    return subprocess.run(  # nosec
        ["pandoc", "--from=markdown", "--to=html", "--wrap=none", "--sandbox"], input=markdown, capture_output=True, text=True, check=True
    ).stdout


def script(listings: Sequence[Listing]) -> str:
    """Quarto's script for the page's listings (templateJsScript), in a script element."""
    parts = []
    for listing in listings:
        columns = [f"'listing-{f}'" for f in listing.fields] + ["{ data: ['index'] }", "{ data: ['categories'] }"]
        columns += [f"{{ data: ['listing-{f}-sort'] }}" for f in listing.sort_fields if _use_sort_target(listing, f)]
        pages = (
            f"page: {listing.page_size},\n    pagination: {{ item: \"<li class='page-item'><a class='page page-link' href='#'></a></li>\" }},"
            if len(listing.items) > listing.page_size
            else ""
        )
        search = "searchColumns: [" + ",".join(f'"listing-{f}"' for f in listing.filter_fields) + "],"
        parts.append(
            f"""
  window.document.addEventListener("DOMContentLoaded", function (_event) {{
    const listingTargetEl = window.document.querySelector('#listing-{listing.id} .list');
    if (!listingTargetEl) {{
      // No listing discovered, do not attach.
      return;
    }}

    const options = {{
      valueNames: [{",".join(columns)}],
      {pages}
      {search}
    }};

    window['quarto-listings'] = window['quarto-listings'] || {{}};
    window['quarto-listings']['listing-{listing.id}'] = new List('listing-{listing.id}', options);

    if (window['quarto-listing-loaded']) {{
      window['quarto-listing-loaded']();
    }}
  }});
  """
        )
    return "<script>\n" + "\n".join(parts) + "</script>"


def categories_html(listings: Sequence[Listing], style: str) -> str:
    """The margin's categories (Quarto's categorySidebar)."""
    counts: dict[str, int] = {}
    total = 0
    for listing in listings:
        total += len(listing.items)
        for item in listing.items:
            for category in item.values.get("categories", []):
                counts[category] = counts.get(category, 0) + 1

    def element(name: str, inner: str, value: str) -> str:
        return f'<div class="category" data-category="{_b64(value)}">{inner}</div>'

    def shown(name: str, count: int) -> str:
        if style == "category-cloud":
            return f'<span class="quarto-category-count category-cloud-{-(-count * 10 // total)}">{html.escape(name)}</span>'
        if style == "category-unnumbered":
            return html.escape(name)
        return f'{html.escape(name)} <span class="quarto-category-count">({count})</span>'

    out = [f'<h5 class="quarto-listing-category-title">{DISPLAY_NAMES["categories"]}</h5><div class="quarto-listing-category {style}">']
    if style == "category-default":
        out.append(element(LANGUAGE["category-all"], shown(LANGUAGE["category-all"], total), ""))
    for name in sorted(counts, key=lambda c: c.lower()):
        out.append(element(name, shown(name, counts[name]), name))
    out.append("</div>")
    return "".join(out)


def _template(page: Any, listing: Listing, config: Any) -> Any:
    """The site's port of a listing's EJS template: ``[theme.listing-templates]`` maps
    the template (from the site's folder) to ``file.py:function``, the site's own code
    (``[site] local-code``)."""
    import importlib.util

    name = posixpath.normpath(posixpath.join(posixpath.dirname(page.source), listing.spec["template"]))
    spec = getattr(config, "settings", {}).get("theme", {}).get("listing-templates", {}).get(name)
    if spec is None:
        return None
    if not config.settings.get("site", {}).get("local-code", False):
        raise ValueError(f"[theme.listing-templates] {name!r} is the site's own code: it runs only with [site] local-code = true")
    file, _, function = str(spec).partition(":")
    module_spec = importlib.util.spec_from_file_location(f"para_listing_template_{abs(hash(file))}", Path(file).resolve())
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return getattr(module, function or "render")


def site_hook(pages: Sequence[Any], config: Any) -> dict[str, Any]:
    """The listings of the site's pages: their variables, listings.json and Quarto's
    scripts (see the module's docstring)."""
    by_source = {p.source: p for p in pages}
    by_url = {p.url: p for p in pages}
    # the site's files that are not pages ([resources] globs), which a listing may name
    resources = sorted(
        {p.as_posix() for g in getattr(config, "settings", {}).get("resources", {}).get("globs", []) for p in Path(".").glob(g) if p.is_file()}
    )
    finishing: list[str] = []
    feeds: list[tuple[Any, Listing, Any]] = []
    items: dict[str, Optional[Item]] = {}
    site_dir = Path(".")
    date_format = config.theme_vars.get("date-format")
    out: dict[str, Any] = {"pages": {}, "files": {}}
    index = []
    for page in sorted(pages, key=lambda p: p.source):
        if page.path.suffix not in (".md", ".qmd"):
            continue
        front, _ = split_front_matter(page.path.read_text(encoding="utf-8"))
        if front is None or not re.search(r"^listing\s*:", front, re.M):
            continue
        spec = _yaml(front).get("listing")
        listings = []
        feed_link = ""
        for one in _listings(spec):
            kind = "custom" if isinstance(one.get("template"), str) else str(one.get("type", "default"))
            listing = Listing(id=str(one["id"]), type=kind, spec=one)
            for other in _contents(page, one, by_source):
                # (a draft is in no listing: [site] draft-mode = "unlinked")
                if getattr(other, "draft", False):
                    continue
                # the listing's exclude: a page whose front matter has each of its values
                exclude = one.get("exclude")
                if isinstance(exclude, dict) and exclude and other.path.suffix in (".md", ".qmd"):
                    meta = _yaml(split_front_matter(other.path.read_text(encoding="utf-8"))[0])
                    if all(meta.get(k) == v for k, v in exclude.items()):
                        continue
                if other.source not in items:
                    items[other.source] = read_item(other, site_dir)
                if items[other.source] is not None:
                    listing.items.append(items[other.source])
            listing.items += raw_items(page, one, by_source, resources)
            listing.items += yaml_items(page, one)
            hydrate(listing)
            listings.append(listing)
            if one.get("feed"):
                feeds.append((page, listing, one["feed"]))
                # (its link in the listing page's head)
                stem_name = posixpath.basename(posixpath.splitext(page.url)[0])
                title = str(config.localized(config.blog_title, config.default_lang) or "")
                feed_link = f'<link rel="alternate" type="application/rss+xml" title="{html.escape(title)}" href="{html.escape(stem_name)}.xml" data-external="1" />'

        if not listings:
            continue
        depth = page.url.count("/")
        root = "." if depth == 0 else "/".join([".."] * depth)
        rendered = {}
        variables_extra: dict[str, str] = {}
        for listing in listings:
            fmt = listing.spec.get("date-format", date_format)
            fmt = str(fmt) if fmt else None
            if listing.type == "table":
                markdown = table_markdown(listing, root, fmt)
            elif listing.type == "default":
                markdown = default_markdown(listing, root, fmt)
            elif listing.type == "custom" and (render := _template(page, listing, config)) is not None:
                markdown = custom_markdown(listing, root, fmt, render)
            else:
                continue
            rendered[listing.id] = {"type": listing.type, "html": _to_html(markdown)}
            if DESCRIPTION_RE.search(rendered[listing.id]["html"]) or IMAGE_RE.search(rendered[listing.id]["html"]):
                # filled in from the listed pages' output: rendered again when they change
                listed = sorted({item.url for item in listing.items})
                digest = hashlib.sha256("\0".join(by_url[u].path.read_text(encoding="utf-8") for u in listed if u in by_url).encode("utf-8")).hexdigest()
                variables_extra[listing.id] = digest
                finishing.append(page.url)
        variables: dict[str, Any] = {
            "quarto-listing": True,
            "quarto-listings": rendered,
            "quarto-listing-script": script(listings),
        }
        if variables_extra:
            variables["quarto-listing-sources"] = dict(variables_extra)
        categories = next((one.spec["categories"] for one in listings if "categories" in one.spec), False)
        if categories:
            style = {"unnumbered": "category-unnumbered", "cloud": "category-cloud"}.get(categories, "category-default") if isinstance(categories, str) else "category-default"
            variables["quarto-listing-margin"] = categories_html(listings, style)
        if feed_link:
            variables["quarto-feed-link"] = feed_link
        out["pages"][page.source] = variables
        seen, hrefs = set(), []
        for listing in listings:
            for item in listing.items:
                if item.external or item.raw:
                    continue
                if item.values["path"] not in seen:
                    seen.add(item.values["path"])
                    hrefs.append("/" + item.url)
        index.append({"listing": "/" + page.url, "items": hrefs})
    # a listing's feed (Quarto's listing feed: an RSS of its newest items, in full), its
    # file claimed now and written once every page is
    made = []
    if feeds and getattr(config, "site_url", None):
        for page, listing, spec in feeds:
            stem = posixpath.splitext(page.url)[0]
            out["files"][stem + ".xml"] = ""
            made.append(functools.partial(write_feed, page, listing, spec, config))
    if finishing or made:
        steps = ([functools.partial(finish, sorted(set(finishing)))] if finishing else []) + made
        out["finish"] = lambda output_dir: [step(output_dir) for step in steps]
    out["files"].update(aliases(pages))
    # the pages whose own source has raw HTML tables, which Quarto reads as tables (its
    # flags, before any filter: a table a filter makes is left as it is)
    from . import preprocess

    for page in pages:
        if page.path.suffix not in (".md", ".qmd", ".ipynb"):
            continue
        made = preprocess(page.path.read_text(encoding="utf-8"), page.path)
        if RAW_TABLE_START.search(made[0] if isinstance(made, tuple) else made):
            out["pages"].setdefault(page.source, {})["quarto-raw-tables"] = True
    # an about page's image (about: image:, Quarto's), copied as it is
    for page in pages:
        if page.path.suffix not in (".md", ".qmd"):
            continue
        front = split_front_matter(page.path.read_text(encoding="utf-8"))[0]
        if front is None or not re.search(r"^about\s*:", front, re.M):
            continue
        about = _yaml(front).get("about")
        image = about.get("image") if isinstance(about, dict) else None
        if isinstance(image, str) and not re.match(r"^[a-z][a-z0-9+.-]*:|/", image):
            try:
                source = trust.readable(image, page.path.parent)
            except trust.Outside as e:
                logger.warning("%s: about: image: %s: %s, left out", page.path, image, e)
                continue
            if source.is_file():
                rel = posixpath.normpath(posixpath.join(posixpath.dirname(page.url), image))
                out["files"][rel] = source.read_bytes()
    # the drafts ([site] draft-mode = "unlinked"): a link to one is its text alone (Quarto's)
    drafts = sorted(p.url for p in pages if getattr(p, "draft", False))
    if drafts:
        for page in pages:
            variables = out["pages"].setdefault(page.source, {})
            variables["quarto-drafts"] = drafts
            variables["quarto-page-url"] = page.url
    # each page's source (which its filters' warnings name), and the site's URL for its
    # repo actions and open-graph tags
    theme_vars = config.theme_vars
    social = theme_vars.get("repo-url") or theme_vars.get("open-graph")
    for page in pages:
        variables = out["pages"].setdefault(page.source, {})
        variables["quarto-source"] = page.source
        if social and config.site_url:
            variables["quarto-site-url"] = str(config.site_url)
    # Quarto's sitemap and robots.txt, for a site with a URL ([site] url, its site-url),
    # and its links to the site's URL internal
    if config.site_url:
        out["files"].update(sitemap(pages, str(config.site_url)))
        # (para.site ends the URL with a slash; site-url as written, theme variable site-url,
        # else without one)
        written = str(config.theme_vars.get("site-url") or "") or str(config.site_url).rstrip("/")
        pattern = written.replace(".", "\\.").replace("/", "\\/")
        for page in pages:
            out["pages"].setdefault(page.source, {})["quarto-site-url-regex"] = pattern
    # reveal.js, its plugins and Quarto's scripts of a deck, in a site with one
    if any(p.path.suffix in (".md", ".qmd") and REVEALJS.search(split_front_matter(p.path.read_text(encoding="utf-8"))[0] or "") for p in pages):
        for lib in sorted(REVEALJS_LIBS.rglob("*")):
            if lib.is_file():
                out["files"][f"site_libs/{lib.relative_to(REVEALJS_LIBS).as_posix()}"] = lib.read_bytes()
    # mermaid's scripts, in a site with a mermaid cell
    if any(p.path.suffix in (".md", ".qmd") and MERMAID.search(p.path.read_text(encoding="utf-8")) for p in pages):
        for lib in sorted(DIAGRAM_LIBS.rglob("*")):
            if lib.is_file():
                out["files"][f"site_libs/{lib.relative_to(DIAGRAM_LIBS).as_posix()}"] = lib.read_bytes()
    if index:
        out["files"]["listings.json"] = json.dumps(index, indent=2, ensure_ascii=False)
        for lib in sorted(LIBS.rglob("*")):
            if lib.is_file():
                out["files"][f"site_libs/{lib.relative_to(LIBS).as_posix()}"] = lib.read_bytes()
    return out


# -- after the build: what Quarto reads of the listed pages' output (completeListingItems)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _parse(path: Path) -> Any:
    """A page of the output (well-formed XHTML), its elements' names without the
    namespace."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(path.read_bytes())
    except ET.ParseError as e:
        raise ValueError(f"{path}: a listing reads this page, which is not well-formed ({e}): its source's raw HTML?") from e
    for el in root.iter():
        el.tag = _local(el.tag)
    return root


def _parents(root: Any) -> dict[Any, Any]:
    return {child: parent for parent in root.iter() for child in parent}


def _remove(root: Any, test: Any) -> None:
    """Remove the elements ``test`` picks (their tail text stays)."""
    parents = _parents(root)
    for el in [e for e in root.iter() if test(e)]:
        parent = parents.get(el)
        if parent is None:
            continue
        index = list(parent).index(el)
        if el.tail:
            if index > 0:
                prev = parent[index - 1]
                prev.tail = (prev.tail or "") + el.tail
            else:
                parent.text = (parent.text or "") + el.tail
        parent.remove(el)


def _unwrap(root: Any, name: str) -> None:
    """Replace each element ``name`` with its content."""
    while True:
        parents = _parents(root)
        el = next((e for e in root.iter() if e.tag == name and e in parents), None)
        if el is None:
            return
        parent = parents[el]
        index = list(parent).index(el)
        before = el.text or ""
        if index > 0:
            parent[index - 1].tail = (parent[index - 1].tail or "") + before
        else:
            parent.text = (parent.text or "") + before
        children = list(el)
        for offset, child in enumerate(children):
            parent.insert(index + offset, child)
        tail = el.tail or ""
        if children:
            children[-1].tail = (children[-1].tail or "") + tail
        elif index > 0:
            parent[index - 1].tail = (parent[index - 1].tail or "") + tail
        else:
            parent.text = (parent.text or "") + tail
        parent.remove(el)


def truncate_text(text: str, length: int) -> str:
    """Quarto's truncateText at a space."""
    if len(text) < length:
        return text
    text = text[:length][:-1]
    space = text.rfind(" ")
    if space > 0:
        text = text[:space]
    if text[-1:] in (",", "/", ":"):
        text = text[:-1]
    return text + "\u2026"


def _truncate(el: Any, max_length: int) -> None:
    """Quarto's truncateNode: text past ``max_length`` characters dropped, the text
    node that crosses it cut at a space."""
    if max_length < 0:
        return
    count = [0]

    def text(value: Optional[str]) -> Optional[str]:
        if not value:
            return value
        n = len(value)
        if count[0] > max_length:
            value = ""
        elif count[0] + n > max_length:
            value = truncate_text(value, max_length - count[0])
        count[0] += n
        return value

    def walk(node: Any) -> None:
        node.text = text(node.text)
        for child in node:
            walk(child)
            child.tail = text(child.tail)

    walk(el)


VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


def _outer(el: Any) -> str:
    """An element as XHTML that HTML parsers read the same: void elements closed with
    ``/>``, the others with their end tag."""
    attrs = "".join(f' {_local(k)}="{html.escape(v)}"' for k, v in el.attrib.items())
    if el.tag in VOID:
        return f"<{el.tag}{attrs} />" + html.escape(el.tail or "", quote=False)
    return f"<{el.tag}{attrs}>{_inner(el)}</{el.tag}>" + html.escape(el.tail or "", quote=False)


def _inner(el: Any) -> str:
    return html.escape(el.text or "", quote=False) + "".join(_outer(child) for child in el)


def read_rendered(path: Path, max_length: int, images: bool) -> tuple[Optional[str], Optional[dict[str, str]]]:
    """Of a page of the output: its first paragraph's HTML (links unwrapped, images
    out, truncated), and its preview image (src, alt) — Quarto's readRenderedContents."""
    root = _parse(path)
    preview = None
    main = next((e for e in root.iter("main") if "content" in e.get("class", "").split()), None)
    _remove(root, lambda e: e.get("id") == "title-block-header" or e.tag == "nav")
    _remove(root, lambda e: e.get("aria-hidden") == "true" or (e.tag == "button" and "code-copy-button" in e.get("class", "").split()))
    for e in root.iter():
        e.attrib.pop("role", None)
    if images:
        imgs = list(root.iter("img"))
        named = re.compile(r"(.*?(?:preview|feature|cover|thumbnail).*?(?:\.png|\.gif|\.jpg|\.jpeg|\.webp|\.svg))", re.I)
        pick = next((i for i in imgs if "preview-image" in i.get("class", "").split()), None)
        pick = pick or next((i for i in imgs if (src := i.get("src")) and not src.startswith("data:") and named.match(src)), None)
        if pick is None and main is not None:
            pick = next((i for i in main.iter("img") if (src := i.get("src")) and not src.startswith(("http:", "https:"))), None)
        if pick is not None:
            preview = {"src": pick.get("src", ""), "alt": pick.get("alt", ""), "title": pick.get("title", "")}
    else:
        _remove(root, lambda e: e.tag == "img")
    _unwrap(root, "a")
    if main is None:
        return None, preview
    for p in main.iter("p"):
        _truncate(p, max_length)
        if inner := _inner(p):
            return inner, preview
    return None, preview


def finish(pages: Sequence[str], output_dir: Path) -> None:
    """Fill in the listings' placeholders of ``pages`` (their URLs) from the listed
    pages' output: the description, a page's first paragraph; the thumbnail, its preview
    image or an empty one."""
    for url in pages:
        path = output_dir / url
        text = path.read_text(encoding="utf-8")
        new = text

        def description(match: re.Match[str]) -> str:
            target = output_dir / match.group(2)
            if not target.exists():
                return ""
            return read_rendered(target, int(match.group(1)), images=False)[0] or ""

        new = DESCRIPTION_RE.sub(description, new)
        while (match := IMAGE_RE.search(new)) is not None:
            placeholder, height = match.group(0), match.group(2)
            target = output_dir / match.group(5)
            preview = read_rendered(target, -1, images=True)[1] if target.exists() else None
            if preview is not None:
                src = posixpath.relpath(posixpath.normpath(posixpath.join(posixpath.dirname(match.group(5)), preview["src"])), posixpath.dirname(url) or ".")
                lazy = "" if match.group(3) == "false" else "loading='lazy' "
                style = f'style="height: {height};" ' if height else ""
                alt = f'alt="{html.escape(preview["alt"])}" ' if preview["alt"] else ""
                img = f'<p class="card-img-top"><img {lazy}src="{html.escape(src)}" {alt}{style}class="thumbnail-image card-img"/></p>'
                new = new.replace(placeholder, img, 1)
                continue
            empty = f'<div class="listing-item-img-placeholder card-img-top" {f"style=\"height: {height};\"" if height else ""}>&#160;</div>'
            linked = re.compile(r"<a\b([^>]*)>(\s*)" + re.escape(placeholder) + r"(\s*)</a>")
            if (m := linked.search(new)) is not None:
                attrs = m.group(1)
                attrs += "" if re.search(r"\saria-hidden=", attrs) else ' aria-hidden="true"'
                attrs += "" if re.search(r"\stabindex=", attrs) else ' tabindex="-1"'
                new = new.replace(m.group(0), f"<a{attrs}>{m.group(2)}{empty}{m.group(3)}</a>", 1)
            else:
                new = new.replace(placeholder, empty, 1)
        if new != text:
            path.write_text(new, encoding="utf-8")


RAW_TABLE_START = re.compile(r"<table\b", re.I)

REDIRECT = """<html xmlns="http://www.w3.org/1999/xhtml">
<head>
  <title>Redirect</title>
  <script type="text/javascript">
    var redirects = {redirects};
    var hash = window.location.hash.startsWith('#') ? window.location.hash.slice(1) : window.location.hash;
    var redirect = redirects[hash] || redirects[""] || "/";
    window.document.title = 'Redirect to  ' +  redirect;
    if (!redirects[hash]) {{
      redirect = redirect + window.location.hash;
    }}
    redirect = redirect + window.location.search;
    window.location.replace(redirect);
  </script>
</head>
<body>
</body>
</html>"""


def aliases(pages: Sequence[Any]) -> dict[str, str]:
    """Quarto's aliases: for each of a page's ``aliases`` (from its folder, or from the
    site's root with /; a folder's is its index.html; #hash, a section), a page there
    that redirects to it, but where a page is."""
    targets: dict[str, list[tuple[str, str]]] = {}
    for page in sorted(pages, key=lambda p: p.source):
        if page.path.suffix not in (".md", ".qmd"):
            continue
        front, _ = split_front_matter(page.path.read_text(encoding="utf-8"))
        if front is None or not re.search(r"^aliases\s*:", front, re.M):
            continue
        names = _yaml(front).get("aliases")
        for alias in names if isinstance(names, list) else []:
            href, _, anchor = str(alias).partition("#")
            if href.endswith("/"):
                href += "index.html"
            elif not posixpath.splitext(href)[1]:
                href += "/index.html"
            target = href[1:] if href.startswith("/") else posixpath.normpath(posixpath.join(posixpath.dirname(page.url), href))
            targets.setdefault(target, []).append((page.url, anchor))
    urls = {p.url for p in pages}
    files = {}
    for target, links in targets.items():
        if target in urls:
            continue
        redirects = {anchor: posixpath.relpath(url, posixpath.dirname(target) or ".") for url, anchor in links}
        files[target] = REDIRECT.format(redirects=json.dumps(redirects, ensure_ascii=False, separators=(",", ":"))) + "\n"
    return files


def sitemap(pages: Sequence[Any], site_url: str) -> dict[str, str]:
    """Quarto's sitemap.xml (each page's URL, and its source's modification time) and
    robots.txt (unless the site has its own); the pages in their sources' order."""
    base = site_url if site_url.endswith("/") else site_url + "/"
    entries = []
    for page in sorted(pages, key=lambda p: p.source):
        meta = _yaml(split_front_matter(page.path.read_text(encoding="utf-8"))[0]) if page.path.suffix in (".md", ".qmd") else {}
        # (nor the 404 page, as Quarto's)
        if meta.get("draft") or page.url == "404.html":
            continue
        mtime = page.path.stat().st_mtime_ns // 1_000_000
        when = datetime.fromtimestamp(mtime / 1000, tz=timezone.utc)
        lastmod = when.strftime("%Y-%m-%dT%H:%M:%S.") + f"{mtime % 1000:03d}Z"
        # (each of its HTML outputs: a talk's deck and its article)
        urls = [page.url, *(u for u in getattr(page, "outputs", ()) if u.endswith(".html") and u != page.url)]
        for url in urls:
            loc = html.escape(html.escape(base + url))
            entries.append(f"  <url>\n    <loc>{loc}</loc>\n    <lastmod>{lastmod}</lastmod>\n  </url>\n")
    files = {"sitemap.xml": '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(entries) + "</urlset>\n"}
    if not Path("robots.txt").is_file():
        files["robots.txt"] = f"Sitemap: {base}sitemap.xml\n"
    return files


# -- a listing's feed


MAIN_RE = re.compile(r'<main\b[^>]*id="quarto-document-content"[^>]*>(.*)</main>', re.S)
TITLE_BLOCK_RE = re.compile(r'<header id="title-block-header".*?</header>', re.S)
URL_ATTR_RE = re.compile(r'(\s(?:href|src)=")([^"#][^"]*)"')


def write_feed(page: Any, listing: Listing, spec: Any, config: Any, output_dir: Path) -> None:
    """Quarto's RSS feed of a listing (``feed: true``, or its options): its newest items
    (``items``, 20), each in full (its page's content without the title block, links from
    the site's URL) and with its front matter's image, at the listing page's name with
    ``.xml``."""
    from email.utils import format_datetime
    from urllib.parse import urljoin

    options = spec if isinstance(spec, dict) else {}
    count = int(options.get("items", 20))
    base = str(config.site_url)
    base = base if base.endswith("/") else base + "/"
    stem = posixpath.splitext(page.url)[0]
    theme_vars = getattr(config, "theme_vars", {}) or {}
    title = html.escape(str(config.localized(config.blog_title, config.default_lang) or ""), quote=False)
    description = html.escape(str(theme_vars.get("site-description") or ""), quote=False)
    items, newest = [], None
    for item in [i for i in listing.items if not i.external and not i.raw][:count]:
        # (a folder's index page as its folder, Quarto's)
        url = base + (item.url[: -len("index.html")] if posixpath.basename(item.url) == "index.html" else item.url)
        when = item.values.get("date")
        # (the date's local midnight, in GMT: Quarto's)
        pub = format_datetime(datetime.fromtimestamp(when[1] / 1000, tz=timezone.utc), usegmt=True) if when else None
        newest = newest or pub
        content = ""
        target = output_dir / item.url
        if target.exists():
            m = MAIN_RE.search(target.read_text(encoding="utf-8"))
            if m:
                content = TITLE_BLOCK_RE.sub("", m.group(1), count=1)
                content = URL_ATTR_RE.sub(lambda u: u.group(1) + html.escape(urljoin(url, html.unescape(u.group(2)))) + '"', content)
        # (its title as Markdown makes it: smart quotes)
        from . import _plain_markdown

        title_text = _plain_markdown(str(item.values.get("title") or "")) if item.values.get("title") else ""
        parts = [f"<item>\n  <title>{html.escape(title_text, quote=False)}</title>\n"]
        for author in item.values.get("author") or []:
            parts.append(f"  <dc:creator>{html.escape(str(author), quote=False)}</dc:creator>\n")
        parts.append(f"  <link>{html.escape(url, quote=False)}</link>\n")
        parts.append(f"  <description><![CDATA[ {content.replace(']]>', ']]]]><![CDATA[>')} ]]></description>\n")
        for category in item.values.get("categories") or []:
            parts.append(f"  <category>{html.escape(str(category), quote=False)}</category>\n")
        parts.append(f"  <guid>{html.escape(url, quote=False)}</guid>\n")
        if pub:
            parts.append(f"  <pubDate>{pub}</pubDate>\n")
        # its front matter's image, as Quarto's media:content: 144 wide where its size is known
        image = item.values.get("image")
        if isinstance(image, str) and image and not re.match(r"^[a-z][a-z0-9+.-]*:|/", image):
            from . import _image_size

            rel = posixpath.normpath(posixpath.join(posixpath.dirname(item.url), image))
            kind = mimetypes.guess_type(rel)[0]
            size = _image_size(output_dir / rel) or _image_size(Path(rel))
            scaled = f' height="{round(144 * size[1] / size[0])}" width="144"' if size and size[0] else ""
            if kind:
                parts.append(f'  <media:content url="{html.escape(base + quote(rel))}" medium="image" type="{kind}"{scaled}/>\n')
        parts.append("</item>\n")
        items.append("".join(parts))
    head = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss  xmlns:atom="http://www.w3.org/2005/Atom" \n      xmlns:media="http://search.yahoo.com/mrss/" \n'
        '      xmlns:content="http://purl.org/rss/1.0/modules/content/" \n      xmlns:dc="http://purl.org/dc/elements/1.1/" \n'
        '      version="2.0">\n<channel>\n'
        f"<title>{title}</title>\n<link>{html.escape(base, quote=False)}</link>\n"
        f'<atom:link href="{html.escape(base + stem + ".xml")}" rel="self" type="application/rss+xml"/>\n'
        f"<description>{description}</description>\n<generator>para.site</generator>\n"
        + (f"<lastBuildDate>{newest}</lastBuildDate>\n" if newest else "")
    )
    (output_dir / (stem + ".xml")).write_text(head + "".join(items) + "</channel>\n</rss>\n", encoding="utf-8")
