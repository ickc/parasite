from __future__ import annotations

from pathlib import Path

import panflute as pf
import pytest

from para.config import Collection, Config, pandoc_version
from para.data import Page

CONFIG = Config()
POSTS = Collection(Path("posts"), Path(""), (".md",), True, ("html",), ())

# the quarto theme is written against the pandoc of Quarto 1.11.9 and frozen there: an
# older pandoc writes other HTML (a table row's classes, an equation's tag), so its tests
# are skipped below that version; the rest of the suite runs down to the floor
quarto_theme = pytest.mark.skipif(pandoc_version() < (3, 10), reason="the quarto theme needs pandoc 3.10 or later")


def make_page(cls: type[Page], path: str, ast: pf.Doc, format: tuple[str, ...] = ("html",)) -> Page:
    """A page of ``posts/`` with ``ast`` as read, in the default profiles."""
    collection = Collection(POSTS.dir, POSTS.out, (Path(path).suffix,), cls is not Page, format, ())
    page = cls(Path("posts") / path, collection, CONFIG.profiles)
    page.ast = ast
    page.set_profiles()
    return page
