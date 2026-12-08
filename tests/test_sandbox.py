"""``--sandbox``: the person building trusts neither the site's content nor its
configuration. One site, whose ``parasite.toml`` says ``local-code = true``, names a read
root beside its folder and copies files from an absolute folder, built with and without
the flag."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

import pytest

from para import trust
from para.config import SettingsError
from para.settings import load

BASE = '[search]\nenabled = false\n[check]\nlinks = false\n[feeds]\nrss = false\natom = false\n'
PAGE = "---\ntitle: A\ninclude-in-header: ../../shared/head.html\n---\n\nText of the page.\n"


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def site(tmp_path, monkeypatch):
    folder = tmp_path / "site"
    write(folder / "pages/a.md", PAGE)
    write(tmp_path / "shared/head.html", "<!-- SHARED-HEAD -->")
    write(tmp_path / "assets/robots.txt", "ASSET")
    monkeypatch.chdir(folder)
    return folder


def config(site: Path, table: str = "", more: str = "") -> Path:
    return write(site / "parasite.toml", f'[site]\ntitle = "T"\nlocal-code = true\nroots = ["../shared"]\n{table}[files]\n{more}' + BASE)


def build(site: Path, **options):
    made = load(site / "parasite.toml")(**options)
    made.exec()
    return made


def warned(caplog, *words: str) -> bool:
    return any(all(w in r.getMessage() for w in words) for r in caplog.records if r.levelno >= logging.WARNING)


def test_without_the_flag_the_site_is_built_as_its_configuration_says(site, tmp_path, caplog):
    marker = tmp_path / "marker"
    write(site / "parasite.toml", f'[site]\ntitle = "T"\nlocal-code = true\nroots = ["../shared"]\n[files]\n"{tmp_path}/assets" = ""\n[hooks]\npre-render = [["touch", "{marker}"]]\n' + BASE)
    with caplog.at_level("INFO"):
        made = build(site)
    assert made.local_code and [r.name for r in made.roots] == ["site", "shared"]
    # the hook ran, logged under its own stage
    assert marker.exists() and "pre-render: touch" in caplog.text and "post-render: touch" not in caplog.text
    assert "SHARED-HEAD" in (site / "output/a/index.html").read_text()
    assert (site / "output/robots.txt").read_text() == "ASSET"


def test_sandbox_refuses_the_sites_own_code(site, tmp_path):
    marker = tmp_path / "marker"
    write(site / "f.lua", f'io.open("{marker}", "w"):close()\nreturn {{}}\n')
    for table in (f'[hooks]\npre-render = [["touch", "{marker}"]]\n', '[filters.own]\nlua = "./f.lua"\ndefault = true\n', '[read]\nfrom = "f.lua"\n', '[theme]\npostprocess = "os:system"\n'):
        config(site, more=table)
        made = None
        with pytest.raises((SystemExit, SettingsError), match="local-code"):
            made = load(site / "parasite.toml")(sandbox=True)
            assert made.local_code is False
            made.exec()
        assert not marker.exists(), table
    # as a site without local-code is refused them
    assert not (site / "output/a/index.html").exists()


def test_sandbox_reads_inside_the_sites_folder_alone(site, tmp_path, caplog):
    # the roots the configuration names are not roots: the page's include is left out
    config(site)
    made = build(site, sandbox=True)
    assert [r.name for r in made.roots] == ["site"]
    page = (site / "output/a/index.html").read_text()
    assert "SHARED-HEAD" not in page and "Text of the page." in page
    assert warned(caplog, "pages/a.md", "include-in-header", "outside")
    # what the configuration reads from outside the site's folder is refused, by its key
    for table, key in (
        (f'"{tmp_path}/assets" = ""\n', "[files]"),
        ('"../assets" = ""\n', "[files]"),
        (f'[media.folders]\n"{tmp_path}/assets" = "media"\n', "[media.folders]"),
        (f'[bundle.css]\n"all.css" = ["{tmp_path}/assets/robots.txt"]\n', "[bundle.css]"),
        (f'[mathjax]\nmacros-file = "{tmp_path}/assets/robots.txt"\n', "[mathjax] macros-file"),
        (f'[profiles.html]\ninclude-after-body = ["{tmp_path}/shared/head.html"]\n', "[profiles.html] include-after-body"),
        (f'[read]\noptions = ["--metadata-file={tmp_path}/shared/head.html"]\n', "[read] options"),
    ):
        config(site, more=table)
        if "macros" in table:
            write(tmp_path / "assets/robots.txt", "{}")
        with pytest.raises(SettingsError) as error:
            load(site / "parasite.toml")(sandbox=True)
        assert key in str(error.value) and "--sandbox" in str(error.value), (key, str(error.value))
        # without the flag, what a configuration names is the site owner's statement
        load(site / "parasite.toml")()


def test_sandbox_checks_the_paths_of_the_sites_theme_table(site, tmp_path):
    from para import themes

    write(site / "mine/post.html", "$body$")
    # the [theme] table of the site's own parasite.toml: files, templates, the Lua API,
    # the folder itself (by its links and its .., not by its text)
    for table, key in (
        (f'[theme.files]\n"{tmp_path}/assets" = "copied"\n', "[theme.files]"),
        ('[theme.files]\n"../assets" = "copied"\n', "[theme.files]"),
        (f'[theme.templates]\nmine = "{tmp_path}/shared/head.html"\n[profiles.html]\ntemplate = "mine"\n', "[theme.templates] mine"),
        (f'[theme]\nlua-api = "{tmp_path}/shared/head.html"\n', "[theme] lua-api"),
        (f'[theme]\ndir = "{themes.HERE}/../../../../.."\n', "[site] theme"),
    ):
        config(site, more=table)
        with pytest.raises(SettingsError) as error:
            load(site / "parasite.toml")(sandbox=True)
        assert key in str(error.value) and "--sandbox" in str(error.value), (key, str(error.value))
        # without the flag, what a configuration names is the site owner's statement
        load(site / "parasite.toml")()
    # inside the site's folder: read without the flag; under it, no template of the
    # site's own is (test_sandbox_reads_no_template_of_the_sites_own), para.site's are
    config(site, more='[theme.templates]\nmine = "mine/post.html"\n[profiles.html]\ntemplate = "mine"\n')
    with pytest.raises(SettingsError, match="--sandbox: a template of the site's own"):
        load(site / "parasite.toml")(sandbox=True)
    made = build(site)
    assert made.profiles["html"].template == site / "mine/post.html" and "Text of the page." in (site / "output/a/index.html").read_text()


def test_sandbox_keeps_the_output_folder_rule(site, tmp_path):
    (tmp_path / "home").mkdir()
    config(site, table='output = "../home"\n')
    for options in ({}, {"sandbox": True}):
        with pytest.raises(SettingsError, match=r"\[site\] output"):
            load(site / "parasite.toml")(**options)
    assert list((tmp_path / "home").iterdir()) == []


def test_sandbox_does_not_prune_on_the_word_of_a_store_in_the_sites_folder(site, tmp_path):
    # a store that says the site's builds made a folder (here they did; one that came
    # with the checkout could say so of any folder)
    write(site / "parasite.toml", '[site]\ntitle = "T"\n[files]\n' + BASE)
    build(site, output_dir=tmp_path / "home")
    write(tmp_path / "home/theirs.txt", "THEIRS")
    with pytest.raises(SystemExit, match="--prune"):
        build(site, output_dir=tmp_path / "home", prune=True, sandbox=True)
    assert (tmp_path / "home/theirs.txt").read_text() == "THEIRS"
    # (a folder that is new or empty is pruned as ever)
    build(site, output_dir=tmp_path / "new", prune=True, sandbox=True)


def test_sandbox_is_pandocs_own_on_each_of_its_calls(site, tmp_path, monkeypatch):
    import panflute.tools

    from para import filters as F

    log = tmp_path / "pandoc.log"
    real = shutil.which("pandoc")
    wrapper = write(tmp_path / "bin/pandoc", f'#!/bin/sh\nprintf \'%s\\n\' "$*" >> {log}\nexec {real} "$@"\n')
    wrapper.chmod(0o755)
    monkeypatch.setattr(panflute.tools, "PANDOC_PATH", str(wrapper))
    installed = tmp_path / "installed"
    write(installed / "upper.lua", "function Str(s) return pandoc.Str(s.text:upper()) end\n")
    monkeypatch.setattr(F, "lua_dirs", lambda: (installed,))
    write(site / "parasite.toml", '[site]\ntitle = "T"\n[files]\n[filters.upper]\nlua = "upper"\ndefault = true\n' + BASE)
    write(site / "pages/a.md", "---\ntitle: A\n---\n\nText.\n")

    def calls(**options) -> list[str]:
        log.unlink(missing_ok=True)
        shutil.rmtree(site / "output", ignore_errors=True)
        build(site, full=True, **options)
        assert "TEXT." in (site / "output/a/index.html").read_text()
        return log.read_text().splitlines()

    # every conversion: the read, the filters' call, the page's writing
    sandboxed = calls(sandbox=True)
    assert len(sandboxed) >= 3 and all("--sandbox" in call for call in sandboxed), sandboxed
    # and last, where no option before it turns it off
    # (panflute puts its own --standalone after the options it is given)
    assert all(call.rpartition("--sandbox")[2].strip() in ("", "--standalone") for call in sandboxed), sandboxed
    # without the flag, a read still is (a reader's own includes read nothing)
    plain = calls()
    reads = [call for call in plain if "--strip-comments" in call]
    assert reads and all("--sandbox" in call for call in reads)
    assert any("--sandbox" not in call for call in plain)


def test_a_link_leading_out_of_a_folder_is_found(tmp_path):
    site = tmp_path / "site"
    write(site / "a/in.txt", "in")
    write(tmp_path / "outside/x.txt", "x")
    (site / "a/inside").symlink_to(site / "a/in.txt")
    assert trust.link_outside(site) is None
    (site / "output").symlink_to(tmp_path / "outside")
    assert trust.link_outside(site, [site / "output"]) is None
    assert trust.link_outside(site) == site / "output"
    (site / "a/out.txt").symlink_to(tmp_path / "outside/x.txt")
    assert trust.link_outside(site, [site / "output"]) == site / "a/out.txt"


def test_sandbox_reads_no_template_of_the_sites_own(site, tmp_path):
    # a template names files for pandoc to read as its partials, by any path, and
    # pandoc's own sandbox does not stop it
    write(tmp_path / "outside/secret.txt", "CANARY-7f3a-outside-the-site")
    write(site / "t/page.html", "<html><body>TEMPLATE ${ ../../outside/secret.txt() }\n$body$</body></html>\n")
    for table in ('[profiles.html]\ntemplate = "t/page.html"\n', '[profiles.html]\noptions = ["--template=t/page.html"]\n', '[theme.templates]\npage = "t/page.html"\n'):
        write(site / "parasite.toml", f'[site]\ntitle = "T"\n{table}[files]\n' + BASE)
        write(site / "pages/a.md", "---\ntitle: A\n---\n\nText of the page.\n")
        with pytest.raises(SettingsError, match="--sandbox: a template of the site's own"):
            load(site / "parasite.toml")(sandbox=True)
    # para.site's own themes' templates are read
    write(site / "parasite.toml", '[site]\ntitle = "T"\n[files]\n' + BASE)
    build(site, sandbox=True)
    assert "Text of the page." in (site / "output/a/index.html").read_text()
    # (without the flag, a template the configuration names is the site's statement)
    write(site / "parasite.toml", '[site]\ntitle = "T"\n[profiles.html]\ntemplate = "t/page.html"\n[files]\n' + BASE)
    build(site, full=True)
    assert "TEMPLATE CANARY" in (site / "output/a/index.html").read_text()
