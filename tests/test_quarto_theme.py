from __future__ import annotations

import panflute as pf
from conftest import quarto_theme

import para.apps  # noqa: F401 (raw Typst, for panflute)
from para.themes.quarto import html_filter, postprocess, revealjs_filter, typst_filter

pytestmark = quarto_theme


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


def test_include(tmp_path, monkeypatch):
    from para.themes.quarto import preprocess

    # (the site's folder, which a page's includes are read inside)
    monkeypatch.chdir(tmp_path)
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


def test_notebook_figures_and_tables(tmp_path):
    """A notebook's page: an image output is a file beside the page, the labelled cell's a
    figure with its caption; an HTML output is raw, a data frame's table Quarto's."""
    import hashlib
    import json

    from para.apps import read_md_to_ast
    from para.themes.quarto import notebook_markdown, preprocess

    svg = '<svg xmlns="http://www.w3.org/2000/svg"/>'
    frame = '<div>\n<style scoped>\n.dataframe th {}\n</style>\n<table border="1" class="dataframe">\n<thead>\n<tr style="text-align: right;">\n<th></th>\n<th>a</th>\n</tr>\n<tr>\n<th>i</th>\n<th></th>\n</tr>\n</thead>\n<tbody>\n<tr>\n<th valign="top">1</th>\n<td>2</td>\n</tr>\n</tbody>\n</table>\n</div>'
    nb = {
        "metadata": {"kernelspec": {"language": "python"}},
        "cells": [
            {"cell_type": "raw", "source": ["---\n", "title: T\n", "---"]},
            {"cell_type": "code", "id": "c1", "execution_count": 1, "source": ['#| label: fig-a\n', '#| fig-cap: "A $x$ \\\\ b"\n', "plot()"],
             "outputs": [{"output_type": "display_data", "data": {"image/svg+xml": [svg], "text/plain": ["<Figure>"]}, "metadata": {}}]},
            {"cell_type": "code", "id": "c2", "execution_count": 2, "source": ["df"],
             "outputs": [{"output_type": "execute_result", "execution_count": 2, "data": {"text/html": [frame], "text/plain": ["a"]}, "metadata": {}}]},
        ],
    }
    name = hashlib.sha1(svg.encode(), usedforsecurity=False).hexdigest() + ".svg"
    media: dict[str, bytes] = {}
    md = notebook_markdown(json.dumps(nb), media)
    # the options leave the code; the cell is cell-LABEL, its image the figure LABEL
    assert '::: {#cell-fig-a .cell execution_count="1"}\n\n``` {.python .cell-code}\nplot()\n```' in md
    assert f"::: {{.cell-output .cell-output-display}}\n![A $x$ \\ b]({name}){{#fig-a}}\n:::" in md
    assert '::: {.cell-output .cell-output-display execution_count="2"}\n```{=html}\n<div>' in md
    assert media == {name: svg.encode()}

    # read as a page: the image is written beside it, and claimed
    path = tmp_path / "nb.ipynb"
    path.write_text(json.dumps(nb))
    claimed = []
    out = tmp_path / "output" / "x"
    doc = read_md_to_ast(lambda ext: [], {}, inputs=[path], out_dir=out, output_dir=tmp_path / "output", preprocess=preprocess, claim=claimed.append)
    assert claimed == [out / name] and (out / name).read_text() == svg
    images = []
    doc.walk(lambda e, d: images.append(e.url) if isinstance(e, pf.Image) else None)
    assert images == [name]

    # the data frame's table as Quarto writes it, small and striped in its cell
    doc.metadata["quarto-raw-tables"] = pf.MetaBool(True)
    html = postprocess(pf.convert_text(html_filter(doc), input_format="panflute", output_format="html"))
    assert '<table data-border="1" class="dataframe caption-top table table-sm table-striped small">' in html
    assert "<style" not in html and 'style="text-align' not in html
    assert '<tr class="header">\n<th data-quarto-table-cell-role="th"></th>' in html and '<tr class="even">\n<th data-quarto-table-cell-role="th">i</th>' in html
    assert '<tr class="odd">\n<th data-quarto-table-cell-role="th" data-valign="top">1</th>' in html
    assert 'id="fig-a"' in html and f'src="{name}"' in html


def test_equations_and_layout():
    _, html = render("$$x$$ {#eq-a}\n\nSee @eq-a and (-@eq-a).\n\n:::: {layout-ncol=\"2\"}\n::: {}\n### H\n\nt\n:::\n::: {}\nu\n:::\n::::\n")
    # (MathML here: the test's render has no --mathjax)
    # (a space before the tag, as Quarto writes it)
    assert 'id="eq-a"' in html and "x \\tag{1}" in html
    assert '<a href="#eq-a" class="quarto-xref">Equation&#160;1</a>' in html and '(<a href="#eq-a" class="quarto-xref">1</a>)' in html
    assert '<div class="quarto-layout-panel" data-layout-ncol="2">' in html
    assert '<section id="h" class="level3 quarto-layout-cell" style="flex-basis: 50.0%;justify-content: flex-start;">' in html


