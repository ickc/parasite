"""The trust boundary: what a site's content and its configuration can make a build do.

**Content** (the sources, their front matter, the files they pull in, the media) never
chooses what runs, and what is read for it lies inside the site's **read roots**: the
site's folder, and the folders ``[site] roots`` names. Every read a page causes asks
:func:`readable`, which judges a path twice, as panclude's built-in does: as written
(``..`` resolved by its text) and once its symbolic links are resolved; the file read is
the one so resolved. Nothing is fetched: :func:`remote` tells a URL from a file.

**The configuration** (``parasite.toml``, and a theme's ``theme.toml``) chooses what a
reader of it can see. Without ``[site] local-code = true`` it runs no code of the
site's: pandoc's options pass an allow-list (:func:`options`), a reader or writer is one
of pandoc's formats (:func:`format_name`), a PDF engine one of :data:`ENGINES`, a theme's
hooks para.site's own (:func:`theme_hook`). ``local-code`` is read from the site's own
``parasite.toml`` only (:mod:`para.settings`).

**The person building** can refuse all of that: ``--sandbox`` trusts neither. No code of
the site's whatever its ``local-code`` says, the site's folder the only read root, every
file the configuration names inside it, pandoc's own ``--sandbox`` on each of its calls.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess  # nosec
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from typing import Any, Callable, Iterable, Optional, Sequence


class Refused(ValueError):
    """What the configuration asks for needs ``[site] local-code = true``, or is never
    allowed."""


class Outside(ValueError):
    """A path that is not inside the site's read roots."""


# reading ####################################################################

# the roots of the build in progress (their symbolic links resolved); None: the working
# directory alone
_ROOTS: Optional[list[str]] = None


def set_roots(folders: Optional[Iterable[str | Path]] = None) -> None:
    """The read roots of the build in progress; None, the default again."""
    global _ROOTS
    _ROOTS = None if folders is None else list(dict.fromkeys(os.path.realpath(f) for f in folders))


def roots() -> list[str]:
    """The read roots: the site's folder (the working directory), and those the site
    names."""
    return _ROOTS if _ROOTS is not None else [os.path.realpath(".")]


def _within(path: str, folders: Iterable[str]) -> bool:
    return any(path == folder or path.startswith(folder.rstrip(os.sep) + os.sep) for folder in folders)


def readable(path: str | Path, base: str | Path = ".", also: Iterable[str | Path] = ()) -> Path:
    """The file ``path`` names from the folder ``base``, if it lies inside a read root (or
    a folder of ``also``, one the configuration names) both as written and once its
    symbolic links are resolved; else :class:`Outside`, saying which. The path returned is
    the resolved one: the file to read."""
    folders = [*roots(), *(os.path.realpath(f) for f in also)]
    written = os.path.normpath(os.path.join(os.path.realpath(base), path))
    if not _within(written, folders):
        raise Outside("outside the site's read roots")
    real = os.path.realpath(written)
    if not _within(real, folders):
        raise Outside("a symbolic link leads outside the site's read roots")
    return Path(real)


def is_readable(path: str | Path, base: str | Path = ".", also: Iterable[str | Path] = ()) -> bool:
    try:
        readable(path, base, also)
    except Outside:
        return False
    return True


def link_outside(folder: Path, skip: Iterable[Path] = ()) -> Optional[Path]:
    """The first symbolic link under ``folder`` (``skip`` and what is under it apart) that
    leads outside it, if any: what a program reading ``folder`` by itself would follow."""
    top = os.path.realpath(folder)
    skipped = {os.path.abspath(p) for p in skip}
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [n for n in dirnames if os.path.abspath(os.path.join(dirpath, n)) not in skipped]
        for name in [*dirnames, *filenames]:
            path = os.path.join(dirpath, name)
            if os.path.islink(path) and not _within(os.path.realpath(path), [top]):
                return Path(path)
    return None


def remote(value: str) -> bool:
    """Whether ``value`` is a URL (pandoc would fetch it), not a file's path."""
    # (a letter alone is a Windows drive)
    return len(urlsplit(value).scheme) > 1 or value.startswith("//")


# formats and engines ########################################################

_FORMAT = re.compile(r"[a-z0-9_]+(?:[+-][a-z0-9_]+)*\Z")
# the PDF engines a build confines (LaTeX's without shell escape, Typst inside the site's
# folder): any other, or a path, is the site's own choice of a program (local-code)
ENGINES = ("pdflatex", "xelatex", "lualatex", "typst")
LATEX_ENGINES = ("pdflatex", "xelatex", "lualatex")
# the filter programs a configuration may name in pandoc's options (--filter)
FILTERS = ("pandoc-crossref",)


