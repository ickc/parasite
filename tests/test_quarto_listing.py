from __future__ import annotations

import json
import re
from types import SimpleNamespace

from conftest import quarto_theme

from para.themes.quarto import listing

pytestmark = quarto_theme


def page(tmp_path, source, text):
    path = tmp_path / source
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return SimpleNamespace(source=source, path=path, url=re.sub(r"\.q?md$", ".html", source))


def test_helpers():
    assert listing._sort("date desc") == [("date", "desc")]
    assert listing._sort(False) == [] and listing._sort(None) is None
    assert listing._sort(["kind", "title asc"]) == [("kind", "asc"), ("title", "asc")]
    # btoa(encodeURIComponent(…))
    assert listing._b64("background,code") == "YmFja2dyb3VuZCUyQ2NvZGU="
    assert listing._listings([{"type": "table"}, {"id": "x"}, {}]) == [
        {"type": "table", "id": "listing-1"}, {"id": "x"}, {"id": "listing-2"}
    ]


def test_site_hook(tmp_path):
    index = page(tmp_path, "notes/index.md", "---\ntitle: Notes\nlisting:\n  contents: ['**/*.md', '!b.md']\n  type: table\n  sort: date desc\n  categories: true\n---\n")
    a = page(tmp_path, "notes/a.md", "---\ndate: 2026-11-06\ncategories: [x, y]\n---\n\n# A heading\n\nfour words in here\n")
    b = page(tmp_path, "notes/b.md", "---\ntitle: B\ndate: 2026-11-07\n---\n")
    c = page(tmp_path, "notes/sub/c.md", "---\ntitle: C\ndate: '2026-11-08'\n---\n")
    made = listing.site_hook([index, a, b, c], SimpleNamespace(theme_vars={"date-format": "YYYY-MM-DD"}, site_url=""))
    variables = made["pages"]["notes/index.md"]
    table = variables["quarto-listings"]["listing"]["html"]
    # newest first, the excluded page out, the title from the first heading
    assert table.index("C</a>") < table.index("A heading</a>") and "B</a>" not in table
    assert 'href="../notes/sub/c.html"' in table and "2026-11-06" in table
    assert "data-listing-word-count-sort=\"4\"" in table or "data-listing-word-count-sort='4'" in table
    assert 'x <span class="quarto-category-count">(1)</span>' in variables["quarto-listing-margin"]
    assert json.loads(made["files"]["listings.json"]) == [
        {"listing": "/notes/index.html", "items": ["/notes/sub/c.html", "/notes/a.html"]}
    ]
    assert "site_libs/quarto-listing/list.min.js" in made["files"]


def test_default_listing_and_finish(tmp_path):
    index = page(tmp_path, "a/index.qmd", "---\ntitle: A\nlisting: default\n---\n")
    item = page(tmp_path, "a/b.md", "---\ntitle: B\nsubtitle: The b\n---\n\nFirst, [linked](x.html) paragraph.\n")
    made = listing.site_hook([index, item], SimpleNamespace(theme_vars={}, site_url=""))
    html = made["pages"]["a/index.qmd"]["quarto-listings"]["listing"]["html"]
    assert 'class="quarto-post image-right"' in html and '<div class="listing-subtitle">' in html
    assert "<!-- desc(5A0113B34292)[max=175]:a/b.html -->" in html
    # the listed page's output, then the listing page's
    out = tmp_path / "out"
    (out / "a").mkdir(parents=True)
    (out / "a/b.html").write_text(
        '<html xmlns="http://www.w3.org/1999/xhtml"><body><main class="content"><header id="title-block-header"><p>no</p></header>'
        '<p>First, <a href="x.html">linked</a> paragraph.<br /></p></main></body></html>'
    )
    (out / "a/index.html").write_text(html)
    made["finish"](out)
    done = (out / "a/index.html").read_text()
    assert "First, linked paragraph.<br />" in done and "desc(" not in done
    assert 'aria-hidden="true" tabindex="-1">' in done and "listing-item-img-placeholder" in done


