from __future__ import annotations

import pytest

from para.settings import SettingsError, load, merge, read


def test_merge_tables_key_by_key_lists_whole():
    base = {"site": {"url": "a", "lang": "en"}, "files": {"files": "", "media": "media"}, "x": [1, 2]}
    over = {"site": {"url": "b"}, "files": {"media": "m"}, "x": [3]}
    assert merge(base, over) == {"site": {"url": "b", "lang": "en"}, "files": {"media": "m"}, "x": [3]}


def test_a_sites_filters_come_first_in_its_order():
    base = {"filters": {"a": {"default": True}, "b": {}}}
    over = {"filters": {"c": {}, "a": {"default": False}}}
    assert list(merge(base, over)["filters"]) == ["c", "a", "b"]
    assert merge(base, over)["filters"]["a"] == {"default": False}


def write(tmp_path, text):
    path = tmp_path / "parasite.toml"
    path.write_text(text)
    return path


def test_load(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = write(
        tmp_path,
        """
[site]
title = { en = "T", zh_tw = "祺" }
author = "A"
email = "a@b"
[profiles.html]
footer = '© {years} <a href="mailto:{email}">{author}</a> function f(){ return 1; }'
""",
    )
    config = load(path)()
    # keys by language are BCP 47 tags (para.lang)
    assert config.blog_title == {"en": "T", "zh-TW": "祺"}
    assert config.blog_author == {"en": "A"}
    html, slides = config.profiles["html"], config.profiles["slides"]
    footer = config.part(html, "footer", "en").replace("{years}", "2020")
    assert footer == '© 2020 <a href="mailto:a@b">A</a> function f(){ return 1; }'
    assert config.part(slides, "footer", "en") == ""
    assert slides.options[-1] == "--to=slidy"
    assert html.filters == ("lightgallery", "mathjax-bold-ell")
    assert read(path)["site"]["lang"] == "en"


def test_unknown_profile(tmp_path):
    path = write(tmp_path, '[[sources]]\ndir = "posts"\next = [".md"]\nformat = ["nope"]\n')
    with pytest.raises(SettingsError):
        load(path)().collections


def test_math_method(monkeypatch):
    from para import config

    monkeypatch.setattr(config, "pandoc_version", lambda: (3, 12))
    assert config.math_method(("--mathjax", "--wrap=none", "--katex=https://k/")) == (
        "--math-method=mathjax",
        "--wrap=none",
        "--math-method=katex:https://k/",
    )
    monkeypatch.setattr(config, "pandoc_version", lambda: (3, 1, 1))
    assert config.math_method(("--mathjax",)) == ("--mathjax",)


def test_default_theme(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = load(write(tmp_path, ""))()
    assert config.theme_dir.name == "bootblog4"
    assert config.profiles["html"].template == config.theme_dir / "templates" / "post.html"
    assert config.index_template == config.theme_dir / "templates" / "index.html"
    assert config.profiles["html"].css[0] == "{root}/assets/css/all-nocdn.css"
    # a bundled file the site lacks is the theme's
    (css,) = config.bundle_css.values()
    assert css[0] == str(config.theme_dir / "_css" / "bootstrap.css")


def test_a_sites_own_theme(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    theme = tmp_path / "my-theme"
    (theme / "t").mkdir(parents=True)
    (theme / "theme.toml").write_text(
        """
[theme]
templates = { post = "t/page.html", index = "t/list.html", slides = "t/slides.html" }
[theme.nav]
ul-class = "menu"
[profiles.html]
css = ["{root}/theme.css"]
js = []
search-form = "<form></form>"
"""
    )
    path = write(
        tmp_path,
        """
[site]
theme = "my-theme"
[profiles.html]
search-form = ""
nav = [{ text = "Home", href = "/" }]
""",
    )
    config = load(path)()
    html = config.profiles["html"]
    assert html.template == theme / "t" / "page.html"
    assert config.index_template == theme / "t" / "list.html"
    assert html.css == ("{root}/theme.css",)
    assert html.js == ()
    # the site's value wins over its theme's
    assert html.search_form == ""
    assert config.part(html, "nav", "en").startswith('<ul class="menu">')


def test_unknown_theme(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="no theme.toml"):
        load(write(tmp_path, '[site]\ntheme = "nope"\n'))
