from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from para import apps

from para.filters import Filter

if TYPE_CHECKING:
    from typing import List

example_path = Path("docs/pages/index.md")


def pandoc_options(ext: str) -> List[str]:
    return ["--from=markdown"]


@pytest.mark.parametrize(
    "filters",
    [
        {"x": Filter("x", python="para.panflute_filters:mathjax_bold_ell_filter", default=True)},
        {},
    ],
)
def test_read_md_to_ast(filters):
    """A source read as its AST: its front matter the metadata, its text the content."""
    import panflute as pf

    doc = apps.read_md_to_ast(pandoc_options, filters, inputs=[example_path])
    assert pf.stringify(doc.metadata["title"]) and doc.get_metadata("source-title") is True
    assert any(isinstance(block, pf.Header) for block in doc.content)



def test_xml_safe():
    assert apps.xml_safe("a\x1b[0;31mred\x1b[0m\x08b\tc\n") == "aredb\tc\n"
    assert apps.xml_safe("<style scoped>x</style>") == "<style>x</style>"
    # void elements closed, but in scripts; quoted ">" kept
    assert apps.xml_safe('<link rel="a"><br><img alt="a>b" /><script>x="<br>"</script>') == (
        '<link rel="a" /><br /><img alt="a>b" /><script>//<![CDATA[\nx="<br>"\n//]]></script>'
    )
    # JavaScript with < or & in a CDATA section; JSON and scripts without them left alone
    assert apps.xml_safe("<script>a && b</script>") == "<script>//<![CDATA[\na && b\n//]]></script>"
    assert apps.xml_safe('<script type="module">a<b</script>') == '<script type="module">//<![CDATA[\na<b\n//]]></script>'
    json = '<script type="application/json">{"a": "<"}</script>'
    assert apps.xml_safe(json) == json
    assert apps.xml_safe("<script>a()</script>") == "<script>a()</script>"
    # a comment holds no "--" nor ends with "-"; a script's are its own
    assert apps.xml_safe("<!-- pandoc --to=html ---><!-- ok -->") == "<!-- pandoc - -to=html - --><!-- ok -->"
    assert apps.xml_safe("<script><!-- a--b --></script>") == "<script>//<![CDATA[\n<!-- a--b -->\n//]]></script>"


def test_mathjax_bold_ell():
    import panflute as pf

    from para.panflute_filters import mathjax_bold_ell_filter

    doc = pf.Doc(pf.Para(pf.Math(r"\mathbf{\ell} + \mathbf{\hat{\ell}} + \mathbf{\hat{x}}", format="InlineMath")))
    doc = mathjax_bold_ell_filter(doc)
    assert doc.content[0].content[0].text == r"\pmb{\ell} + \pmb{\hat{\ell}} + \mathbf{\hat{x}}"



def test_profile_metadata():
    import panflute as pf

    doc = pf.convert_text(
        "---\nauthor: A\nformat:\n  html: default\n  slides:\n    metadata:\n      author: A B\n---\nx\n",
        standalone=True,
    )
    apps.profile_metadata(doc, "html")
    assert doc.get_metadata("author") == "A"
    apps.profile_metadata(doc, "slides")
    assert doc.get_metadata("author") == "A B"


def test_split_filter_options():
    reader, filters = apps.split_filter_options(
        ["--from=ipynb", "--filter=pandoc-crossref", "--citeproc", "--bibliography", "c.yaml", "-M", "a=b", "--strip-comments"]
    )
    assert reader == ["--from=ipynb", "--strip-comments"]
    assert filters == ["--filter=pandoc-crossref", "--citeproc", "--bibliography", "c.yaml", "-M", "a=b"]


def test_select_content():
    import panflute as pf

    from para.config import Config
    from para.panflute_filters import select_content

    text = (
        "a\n\n::: {.content-visible when-format=\"html\"}\npage\n:::\n\n"
        "::: {.content-visible when-format=\"slides\"}\nslides\n:::\n\n"
        "::: {.content-hidden unless-format=\"slidy\"}\nonly slidy\n:::\n"
    )
    profiles = Config().profiles
    html = pf.stringify(select_content(pf.convert_text(text, standalone=True), profiles["html"]))
    slides = pf.stringify(select_content(pf.convert_text(text, standalone=True), profiles["slides"]))
    assert html.split() == ["a", "page"]
    assert slides.split() == ["a", "slides", "only", "slidy"]


def test_select_text():
    from para.config import Config
    from para.panflute_filters import select_text

    text = (
        "# A\n\n::: {.content-visible when-format=\"html\"}\n# B\n\n::: {.columns}\nx\n:::\n:::\n\n"
        "::: {.content-visible when-format=\"slides\"}\n# B\n\n```\n:::\n```\n:::\n\n# C\n"
    )
    profiles = Config().profiles
    assert select_text(text, profiles["html"]) == "# A\n\n# B\n\n::: {.columns}\nx\n:::\n\n\n# C\n"
    assert select_text(text, profiles["slides"]) == "# A\n\n\n# B\n\n```\n:::\n```\n\n# C\n"


def test_xml_safe_bare_attributes():
    from para.apps import xml_safe

    out = xml_safe('<video controls preload="metadata" src="a.mp4"></video><input type="file" hidden><script>if (a<b) x("<i hidden>")</script>')
    assert '<video controls="" preload="metadata" src="a.mp4">' in out and '<input type="file" hidden="" />' in out
    # not in a script
    assert '"<i hidden>"' in out


def test_xml_safe_is_linear_in_a_tags_spaces():
    """A void tag before a long run of spaces was read again from each of them."""
    import time

    html = "<p>x</p><br" + " " * 200_000 + "/><p>y</p><img src=a" + " " * 200_000 + "><br >"
    start = time.perf_counter()
    out = apps.xml_safe(html)
    assert out.startswith("<p>x</p><br" + " " * 200_000 + "/>") and out.endswith("<img src=a /><br />")
    # many tags left open, each once read to the end of the page (a tag ends at the next)
    assert apps.xml_safe("<br " * 100_000 + "<br>") == "<br " * 100_000 + "<br />"
    # (a "<" in a quoted value is the value's)
    assert apps.xml_safe('<img alt="a < b" src=x><br a=\'<br\'>') == '<img alt="a < b" src=x /><br a=\'<br\' />'
    assert time.perf_counter() - start < 2