@lru_cache(maxsize=None)
def _formats(kind: str) -> frozenset[str]:
    out = subprocess.run(["pandoc", f"--list-{kind}-formats"], capture_output=True, text=True, check=True).stdout  # nosec
    return frozenset(out.split())


def format_name(value: str, kind: str = "input") -> str:
    """``value`` if it is one of pandoc's ``kind`` (input, output) formats with its
    extensions (``markdown+mark-smart``); else :class:`Refused` (a path would be a custom
    reader or writer: a Lua program)."""
    if not isinstance(value, str) or not _FORMAT.match(value) or re.split(r"[+-]", value, maxsplit=1)[0] not in _formats(kind):
        raise Refused(f"{value!r} is not one of pandoc's {kind} formats (with +extension or -extension)")
    return value


def engine_name(value: str) -> str:
    """``value`` if it is one of :data:`ENGINES` by name; else :class:`Refused`."""
    if value not in ENGINES:
        raise Refused(f"{value!r} is not one of the PDF engines {', '.join(ENGINES)}")
    return value


def installed(name: str) -> str:
    """The installed program ``name`` (on the PATH, not a file of the site's), by its
    full path."""
    found = shutil.which(name)
    if found is None:
        raise Refused(f"{name} is not installed")
    if _within(os.path.realpath(found), roots()):
        raise Refused(f"{name} is found in the site's folder ({found}), not installed")
    return os.path.abspath(found)


# pandoc's options ###########################################################


def config_path(value: str | Path, key: str, strict: bool = False, also: Iterable[str | Path] = ()) -> str:
    """A file or folder the configuration names under ``key``: never a URL (nothing is
    fetched); ``strict`` (the builder's ``--sandbox``), inside the site's folder (or a
    folder of ``also``: para.site's own theme). :class:`Refused` otherwise, naming ``key``."""
    if remote(str(value)):
        raise Refused(f"{key}: {str(value)!r}: a URL is not fetched: a build reads files only")
    if strict:
        try:
            readable(value, also=also)
        except Outside as e:
            raise Refused(f"{key}: {str(value)!r}: {e} (--sandbox: the configuration reads inside the site's folder only)") from e
    return str(value)


def _any(value: str, strict: bool) -> str:
    return value


def _file(value: str, strict: bool) -> str:
    return config_path(value, "a file", strict)


def _template(value: str, strict: bool) -> str:
    try:
        readable(_file(value, strict))
    except Outside as e:
        raise Refused(str(e)) from e
    return value


def _filter(value: str, strict: bool) -> str:
    if value not in FILTERS:
        raise Refused(f"a filter in pandoc's options is one of {', '.join(FILTERS)} (others are [filters.NAME])")
    return installed(value)


# the options a configuration may give pandoc without local-code: those that take a
# value (and its check), and the flags. Not among them, by design: what runs code
# (--lua-filter, --filter but the programs above, --defaults, --pdf-engine,
# --pdf-engine-opt, --data-dir and its init.lua), what writes (--output, --extract-media,
# --log), what makes pandoc read or fetch the files a document names (--embed-resources,
# --self-contained, --resource-path, --request-header), and a custom reader or writer
VALUE_OPTIONS: dict[str, Callable[[str, bool], str]] = {
    "--from": lambda v, _: format_name(v, "input"),
    "--read": lambda v, _: format_name(v, "input"),
    "--to": lambda v, _: format_name(v, "output"),
    "--write": lambda v, _: format_name(v, "output"),
    "--filter": _filter,
    "--template": _template,
    "--metadata-file": _file,
    "--bibliography": _file,
    "--csl": _file,
    "--citation-abbreviations": _file,
    "--abbreviations": _file,
    "--syntax-definition": _file,
    "--include-in-header": _file,
    "--include-before-body": _file,
    "--include-after-body": _file,
    **{
        name: _any
        for name in (
            "--metadata", "--variable", "--variable-json", "--default-image-extension", "--shift-heading-level-by",
            "--indented-code-classes", "--tab-stop", "--track-changes", "--ipynb-output", "--wrap", "--columns", "--eol",
            "--toc-depth", "--number-offset", "--top-level-division", "--email-obfuscation", "--id-prefix", "--title-prefix",
            "--css", "--highlight-style", "--syntax-highlighting", "--slide-level", "--reference-location",
            "--figure-caption-position", "--table-caption-position", "--markdown-headings", "--dpi", "--math-method",
        )
    },
}  # fmt: skip
# (a flag has no value: --toc=false, --sandbox=false would turn off what para.site set.
# --sandbox itself is not here: para.site sets it, last, on its calls)
FLAG_OPTIONS = frozenset((
    "--citeproc", "--file-scope", "--preserve-tabs", "--strip-comments", "--toc", "--table-of-contents", "--lof", "--lot",
    "--number-sections", "--section-divs", "--html-q-tags", "--no-highlight", "--mathjax", "--mathml", "--katex", "--webtex",
    "--gladtex", "--incremental", "--reference-links", "--list-tables", "--listings", "--ascii", "--standalone", "--natbib",
    "--biblatex", "--quiet", "--fail-if-warnings", "--link-images",
))  # fmt: skip
# the flags that may have a value joined by "=": a URL of the script
VALUED_FLAGS = frozenset(("--mathjax", "--katex", "--webtex"))
# flags that do nothing in a read (which writes no document), where sites have them
READ_FLAG_OPTIONS = frozenset(("--embed-resources", "--self-contained"))
SHORT_OPTIONS = {
    "-f": "--from", "-r": "--read", "-t": "--to", "-w": "--write", "-F": "--filter", "-M": "--metadata", "-V": "--variable",
    "-c": "--css", "-H": "--include-in-header", "-B": "--include-before-body", "-A": "--include-after-body",
    "-T": "--title-prefix", "-C": "--citeproc", "-N": "--number-sections", "-s": "--standalone", "-i": "--incremental",
}  # fmt: skip