def typst(md: str, **meta) -> tuple[list[str], str]:
    """The pandoc options the Typst filter asks for, and the document's Typst."""
    doc = pf.convert_text(md, standalone=True)
    for k, v in meta.items():
        doc.metadata[k] = v
    doc = typst_filter(doc)
    options = [pf.stringify(o) for o in doc.metadata["output-options"].content]
    return options, pf.convert_text(doc, input_format="panflute", output_format="typst", extra_args=["--wrap=none"])


TYPST_FLOATS = """# S {#sec-s}

$$x$$ {#eq-a}

![c](a.png){#fig-a fig-alt="what it shows"}

::: {#tbl-t}
| a |
|---|
| 1 |

: cap
:::

::: {#fig-two layout-ncol=2}
![one](a.png)

![two](b.png)

Both.
:::

See @sec-s, @eq-a, @fig-a, @tbl-t, @fig-two and (-@fig-a).
"""


def test_typst_floats_and_references():
    options, out = typst(TYPST_FLOATS, **{"section-numbering": pf.MetaString("1.1")})
    # code in Quarto's highlighting style
    assert any(o.startswith("--highlight-style=") and o.endswith("arrow-light.theme") for o in options)
    # Typst's own numbers: the ones the captions and headings show
    for key, word in (("sec-s", "Section"), ("eq-a", "Equation"), ("fig-a", "Figure"), ("tbl-t", "Table"), ("fig-two", "Figure")):
        assert f"#ref(<{key}>, supplement: [{word}])" in out
    assert "(#ref(<fig-a>, supplement: []))" in out
    # the table of a labelled div is the labelled table
    assert ", kind: table\n  )\n<tbl-t>" in out and "] <tbl-t>" not in out
    # subfigures: one figure with the div's caption, its figures in a grid
    assert "#quarto_super(\nkind: image,\ncaption: [\nBoth.\n],\nlabel: <fig-two>," in out
    assert "#grid(columns: 2, gutter: 2em,\n[\n#figure(image(\"a.png\"" in out
    # the image's alternative text is the page's, not its caption
    assert 'alt: "what it shows"' in out
    # sections not numbered: a link with the section's title
    _, out = typst(TYPST_FLOATS)
    assert "#link(<sec-s>)[Section\u00a0S]" in out and "#ref(<eq-a>, supplement: [Equation])" in out


def test_an_include_of_itself_or_too_large_is_an_error(tmp_path, monkeypatch):
    import pytest

    from para.themes import quarto

    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.md").write_text("A {{< include b.md >}}")
    (tmp_path / "b.md").write_text("B {{< include a.md >}}")
    (tmp_path / "self.md").write_text("S {{< include self.md >}} {{< include self.md >}}")
    with pytest.raises(ValueError, match="page.qmd: include a.md: the file includes itself"):
        quarto.preprocess("{{< include a.md >}}", tmp_path / "page.qmd")
    with pytest.raises(ValueError, match="includes itself"):
        quarto.preprocess("{{< include self.md >}}", tmp_path / "page.qmd")
    # the same file twice is no cycle; what a page's includes come to has a limit
    (tmp_path / "leaf.md").write_text("x" * 100)
    (tmp_path / "twice.md").write_text("{{< include leaf.md >}}{{< include leaf.md >}}")
    assert quarto.preprocess("{{< include twice.md >}}{{< include twice.md >}}", tmp_path / "page.qmd") == "x" * 400
    monkeypatch.setattr(quarto, "INCLUDE_LIMIT", 300)
    with pytest.raises(ValueError, match="page.qmd: its includes come to more than"):
        quarto.preprocess("{{< include twice.md >}}{{< include twice.md >}}", tmp_path / "page.qmd")
    with pytest.raises(ValueError, match="page.qmd: include missing.md: No such file"):
        quarto.preprocess("{{< include missing.md >}}", tmp_path / "page.qmd")


def test_a_chain_of_small_includes_stops_by_their_number(tmp_path, monkeypatch):
    import time

    import pytest

    from para.themes import quarto

    # no cycle, and far below the size limit: eleven small files, each including the
    # next six times, are sixty million includes
    monkeypatch.chdir(tmp_path)
    for i in range(11):
        (tmp_path / f"f{i}.md").write_text("x\n" + (f"{{{{< include f{i + 1}.md >}}}}\n" * 6 if i < 10 else ""))
    start = time.perf_counter()
    with pytest.raises(ValueError, match=f"f0.md: it includes more than {quarto.INCLUDE_COUNT} files"):
        quarto.preprocess((tmp_path / "f0.md").read_text(), tmp_path / "f0.md")
    assert time.perf_counter() - start < 30


