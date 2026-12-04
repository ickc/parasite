from __future__ import annotations

from types import SimpleNamespace

import panflute as pf

from para.navigation import linked_targets, page_metadata, resolve, rewrite_links, source_target

URLS = {"index.md": "index.html", "a/b.md": "a/b.html", "a/c.md": "a/c.html", "d/index.md": "d/"}


def test_source_target():
    assert source_target("a/b.md", "c.md#x", URLS) == ("a/c.html", "x")
    assert source_target("a/b.md", "../index.md", URLS) == ("index.html", "")
    assert source_target("a/b.md", "/d/index.md", URLS) == ("d/", "")
    assert source_target("a/b.md", "https://e.org/a/c.md", URLS) is None
    assert source_target("a/b.md", "#x", URLS) is None
    assert source_target("a/b.md", "c.pdf", URLS) is None


def test_rewrite_links():
    doc = pf.Doc(pf.Para(pf.Link(pf.Str("c"), url="c.md#x"), pf.Link(pf.Str("p"), url="p.pdf")))
    rewrite_links(doc, "a/b.md", "..", URLS)
    links = [e.url for e in doc.content[0].content]
    assert links == ["../a/c.html#x", "p.pdf"]
    record = SimpleNamespace(source="a/b.md", links=("c.md#x", "p.pdf", "../index.md"))
    assert linked_targets(record, URLS) == ["a/c.html", "index.html"]


def records():
    return {
        source: SimpleNamespace(source=source, url=url, title=None if source == "a/c.md" else source.upper())
        for source, url in URLS.items()
    }


def test_sidebar():
    items = resolve(
        [
            {"href": "index.md", "text": "Home"},
            {"section": "A", "contents": [{"auto": "a/*.md"}]},
            "d/index.md",
            {"href": "https://e.org", "text": "E"},
        ],
        records(),
    )
    meta = page_metadata(items, "a/c.html", "..")
    kinds = [("link" if e["link"] else "start" if e["start"] else "end", e["text"]) for e in meta["sidebar"]]
    assert kinds == [("link", "Home"), ("start", "A"), ("link", "A/B.MD"), ("link", "c"), ("end", "A"), ("link", "D/INDEX.MD"), ("link", "E")]
    entries = meta["sidebar"]
    assert entries[3]["href"] == "../a/c.html" and entries[3]["active"]
    assert entries[6]["href"] == "https://e.org" and not entries[6]["active"]
    # every entry has every key: templates cannot fall back to an outer one
    assert all(set(e) == set(entries[0]) for e in entries)
    assert entries[1]["expanded"] and entries[1]["id"] == "1"
    # a section without a link leads to its first page
    assert meta["breadcrumbs"] == [{"text": "A", "href": "../a/b.html"}, {"text": "c", "href": "../a/c.html"}]
    assert meta["prev"] == {"text": "A/B.MD", "href": "../a/b.html"}
    assert meta["next"] == {"text": "D/INDEX.MD", "href": "../d/"}
    first = page_metadata(items, "index.html", ".")
    assert "prev" not in first and first["next"]["href"] == "./a/b.html"
