"""The trust boundary: what a site's content and its configuration can make a build do.

**Content** (the sources, their front matter, the files they pull in, the media) never
chooses what runs, and what is read for it lies inside the site's **read roots**: the
site's folder, and the folders ``[site] roots`` names. Every read a page causes asks
:func:`readable`, which judges a path as written (``..`` resolved by its text) and as
the operating system resolves it (each symbolic link followed where it stands), and
returns the resolved path: **that** is the one opened, copied or given to pandoc, never
the string that was judged. Nothing is fetched: :func:`remote` tells a URL from a file.
A page's metadata is checked as it finally is, before an output's filters run
(:func:`para.apps.final_metadata`): the keys that are a render filter's to set
(:data:`RENDER_KEYS`), the files citeproc reads by itself (:data:`FILE_KEYS`).

**The configuration** (``parasite.toml``, and a theme's ``theme.toml``) chooses what a
reader of it can see: a file it names is read wherever the configuration writes it, but
not through a symbolic link that leads out of the read roots (:func:`config_path`: the
link is the content's). Without ``[site] local-code = true`` it runs no code of the
site's: pandoc's options pass an allow-list (:func:`options`), a reader or writer is one
of pandoc's formats (:func:`format_name`), a PDF engine one of :data:`ENGINES`, a theme's
hooks para.site's own (:func:`theme_hook`). ``local-code`` is read from the site's own
``parasite.toml`` only (:mod:`para.settings`).

**The person building** can refuse all of that: ``--sandbox`` trusts neither. No code of
the site's whatever its ``local-code`` says, the site's folder the only read root, every
file the configuration names inside it, no template of the site's own, pandoc's own
``--sandbox`` on each of its calls (last: no option before it turns it off).

These are refusals, made before para.site reads, writes or starts something; they do
not confine the programs it starts, which run as the person building. So the programs
are given nothing of the site's to obey: the files pandoc reads by a name of its own
making are checked by that name (:func:`citation_name`), no style that names another to
fetch (:func:`dependent_style`), and the link checker and the search indexer run in an
empty folder (:mod:`para.check`, :mod:`para.search`).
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
from xml.etree import ElementTree  # nosec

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
    """The file ``path`` names from the folder ``base``, resolved, if it lies inside a read
    root (or a folder of ``also``, one the configuration names); else :class:`Outside`,
    saying which. **The path returned is the file to read**: open, copy or hand to pandoc
    that one, not ``path``.

    A path is judged three ways, and all must be inside: as written (``..`` taken out by
    its text); as the operating system resolves it (each symbolic link followed where it
    stands, so ``link/..`` is the folder above the link's target: this is the path
    returned); and as its text resolves once ``..`` is taken out first (what a caller that
    tidied the path before opening it would get)."""
    if "\0" in str(path):
        # (no file has such a name: the system would not even look)
        raise Outside("no path: it has a NUL character")
    folders = [*roots(), *(os.path.realpath(f) for f in also)]
    joined = os.path.join(os.path.realpath(base), path)
    written = os.path.normpath(joined)
    if not _within(written, folders):
        raise Outside("outside the site's read roots")
    real = os.path.realpath(joined)
    if not _within(real, folders) or not _within(os.path.realpath(written), folders):
        raise Outside("a symbolic link leads outside the site's read roots")
    return Path(real)


def inside(path: str | Path, base: str | Path = ".", also: Iterable[str | Path] = ()) -> Optional[Path]:
    """:func:`readable`'s resolved path, or None for a path outside."""
    try:
        return readable(path, base, also)
    except Outside:
        return None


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


# metadata that only a render filter sets, for the call that writes its output (pandoc's
# options): never a document's own, nor the configuration's
RENDER_KEYS = ("output-options",)
# metadata naming files that citeproc, or pandoc-crossref, reads (or fetches) itself,
# whatever pandoc's sandbox says (citation-style is pandoc's other name for csl)
FILE_KEYS = ("bibliography", "csl", "citation-style", "citation-abbreviations", "crossrefYaml")
# the extension pandoc gives a name of these that has no dot in it, before it looks
EXTENSIONS = {"csl": ".csl", "citation-style": ".csl", "citation-abbreviations": ".json"}
STYLE_KEYS = ("csl", "citation-style")


def citation_name(key: str, name: str) -> str:
    """The file citeproc reads for ``name`` under ``key`` (a metadata key, or the option
    of that name): a style, or a list of abbreviations, named with no dot anywhere gets
    its extension (``chicago`` is ``chicago.csl``)."""
    extension = EXTENSIONS.get(key, "")
    return name + extension if extension and "." not in name else name