def test_a_formats_includes_leave_the_front_matter_as_written():
    from para.themes.quarto import _raw_includes_out

    front = (
        "---\ntitle: \"A: b\"\nversion: 1.10\nanswer: Yes\ndate: 2026-01-02\nabstract: |\n  Two\n  lines.\n"
        "format:\n  html:\n    toc: true\n    include-in-header:\n      text: |\n        <script>@preview/x</script>\n    toc-depth: 2\n    include-after-body: after.html\n    # kept\n    code-fold: true\n"
        "  typst:\n    include-before-body:\n      - text: '@preview/y'\n  pdf: default\nlast: 0o17\n---\n\nBody.\n"
    )
    out = _raw_includes_out(front)
    assert out == (
        "---\ntitle: \"A: b\"\nversion: 1.10\nanswer: Yes\ndate: 2026-01-02\nabstract: |\n  Two\n  lines.\n"
        "format:\n  html:\n    toc: true\n    toc-depth: 2\n    # kept\n    code-fold: true\n"
        "  typst:\n    {}\n  pdf: default\nlast: 0o17\n---\n\nBody.\n"
    )
    import yaml

    assert yaml.safe_load(out.split("---\n")[1])["format"] == {"html": {"toc": True, "toc-depth": 2, "code-fold": True}, "typst": {}, "pdf": "default"}
    # nothing to take out: the text itself
    plain = "---\ntitle: T\nversion: 1.10\n---\n\nBody.\n"
    assert _raw_includes_out(plain) is plain
    # written on one line, the whole is written again, without the includes
    flow = "---\nformat: {html: {include-in-header: {text: x}, toc: true}}\n---\n\nBody.\n"
    assert yaml.safe_load(_raw_includes_out(flow).split("---\n")[1]) == {"format": {"html": {"toc": True}}}


def test_patterns_a_page_can_feed_are_not_slow():
    """Each was quadratic or worse in what a page can write (measured: seconds at these
    sizes, hours at a megabyte)."""
    import json
    import time

    import panflute as pf

    from para.navigation import _glob_regex
    from para.themes import quarto

    start = time.perf_counter()
    # a notebook's first heading before long runs of spaces
    cell = {"cell_type": "markdown", "source": "# A title" + " " * 100_000 + "b" + " " * 100_000 + "\x01\n\nText.\n"}
    assert quarto.notebook_markdown(json.dumps({"cells": [cell], "metadata": {}})).startswith('---\ntitle: "A title')
    cell = {"cell_type": "markdown", "source": "# A title  \n\nText.\n"}
    assert quarto.notebook_markdown(json.dumps({"cells": [cell], "metadata": {}})).startswith('---\ntitle: "A title"\n')
    # an image's URL that repeats a preview image's names
    doc = pf.Doc(pf.Para(pf.Image(url="preview" * 20_000), pf.Image(url="img/cover.png")))
    assert quarto._preview_image(doc).url == "img/cover.png"
    # a listing's glob of many **/
    pattern = _glob_regex("**/" * 40 + "x.md")
    assert pattern.pattern == _glob_regex("**/x.md").pattern and not pattern.match("a/" * 80 + "y.md") and pattern.match("a/b/x.md")
    assert time.perf_counter() - start < 2


def test_reveal_js_is_in_the_package():
    """A deck's page loads these from the theme: they must be in a checkout
    (an ignore rule for `dist/` once kept them out of the repository)."""
    from pathlib import Path

    import para.themes.quarto as theme

    dist = Path(theme.__file__).parent / "revealjs_libs" / "revealjs" / "dist"
    for name in ("reveal.js", "reveal.css", "reset.css", "theme/fonts"):
        assert (dist / name).exists(), name



def test_typst_options_maps_and_lists():
    """A page's format: typst: map (margin) reaches the template as a map, its pairs."""
    md = "---\nformat:\n  typst:\n    margin:\n      left: 0.75in\n      top: 1in\n    toc: true\n    fontsize: 10pt\n---\n\nText.\n"
    doc = typst_filter(pf.convert_text(md, standalone=True))
    margin = doc.metadata["margin"]
    assert isinstance(margin, pf.MetaMap)
    assert {k: pf.stringify(v) for k, v in margin.content.items()} == {"left": "0.75in", "top": "1in"}
    assert doc.get_metadata("toc") is True and doc.get_metadata("fontsize") == "10pt"


def test_revealjs_scale_and_css():
    md = "---\nformat:\n  revealjs:\n    min-scale: 0.1\n    css: ../assets/theme.css\n---\n\n## A\n\nText.\n"
    doc = pf.convert_text(md, standalone=True)
    doc.metadata["css"] = pf.MetaList(pf.MetaString("profile.css"))
    doc = revealjs_filter(doc)
    assert doc.get_metadata("revealjs-min-scale") == "0.1" and doc.get_metadata("revealjs-max-scale") == "2.0"
    assert doc.get_metadata("css") == ["profile.css", "../assets/theme.css"]
