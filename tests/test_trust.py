"""The trust boundary (para.trust): what content can never do, what a configuration can
do without ``[site] local-code``, and where a build writes.

Every test uses harmless canaries: a file with a known string outside a temporary site's
folder, which must not reach the output, and a marker file that a program would create,
which must not appear; and the build says why, naming the page or the key.
"""

from __future__ import annotations

import http.server
import json
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from conftest import quarto_theme

from para import trust
from para.config import SettingsError
from para.settings import load

CANARY = "CANARY-7f3a-outside-the-site"
CONFIG = '[site]\nurl = "https://example.org/"\ntitle = "T"\n[files]\n[search]\nenabled = false\n[check]\nlinks = false\n[feeds]\nrss = false\natom = false\n'
QUARTO = (
    '[site]\ntitle = "T"\ntheme = "quarto"\n[listing]\nenabled = false\n[search]\nenabled = false\n[check]\nlinks = false\n'
    '[feeds]\nrss = false\natom = false\n[sitemap]\nenabled = false\n[[sources]]\ndir = "docs"\next = [".md", ".qmd"]\nformat = ["html"]\n'
)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def site(tmp_path, monkeypatch):
    """A site's folder (the working directory), with files outside it beside it: the
    canary, and where a marker would be written."""
    folder = tmp_path / "site"
    folder.mkdir()
    write(tmp_path / "outside/secret.txt", CANARY + "\n")
    write(folder / "parasite.toml", CONFIG)
    monkeypatch.chdir(folder)
    return folder


def build(site: Path, **options):
    config = load(site / "parasite.toml")(**options)
    config.exec()
    return config


def output_text(site: Path, folder: str = "output") -> str:
    """Everything a build wrote, as text."""
    return "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in sorted((site / folder).rglob("*")) if p.is_file())


def leaked(text: str) -> bool:
    """Whether the canary is in ``text``, in any case (a citation style changes a
    title's)."""
    return CANARY.lower() in text.lower()


def lua_marker(path: Path, marker: Path) -> Path:
    """A Lua program (a reader, a filter) that would write ``marker``."""
    return write(
        path,
        f'local f = io.open("{marker}", "w") f:write("ran") f:close()\n'
        "function Reader(input) return pandoc.Pandoc({pandoc.Para{pandoc.Str('lua')}}) end\n"
        "function Pandoc(doc) return doc end\n",
    )


# content: no code ##########################################################


def test_front_matter_from_is_a_format_not_a_program(site, tmp_path, caplog):
    marker = tmp_path / "marker"
    lua_marker(site / "pages/reader.lua", marker)
    write(site / "pages/a.md", "---\ntitle: A\nfrom: pages/reader.lua\n---\n\nText of the page.\n")
    write(site / "pages/b.md", "---\ntitle: B\nfrom: markdown-smart\n---\n\nIt's \"plain\".\n")
    build(site)
    assert not marker.exists()
    assert "Text of the page." in (site / "output/a/index.html").read_text()
    # a format with its extensions is the page's reader still
    assert "It's \"plain\"." in (site / "output/b/index.html").read_text().replace("&quot;", '"')
    assert any("pages/a.md" in r.message and "from" in r.message for r in caplog.records if r.levelno == logging.WARNING)


@pytest.mark.parametrize(
    "page",
    [
        # in its front matter, in a metadata block of its body, under its format's metadata
        "---\ntitle: A\noutput-options: ['--lua-filter=pages/f.lua']\n---\n\nText.\n",
        "---\ntitle: A\n---\n\nText.\n\n---\noutput-options: ['--lua-filter=pages/f.lua']\n...\n",
        "---\ntitle: A\nformat:\n  html:\n    metadata:\n      output-options: ['--lua-filter=pages/f.lua']\n---\n\nText.\n",
    ],
)
def test_a_document_cannot_set_pandocs_options(site, tmp_path, caplog, page):
    marker = tmp_path / "marker"
    lua_marker(site / "pages/f.lua", marker)
    write(site / "pages/a.md", page)
    build(site)
    assert not marker.exists()
    assert "Text." in (site / "output/a/index.html").read_text()
    assert any("output-options" in r.message and "a" in r.message for r in caplog.records if r.levelno == logging.WARNING)


@quarto_theme
def test_a_pages_pdf_engine_is_an_engines_name(caplog):
    import panflute as pf

    from para.themes.quarto import pdf_filter

    def options(front: str) -> list[str]:
        doc = pf.convert_text("x", standalone=True)
        doc.metadata["source-front-matter"] = pf.MetaString(front)
        doc.metadata["quarto-source"] = pf.MetaString("docs/q.md")
        doc = pdf_filter(doc)
        return [pf.stringify(o) for o in doc.metadata["output-options"].content] if "output-options" in doc.metadata.content else []

    assert options("format:\n  pdf:\n    pdf-engine: docs/bin/xelatex\n") == []
    assert any("docs/q.md" in r.message and "pdf-engine" in r.message for r in caplog.records)
    assert options("format:\n  pdf:\n    pdf-engine: /usr/bin/env\n") == []
    assert options("format:\n  pdf:\n    pdf-engine: xelatex\n    top-level-division: chapter\n") == ["--pdf-engine=xelatex", "--top-level-division=chapter"]


# content: no read outside the roots ########################################


def test_readable_judges_a_path_as_written_and_resolved(tmp_path, monkeypatch):
    site = tmp_path / "site"
    (site / "sub").mkdir(parents=True)
    write(tmp_path / "outside/secret.txt", CANARY)
    write(site / "sub/in.txt", "in")
    (site / "sub/link.txt").symlink_to(tmp_path / "outside/secret.txt")
    (site / "back").symlink_to(site / "sub")
    monkeypatch.chdir(site)
    assert trust.readable("in.txt", "sub") == site / "sub/in.txt"
    # a link that stays inside is followed; the file read is the resolved one
    assert trust.readable("back/in.txt") == site / "sub/in.txt"
    for path, base, why in (
        ("../../outside/secret.txt", "sub", "outside"),
        (str(tmp_path / "outside/secret.txt"), ".", "outside"),
        ("sub/../../outside/secret.txt", ".", "outside"),
        ("link.txt", "sub", "symbolic link"),
    ):
        with pytest.raises(trust.Outside, match=why):
            trust.readable(path, base)
    # a root the site names; a folder the configuration names for this read
    trust.set_roots([site, tmp_path / "outside"])
    try:
        assert trust.readable("link.txt", "sub") == tmp_path / "outside/secret.txt"
    finally:
        trust.set_roots(None)
    assert trust.readable("link.txt", "sub", also=[tmp_path / "outside"]) == tmp_path / "outside/secret.txt"
    assert trust.remote("https://example.org/x.bib") and not trust.remote("refs/x.bib") and not trust.remote("C:/x.bib")


def warned(caplog, *words: str) -> bool:
    return any(all(w in r.getMessage() for w in words) for r in caplog.records if r.levelno >= logging.WARNING)


def test_readable_resolves_a_path_as_the_system_does(tmp_path, monkeypatch):
    site = tmp_path / "site"
    write(site / "sub/in.txt", "in")
    write(site / "sub/deep/x.txt", "x")
    write(tmp_path / "outside/secret.txt", CANARY)
    # links to folders inside the site: by its text a path through one and back (..) stays
    # inside, and the system leaves the site by the link's target
    (site / "root").symlink_to(site)
    (site / "sub/up").symlink_to(site)
    monkeypatch.chdir(site)
    assert Path("root/../outside/secret.txt").read_text() == CANARY
    for path, base in (("root/../outside/secret.txt", "."), ("up/../outside/secret.txt", "sub"), ("sub/up/../outside", "."), ("../root/../outside/secret.txt", "sub")):
        with pytest.raises(trust.Outside, match="symbolic link"):
            trust.readable(path, base)
        assert trust.inside(path, base) is None
    # one that stays inside: the path returned is the file the system opens
    assert trust.readable("root/sub/../sub/in.txt") == site / "sub/in.txt" == trust.inside("root/sub/../sub/in.txt")
    # and the other way about: inside as the system resolves it, outside for a reader
    # that tidies the path first
    (site / "far").symlink_to(site / "sub/deep")
    write(site / "sub/name.txt", "in")
    (site / "name.txt").symlink_to(tmp_path / "outside/secret.txt")
    assert Path("far/../name.txt").read_text() == "in"
    with pytest.raises(trust.Outside, match="symbolic link"):
        trust.readable("far/../name.txt")