@lru_cache(maxsize=None)
def _dependent(file: str, modified: int, size: int) -> bool:
    try:
        for _, element in ElementTree.iterparse(file):
            if element.tag.rpartition("}")[2] == "link" and "independent-parent" in element.get("rel", ""):
                return True
    except (ElementTree.ParseError, OSError, ValueError):
        return True
    return False


def dependent_style(file: str | Path) -> bool:
    """Whether the citation style ``file`` is a dependent one: it names its parent style
    by a URL, and citeproc reads a file of that name where it finds one, or else fetches
    it. The file is parsed as the XML it is (the link can be written in more than one
    way); one that does not parse counts, for there is nothing to read it as."""
    try:
        stat = os.stat(file)
    except OSError:
        return False
    return _dependent(str(file), stat.st_mtime_ns, stat.st_size)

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
    """The file or folder the configuration names under ``key``, from the site's folder:
    the path to read (:func:`readable`'s, resolved) if it is inside the read roots (or a
    folder of ``also``: para.site's own theme). Never a URL (nothing is fetched). A path
    that the configuration itself writes outside them (``/srv/assets``, ``../shared``) is
    its statement of what the site reads, and is returned resolved too; but not one that
    is inside as written and that a symbolic link takes outside (the link is the
    content's, not the configuration's: name its target in ``[site] roots``), and under
    ``strict`` (the builder's ``--sandbox``) none at all. :class:`Refused` otherwise,
    naming ``key``."""
    if remote(str(value)):
        raise Refused(f"{key}: {str(value)!r}: a URL is not fetched: a build reads files only")
    folders = [*roots(), *(os.path.realpath(f) for f in also)]
    joined = os.path.join(os.path.realpath("."), value)
    if not strict and not _within(os.path.normpath(joined), folders):
        return os.path.realpath(joined)
    try:
        return str(readable(value, also=also))
    except Outside as e:
        why = " (--sandbox: the configuration reads inside the site's folder only)" if strict else " (a folder the site reads besides its own is named in [site] roots)"
        raise Refused(f"{key}: {str(value)!r}: {e}{why}") from e


def _any(value: str, strict: bool, reading: bool) -> str:
    return value


def _file(value: str, strict: bool, reading: bool = False) -> str:
    """A file an option names: the checked path, the one to read. A bare name that is
    no file of the site's folder stays as given: pandoc's own (a citation style), or a
    file of each page's folder, checked for the page that reads it."""
    checked = config_path(value, "a file", strict)
    return checked if os.path.exists(checked) or os.path.dirname(value) else value


def _citation(key: str) -> Callable[[str, bool, bool], str]:
    """The check of a file for citeproc, named under ``key``. In a read's options, one
    named without a folder is a file of each page's folder, or of the site's, or pandoc's
    own, and is checked for the page that reads it; in a profile's, whose call looks in
    no page's folder, it is the site's and is checked here. By the name pandoc reads
    (:func:`citation_name`); never a dependent style (:func:`dependent_style`)."""

    def check(value: str, strict: bool, reading: bool) -> str:
        if reading and not os.path.dirname(value):
            return value
        checked = _file(citation_name(key, value), strict)
        if not os.path.exists(checked) and not os.path.dirname(value):
            # (pandoc's own, of its data directory: as given)
            return value
        if key in STYLE_KEYS and dependent_style(checked):
            raise Refused("a dependent citation style (citeproc would look for its parent style, and fetch it): name the parent style's file")
        return checked

    return check


# (pandoc reads whatever file a template names as a partial, by any path, its own sandbox
# or not: a template is read for what it says, like the configuration that names it)
OWN_TEMPLATE = "--sandbox: a template of the site's own is not read (a template names files for pandoc to read, as its partials, wherever they are)"


def _template(value: str, strict: bool, reading: bool) -> str:
    if strict:
        raise Refused(OWN_TEMPLATE)
    if not os.path.splitext(value)[1]:
        # (pandoc would read the file of this name with the output format's extension)
        raise Refused("a template is named with its extension")
    try:
        return str(readable(value))
    except Outside as e:
        raise Refused(str(e)) from e


def _style(value: str, strict: bool, reading: bool) -> str:
    """A highlighting style: one of pandoc's by name, or a file (``.theme``)."""
    return _file(value, strict) if os.path.dirname(value) or value.endswith(".theme") else value


def _metadata(value: str, strict: bool, reading: bool) -> str:
    """``KEY`` or ``KEY:VALUE`` (``KEY=VALUE`` for a variable): not a key that is para.site's own to set."""
    key, sep, named = re.split(r"([:=])", value, maxsplit=1) if re.search(r"[:=]", value) else (value, "", "")
    if key.strip() in RENDER_KEYS:
        raise Refused(f"{key.strip()!r} is a render filter's to set, not the configuration's")
    if key.strip() in FILE_KEYS and named.strip():
        # (a file citeproc reads: checked as the option of that name is)
        return f"{key}{sep}{_citation(key.strip())(named.strip(), strict, reading)}"
    return value


