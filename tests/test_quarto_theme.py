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
        '<h2 class="anchored x" data-anchor-id="b">B</h2>',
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
    assert postprocess('<table class="t table" style="width:100%;">') == '<table class="t table">'
    # a table without rows in its body keeps its width, as in Quarto
    assert postprocess('<table class="caption-top" style="width:100%;">') == '<table class="caption-top" style="width:100%;">'


def test_callouts():
    _, html = render('::: {.callout-note appearance="minimal"}\nA.\n:::\n\n::: {.callout-tip collapse="true" title="T"}\nB.\n:::\n\n::: callout-warning\n## H\n\nC.\n:::\n')
    assert '<div class="callout callout-style-simple callout-note no-icon">' in html
    assert '<div class="callout-body d-flex">' in html
    # only a callout with a header is counted
    assert 'data-bs-target=".callout-1-contents"' in html and 'aria-expanded="false"' in html
    assert '<span class="screen-reader-only">Tip</span>T' in html
    assert '<div id="callout-1" class="callout-1-contents callout-collapse collapse">' in html
    # a heading first in a callout is its title, not a heading of the page
    assert '<span class="screen-reader-only">Warning</span>H' in html and "<h2" not in html


def test_figures_and_tables():
    _, html = render('![Cap](a.png){fig-align="left"}\n\nInline ![x](b.png).\n\n| a |\n|---|\n\n| a |\n|---|\n| 1 |\n')
    assert '<div class="quarto-figure quarto-figure-left">' in html
    assert '<img src="a.png" class="img-fluid figure-img" />' in html and "<figcaption>Cap</figcaption>" in html
    assert '<img src="b.png" class="img-fluid" alt="x" />' in html
    # Bootstrap's table class only on a table with rows in its body
    tables = [line for line in html.splitlines() if line.startswith("<table")]
    assert tables == ['<table class="caption-top">', '<table class="caption-top table">']


def test_dates_and_title_block():
    from para.themes.quarto import format_date

    assert format_date("2026-10-26", "long") == "October 26, 2026"
    assert format_date("2026-10-06", "YYYY-MM-DD [at] ddd") == "2026-10-06 at Tue"
    assert format_date("not a date", "long") is None
    doc, _ = render("x", date=pf.MetaString("2026-10-26"))
    assert pf.stringify(doc.metadata["date"]) == "October 26, 2026"
    assert doc.get_metadata("quarto-title-block") is True
    doc, _ = render("x")
    assert doc.get_metadata("quarto-title-block") is False


def test_include(tmp_path):
    from para.themes.quarto import preprocess

    (tmp_path / "sub").mkdir()
    (tmp_path / "sub/a.py").write_text("print(1)\n")
    (tmp_path / "sub/b.md").write_text("{{< include a.py >}}")
    page = tmp_path / "page.qmd"
    assert preprocess("```python\n{{< include sub/b.md >}}\n```\n", page) == "```python\nprint(1)\n\n```\n"


def test_column_grid_and_code_lines():
    from para.themes.quarto import column_grid

    page = (
        '<div id="quarto-content" class="page-layout-article"><main class="content"><section id="a">'
        '<div class="x column-page-inset-left"><p>t</p></div></section></main></div>'
    )
    out = column_grid(page)
    assert '<main class="content page-columns page-full">' in out
    assert '<section id="a" class="page-columns page-full">' in out
    assert '<div id="quarto-content" class="page-layout-article">' in out
    # not in a full page
    assert column_grid(page.replace("page-layout-article", "page-layout-full")) == page.replace("page-layout-article", "page-layout-full")
    assert postprocess('<span id="cb1-3"><a href="#cb1-3">') == '<span id="cb1-3"><a href="#cb1-3" aria-label="3">'


def test_notebook_markdown():
    import json

    from para.themes.quarto import notebook_markdown

    nb = {
        "metadata": {"kernelspec": {"language": "python"}},
        "cells": [
            {"cell_type": "raw", "source": ["---\n", "title: T\n", "---"]},
            {"cell_type": "markdown", "source": ["# A\n", "text"]},
            {"cell_type": "code", "id": "c1", "execution_count": 1, "source": ["print(1)"],
             "outputs": [{"output_type": "stream", "name": "stdout", "text": ["1\n"]}, {"output_type": "stream", "name": "stdout", "text": ["2\n\n"]}]},
        ],
    }
    md = notebook_markdown(json.dumps(nb))
    assert md.startswith("---\ntitle: T\n---\n\n# A\ntext\n\n::: {#c1 .cell execution_count=\"1\"}")
    assert "``` {.python .cell-code}\nprint(1)\n```" in md
    # consecutive streams are one output, its last newline dropped
    assert "::: {.cell-output .cell-output-stdout}\n```\n1\n2\n\n```\n:::" in md


def test_equations_and_layout():
    _, html = render("$$x$$ {#eq-a}\n\nSee @eq-a and (-@eq-a).\n\n:::: {layout-ncol=\"2\"}\n::: {}\n### H\n\nt\n:::\n::: {}\nu\n:::\n::::\n")
    # (MathML here: the test's render has no --mathjax)
    # (a space before the tag, as Quarto writes it)
    assert 'id="eq-a"' in html and "x \\tag{1}" in html
    assert '<a href="#eq-a" class="quarto-xref">Equation&#160;1</a>' in html and '(<a href="#eq-a" class="quarto-xref">1</a>)' in html
    assert '<div class="quarto-layout-panel" data-layout-ncol="2">' in html
    assert '<section id="h" class="level3 quarto-layout-cell" style="flex-basis: 50.0%;justify-content: flex-start;">' in html