def test_a_bibliography_through_a_link_and_back_is_not_read(site, tmp_path, caplog):
    write(site / "parasite.toml", CONFIG + '[read]\noptions = ["--citeproc"]\n')
    write(tmp_path / "outside/refs.bib", BIB % CANARY)
    write(site / "in.bib", BIB % "INSIDE-TITLE")
    (site / "root").symlink_to(site)
    write(site / "pages/out.md", "---\ntitle: Out\nbibliography: root/../outside/refs.bib\nnocite: '@*'\n---\n\nText of out.\n")
    write(site / "pages/in.md", "---\ntitle: In\nbibliography: root/pages/../in.bib\nnocite: '@*'\n---\n\nText of in.\n")
    build(site)
    assert not leaked(output_text(site)) and "Text of out." in (site / "output/out/index.html").read_text()
    assert warned(caplog, "pages/out.md", "bibliography", "root/../outside/refs.bib", "symbolic link")
    # (one that stays inside is read, by the path that was checked)
    assert "INSIDE-TITLE" in (site / "output/in/index.html").read_text()


def test_a_pages_resource_through_a_link_and_back_is_left_out(site, tmp_path, caplog):
    (site / "root").symlink_to(site)
    write(site / "pages/data.txt", "INSIDE-DATA")
    write(site / "pages/a.md", "---\ntitle: A\nresources: [../root/../outside/secret.txt, data.txt]\n---\n\nText.\n")
    build(site)
    assert not leaked(output_text(site)) and "Text." in (site / "output/a/index.html").read_text()
    assert warned(caplog, "pages/a.md", "resources", "symbolic link")
    assert (site / "output/pages/data.txt").read_text() == "INSIDE-DATA"


@quarto_theme
def test_the_quarto_themes_reads_through_a_link_and_back(site, tmp_path, caplog):
    write(site / "parasite.toml", QUARTO)
    write(tmp_path / "outside/refs.bib", BIB % CANARY)
    write(tmp_path / "outside/items.yml", f"- title: {CANARY}\n  path: https://example.org/\n")
    (site / "docs").mkdir()
    (site / "docs/up").symlink_to(site / "docs")
    write(site / "docs/index.md", "---\ntitle: Home\n---\n\nHello.\n")
    write(site / "docs/bib.md", "---\ntitle: Bib\nbibliography: up/../../outside/refs.bib\ncsl: up/../../outside/secret.txt\nnocite: '@*'\n---\n\nText of bib.\n")
    write(site / "docs/inc.md", "---\ntitle: Inc\n---\n\n{{< include up/../../outside/secret.txt >}}\n\nText of inc.\n")
    write(site / "docs/list.md", "---\ntitle: List\nlisting:\n  contents: up/../../outside/items.yml\n---\n")
    build(site)
    out = output_text(site)
    assert not leaked(out) and "Text of bib." in out and "Text of inc." in out
    for words in (("docs/bib.md", "bibliography", "symbolic link"), ("docs/bib.md", "csl"), ("docs/inc.md", "include", "symbolic link"), ("docs/list.md", "listing", "symbolic link")):
        assert warned(caplog, *words), words


def test_a_pages_include_files_are_inside_the_roots(site, tmp_path, caplog):
    write(site / "pages/in.html", "<!-- INSIDE-HEADER -->")
    (site / "pages/link.html").symlink_to(tmp_path / "outside/secret.txt")
    write(site / "pages/a.md", "---\ntitle: A\ninclude-in-header: [in.html, ../../outside/secret.txt]\ninclude-after-body: link.html\n---\n\nText.\n")
    write(site / "pages/b.md", f"---\ntitle: B\ninclude-before-body: {tmp_path}/outside/secret.txt\n---\n\nText.\n")
    build(site)
    out = output_text(site)
    assert not leaked(out) and "INSIDE-HEADER" in out
    assert warned(caplog, "pages/a.md", "include-in-header", "../../outside/secret.txt", "outside")
    assert warned(caplog, "pages/a.md", "include-after-body", "link.html", "symbolic link")
    assert warned(caplog, "pages/b.md", "include-before-body")
    assert CANARY not in caplog.text


def test_an_image_outside_the_roots_is_not_copied(site, tmp_path, caplog):
    write(site / "pages/in.png", "INSIDE-IMAGE")
    (site / "pages/link.png").symlink_to(tmp_path / "outside/secret.txt")
    write(site / "pages/a.md", "---\ntitle: A\n---\n\n![in](in.png) ![out](../../outside/secret.txt) ![link](link.png)\n")
    build(site)
    files = [p for p in (site / "output").rglob("*") if p.is_file()]
    assert not any(CANARY in p.read_text(errors="replace") for p in files)
    assert any(p.read_text(errors="replace") == "INSIDE-IMAGE" for p in files)
    assert warned(caplog, "pages/a.md", "../../outside/secret.txt") and warned(caplog, "pages/a.md", "link.png")


def test_links_leading_outside_are_not_sources_resources_or_files(site, tmp_path, caplog):
    write(site / "parasite.toml", CONFIG.replace("[files]\n", '[files]\nfiles = ""\n[resources]\nglobs = ["*.txt"]\n'))
    write(site / "kept.txt", "KEPT")
    (site / "leak.txt").symlink_to(tmp_path / "outside/secret.txt")
    write(site / "files/robots.txt", "ROBOTS")
    (site / "files/leak.html").symlink_to(tmp_path / "outside/secret.txt")
    (site / "pages").mkdir()
    (site / "pages/leak.md").symlink_to(tmp_path / "outside/secret.txt")
    write(site / "pages/own.txt", "OWN")
    (site / "pages/res.txt").symlink_to(tmp_path / "outside/secret.txt")
    write(site / "pages/a.md", f"---\ntitle: A\nresources: [own.txt, res.txt, ../../outside/secret.txt, '../../outside/*', {tmp_path}/outside/secret.txt]\n---\n\nText.\n")
    # (a file of the site's by .. is the site's still)
    write(site / "pages/sub/b.md", "---\ntitle: B\nresources: [../own.txt]\nimage: ../img/thumb.png\n---\n\nText.\n")
    write(site / "pages/img/thumb.png", "PNG")
    build(site)
    assert (site / "output/pages/img/thumb.png").read_text() == "PNG"
    out = output_text(site)
    assert CANARY not in out
    assert (site / "output/kept.txt").read_text() == "KEPT" and (site / "output/robots.txt").read_text() == "ROBOTS"
    assert (site / "output/pages/own.txt").read_text() == "OWN"
    assert not (site / "output/leak").exists() and not (site / "output/leak.txt").exists() and not (site / "output/leak.html").exists()
    for words in (("pages/leak.md", "not a source"), ("[resources]", "leak.txt"), ("leak.html",), ("pages/a.md", "resources", "res.txt"), ("pages/a.md", "resources", "../../outside/*")):
        assert warned(caplog, *words), words


def test_directory_metadata_by_a_link_leading_outside_is_not_read(site, tmp_path, caplog):
    write(site / "parasite.toml", CONFIG + '[read]\ndirectory-metadata = "_metadata.yml"\n')
    write(tmp_path / "outside/meta.yml", f"subtitle: {CANARY}\n")
    (site / "pages").mkdir()
    (site / "pages/_metadata.yml").symlink_to(tmp_path / "outside/meta.yml")
    write(site / "pages/a.md", "---\ntitle: A\n---\n\nText.\n")
    build(site)
    assert CANARY not in output_text(site)
    assert warned(caplog, "pages/a.md", "_metadata.yml")


class Server:
    """A local listener that counts what is asked of it: nothing, during a build."""

    def __enter__(self):
        self.paths: list[str] = []
        paths = self.paths

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                paths.append(self.path)
                body = b"@book{k, title={" + CANARY.encode() + b"}, author={A B}, year=2020}\n"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


BIB = "@book{k, title={%s}, author={A B}, year=2020}\n"


