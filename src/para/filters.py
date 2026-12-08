"""Filters: the site's allow-list (``[filters.NAME]``), and the documents' choice from it.

A filter is code from something installed, named in the site's config: Python as an
importable ``module:function`` (taking and returning a panflute document), or Lua by
name, found where packages install Lua filters (the environment's
``share/pandoc/filters/``, as pandoc-forge's do) or in pandoc's user data directory. A
path in the site (``lua = "filters/x.lua"``, as Quarto sites have) is the escape hatch:
it runs only if the site says ``[site] local-code = true``.

It runs at ``read`` (after reading, for every output) or ``render`` (for an output whose
profile names it). A read filter runs on a document if it is a ``default``, and a
document chooses with Quarto's key: ``filters: [texp, -pantable]`` turns ``texp`` on and
``pantable`` off; a render filter it names runs for all its outputs. Filters run in the
allow-list's order, whatever the document's: two documents with the same filters run
them the same way. A Lua render filter runs in the pandoc call that writes the output,
after the Python ones, so that it sees the output's format.
"""

from __future__ import annotations

import os
import subprocess  # nosec
import sys
from dataclasses import dataclass
from functools import lru_cache
from importlib import import_module
from pathlib import Path
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Optional

from panflute.tools import convert_text

if TYPE_CHECKING:
    from typing import Callable, Iterable, Sequence

    from panflute import Doc

STAGES = ("read", "pre-render", "render")


class FilterError(ValueError):
    pass


def import_filter(spec: str) -> Any:
    """``module:function`` imported."""
    module, _, attr = spec.partition(":")
    if not attr:
        raise FilterError(f"{spec!r}: a filter is 'module:function'")
    obj = import_module(module)
    for name in attr.split("."):
        obj = getattr(obj, name)
    return obj


@lru_cache(maxsize=None)
def lua_dirs() -> tuple[Path, ...]:
    """Where installed Lua filters are: the environment's ``share/pandoc/filters/``, and
    pandoc's user data directory's ``filters/``."""
    res = [Path(sys.prefix) / "share" / "pandoc" / "filters"]
    if prefix := os.environ.get("CONDA_PREFIX"):
        res.append(Path(prefix) / "share" / "pandoc" / "filters")
    out = subprocess.run(["pandoc", "--version"], capture_output=True, text=True, check=True).stdout  # nosec
    for line in out.splitlines():
        if line.startswith("User data directory:"):
            res.append(Path(line.partition(":")[2].strip()) / "filters")
    return tuple(dict.fromkeys(res))


def find_lua(name: str) -> Path:
    """The installed Lua filter ``name`` (``amsthm`` or ``amsthm.lua``)."""
    if "/" in name or "\\" in name:
        raise FilterError(f"lua = {name!r}: a filter's name, not a path (it is found where filters are installed)")
    file = name if name.endswith(".lua") else f"{name}.lua"
    for folder in lua_dirs():
        if (path := folder / file).is_file():
            return path
    raise FilterError(f"lua = {name!r}: not installed in {', '.join(map(str, lua_dirs()))}")


@dataclass(frozen=True)
class Filter:
    """A filter of the allow-list: Python (``function``) or Lua (``lua``)."""

    name: str
    at: str = "read"
    python: str = ""
    lua: str = ""
    inputs: tuple[str, ...] = ()
    default: bool = False
    # a Lua filter of the site's own, by path (needs [site] local-code)
    local: bool = False

    @classmethod
    def from_spec(cls, name: str, spec: Mapping[str, Any], local_code: bool = False) -> Filter:
        unknown = set(spec) - {"python", "lua", "wasm", "at", "inputs", "default"}
        if unknown:
            raise FilterError(f"[filters.{name}]: unknown keys {sorted(unknown)}")
        if "wasm" in spec:
            raise FilterError(f"[filters.{name}]: WebAssembly filters are not supported yet")
        if ("python" in spec) == ("lua" in spec):
            raise FilterError(f"[filters.{name}]: one of python or lua")
        at = spec.get("at", "read")
        if at not in STAGES:
            raise FilterError(f"[filters.{name}]: at = {at!r}, one of {STAGES}")
        lua = spec.get("lua", "")
        local = "/" in lua or "\\" in lua
        if local and not local_code:
            raise FilterError(
                f"[filters.{name}]: lua = {lua!r} is a file of the site's: it runs only with [site] local-code = true"
            )
        return cls(
            name=name,
            at=at,
            python=spec.get("python", ""),
            lua=lua,
            inputs=tuple(spec.get("inputs", ())),
            default=bool(spec.get("default", False)),
            local=local,
        )

    @property
    def function(self) -> Callable[[Doc], Doc]:
        return import_filter(self.python)

    @property
    def path(self) -> Path:
        if self.local:
            path = Path(self.lua).resolve()
            if not path.is_file():
                raise FilterError(f"[filters.{self.name}]: lua = {self.lua!r}: no such file")
            return path
        return find_lua(self.lua)

    def check(self) -> None:
        """That what it names is installed."""
        self.function if self.python else self.path


def document_choice(value: Any, filters: Mapping[str, Filter], where: str) -> tuple[set[str], set[str]]:
    """A document's ``filters``: the names it turns on, and off (``-name``)."""
    if value is None:
        return set(), set()
    names = value if isinstance(value, list) else [value]
    on: set[str] = set()
    off: set[str] = set()
    for item in names:
        # Quarto's {path: …, at: …}: the path is the name (the site's [filters] says when it runs)
        if isinstance(item, Mapping) and isinstance(item.get("path"), str) and set(item) <= {"path", "at"}:
            item = item["path"]
        if not isinstance(item, str):
            raise FilterError(f"{where}: filters: {item!r}: a filter's name (Quarto's filters with options are not supported)")
        name = item[1:] if item.startswith("-") else item
        if name not in filters:
            hint = "a path is not allowed; " if "/" in name or name.endswith((".lua", ".py")) else ""
            raise FilterError(f"{where}: filters: {item!r}: {hint}add it to the site's [filters.NAME] first")
        (off if item.startswith("-") else on).add(name)
    return on, off


