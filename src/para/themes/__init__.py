"""Themes: how pages look, apart from what they say.

A theme is a folder with a ``theme.toml``: settings merged between para.site's defaults
and the site's parasite.toml (the profiles' style sheets and scripts, the bundles, the
search form, …), and a ``[theme]`` table of its own:

- ``templates``: the pandoc templates by name (``post``, ``index``, ``slides``, …),
  relative to the folder: a profile's ``template`` names one of them, or is a path;
- ``nav``: the classes of the nav's HTML (:func:`para.helpers.nav`);
- ``postprocess``: an importable ``module:function`` taking and returning a page's HTML,
  for what a filter cannot do (installed code only, as filters);
- ``site-hook``: an importable ``module:function`` called once a build with the site's
  pages (``source``, ``path``, ``url``) and its configuration, returning ``pages``,
  variables by source (raw HTML, booleans, tables of them), ``files``, data by path
  in the output, and ``finish``, called with the output folder once every page is
  written: what pages show of other pages (the quarto theme's listings);
- ``preprocess``: an importable ``module:function`` taking a Markdown source's text and
  path, giving the text pandoc reads (Quarto's includes); or, for a notebook, that text,
  its format, and the media of the source the text names (an image's URL and its bytes);
- ``format-links``: a page's default ``format-links`` (Quarto's); ``format-options``, by
  profile, the options of a page's ``format: NAME:`` the theme reads itself;
- ``lua-api``: a Lua file, relative to the folder, run before each of a site's own Lua
  filters, with ``PARA`` set (``input_file``, ``project_directory``): the API those
  filters expect (the quarto theme's: Quarto's ``quarto`` table);
- ``files``: folders of the theme copied whole into the output: theme folder = output
  folder;
- ``vars``: template variables of every page (a page's own metadata wins), raw HTML or
  booleans; ``{root}`` in a string becomes the page's root; ``page-vars``, by source,
  those of one page (a site's: ``[theme.page-vars."a/b.md"]``).

The theme's files (style sheets named in ``[bundle.css]``, …) are found in its folder
when the site has no file of its own at that path. para.site's themes are folders here,
named by ``[site] theme``; a site's own theme is a path to its folder.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
DEFAULT = "bootblog4"
FILE = "theme.toml"

# tables that list a site's own entries: a site's replaces the default whole
WHOLE = {("files",), ("media", "folders"), ("bundle", "css"), ("bundle", "js")}
# tables whose order matters: a site's keys come first, in its order
ORDERED = {("filters",)}


class ThemeError(ValueError):
    pass


def merge(base: dict[str, Any], over: dict[str, Any], at: tuple[str, ...] = ()) -> dict[str, Any]:
    """``over`` merged into ``base``: tables key by key (but those in :data:`WHOLE`),
    anything else replaced; in the tables of :data:`ORDERED` ``over``'s keys first."""
    res = dict(base)
    for key, value in over.items():
        here = (*at, key)
        if isinstance(value, dict) and isinstance(res.get(key), dict) and here not in WHOLE:
            res[key] = merge(res[key], value, here)
        else:
            res[key] = value
    if at in ORDERED:
        res = {**{key: res[key] for key in over}, **{key: v for key, v in res.items() if key not in over}}
    return res


def folder(name: str, base: Path = Path()) -> Path:
    """The folder of theme ``name``: one of para.site's, else a path from ``base``."""
    res = HERE / name if "/" not in name and (HERE / name / FILE).is_file() else base / name
    if not (res / FILE).is_file():
        raise ThemeError(f"theme {name!r}: no {FILE} in {res}")
    return res.resolve()


def load(name: str, base: Path = Path()) -> dict[str, Any]:
    """Theme ``name``'s settings, its ``[theme]`` table with ``dir`` (its folder) and
    its templates as absolute paths."""
    dir = folder(name, base)
    with open(dir / FILE, "rb") as f:
        res = tomllib.load(f)
    theme = dict(res.get("theme", {}))
    theme["dir"] = str(dir)
    theme["templates"] = {k: str(dir / v) for k, v in theme.get("templates", {}).items()}
    theme.setdefault("nav", {})
    theme["files"] = {str(dir / k): v for k, v in theme.get("files", {}).items()}
    if "lua-api" in theme:
        theme["lua-api"] = str(dir / theme["lua-api"])
    theme.setdefault("vars", {})
    res["theme"] = theme
    return res


def apply(core: dict[str, Any], site: dict[str, Any], base: Path = Path()) -> dict[str, Any]:
    """The settings of a site: ``site`` (its parasite.toml) merged over its theme's,
    merged over ``core`` (para.site's defaults)."""
    name = site.get("site", {}).get("theme") or core["site"]["theme"]
    return merge(merge(core, load(name, base)), site)