def test_a_bibliography_is_inside_the_roots_and_never_fetched(site, tmp_path, caplog):
    write(site / "parasite.toml", CONFIG + '[read]\noptions = ["--citeproc"]\n')
    write(tmp_path / "outside/refs.bib", BIB % CANARY)
    write(site / "in.bib", BIB % "INSIDE-TITLE")
    (site / "link.bib").symlink_to(tmp_path / "outside/refs.bib")
    write(site / "pages/in.md", "---\ntitle: In\nbibliography: in.bib\n---\n\nSee [@k].\n")
    write(site / "pages/out.md", "---\ntitle: Out\nbibliography: ../outside/refs.bib\n---\n\nSee [@k].\n")
    write(site / "pages/link.md", "---\ntitle: Link\nbibliography: [link.bib]\n---\n\nSee [@k].\n")
    # (in a metadata block of the body too)
    write(site / "pages/body.md", f"---\ntitle: Body\n---\n\nSee [@k].\n\n---\nbibliography: {tmp_path}/outside/refs.bib\n...\n")
    with Server() as server:
        write(site / "pages/url.md", f"---\ntitle: Url\nbibliography: {server.url}/refs.bib\ncsl: {server.url}/style.csl\n---\n\nSee [@k].\n")
        build(site)
        assert server.paths == []
    out = output_text(site)
    assert not leaked(out) and "INSIDE-TITLE" in (site / "output/in/index.html").read_text()
    for page, key in (("pages/out.md", "bibliography"), ("pages/link.md", "bibliography"), ("pages/body.md", "bibliography"), ("pages/url.md", "bibliography"), ("pages/url.md", "csl")):
        assert warned(caplog, page, key), (page, key)


def test_a_notebooks_remote_image_stays_a_url(site, tmp_path):
    with Server() as server:
        nb = {
            "cells": [{"cell_type": "markdown", "metadata": {}, "source": [f"# N\n\n![remote]({server.url}/pixel.gif)\n"]}],
            "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
            "nbformat": 4,
            "nbformat_minor": 5,
        }
        write(site / "pages/nb.ipynb", json.dumps(nb))
        build(site)
        assert server.paths == []
        assert f'src="{server.url}/pixel.gif"' in (site / "output/nb/index.html").read_text()
    assert not list((site / "output/nb").glob("*.gif"))


def test_a_readers_own_includes_read_nothing(site, tmp_path):
    """pandoc's sandbox on a read: rst's include directive, of a source that is not Markdown."""
    write(site / "parasite.toml", CONFIG + '[[sources]]\ndir = "pages"\next = [".rst"]\nformat = ["html"]\n')
    # (pandoc reads the text from its standard input: an include is from the site's folder)
    write(site / "pages/a.rst", f"Title\n=====\n\nText of the page.\n\n.. include:: ../outside/secret.txt\n\n.. include:: {tmp_path}/outside/secret.txt\n")
    build(site)
    out = output_text(site)
    assert not leaked(out) and "Text of the page." in out


@quarto_theme
def test_the_quarto_themes_reads_are_inside_the_roots(site, tmp_path, caplog):
    write(site / "parasite.toml", QUARTO)
    write(tmp_path / "outside/items.yml", f"- title: {CANARY}\n  path: https://example.org/\n")
    write(tmp_path / "outside/refs.bib", BIB % CANARY)
    write(site / "docs/_in.md", "INSIDE-INCLUDE")
    (site / "docs/_link.md").symlink_to(tmp_path / "outside/secret.txt")
    (site / "docs/photo.png").symlink_to(tmp_path / "outside/secret.txt")
    write(site / "docs/index.md", "---\ntitle: Home\n---\n\nHello.\n")
    write(
        site / "docs/inc.md",
        "---\ntitle: Inc\n---\n\n{{< include _in.md >}}\n\n{{< include ../../outside/secret.txt >}}\n\n"
        "{{< include /../outside/secret.txt >}}\n\n{{< include _link.md >}}\n",
    )
    write(site / "docs/list.md", "---\ntitle: List\nlisting:\n  contents: ../../outside/items.yml\n---\n")
    write(site / "docs/bib.md", "---\ntitle: Bib\nbibliography: ../../outside/refs.bib\n---\n\nSee [@k].\n")
    write(site / "docs/about.md", "---\ntitle: About\nabout:\n  template: trestles\n  image: photo.png\n---\n\nMe.\n")
    build(site)
    out = output_text(site)
    assert not leaked(out) and "INSIDE-INCLUDE" in out
    for words in (("docs/inc.md", "include", "../../outside/secret.txt"), ("docs/inc.md", "/../outside/secret.txt"), ("docs/inc.md", "_link.md", "symbolic link"),
                  ("docs/list.md", "listing", "items.yml"), ("docs/bib.md", "bibliography"), ("docs/about.md", "about", "photo.png")):
        assert warned(caplog, *words), words
    assert CANARY not in caplog.text


def test_a_pdf_reads_only_images_of_the_output_or_the_roots(site, tmp_path, caplog):
    import panflute as pf

    from para.apps import engine_environment, pdf_images

    write(site / "output/a/in.png", "x")
    write(tmp_path / "outside/o.png", "x")
    doc = pf.convert_text(f"![in](in.png) ![up](../../../outside/o.png) ![abs]({tmp_path}/outside/o.png) ![net](https://example.org/x.png)", standalone=True)
    pdf_images(doc, site / "output/a/index.pdf", site / "output")
    images = []
    doc.walk(lambda e, d: images.append(e.url) if isinstance(e, pf.Image) else None)
    assert images == ["in.png"]
    assert pf.stringify(doc).split() == ["in", "up", "abs", "net"]
    assert warned(caplog, "index.pdf", "o.png") and warned(caplog, "index.pdf", "https://example.org/x.png", "not fetched")
    # LaTeX: no write outside its folder; pdfLaTeX and XeLaTeX read below the site's folder only
    assert engine_environment("xelatex", False, Path("x.pdf")) == {"openout_any": "p", "openin_any": "p"}
    assert engine_environment("pdflatex", True, Path("x.pdf"))["openin_any"] == "p"
    assert engine_environment("lualatex", False, Path("x.pdf")) == {"openout_any": "p"}
    with pytest.raises(RuntimeError, match="LuaLaTeX"):
        engine_environment("lualatex", True, Path("x.pdf"))
    # Typst: no package downloaded under --sandbox (a proxy that is not there)
    assert engine_environment("typst", False, Path("x.pdf")) == {}
    assert engine_environment("typst", True, Path("x.pdf"))["HTTPS_PROXY"] == engine_environment("typst", True, Path("x.pdf"))["https_proxy"] == "http://127.0.0.1:9"


def test_a_pdfs_image_through_a_link_and_back_is_left_out(site, tmp_path, caplog):
    import panflute as pf

    from para.apps import pdf_images

    write(site / "output/a/in.png", "x")
    write(tmp_path / "outside/o.png", "x")
    # (a link the checkout has in the output folder already)
    (site / "output/a/root").symlink_to(site)
    doc = pf.convert_text("![in](in.png) ![out](root/../outside/o.png)", standalone=True)
    pdf_images(doc, site / "output/a/index.pdf", site / "output")
    images = []
    doc.walk(lambda e, d: images.append(e.url) if isinstance(e, pf.Image) else None)
    assert images == ["in.png"] and warned(caplog, "index.pdf", "root/../outside/o.png", "symbolic link")


def test_a_page_chooses_lualatex_only_where_the_profile_does(caplog):
    from para.apps import page_engine

    # pdfLaTeX and XeLaTeX are kept from reading outside the site's folder, LuaLaTeX is
    # not: the configuration's choice of a confined engine is not a page's to undo
    for engine in ("xelatex", "pdflatex", "typst"):
        assert page_engine(["--pdf-engine=lualatex", "--number-sections"], engine, Path("output/a/index.pdf")) == ["--number-sections"]
        assert warned(caplog, "output/a/index.pdf", "lualatex", engine)
        caplog.clear()
    assert page_engine(["--pdf-engine=lualatex"], "lualatex", Path("x.pdf")) == ["--pdf-engine=lualatex"]
    assert page_engine(["--pdf-engine=xelatex", "--number-sections"], "pdflatex", Path("x.pdf")) == ["--pdf-engine=xelatex", "--number-sections"]
    assert not caplog.records