def _filter(value: str, strict: bool, reading: bool) -> str:
    if value not in FILTERS:
        raise Refused(f"a filter in pandoc's options is one of {', '.join(FILTERS)} (others are [filters.NAME])")
    return installed(value)


# the options a configuration may give pandoc without local-code: those that take a
# value (and its check), and the flags. Not among them, by design: what runs code
# (--lua-filter, --filter but the programs above, --defaults, --pdf-engine,
# --pdf-engine-opt, --data-dir and its init.lua), what writes (--output, --extract-media,
# --log), what makes pandoc read or fetch the files a document names (--embed-resources,
# --self-contained, --resource-path, --request-header), and a custom reader or writer
VALUE_OPTIONS: dict[str, Callable[[str, bool, bool], str]] = {
    "--from": lambda v, *_: format_name(v, "input"),
    "--read": lambda v, *_: format_name(v, "input"),
    "--to": lambda v, *_: format_name(v, "output"),
    "--write": lambda v, *_: format_name(v, "output"),
    "--filter": _filter,
    "--template": _template,
    "--metadata-file": _file,
    "--bibliography": _citation("bibliography"),
    "--csl": _citation("csl"),
    "--citation-abbreviations": _citation("citation-abbreviations"),
    "--abbreviations": _file,
    "--syntax-definition": _file,
    "--highlight-style": _style,
    "--syntax-highlighting": _style,
    "--metadata": _metadata,
    "--variable": _metadata,
    "--variable-json": _metadata,
    "--include-in-header": _file,
    "--include-before-body": _file,
    "--include-after-body": _file,
    **{
        name: _any
        for name in (
            "--default-image-extension", "--shift-heading-level-by",
            "--indented-code-classes", "--tab-stop", "--track-changes", "--ipynb-output", "--wrap", "--columns", "--eol",
            "--toc-depth", "--number-offset", "--top-level-division", "--email-obfuscation", "--id-prefix", "--title-prefix",
            "--css", "--slide-level", "--reference-location",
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


CITATION_OPTIONS = ("--bibliography", "--csl", "--citation-abbreviations")


def named_files(given: Iterable[str], raw: bool = False) -> set[str]:
    """The files that pandoc's options ``given`` name for citeproc, which are the
    configuration's own statement of what is read: of checked options (:func:`options`),
    those named by a full path (a bare name is looked for from each page, and checked
    there); with ``raw`` (the options of a site with local-code, as it wrote them), all."""
    res = set()
    it = iter(given)
    for option in it:
        if option.startswith("--"):
            name, joined, value = option.partition("=")
        elif option[:2] in SHORT_OPTIONS:
            name, value = SHORT_OPTIONS[option[:2]], option[2:]
            joined = "=" if value else ""
        else:
            continue
        if name not in (*CITATION_OPTIONS, "--metadata"):
            continue
        if not joined:
            value = next(it, "")
        if name == "--metadata":
            key, _, value = re.split(r"([:=])", value, maxsplit=1) if re.search(r"[:=]", value) else (value, "", "")
            if key.strip() not in FILE_KEYS:
                continue
        if (value := value.strip()) and (raw or os.path.isabs(value)):
            res.add(value)
    return res


def options(given: Sequence[str], key: str, strict: bool = False, reading: bool = False) -> list[str]:
    """pandoc's options ``given`` under ``key`` of the configuration, checked against the
    allow-list (:data:`VALUE_OPTIONS`, :data:`FLAG_OPTIONS`); a filter program by its
    installed path. An option is written in full (pandoc would take an abbreviation: here
    it is not on the list), ``--name=value`` or ``--name value``, or by its letter
    (``-M key=value``, ``-Mkey=value``). ``strict`` (``--sandbox``): the files they name are
    inside the site's folder; ``reading``: the options of a read. :class:`Refused`, naming
    ``key`` and the option, for anything else."""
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
            value = VALUE_OPTIONS[name](value, strict, reading)
        except Refused as e:
            raise refuse(str(e)) from e
        res.append(f"{name}={value}")
    if not reading and any(o.startswith("--metadata-file=") for o in res) and any(o in ("--citeproc", "-C") or o.startswith("--filter=") for o in res):
        # (the call that writes an output applies the file's metadata itself: what it
        # names for citeproc, or a filter, to read would be read unchecked)
        raise Refused(f"{key}: --metadata-file with --citeproc or --filter: a metadata file can name files for them to read, which is checked in a read: give these in [read] options")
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