def options(given: Sequence[str], key: str, strict: bool = False, reading: bool = False) -> list[str]:
    """pandoc's options ``given`` under ``key`` of the configuration, checked against the
    allow-list (:data:`VALUE_OPTIONS`, :data:`FLAG_OPTIONS`); a filter program by its
    installed path. An option is written in full (pandoc would take an abbreviation: here
    it is not on the list), ``--name=value`` or ``--name value``, or by its letter
    (``-M key=value``, ``-Mkey=value``). ``strict`` (``--sandbox``): the files they name are
    inside the site's folder; ``reading``: the options of a read. :class:`Refused`, naming ``key`` and the option, for anything
    else."""
    res: list[str] = []
    it = iter(given)
    for option in it:

        def refuse(why: str) -> Refused:
            return Refused(f"{key}: {option!r}: {why}")

        if not isinstance(option, str):
            raise refuse("an option is a string")
        if option.startswith("--"):
            name, joined, value = option.partition("=")
        elif option[:2] in SHORT_OPTIONS:
            name, value = SHORT_OPTIONS[option[:2]], option[2:]
            joined = "=" if value else ""
        else:
            raise refuse("not an option (pandoc would read it as an input file, or as several options in one)")
        if name in FLAG_OPTIONS or (reading and name in READ_FLAG_OPTIONS):
            if not option.startswith("--") and joined:
                raise refuse("options are given one at a time")
            if joined and name not in VALUED_FLAGS:
                raise refuse("this option takes no value")
            res.append(option)
            continue
        if name not in VALUE_OPTIONS:
            raise refuse(
                "not among the pandoc options a site may set without [site] local-code = true"
                " (written in full; see the documentation's Configuration)"
            )
        if not joined:
            value = next(it, None)
            if not isinstance(value, str):
                raise refuse("needs a value")
        try:
            value = VALUE_OPTIONS[name](value, strict)
        except Refused as e:
            raise refuse(str(e)) from e
        res.append(f"{name}={value}")
    return res


# a theme's hooks ############################################################

THEME_HOOKS = ("postprocess", "preprocess", "site-hook")


def theme_hook(settings: dict[str, Any], name: str) -> Any:
    """The theme's hook ``name`` (``[theme] postprocess``, ``preprocess``, ``site-hook``),
    imported; None if it has none. Without local-code it is a function of one of
    para.site's own themes: any other callable is the site's choice of code."""
    spec = settings["theme"].get(name)
    if spec is None:
        return None
    from .filters import import_filter

    local = bool(settings["site"].get("local-code", False))
    if not local and not str(spec).startswith("para.themes."):
        raise Refused(f"[theme] {name} = {spec!r} is not one of para.site's themes' own: it runs only with [site] local-code = true")
    hook = import_filter(str(spec))
    if not local and not (callable(hook) and str(getattr(hook, "__module__", "")).startswith("para.themes.")):
        raise Refused(f"[theme] {name} = {spec!r} is not a function of para.site's themes: it runs only with [site] local-code = true")
    return hook