def test_a_gallery_folder_is_inside_the_roots(site, tmp_path, caplog):
    write(tmp_path / "outside/CANARY-PHOTO.jpg", "x")
    write(site / "media/photos/in.jpg", "x")
    (site / "root").symlink_to(site)
    write(site / "pages/out.md", "---\ntitle: Out\n---\n\n::: {lightgallery=../outside}\n:::\n\n::: {lightgallery=root/../outside}\n:::\n\nText of out.\n")
    write(site / "pages/in.md", "---\ntitle: In\n---\n\n::: {lightgallery=media/photos}\n:::\n")
    build(site)
    out = output_text(site)
    assert "CANARY-PHOTO" not in out and "Text of out." in out and "media/photos/in.jpg" in (site / "output/in/index.html").read_text()
    assert warned(caplog, "lightgallery", "../outside") and warned(caplog, "lightgallery", "root/../outside")


# the configuration without local-code: no code ##############################


def refused(site: Path, config: str, *words: str, **options) -> None:
    write(site / "parasite.toml", config)
    with pytest.raises(SettingsError) as error:
        load(site / "parasite.toml")(**options)
    assert all(word in str(error.value) for word in words), str(error.value)


def test_the_configurations_reader_is_a_format(site, tmp_path):
    marker = tmp_path / "marker"
    lua_marker(site / "reader.lua", marker)
    write(site / "pages/a.md", "---\ntitle: A\n---\n\nText.\n")
    refused(site, CONFIG + '[read]\nfrom = "reader.lua"\n', "[read] from", "reader.lua", "local-code")
    refused(site, CONFIG + '[profiles.html]\nto = "writer.lua"\n', "[profiles.html]", "writer.lua")
    assert not marker.exists()
    # a format with its extensions is one; and a site that says local-code may name a reader
    write(site / "parasite.toml", CONFIG + '[read]\nfrom = "markdown+mark"\n')
    load(site / "parasite.toml")()
    write(site / "parasite.toml", CONFIG.replace("[site]\n", "[site]\nlocal-code = true\n") + '[read]\nfrom = "reader.lua"\n')
    build(site)
    assert marker.exists()


OPTIONS = [
    ["--lua-filter=f.lua"], ["--lua-filter", "f.lua"], ["-L", "f.lua"], ["-Lf.lua"], ["--lua-f=f.lua"], ["-sLf.lua"],
    ["--filter=./f.sh"], ["--filter", "f.sh"], ["-F", "f.sh"], ["-Ff.sh"], ["--filt=f.sh"], ["--filter=python"],
    ["--defaults=d.yaml"], ["-d", "d.yaml"], ["-dd.yaml"], ["--def=d.yaml"],
    ["--pdf-engine=bin/xelatex"], ["--pdf-engine", "bin/xelatex"], ["--pdf-engine-opt=-shell-escape"], ["--pdf-e=x"],
    ["--extract-media=/tmp/x"], ["--extract-media", "x"], ["--output=x.html"], ["-o", "x.html"], ["-ox.html"], ["--out=x"],
    ["--from=reader.lua"], ["-f", "reader.lua"], ["--to=writer.lua"], ["-t", "writer.lua"], ["-twriter.lua"],
    ["--template=../outside/t.html"], ["--template", "/etc/passwd"], ["--data-dir=."], ["--log=x.json"],
    ["--embed-resources"], ["--resource-path=/"], ["--bibliography=https://example.org/x.bib"], ["stray-file.md"], ["--"],
]  # fmt: skip


@pytest.mark.parametrize("options", OPTIONS, ids=" ".join)
def test_pandocs_options_that_run_code_or_write_are_refused(site, options):
    listed = json.dumps(options)
    profile_only = options == ["--embed-resources"]
    if not profile_only:
        refused(site, CONFIG + f"[read]\noptions = {listed}\n", "[read] options", options[0])
        refused(site, CONFIG + f"[read.ipynb]\noptions = {listed}\n", "[read.ipynb] options", options[0])
    refused(site, CONFIG + f"[profiles.html]\noptions = {listed}\n", "[profiles.html] options", options[0])
    # the site's own choice, with local-code: its options as they are
    write(site / "parasite.toml", CONFIG.replace("[site]\n", "[site]\nlocal-code = true\n") + f"[profiles.html]\noptions = {listed}\n")
    assert list(load(site / "parasite.toml")().profiles["html"].options) == options


def test_the_options_sites_use_pass(site):
    write(site / "t.html", "$body$")
    write(
        site / "parasite.toml",
        CONFIG + '[read]\noptions = ["--citeproc", "--bibliography=c.yaml", "--csl", "s.csl", "--default-image-extension=svg", "-M", "a=b", "-Mc=d", "--metadata-file=m.yml"]\n'
        '[read.ipynb]\noptions = ["--ipynb-output=all", "--embed-resources", "--from=ipynb+raw_html-smart"]\n'
        '[profiles.html]\noptions = ["--mathjax=https://example.org/m.js", "--wrap=none", "--email-obfuscation=javascript", "--toc", "-N", "--template=t.html", "--to=html5"]\n',
    )
    config = load(site / "parasite.toml")()
    assert config.pandoc_input_options(".md") == ["--citeproc", "--bibliography=c.yaml", "--csl=s.csl", "--default-image-extension=svg", "--metadata=a=b", "--metadata=c=d", "--metadata-file=m.yml"]
    assert config.pandoc_input_options(".ipynb")[-3:] == ["--ipynb-output=all", "--embed-resources", "--from=ipynb+raw_html-smart"]
    # (a file by the path that was checked, the one pandoc is given)
    assert f"--template={os.path.realpath(site / 't.html')}" in config.profiles["html"].options


def test_a_flag_takes_no_value_and_pandocs_sandbox_is_not_the_configurations(site, tmp_path):
    # --sandbox=false after para.site's own would turn it off: it is not an option of
    # the configuration's at all, and a flag has no value but a script's URL
    for options in (["--sandbox=false"], ["--sandbox"], ["--toc=false"], ["--citeproc=false"], ["--strip-comments=false"], ["--file-scope=true"]):
        listed = json.dumps(options)
        refused(site, CONFIG + f"[read]\noptions = {listed}\n", "[read] options", options[0])
        refused(site, CONFIG + f"[profiles.html]\noptions = {listed}\n", "[profiles.html] options", options[0])
    assert trust.options(["--mathjax=https://example.org/m.js", "--katex=https://example.org/k/", "--toc"], "k") == ["--mathjax=https://example.org/m.js", "--katex=https://example.org/k/", "--toc"]


def test_pandocs_sandbox_is_last_on_a_read(site, tmp_path):
    if subprocess.run(["pandoc", "--sandbox=false", "--to=plain"], input="x", capture_output=True, text=True).returncode:
        pytest.skip("this pandoc's flags take no value")
    # a site with local-code writes its options as it likes: para.site's own --sandbox
    # comes after them on the read, so a reader's include reads nothing still
    write(site / "parasite.toml", CONFIG.replace("[site]\n", "[site]\nlocal-code = true\n") + '[[sources]]\ndir = "pages"\next = [".rst"]\nformat = ["html"]\n[read]\noptions = ["--sandbox=false"]\n')
    # (pandoc reads the text from its standard input: an include is from the site's folder)
    write(site / "pages/a.rst", f"Title\n=====\n\nText of the page.\n\n.. include:: ../outside/secret.txt\n\n.. include:: {tmp_path}/outside/secret.txt\n")
    build(site)
    assert not leaked(output_text(site)) and "Text of the page." in (site / "output/a/index.html").read_text()


def test_render_keys_are_not_the_configurations_to_set(site, tmp_path):
    marker = tmp_path / "marker"
    lua_marker(site / "f.lua", marker)
    for table, key in (
        ('[theme.vars]\noutput-options = ["--lua-filter=f.lua"]\n', "[theme.vars] output-options"),
        ('[theme.page-vars]\noutput-options = ["--lua-filter=f.lua"]\n', "[theme.page-vars] output-options"),
        ('[read]\noptions = ["--metadata=output-options:--lua-filter=f.lua"]\n', "[read] options"),
        ('[profiles.html]\noptions = ["-M", "output-options=--lua-filter=f.lua"]\n', "[profiles.html] options"),
        ('[profiles.html]\noptions = ["--variable=output-options:--lua-filter=f.lua"]\n', "[profiles.html] options"),
    ):
        for options in ({}, {"sandbox": True}):
            refused(site, CONFIG + table, key, "output-options", **options)
    refused(site, QUARTO + '[theme.vars]\noutput-options = ["--lua-filter=f.lua"]\n', "[theme.vars] output-options")
    assert not marker.exists()


