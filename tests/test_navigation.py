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
    assert kinds == [("link", "Home"), ("start", "A"), ("link", "A/B.MD"), ("link", "C"), ("end", "A"), ("link", "D/INDEX.MD"), ("link", "E")]
    entries = meta["sidebar"]
    assert entries[3]["href"] == "../a/c.html" and entries[3]["active"]
    assert entries[6]["href"] == "https://e.org" and not entries[6]["active"]
    # every entry has every key: templates cannot fall back to an outer one
    assert all(set(e) == set(entries[0]) for e in entries)
    assert entries[1]["expanded"] and entries[1]["id"] == "1"
    # a section without a link leads to its first page
    assert meta["breadcrumbs"] == [{"text": "A", "href": "../a/b.html"}, {"text": "C", "href": "../a/c.html"}]
    assert meta["prev"] == {"text": "A/B.MD", "href": "../a/b.html"}
    assert meta["next"] == {"text": "D/INDEX.MD", "href": "../d/"}
    first = page_metadata(items, "index.html", ".")
    assert "prev" not in first and first["next"]["href"] == "./a/b.html"


def test_auto_sidebar():
    from para.navigation import auto_contents, markdown_title, title_from_path

    sources = ["index.md", "b.md", "A.md", "x/index.md", "x/y.md", "n/1-intro_call/z.md", "n/a.md"]
    recs = {s: SimpleNamespace(source=s, url=s.replace(".md", ".html"), title=s.upper()) for s in sources}
    contents = auto_contents(True, recs, {"x/y.md": "`y`"})
    # pages first, then sections, by name; the site's index left out
    assert contents == [
        {"href": "A.md", "text": "A.MD"},
        {"href": "b.md", "text": "B.MD"},
        {"section": "X/INDEX.MD", "href": "x/index.md", "contents": [{"href": "x/y.md", "text": "`y`"}]},
        {"section": "N", "contents": [
            {"href": "n/a.md", "text": "N/A.MD"},
            {"section": "1 Intro Call", "contents": [{"href": "n/1-intro_call/z.md", "text": "N/1-INTRO_CALL/Z.MD"}]},
        ]},
    ]
    assert auto_contents("x", recs)[0]["section"] == "X/INDEX.MD"
    assert [c["href"] for c in auto_contents("n/*.md", recs)] == ["n/a.md"]
    assert title_from_path("the-state-of_the-art") == "The State of the Art"
    assert markdown_title("Intro.\n\n```\n# not this\n```\n\n## `a` b {#x}\n") == "`a` b"
    assert markdown_title("---\ntitle: T\n---\n# H\n") is None
    assert markdown_title("Title\n=====\n") == "Title"


def test_sidebar_menu():
    from para.navigation import Item, sidebar_menu

    items = [
        Item(text="Notes", url="notes/index.html", section=True, children=[
            Item(text="A", url="notes/a.html"),
            Item(text="Sub", url="notes/sub/index.html", section=True, children=[Item(text="C", url="notes/sub/c.html")]),
        ]),
        Item(text="Other", url="other.html"),
    ]
    menu = sidebar_menu(items, "Notes title")
    assert menu.text == "Notes title" and menu.section
    # a section's name a heading, a section in it its first page
    assert [(i.text, i.url, i.header) for i in menu.children] == [
        ("Notes", "", True), ("A", "notes/a.html", False), ("Sub", "notes/sub/c.html", False), ("Other", "other.html", False)
    ]


def test_smart_text():
    from para.navigation import smart

    assert smart("Maintainer's guide") == "Maintainer’s guide"
    assert smart("plain") == "plain"
