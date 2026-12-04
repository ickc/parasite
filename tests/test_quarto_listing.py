from __future__ import annotations

import json
from types import SimpleNamespace

from para.themes.quarto import listing


def page(tmp_path, source, text):
    path = tmp_path / source
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return SimpleNamespace(source=source, path=path, url=source.replace(".md", ".html"))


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
    made = listing.site_hook([index, a, b, c], SimpleNamespace(theme_vars={"date-format": "YYYY-MM-DD"}))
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