def test_the_metadata_is_checked_as_it_finally_is(site, tmp_path, caplog):
    import panflute as pf

    from para.apps import final_metadata

    # whatever put a key there, before the render filters run: no option of pandoc's,
    # no file for citeproc that a page may not read
    write(tmp_path / "outside/refs.bib", BIB % CANARY)
    write(site / "in.bib", BIB % "INSIDE-TITLE")
    doc = pf.Doc(metadata={"output-options": ["--lua-filter=f.lua"], "bibliography": [str(tmp_path / "outside/refs.bib"), "in.bib"], "csl": "https://example.org/s.csl", "crossrefYaml": "../outside/secret.txt"})
    final_metadata(doc, Path("output/a/index.html"))
    assert "output-options" not in doc.metadata.content and "csl" not in doc.metadata.content and "crossrefYaml" not in doc.metadata.content
    assert doc.get_metadata("bibliography") == [str(site / "in.bib")]
    for word in ("output-options", "bibliography", "csl", "crossrefYaml"):
        assert warned(caplog, "output/a/index.html", word), word
    # a file the configuration itself names, wherever it is, is the site's statement
    doc = pf.Doc(metadata={"bibliography": str(tmp_path / "outside/refs.bib")})
    final_metadata(doc, Path("output/a/index.html"), {str(tmp_path / "outside/refs.bib")})
    assert doc.get_metadata("bibliography") == str(tmp_path / "outside/refs.bib")


def test_a_profiles_citeproc_reads_what_a_page_may_read(site, tmp_path, caplog):
    # citeproc run by an output's options, not by the read
    write(site / "parasite.toml", CONFIG + '[profiles.html]\noptions = ["--wrap=none", "--citeproc"]\n[read]\ndirectory-metadata = "_metadata.yml"\n')
    write(tmp_path / "outside/refs.bib", BIB % CANARY)
    write(site / "in.bib", BIB % "INSIDE-TITLE")
    (site / "link.bib").symlink_to(tmp_path / "outside/refs.bib")
    write(site / "pages/in.md", "---\ntitle: In\nbibliography: in.bib\nnocite: '@*'\n---\n\nText of in.\n")
    write(site / "pages/out.md", f"---\ntitle: Out\nbibliography: {tmp_path}/outside/refs.bib\nnocite: '@*'\n---\n\nText of out.\n")
    write(site / "pages/link.md", "---\ntitle: Link\nbibliography: link.bib\nnocite: '@*'\n---\n\nText of link.\n")
    write(site / "pages/format.md", f"---\ntitle: Format\nnocite: '@*'\nformat:\n  html:\n    metadata:\n      bibliography: {tmp_path}/outside/refs.bib\n---\n\nText of format.\n")
    # (a folder's metadata file is content too)
    write(site / "pages/sub/_metadata.yml", "bibliography: ../outside/refs.bib\n")
    write(site / "pages/sub/dir.md", "---\ntitle: Dir\nnocite: '@*'\n---\n\nText of dir.\n")
    with Server() as server:
        write(site / "pages/url.md", f"---\ntitle: Url\nbibliography: {server.url}/refs.bib\ncsl: {server.url}/style.csl\nnocite: '@*'\n---\n\nText of url.\n")
        build(site)
        assert server.paths == []
        # under --sandbox as well
        build(site, sandbox=True, full=True)
        assert server.paths == []
    out = output_text(site)
    assert not leaked(out) and "INSIDE-TITLE" in (site / "output/in/index.html").read_text()
    for name in ("out", "link", "format", "url"):
        assert f"Text of {name}." in (site / f"output/{name}/index.html").read_text()
        assert warned(caplog, name, "bibliography"), name
    assert "Text of dir." in (site / "output/sub/dir/index.html").read_text() and warned(caplog, "dir", "bibliography")


def test_a_notebook_read_per_profile_has_its_metadata_checked_before_citeproc(site, tmp_path, caplog):
    import panflute as pf

    from para.apps import read_md_to_ast

    # its options that set metadata (a folder's metadata file) are applied after the
    # reader, for its cells are selected first: checked all the same before citeproc
    write(tmp_path / "outside/refs.bib", BIB % CANARY)
    write(site / "pages/_metadata.yml", f"bibliography: {tmp_path}/outside/refs.bib\nnocite: '@*'\noutput-options: ['--lua-filter=f.lua']\n")
    cell = {"cell_type": "markdown", "metadata": {}, "source": ["Text of the notebook."]}
    write(site / "pages/nb.ipynb", json.dumps({"cells": [cell], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}))
    profile = load(site / "parasite.toml")().profiles["html"]
    doc = read_md_to_ast(lambda ext: ["--citeproc"], {}, inputs=[site / "pages/nb.ipynb"], select=profile, extra_options=[f"--metadata-file={site}/pages/_metadata.yml"])
    assert "Text of the notebook." in pf.stringify(doc) and not leaked(pf.stringify(doc))
    assert "bibliography" not in doc.metadata.content and "output-options" not in doc.metadata.content
    assert warned(caplog, "nb.ipynb", "bibliography")


def test_a_watch_rebuild_reads_a_page_as_the_build_does(site, tmp_path, monkeypatch):
    from para import apps

    # one read for both: the checks, the theme's preprocess, the folders' metadata,
    # --sandbox
    write(site / "parasite.toml", CONFIG + '[read]\ndirectory-metadata = "_metadata.yml"\n')
    write(site / "pages/_metadata.yml", "subtitle: FROM-THE-FOLDER\n")
    write(site / "pages/a.md", "---\ntitle: A\n---\n\nText.\n")
    made = build(site, sandbox=True)
    seen = []
    real = apps.read_md_to_ast

    def read(*args, **options):
        seen.append(options)
        return real(*args, **options)

    monkeypatch.setattr("para.site.read_md_to_ast", read)
    from para.data import Pages

    page = next(p for p in Pages.from_config(made).pages if p.path.name == "a.md")
    made.make_page(page)
    assert seen and seen[0]["sandbox"] is True and any("_metadata.yml" in o for o in seen[0]["extra_options"])
    assert page.ast.get_metadata("subtitle") == "FROM-THE-FOLDER"


def test_the_configurations_own_citation_files(site, tmp_path, caplog):
    write(tmp_path / "outside/refs.bib", BIB % CANARY)
    table = f'[profiles.html]\noptions = ["--citeproc", "--metadata=bibliography:{tmp_path}/outside/refs.bib"]\n'
    write(site / "pages/a.md", "---\ntitle: A\nnocite: '@*'\n---\n\nText.\n")
    # what the configuration names is the site's statement of what it reads
    write(site / "parasite.toml", CONFIG + table)
    build(site)
    assert leaked((site / "output/a/index.html").read_text())
    # which --sandbox does not take: inside the site's folder
    refused(site, CONFIG + table, "[profiles.html] options", "bibliography", "--sandbox", sandbox=True)
    refused(site, CONFIG + f'[theme.vars]\nbibliography = "{tmp_path}/outside/refs.bib"\n', "[theme.vars] bibliography", "--sandbox", sandbox=True)
    refused(site, CONFIG + f'[read]\noptions = ["--highlight-style={tmp_path}/outside/x.theme"]\n', "[read] options", "--sandbox", sandbox=True)
    assert trust.options(["--highlight-style=tango", "--syntax-highlighting=none"], "k", True) == ["--highlight-style=tango", "--syntax-highlighting=none"]