def chosen(
    filters: Mapping[str, Filter],
    stage: str,
    doc_filters: Any,
    where: str,
    ext: str = "",
    profile: Sequence[str] = (),
) -> list[Filter]:
    """The filters of ``stage`` that run on a document, in the allow-list's order: read
    filters by default or the document's choice (for input format ``ext``), render
    filters by the ``profile``'s or the document's."""
    on, off = document_choice(doc_filters, filters, where)
    res = []
    for f in filters.values():
        if f.at != stage or f.name in off:
            continue
        if stage == "read":
            if f.inputs and ext.lstrip(".") not in f.inputs:
                continue
            if f.default or f.name in on:
                res.append(f)
        elif f.name in profile or f.name in on:
            res.append(f)
    return res


@dataclass(frozen=True)
class LuaContext:
    """What a site's own Lua filter is run with: the source's and the site's folders,
    and the theme's Lua API (``[theme] lua-api``), run before it."""

    input_file: str
    project_directory: str
    api: str = ""
    # at render, the output's format (pandoc's FORMAT: html, latex, revealjs)
    format: str = ""

    def wrap(self, path: Path, folder: Path) -> Path:
        """A Lua filter in ``folder`` that sets ``PARA``, runs the API, then the filter
        ``path`` (its returned filters, else its global functions)."""
        def q(text: object) -> str:
            """A Lua string literal (UTF-8 as it is)."""
            return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'

        lines = [f"PARA = {{ input_file = {q(self.input_file)}, project_directory = {q(self.project_directory)} }}"]
        # the filter's own path, as pandoc sets it (the wrapper is elsewhere)
        lines.append(f"PANDOC_SCRIPT_FILE = {q(path)}")
        if self.format:
            # a filter run before the output's call (pre-render) sees the output's format
            lines.append(f"FORMAT = {q(self.format)}")
        if not self.api:
            lines.append(f"return dofile({q(path)})")
        else:
            lines.append(f"dofile({q(self.api)})")
            # the filter's filters (a list, a table, else its global functions), then what
            # the API's quarto.doc.include_text collected, in the document's header
            lines += [
                f"local filters = dofile({q(path)})",
                "if filters == nil then",
                "  local own = {}",
                "  for name, fn in pairs(_G) do",
                '    if type(fn) == "function" and name:match("^%u") then own[name] = fn end',
                "  end",
                "  filters = {own}",
                "elseif filters[1] == nil then",
                "  filters = {filters}",
                "end",
                "if PARA_INCLUDES then table.insert(filters, PARA_INCLUDES) end",
                "return filters",
            ]
        out = folder / f"{len(list(folder.iterdir()))}-{path.name}"
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return out


def lua_filter_args(chain: Iterable[Filter], context: Optional[LuaContext], folder: Optional[Path]) -> list[str]:
    """The ``--lua-filter`` options of ``chain``'s Lua filters, a site's own wrapped in
    ``context`` (written into ``folder``)."""
    return [
        f"--lua-filter={context.wrap(f.path, folder) if f.local and context is not None and folder is not None else f.path}"
        for f in chain
        if f.lua
    ]


def run(
    chain: Iterable[Filter], doc: Doc, context: Optional[LuaContext] = None, media_dir: Optional[Path] = None, sandbox: bool = False
) -> Doc:
    """``doc`` through ``chain``: Python in process, consecutive Lua filters in one pandoc
    call; a site's own Lua filters with ``context`` (:class:`LuaContext`). With
    ``media_dir``, the images the document names from pandoc's media bag at the end of
    such a call are written there, and named by those paths
    (:func:`para.media.media_bag_filter`): the bag does not outlive the call. ``sandbox``:
    pandoc's own ``--sandbox`` on those calls."""
    import tempfile

    lua: list[Filter] = []

    with tempfile.TemporaryDirectory() as tmp:

        def flush(doc: Doc) -> Doc:
            if not lua:
                return doc
            args = lua_filter_args(lua, context, Path(tmp))
            if media_dir is not None:
                from .media import media_bag_filter

                args.append(f"--lua-filter={media_bag_filter(media_dir, Path(tmp))}")
            if sandbox:
                # pandoc's own, last
                args.append("--sandbox")
            local = context is not None and any(f.local for f in lua)
            lua.clear()
            if not local:
                return convert_text(doc, input_format="panflute", output_format="panflute", standalone=True, extra_args=args)
            # a site's own filters run in the source's folder, as Quarto runs them (a
            # file they read is the page's)
            import io
            import json

            from panflute import load

            out = subprocess.run(  # nosec
                ["pandoc", "--from=json", "--to=json", *args],
                input=json.dumps(doc.to_json()),
                capture_output=True,
                text=True,
                encoding="utf-8",
                cwd=Path(context.input_file).parent,
            )
            if out.returncode:
                raise FilterError(out.stderr.strip())
            if out.stderr:
                sys.stderr.write(out.stderr)
            return load(io.StringIO(out.stdout))

        for f in chain:
            if f.lua:
                lua.append(f)
            else:
                doc = f.function(flush(doc))
        return flush(doc)