def test_truncate():
    assert listing.truncate_text("one two three four", 9) == "one two…"
    assert listing.truncate_text("short", 9) == "short"


def test_sitemap(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    a = page(tmp_path, "a.md", "# A\n")
    b = page(tmp_path, "b.md", "---\ndraft: true\n---\n")
    made = listing.site_hook([a, b], SimpleNamespace(theme_vars={}, site_url="https://e.org/x/"))
    xml = made["files"]["sitemap.xml"]
    assert "<loc>https://e.org/x/a.html</loc>" in xml and "b.html" not in xml
    assert made["files"]["robots.txt"] == "Sitemap: https://e.org/x/sitemap.xml\n"
    assert made["pages"]["a.md"]["quarto-site-url-regex"] == "https:\\/\\/e\\.org\\/x"


def test_feed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "out/posts").mkdir(parents=True)
    # a 4×2 GIF: an item's image is 144 wide in the feed, its height in proportion
    (tmp_path / "out/posts/a.gif").write_bytes(b"GIF89a\x04\x00\x02\x00")
    (tmp_path / "out/posts/a.html").write_text(
        '<main class="content" id="quarto-document-content">\n<header id="title-block-header"><h1>A</h1></header>\n'
        '<p>Text, <a href="b.html">a link</a>.</p>\n</main>'
    )
    item = listing.Item(values={"title": "A", "author": ["N"], "categories": ["x"], "date": (None, 1_600_000_000_000), "image": "a.gif"}, url="posts/a.html")
    plain = listing.Item(values={"title": "B"}, url="posts/b.html")
    config = SimpleNamespace(site_url="https://e.org", theme_vars={"site-description": "D"}, blog_title="T", default_lang="en", localized=lambda value, lang: value)
    listing.write_feed(SimpleNamespace(url="index.html"), listing.Listing("listing", "default", {}, [item, plain]), True, config, tmp_path / "out")
    xml = (tmp_path / "out/index.xml").read_text()
    assert "<title>T</title>\n<link>https://e.org/</link>" in xml and xml.count("<item>") == 2
    assert "<link>https://e.org/posts/a.html</link>" in xml and "<dc:creator>N</dc:creator>" in xml and "<category>x</category>" in xml
    # the page's content without its title block, its links from the site's URL
    assert '<p>Text, <a href="https://e.org/posts/b.html">a link</a>.</p>' in xml and "title-block-header" not in xml
    assert '<media:content url="https://e.org/posts/a.gif" medium="image" type="image/gif" height="72" width="144"/>' in xml
    assert xml.count("<media:content") == 1


def test_a_listing_below_the_root_lists_a_folder(tmp_path):
    index = page(tmp_path, "blog/index.md", "---\ntitle: Blog\nlisting:\n  contents: posts\n---\n")
    other = page(tmp_path, "blog/list.md", "---\ntitle: Blog\nlisting:\n  contents: [posts/, 'b.md']\n---\n")
    a = page(tmp_path, "blog/posts/a.md", "---\ntitle: A\n---\n")
    deep = page(tmp_path, "blog/posts/2026/deep.md", "---\ntitle: Deep\n---\n")
    b = page(tmp_path, "blog/sub/b.md", "---\ntitle: B\n---\n")
    by_source = {p.source: p for p in (index, other, a, deep, b)}
    assert [p.source for p in listing._contents(index, {"contents": "posts"}, by_source)] == ["blog/posts/2026/deep.md", "blog/posts/a.md"]
    assert [p.source for p in listing._contents(other, {"contents": ["posts/", "b.md"]}, by_source)] == ["blog/posts/2026/deep.md", "blog/posts/a.md", "blog/sub/b.md"]
    # at the root, as before
    top = page(tmp_path, "index.md", "---\ntitle: Top\n---\n")
    assert [p.source for p in listing._contents(top, {"contents": "blog/posts"}, by_source)] == ["blog/posts/2026/deep.md", "blog/posts/a.md"]