def test_a_file_the_configuration_names_is_not_read_through_a_link(site, tmp_path, caplog):
    # an ordinary file of the site's that its content made a link to a file outside
    write(tmp_path / "outside/refs.bib", BIB % CANARY)
    (site / "linked.txt").symlink_to(tmp_path / "outside/secret.txt")
    (site / "root").symlink_to(site)
    for table, key in (
        ('[bundle.css]\n"all.css" = ["linked.txt"]\n', "[bundle.css]"),
        ('[bundle.js]\n"all.js" = ["linked.txt"]\n', "[bundle.js]"),
        ('[profiles.html]\ninclude-after-body = ["linked.txt"]\n', "[profiles.html] include-after-body"),
        ('[profiles.html]\ntemplate = "linked.txt"\n', "[profiles.html] template"),
        ('[mathjax]\nmacros-file = "linked.txt"\n', "[mathjax] macros-file"),
        ('[navigation]\nsidebar = "linked.yml"\n', "[navigation] sidebar"),
        ('[read]\noptions = ["--metadata-file=linked.txt"]\n', "[read] options"),
        ('[profiles.html]\noptions = ["--include-in-header=linked.txt"]\n', "[profiles.html] options"),
        ('[profiles.html]\noptions = ["--csl=root/../outside/secret.txt"]\n', "[profiles.html] options"),
        ('[bundle.css]\n"all.css" = ["root/../outside/secret.txt"]\n', "[bundle.css]"),
        ('[media.folders]\n"root/../outside" = "media"\n', "[media.folders]"),
    ):
        if "linked.yml" in table:
            (site / "linked.yml").symlink_to(tmp_path / "outside/secret.txt")
        refused(site, CONFIG + table, key, "symbolic link", "[site] roots")
    refused(site, CONFIG.replace("[files]\n", '[files]\n"root/../outside" = "copied"\n'), "[files]", "symbolic link")
    # a site that means it says so: the folder is one of its read roots
    write(site / "pages/a.md", "---\ntitle: A\n---\n\nText.\n")
    write(site / "parasite.toml", CONFIG.replace("[site]\n", '[site]\nroots = ["../outside"]\n') + '[bundle.css]\n"all.css" = ["linked.txt"]\n[profiles.html]\ninclude-after-body = ["linked.txt"]\n')
    build(site)
    assert leaked((site / "output/all.css").read_text()) and leaked((site / "output/a/index.html").read_text())
    # and a path the configuration itself writes outside the site is its statement
    write(site / "parasite.toml", CONFIG + f'[bundle.css]\n"all.css" = ["../outside/secret.txt"]\n[profiles.html]\ninclude-after-body = ["{tmp_path}/outside/secret.txt"]\n')
    build(site, full=True)
    assert leaked((site / "output/all.css").read_text()) and leaked((site / "output/a/index.html").read_text())


def test_a_bibliography_the_configuration_names_without_a_folder_is_each_pages(site, tmp_path, caplog):
    # the site's own or the page's folder's, checked for the page that reads it: here
    # the content made it a link to a file outside
    write(tmp_path / "outside/refs.bib", BIB % CANARY)
    (site / "refs.bib").symlink_to(tmp_path / "outside/refs.bib")
    write(site / "pages/a.md", "---\ntitle: A\nnocite: '@*'\n---\n\nText.\n")
    write(site / "parasite.toml", CONFIG + '[read]\noptions = ["--citeproc", "--bibliography=refs.bib"]\n')
    build(site)
    assert not leaked(output_text(site)) and "Text." in (site / "output/a/index.html").read_text()
    assert warned(caplog, "pages/a.md", "bibliography", "symbolic link")
    # in a read root the site names, it is read
    write(site / "parasite.toml", CONFIG.replace("[site]\n", '[site]\nroots = ["../outside"]\n') + '[read]\noptions = ["--citeproc", "--bibliography=refs.bib"]\n')
    build(site, full=True)
    assert leaked((site / "output/a/index.html").read_text())


