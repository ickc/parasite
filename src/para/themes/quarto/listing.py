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
import calendar
import functools
import html
import json
import posixpath
import re
import subprocess  # nosec
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import quote

from ...navigation import _glob_regex, extract_heading, split_front_matter
from . import format_date

if TYPE_CHECKING:
    from typing import Mapping, Sequence

HERE = Path(__file__).parent
LIBS = HERE / "listing_libs"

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


@dataclass
class Item:
    """A listed page: its front matter's values, and what Quarto adds."""

    values: dict[str, Any]
    # its output, from the site's root
    url: str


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
    milliseconds since the epoch. A YAML date is midnight UTC (js-yaml's), a string's
    date midnight local time."""
    if isinstance(value, datetime):
        return value, int(value.timestamp() * 1000)
    if isinstance(value, date):
        ms = calendar.timegm(value.timetuple()) * 1000
        return datetime.fromtimestamp(ms / 1000), ms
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
    if description is not None:
        values["description"] = description
    values["filename"] = posixpath.basename(page.source)
    mtime = page.path.stat().st_mtime_ns // 1_000_000
    values["file-modified"] = (datetime.fromtimestamp(mtime / 1000), mtime)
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
    folder is all below it; ``!`` excludes."""
    contents = spec.get("contents", "*")
    globs = contents if isinstance(contents, list) else [contents]
    here = posixpath.dirname(page.source)
    include, exclude = [], []
    for glob in globs:
        if not isinstance(glob, str):
            continue
        negate = glob.startswith("!")
        glob = glob[1:] if negate else glob
        path = glob.lstrip("/") if glob.startswith("/") else posixpath.normpath(posixpath.join(here, glob))
        if any(s.startswith(path + "/") for s in by_source):
            path += "/**"
        (exclude if negate else include).append(_glob_regex(path if "/" in path else "./" + path))
    out = []
    for source in sorted(by_source):
        if source == page.source:
            continue
        candidate = source if "/" in source else "./" + source
        if any(r.match(candidate) for r in include) and not any(r.match(candidate) for r in exclude):
            out.append(by_source[source])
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
    listing.sort_fields = list(spec.get("sort-fields", suggested if kind == "table" else DEFAULT_SORT_FIELDS))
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
        shown = DISPLAY_NAMES.get(name, name)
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
    text = html.escape(_js_string(value)) if value not in (None, "") else "&nbsp;"
    if name in listing.links:
        return f'<a href="{href}" class="{name} listing-{name}">{text}</a>'
    return f'<span class="listing-{name}">{text}</span>'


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
        shown = html.escape(DISPLAY_NAMES.get(name, name))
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


@functools.lru_cache(maxsize=None)
def _to_html(markdown: str) -> str:
    return subprocess.run(  # nosec
        ["pandoc", "--from=markdown", "--to=html", "--wrap=none"], input=markdown, capture_output=True, text=True, check=True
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


def site_hook(pages: Sequence[Any], config: Any) -> dict[str, Any]:
    """The listings of the site's pages: their variables, listings.json and Quarto's
    scripts (see the module's docstring)."""
    by_source = {p.source: p for p in pages}
    items: dict[str, Optional[Item]] = {}
    site_dir = Path(".")
    date_format = config.theme_vars.get("date-format")
    out: dict[str, Any] = {"pages": {}, "files": {}}
    index = []
    for page in sorted(pages, key=lambda p: p.source):
        if page.path.suffix != ".md":
            continue
        front, _ = split_front_matter(page.path.read_text(encoding="utf-8"))
        if front is None or not re.search(r"^listing\s*:", front, re.M):
            continue
        spec = _yaml(front).get("listing")
        listings = []
        for one in _listings(spec):
            listing = Listing(id=str(one["id"]), type=str(one.get("type", "default")), spec=one)
            for other in _contents(page, one, by_source):
                if other.source not in items:
                    items[other.source] = read_item(other, site_dir)
                if items[other.source] is not None:
                    listing.items.append(items[other.source])
            hydrate(listing)
            listings.append(listing)
        if not listings:
            continue
        depth = page.url.count("/")
        root = "." if depth == 0 else "/".join([".."] * depth)
        rendered = {}
        for listing in listings:
            if listing.type != "table":
                continue
            fmt = listing.spec.get("date-format", date_format)
            rendered[listing.id] = {"type": listing.type, "html": _to_html(table_markdown(listing, root, str(fmt) if fmt else None))}
        variables: dict[str, Any] = {
            "quarto-listing": True,
            "quarto-listings": rendered,
            "quarto-listing-script": script(listings),
        }
        categories = next((one.spec["categories"] for one in listings if "categories" in one.spec), False)
        if categories:
            style = {"unnumbered": "category-unnumbered", "cloud": "category-cloud"}.get(categories, "category-default") if isinstance(categories, str) else "category-default"
            variables["quarto-listing-margin"] = categories_html(listings, style)
        out["pages"][page.source] = variables
        seen, hrefs = set(), []
        for listing in listings:
            for item in listing.items:
                if item.values["path"] not in seen:
                    seen.add(item.values["path"])
                    hrefs.append("/" + item.url)
        index.append({"listing": "/" + page.url, "items": hrefs})
    if index:
        out["files"]["listings.json"] = json.dumps(index, indent=2, ensure_ascii=False)
        for lib in sorted(LIBS.rglob("*")):
            if lib.is_file():
                out["files"][f"site_libs/{lib.relative_to(LIBS).as_posix()}"] = lib.read_bytes()
    return out
