from __future__ import annotations

import panflute as pf

from para.themes.quarto import html_filter, postprocess


def render(md: str, **meta) -> tuple[pf.Doc, str]:
    doc = pf.convert_text(md, standalone=True)
    for k, v in meta.items():
        doc.metadata[k] = v
    doc = html_filter(doc)
    return doc, pf.convert_text(doc, input_format="panflute", output_format="html")


def test_sections_and_headings():
    doc, html = render("# A\n\n## B {.x}\n\ntext\n\n# C\n")
    assert html.splitlines() == [
        '<section id="a" class="level1">',
        "<h1>A</h1>",
        '<section id="b" class="x level2">',
        '<h2 class="anchored" data-anchor-id="b">B</h2>',
        "<p>text</p>",
        "</section>",
        "</section>",
        '<section id="c" class="level1">',
        "<h1>C</h1>",
        "</section>",
    ]


def test_toc():
    doc, _ = render("# A\n\n## B\n\n### C\n\n## D\n")
    toc = doc.metadata["quarto-toc"].content[0].text
    assert 'class="nav-link active" data-scroll-target="#a"' in toc
    assert '<ul class="collapse">' in toc
    assert toc.count("<ul") == toc.count("</ul>")
    assert "quarto-fullcontent" not in doc.metadata.content
    doc, _ = render("# A\n", toc=pf.MetaBool(False))
    assert "quarto-toc" not in doc.metadata.content
    assert doc.get_metadata("quarto-fullcontent") is True


def test_tables_quotes_code_title():
    _, html = render("| a | b |\n|---|---|\n| [x](y) | 2 |\n| 3 | 4 |\n\n> q\n\n```sh\nc\n```\n\n```\nplain\n```\n")
    assert '<table class="caption-top table">' in html and "<colgroup>" not in html
    assert '<tr class="header">' in html and '<tr class="odd">' in html and '<tr class="even">' in html
    assert '<blockquote class="blockquote">' in html
    # the copy button on what pandoc highlights (sh is bash), not on a plain block
    assert html.count('<div class="code-copy-outer-scaffold">') == 1 and "code-with-copy" in html
    assert "<pre><code>plain</code></pre>" in html
    doc, _ = render("x", **{"page-stem": pf.MetaString("01-README")})
    assert doc.get_metadata("quarto-pagetitle") == "readme"


def test_postprocess():
    assert postprocess('<table class="t" style="width:100%;">') == '<table class="t">'