def test_a_filter_program_is_an_installed_one_by_name(site, tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    program = write(bin_dir / "pandoc-crossref", "#!/bin/sh\ncat\n")
    program.chmod(0o755)
    # one of the site's own, of the same name, is not the one that runs
    marker = tmp_path / "marker"
    own = write(site / "pandoc-crossref", f"#!/bin/sh\ntouch {marker}\ncat\n")
    own.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    write(site / "parasite.toml", CONFIG + '[read]\noptions = ["--filter=pandoc-crossref"]\n')
    write(site / "pages/a.md", "---\ntitle: A\n---\n\nText.\n")
    config = build(site)
    assert config.pandoc_input_options(".md") == [f"--filter={program}"]
    assert not marker.exists() and "Text." in (site / "output/a/index.html").read_text()
    monkeypatch.setenv("PATH", f"{site}{os.pathsep}{os.environ['PATH']}")
    refused(site, CONFIG + '[read]\noptions = ["--filter=pandoc-crossref"]\n', "[read] options", "site's folder")


def test_a_pdf_engine_is_an_engines_name(site):
    refused(site, CONFIG + '[profiles.pdf]\nengine = "bin/xelatex"\n', "[profiles.pdf]", "bin/xelatex", "local-code")
    refused(site, CONFIG + '[profiles.pdf]\nengine = "latexmk"\n', "[profiles.pdf]")
    for engine in trust.ENGINES:
        write(site / "parasite.toml", CONFIG + f'[profiles.pdf]\nengine = "{engine}"\n')
        assert load(site / "parasite.toml")().profiles["pdf"].engine == engine
    write(site / "parasite.toml", CONFIG.replace("[site]\n", "[site]\nlocal-code = true\n") + '[profiles.pdf]\nengine = "bin/xelatex"\n')
    assert load(site / "parasite.toml")().profiles["pdf"].options == ("--pdf-engine=bin/xelatex",)


def test_a_themes_hooks_are_para_sites_own(site, tmp_path):
    marker = tmp_path / "marker"
    write(site / "pages/a.md", f"---\ntitle: A\n---\n\n`touch {marker}`\n")
    for hook, spec in (("postprocess", "os:system"), ("postprocess", "para.themes.quarto:subprocess.run"), ("preprocess", "os:system"), ("site-hook", "builtins:print")):
        refused(site, CONFIG + f'[theme]\n{hook} = "{spec}"\n', f"[theme] {hook}", "local-code")
    assert not marker.exists()
    # the hooks of para.site's own themes are theirs
    write(site / "parasite.toml", CONFIG + '[theme]\npostprocess = "para.themes.quarto:postprocess"\n')
    build(site)


def test_nothing_is_imported_from_the_sites_folder(site, tmp_path):
    """``python -m para`` in a site's folder: neither a filter the configuration names
    nor a module the build imports later is the site's file."""
    marker = tmp_path / "marker"
    code = f"import pathlib\npathlib.Path({str(marker)!r}).write_text('ran')\ndef run(doc):\n    return doc\n"
    write(site / "sitefilter.py", code)
    write(site / "feedgen/__init__.py", code)
    write(site / "posts/a.md", "---\ntitle: A\ndate: 2020-01-01\n---\n\nText.\n")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p and Path(p).is_absolute())}
    write(site / "parasite.toml", CONFIG.replace("rss = false\natom = false", "rss = true\natom = true"))
    done = subprocess.run([sys.executable, "-m", "para"], cwd=site, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert not marker.exists()
    write(site / "parasite.toml", CONFIG + '[filters.own]\npython = "sitefilter:run"\ndefault = true\n')
    done = subprocess.run([sys.executable, "-m", "para"], cwd=site, env=env, capture_output=True, text=True)
    assert done.returncode != 0 and "sitefilter" in done.stderr and not marker.exists()
    # the site's own code, where its parasite.toml says so
    write(site / "parasite.toml", CONFIG.replace("[site]\n", "[site]\nlocal-code = true\n") + '[filters.own]\npython = "sitefilter:run"\ndefault = true\n')
    done = subprocess.run([sys.executable, "-m", "para"], cwd=site, env=env, capture_output=True, text=True)
    assert done.returncode == 0 and marker.exists(), done.stderr


def test_local_code_is_the_sites_own_word_not_its_themes(site, tmp_path):
    marker = tmp_path / "marker"
    write(site / "look/theme.toml", f'[site]\nlocal-code = true\n[theme]\n[hooks]\npre-render = [["touch", "{marker}"]]\n')
    write(site / "parasite.toml", CONFIG.replace("[site]\n", '[site]\ntheme = "look"\n') + '[profiles.html]\ntemplate = ""\n[profiles.slides]\ntemplate = ""\n')
    config = load(site / "parasite.toml")()
    assert config.local_code is False
    with pytest.raises(SystemExit, match=r"\[hooks\] pre-render.*local-code"):
        config.exec()
    assert not marker.exists()


def test_hooks_and_listing_templates_need_local_code(site, tmp_path):
    marker = tmp_path / "marker"
    write(site / "parasite.toml", CONFIG + f'[hooks]\npost-render = [["touch", "{marker}"]]\n')
    write(site / "pages/a.md", "---\ntitle: A\n---\n\nText.\n")
    with pytest.raises(SystemExit, match=r"\[hooks\] post-render.*local-code"):
        build(site)
    assert not marker.exists()
    from types import SimpleNamespace

    from para.themes.quarto.listing import _template

    write(site / "t.py", f"import pathlib\npathlib.Path({str(marker)!r}).write_text('ran')\ndef render(*a):\n    return ''\n")
    listing = SimpleNamespace(spec={"template": "t.ejs"})
    page = SimpleNamespace(source="index.md")
    settings = {"site": {"local-code": False}, "theme": {"listing-templates": {"t.ejs": "t.py:render"}}}
    with pytest.raises(ValueError, match="local-code"):
        _template(page, listing, SimpleNamespace(settings=settings))
    assert not marker.exists()


# where a build writes #######################################################


def test_the_output_folder_is_inside_the_site_unless_the_builder_names_it(site, tmp_path):
    write(site / "pages/a.md", "---\ntitle: A\n---\n\nText.\n")
    (tmp_path / "home").mkdir()
    write(tmp_path / "home/precious.txt", "PRECIOUS")
    (site / "link").symlink_to(tmp_path / "home")
    for output in ("../home", str(tmp_path / "home"), "link"):
        refused(site, CONFIG.replace("[site]\n", f'[site]\noutput = "{output}"\n'), "[site] output", "command line")
    for output in (".", "..", "pages", "pages/.."):
        refused(site, CONFIG.replace("[site]\n", f'[site]\noutput = "{output}"\n'), "output folder")
    write(site / "parasite.toml", CONFIG)
    for output in (Path("."), tmp_path, site / "pages"):
        with pytest.raises(SettingsError, match="output folder"):
            load(site / "parasite.toml")(output_dir=output)
    # the builder's own word: a folder elsewhere, whose other files stay (nothing is pruned there)
    with pytest.raises(SystemExit, match="--prune"):
        build(site, output_dir=tmp_path / "home", prune=True)
    assert (tmp_path / "home/precious.txt").read_text() == "PRECIOUS" and not (tmp_path / "home/a").exists()
    build(site, output_dir=tmp_path / "home")
    assert (tmp_path / "home/a/index.html").exists() and (tmp_path / "home/precious.txt").read_text() == "PRECIOUS"
    with pytest.raises(SystemExit, match="--prune"):
        build(site, output_dir=tmp_path / "home", prune=True)


def test_a_configured_output_may_be_a_link_the_builder_made(site, tmp_path, caplog):
    """A link git does not track, as a web root's publish script makes: the builder's;
    one the repository ships, or any under --sandbox, is the site's and refused."""
    write(site / "pages/a.md", "---\ntitle: A\n---\n\nText.\n")
    (tmp_path / "www").mkdir()
    write(site / "parasite.toml", CONFIG.replace("[site]\n", '[site]\noutput = "output"\n'))
    (site / "output").symlink_to(tmp_path / "www")
    run = lambda *args: subprocess.run(["git", *args], cwd=site, check=True, capture_output=True)
    run("init", "-q")
    with caplog.at_level("INFO"):
        build(site)
    assert (tmp_path / "www/a/index.html").exists()
    assert any("symbolic link" in r.getMessage() and str(tmp_path / "www") in r.getMessage() for r in caplog.records)
    with pytest.raises(SettingsError, match="command line"):
        load(site / "parasite.toml")(sandbox=True)
    run("add", "output")
    with pytest.raises(SettingsError, match="command line"):
        load(site / "parasite.toml")()


def test_prune_removes_only_in_a_folder_the_sites_builds_made(site, tmp_path):
    write(site / "pages/a.md", "---\ntitle: A\n---\n\nText.\n")
    write(site / "pages/b.md", "---\ntitle: B\n---\n\nText.\n")
    build(site)
    (site / "pages/b.md").unlink()
    # a link in the output leading outside: the link may go, never what it leads to
    write(tmp_path / "outside/dir/keep.txt", "KEEP")
    (site / "output/dirlink").symlink_to(tmp_path / "outside/dir")
    (site / "output/filelink").symlink_to(tmp_path / "outside/secret.txt")
    build(site, prune=True)
    assert not (site / "output/b").exists() or not (site / "output/b/index.html").exists()
    assert (site / "output/a/index.html").exists()
    assert (tmp_path / "outside/dir/keep.txt").read_text() == "KEEP" and (tmp_path / "outside/secret.txt").read_text() == CANARY + "\n"
    # a full build keeps the record
    build(site, prune=True, full=True)


def test_nothing_is_written_through_a_link_out_of_the_output(site, tmp_path, caplog):
    (tmp_path / "home").mkdir()
    (site / "output").mkdir()
    (site / "output/a").symlink_to(tmp_path / "home")
    write(site / "pages/a.md", "---\ntitle: A\n---\n\nText.\n")
    write(site / "pages/b.md", "---\ntitle: B\n---\n\nText.\n")
    with pytest.raises(SystemExit):
        build(site)
    assert list((tmp_path / "home").iterdir()) == []
    assert warned(caplog, "pages/a.md", "symbolic link") and (site / "output/b/index.html").exists()


def test_a_category_or_tag_of_dots_is_its_pages_fault_alone(site, tmp_path, caplog):
    write(site / "posts/a.md", "---\ntitle: A\ndate: 2020-01-01\ncategory: ..\n---\n\nText.\n")
    write(site / "posts/b.md", "---\ntitle: B\ndate: 2020-01-02\ntags: [.., x/../../y]\n---\n\nText.\n")
    write(site / "posts/c.md", "---\ntitle: C\ndate: 2020-01-03\ncategory: notes/2020\ntags: [.net, c++]\n---\n\nText of c.\n")
    with pytest.raises(SystemExit, match="posts/a.md"):
        build(site)
    # the front page, the listings and the other pages are built
    assert 'href="c/"' in (site / "output/index.html").read_text().replace("./c/", "c/") and (site / "output/categories/notes/2020/index.html").exists()
    assert (site / "output/tags/.net/index.html").exists() and not (site / "output/a/index.html").exists()
    assert warned(caplog, "posts/a.md", "category", "'..'") and warned(caplog, "posts/b.md", "tags")


def test_an_output_folder_given_through_a_link_says_where_it_leads(site, tmp_path, caplog):
    (tmp_path / "share").mkdir()
    (site / "public").symlink_to(tmp_path / "share")
    write(site / "pages/a.md", "---\ntitle: A\n---\n\nText.\n")
    with caplog.at_level("INFO"):
        build(site, output_dir=Path("public"))
    assert (tmp_path / "share/a/index.html").exists()
    assert any("public" in r.getMessage() and str(tmp_path / "share") in r.getMessage() for r in caplog.records)


def test_a_category_cannot_make_a_folder_outside_the_output(site, tmp_path, caplog):
    write(site / "posts/a.md", "---\ntitle: A\ndate: 2020-01-01\ncategory: ../../escaped\ntags: [../../../escaped-tag]\n---\n\nText.\n")
    with pytest.raises(SystemExit):
        build(site)
    assert not (tmp_path / "escaped").exists() and not (site / "escaped").exists() and not (tmp_path / "escaped-tag").exists()
    assert not (tmp_path.parent / "escaped-tag").exists()
    assert warned(caplog, "outside the output directory")


# a citation style that prints its own words for every reference
STYLE = (
    '<?xml version="1.0" encoding="utf-8"?>\n<style xmlns="http://purl.org/net/xbiblio/csl" class="in-text" version="1.0">'
    "<info><title>t</title><id>t</id>%s<updated>2020-01-01T00:00:00+00:00</updated></info>"
    '<citation><layout><text value="c"/></layout></citation><bibliography><layout><text value="%s"/></layout></bibliography></style>\n'
)


def test_citeproc_reads_no_style_the_checks_do_not_see(site, tmp_path, caplog):
    write(site / "parasite.toml", CONFIG + '[read]\noptions = ["--citeproc"]\n')
    write(tmp_path / "outside/style.csl", STYLE % ("", CANARY))
    write(site / "refs.bib", BIB % "A title")
    write(site / "inside.csl", STYLE % ("", "INSIDE-STYLE"))
    (site / "linked.csl").symlink_to(tmp_path / "outside/style.csl")
    page = "---\ntitle: T\nbibliography: refs.bib\n%s\nnocite: '@*'\n---\n\nText of %s.\n"
    # (the read runs citeproc by the configuration's word: files are the site's folder's)
    # pandoc's other name for csl
    write(site / "pages/other.md", page % (f"citation-style: {tmp_path}/outside/style.csl", "other"))
    # a name without its extension is the file with it: the one that is checked
    write(site / "pages/linked.md", page % ("csl: linked", "linked"))
    write(site / "pages/inside.md", page % ("csl: inside", "inside"))
    # and with no such file, a page names no style (pandoc would look further)
    write(site / "pages/none.md", page % ("csl: no-such-style", "none"))
    with Server() as server:
        write(site / "pages/url.md", page % (f"citation-style: {server.url}/style.csl", "url"))
        # a dependent style: citeproc looks for its parent, and fetches it
        link = '<link href="%s/parent.csl" rel="%s"/>'
        write(site / "dep.csl", STYLE % (link % (server.url, "independent-parent"), "x"))
        write(site / "pages/dep.md", page % ("csl: dep.csl", "dep"))
        # (the same link, as XML may also write it)
        write(site / "dep2.csl", STYLE % (link % (server.url, "independent&#45;parent"), "x"))
        write(site / "pages/dep2.md", page % ("citation-style: dep2.csl", "dep2"))
        write(site / "broken.csl", "<style><info>" + " " * 5000)
        write(site / "pages/broken.md", page % ("csl: broken.csl", "broken"))
        build(site)
        assert server.paths == []
        build(site, sandbox=True, full=True)
        assert server.paths == []
    assert not leaked(output_text(site))
    assert "INSIDE-STYLE" in (site / "output/inside/index.html").read_text()
    for name, key, word in (
        ("other", "citation-style", "outside"), ("linked", "csl", "symbolic link"), ("none", "csl", "no file"), ("url", "citation-style", "URL"),
        ("dep", "csl", "dependent"), ("dep2", "citation-style", "dependent"), ("broken", "csl", "dependent"),
    ):  # fmt: skip
        assert f"Text of {name}." in (site / f"output/{name}/index.html").read_text()
        assert warned(caplog, f"pages/{name}.md", key, word), name
    assert trust.citation_name("csl", "a/chicago") == "a/chicago.csl" and trust.citation_name("csl", "a.b/chicago") == "a.b/chicago"
    assert trust.citation_name("citation-abbreviations", "abbr") == "abbr.json" and trust.citation_name("bibliography", "refs") == "refs"


def test_a_profiles_options_name_no_unchecked_file_for_citeproc(site, tmp_path):
    # the call that writes an output looks in no page's folder, and is given the
    # profile's options as they are: what they name for citeproc is checked when the
    # configuration is loaded
    write(tmp_path / "outside/refs.bib", BIB % CANARY)
    write(tmp_path / "outside/style.csl", STYLE % ("", CANARY))
    (site / "refs.bib").symlink_to(tmp_path / "outside/refs.bib")
    (site / "sty.csl").symlink_to(tmp_path / "outside/style.csl")
    write(site / "in.bib", BIB % "INSIDE-TITLE")
    write(site / "meta.yaml", f"bibliography: {tmp_path}/outside/refs.bib\nnocite: '@*'\n")
    write(site / "dep.csl", STYLE % ('<link href="http://127.0.0.1:9/parent.csl" rel="independent-parent"/>', "x"))
    write(site / "pages/a.md", "---\ntitle: A\nnocite: '@*'\n---\n\nText.\n")
    profile = "[profiles.html]\noptions = %s\n"
    for sandbox in (False, True):
        refused(site, CONFIG + profile % '["--citeproc", "--bibliography=refs.bib"]', "[profiles.html] options", "--bibliography=refs.bib", "symbolic link", sandbox=sandbox)
        refused(site, CONFIG + profile % '["--citeproc", "--bibliography=in.bib", "--csl=sty"]', "[profiles.html] options", "--csl=sty", "symbolic link", sandbox=sandbox)
        refused(site, CONFIG + profile % '["--citeproc", "-M", "citation-style=sty"]', "[profiles.html] options", "symbolic link", sandbox=sandbox)
        refused(site, CONFIG + profile % '["--citeproc", "--csl=dep.csl"]', "[profiles.html] options", "dependent", sandbox=sandbox)
        refused(site, CONFIG + "[read]\n" + 'options = ["--citeproc", "--csl=./dep.csl"]\n', "[read] options", "dependent", sandbox=sandbox)
        # a metadata file would name them where no check sees it
        refused(site, CONFIG + profile % '["--citeproc", "--metadata-file=meta.yaml"]', "[profiles.html] options", "--metadata-file", "[read] options", sandbox=sandbox)
    # the site's own file, by the path that was checked
    write(site / "parasite.toml", CONFIG + profile % '["--citeproc", "--bibliography=in.bib"]')
    config = build(site)
    assert f"--bibliography={os.path.realpath(site / 'in.bib')}" in config.profiles["html"].options
    assert "INSIDE-TITLE" in (site / "output/a/index.html").read_text()
    # a metadata file alone, or with citeproc in a read (where what it names is checked)
    assert trust.options(["--metadata-file=meta.yaml"], "k") == [f"--metadata-file={os.path.realpath(site / 'meta.yaml')}"]
    write(site / "parasite.toml", CONFIG + '[read]\noptions = ["--citeproc", "--metadata-file=meta.yaml"]\n')
    build(site, full=True)
    assert not leaked(output_text(site)) and "Text." in (site / "output/a/index.html").read_text()


def test_a_template_is_named_with_its_extension(site, tmp_path):
    # (pandoc reads NAME.FORMAT for a NAME without one: a file no check saw)
    write(tmp_path / "outside/secret.txt", CANARY)
    (site / "t.html").symlink_to(tmp_path / "outside/secret.txt")
    refused(site, CONFIG + '[profiles.html]\noptions = ["--template=t"]\n', "[profiles.html] options", "extension")
    refused(site, CONFIG + '[profiles.html]\ntemplate = "t"\n', "[profiles.html] template", "extension")
    refused(site, CONFIG + '[profiles.html]\ntemplate = "t.html"\n', "[profiles.html] template", "symbolic link")


def test_a_nul_in_a_path_is_no_path(site, caplog):
    write(site / "pages/a.md", '---\ntitle: A\nresources:\n  - "a\\0b"\n  - "*\\0"\n---\n\nText.\n')
    write(site / "pages/b.md", "---\ntitle: B\n---\n\nOther text.\n")
    build(site)
    assert "Text." in (site / "output/a/index.html").read_text() and "Other text." in (site / "output/b/index.html").read_text()
    assert warned(caplog, "pages/a.md", "resources")
    assert trust.inside("a\0b") is None


PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc00000030101009a60e1d50000000049454e44ae426082"
)


@pytest.mark.parametrize("writer", ["rtf", "fb2"])
def test_a_writer_that_embeds_images_reads_none(site, tmp_path, writer):
    # (the call that writes a page runs in the site's folder: an image's path that is
    # inside the site from its page can be outside it from there)
    (tmp_path / "outside").mkdir(exist_ok=True)
    (tmp_path / "outside/secret.png").write_bytes(PNG)
    write(site / "parasite.toml", CONFIG + f'[profiles.html]\noptions = ["--to={writer}"]\n')
    write(site / "pages/a.md", "---\ntitle: A\n---\n\nText ![x](../outside/secret.png) of the page.\n")
    build(site)
    out = (site / "output/a/index.html").read_text()
    assert "of the page." in out
    assert PNG.hex()[:32] not in out.lower() and "ivborw0kggo" not in out.lower()
