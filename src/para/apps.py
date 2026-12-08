"""Reading sources and writing pages: the work the pipeline does per page."""

from __future__ import annotations

import dataclasses
import json
import os
import re
import subprocess  # nosec
import tempfile
from logging import getLogger
from pathlib import Path
from typing import TYPE_CHECKING

import panflute as pf
from panflute.tools import convert_text

from .media import (
    EMBEDDED_MEDIA_EXTS,
    default_image_extension,
    extract_media_options,
    localize_bag_media,
    localize_extracted_media,
    place_source_media,
    rebase_relative_urls,
    relative_root_urls,
)
from . import trust
from .data import MARKDOWN_EXTS, format_csl, front_matter_text
from .deps import touch
from .filters import LuaContext, chosen, lua_filter_args, run
from .lang import convert
from .panflute_filters import meta_append, select_content, select_text

# raw Typst (```{=typst}), which panflute 2.3 does not know of
pf.elements.RAW_FORMATS.add("typst")

if TYPE_CHECKING:
    from .config import Config, Profile
    from .output import Output
    from typing import Callable, Collection, Dict, List, Mapping, Optional, Sequence


    from .filters import Filter

logger = getLogger(__name__)

# ANSI escape sequences (colours in notebook outputs), and the C0 controls XML forbids
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
XML_INVALID = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")


# (its attributes taken whole, never given back: a tag with a long run of spaces is read
# once; and no "<" outside a quoted value, so a tag left open is read to the next tag,
# not to the end of the page, once for each of many)
VOID = re.compile(r"<(area|base|br|col|embed|hr|img|input|link|meta|source|track|wbr)\b((?:[^<>\"']|\"[^\"]*\"|'[^']*')*+)>", re.I)


def _void(match: re.Match[str]) -> str:
    """A void element closed (``<br>`` as ``<br />``), unless it is."""
    attrs = match.group(2)
    return match.group(0) if attrs.endswith("/") else f"<{match.group(1)}{attrs.rstrip()} />"


RAW_TEXT = re.compile(r"(<script\b.*?</script>|<style\b.*?</style>)", re.S | re.I)
SCRIPT = re.compile(r"(<script\b([^>]*)>)(.*?)(</script>)", re.S)
# script types that are JavaScript (a comment hides the CDATA markers from it)
JS_TYPES = ("", "text/javascript", "application/javascript", "module")


def _cdata(match: re.Match) -> str:
    open_tag, attrs, body, close = match.groups()
    kind = re.search(r'\btype\s*=\s*"([^"]*)"', attrs)
    if ("<" not in body and "&" not in body) or "<![CDATA[" in body or (kind and kind.group(1) not in JS_TYPES):
        return match.group(0)
    return f"{open_tag}//<![CDATA[\n{body}\n//]]>{close}"


# a start tag, and in its attributes a quoted value or a name without one
START_TAG = re.compile(r"<([A-Za-z][\w:-]*)(\s[^<>]*?)(/?)>")
BARE_ATTRIBUTE = re.compile(r"(\"[^\"]*\"|'[^']*')|(?<=\s)([A-Za-z_:][-\w:.]*)(?!\s*=)(?=[\s/]|$)")


def _valued(match: re.Match[str]) -> str:
    """A start tag whose attributes without a value (a source's <video controls>) have
    an empty one, as HTML reads them (``controls=""``)."""
    attrs = BARE_ATTRIBUTE.sub(lambda m: m.group(1) or f'{m.group(2)}=""', match.group(2))
    return f"<{match.group(1)}{attrs}{match.group(3)}>"


# a page's own include files (front matter, Quarto's keys) and the parts they join
PAGE_INCLUDES = {"include-in-header": "header-includes", "include-before-body": "include-before", "include-after-body": "include-after"}


def xml_safe(html: str) -> str:
    """Drop what makes a page not well-formed XML: terminal escapes, C0 controls (in a
    script or style, written as JavaScript's \\u escapes), and
    pandas' <style scoped> (an obsolete attribute without a value); close void elements
    (``<link …>`` in a source's raw HTML) and give attributes without a value an empty
    one (``<video controls>``), and break a comment's ``--`` (XML's comments cannot
    hold it: a notebook's ``pandoc --to=…``), outside scripts and styles; and put inline
    JavaScript with ``<`` or ``&`` in a CDATA section, behind ``//`` comments, so that
    both an XML and an HTML parser read the same script."""
    # in a script, a character XML cannot hold is written as a JavaScript escape (the
    # same in a string, where alone it can be); elsewhere, terminal escapes and C0
    # controls are dropped
    parts = RAW_TEXT.split(html)
    html = "".join(
        XML_INVALID.sub(lambda m: f"\\u{ord(m.group(0)):04x}", part) if i % 2 else XML_INVALID.sub("", ANSI_ESCAPE.sub("", part))
        for i, part in enumerate(parts)
    )
    html = SCRIPT.sub(_cdata, html)
    # void elements closed (raw HTML in a source: <link …>), but in scripts and styles
    parts = RAW_TEXT.split(html)
    html = "".join(part if i % 2 else _comments(VOID.sub(_void, START_TAG.sub(_valued, part))) for i, part in enumerate(parts))
    return html.replace("<style scoped>", "<style>")


COMMENT = re.compile(r"<!--(.*?)-->", re.S)


def _comments(html: str) -> str:
    """``html`` whose comments hold no ``--`` nor end with ``-`` (XML's rule): ``- -``."""

    def safe(m: re.Match[str]) -> str:
        body = m.group(1)
        if "--" not in body and not body.endswith("-"):
            return m.group(0)
        while "--" in body:
            body = body.replace("--", "- -")
        return f"<!--{body} -->" if body.endswith("-") else f"<!--{body}-->"

    return COMMENT.sub(safe, html)


def _meta_value(value: Any) -> pf.MetaValue:
    """A TOML value as metadata: a table a map, a list a list, a boolean, else a string."""
    if isinstance(value, bool):
        return pf.MetaBool(value)
    if isinstance(value, dict):
        return pf.MetaMap(**{str(k): _meta_value(v) for k, v in value.items()})
    if isinstance(value, list):
        return pf.MetaList(*(_meta_value(v) for v in value))
    return pf.MetaString(str(value))


# pandoc options that run filters or feed them (citeproc's): with a value, and flags
FILTER_OPTIONS = ("--filter", "-F", "--lua-filter", "-L", "--bibliography", "--csl", "--citation-abbreviations",
                  "--metadata", "-M", "--metadata-file")
FILTER_FLAGS = ("--citeproc", "-C")


# of those, the ones that only set metadata: a reader reads them as well
METADATA_OPTIONS = ("--metadata", "-M", "--metadata-file")
# metadata naming files that citeproc reads (or fetches) itself, whatever pandoc's sandbox
CITATION_KEYS = trust.FILE_KEYS
# pandoc's own sandbox, on every call that converts a page's text: set last
SANDBOX = ["--sandbox"]
# metadata that only a render filter sets, for the call that writes its output (pandoc's
# options): never a document's own
RENDER_KEYS = trust.RENDER_KEYS


def split_filter_options(options: List[str], metadata: bool = True) -> tuple[List[str], List[str]]:
    """``options`` as (the reader's, the filters'): see :data:`FILTER_OPTIONS`; with
    ``metadata`` False, those that set metadata stay the reader's."""
    reader: List[str] = []
    filters: List[str] = []
    it = iter(options)
    for option in it:
        name = option.split("=", 1)[0]
        if not name.startswith("--") and len(name) > 2:
            name = name[:2]
        if option in FILTER_FLAGS:
            filters.append(option)
        elif name in FILTER_OPTIONS and not metadata and name in METADATA_OPTIONS:
            reader.append(option)
            if "=" not in option and not (not name.startswith("--") and len(option) > 2):
                reader.append(next(it))
        elif name in FILTER_OPTIONS:
            filters.append(option)
            if "=" not in option and not (name.startswith("-") and not name.startswith("--") and len(option) > 2):
                filters.append(next(it))
        else:
            reader.append(option)
    return reader, filters


def read_md_to_ast(
    pandoc_options: Callable[[str], List[str]],
    filters: Mapping[str, Filter],
    inputs: List[Path] = [],
    out_dir: Optional[Path] = None,
    output_dir: Path = Path("output"),
    files_folders: Dict[str, str] = {},
    convert_pdf_media: bool = True,
    claim: Optional[Callable[[Path], None]] = None,
    select: Optional[Profile] = None,
    pandoc_filters: bool = True,
    extra_options: Sequence[str] = (),
    conversion: str = "",
    preprocess: Optional[Callable[[str, Path], str]] = None,
    lua_api: str = "",
    citeproc_auto: bool = False,
    markdown_from: str = "",
    sandbox: bool = False,
    citation_files: Collection[str] = (),
) -> pf.elements.Doc:
    """Read from markdown to panflute AST

    If ``out_dir``, the output directory of the page, is given, embedded media are
    written there, as are the images the document names from pandoc's media bag once its
    Lua read filters have run, and relative URLs to local files are made to work from the
    page, see :mod:`para.media`; ``claim`` is told each media file written.

    With ``select``, the document is read as that profile's output sees it: its content
    per profile is selected before pandoc reads it (:func:`para.panflute_filters.select_text`:
    heading identifiers, crossref's numbers and citeproc's bibliography are the
    output's own), or for a notebook after parsing and before pandoc's filters.
    ``pandoc_filters`` False leaves out pandoc's filters (crossref, citeproc, Lua).
    ``preprocess`` (the theme's) takes a Markdown source's or a notebook's text and path,
    and gives the text pandoc reads (or the text and its format: a notebook as Markdown;
    and then the media in the source that the text names, an image's URL and its bytes,
    written next to the page as embedded media are); ``lua_api`` (the theme's) is run before the site's own Lua filters;
    ``citeproc_auto`` runs citeproc on a source whose front matter names a bibliography.
    ``markdown_from`` reads a Markdown source (the site's ``[read] from``) unless its
    front matter names its own reader.
    ``citation_files`` are the files the configuration itself names for citeproc
    (:attr:`para.config.Config.named_citation_files`), which a page may name as well.
    ``sandbox`` runs the site's filters under pandoc's ``--sandbox`` too (the read itself
    always is: a reader's own includes, rst's or LaTeX's, read nothing, and nothing is
    fetched).
    What the source names is read inside the site's read roots only (:mod:`para.trust`):
    its include files, its bibliography and citation style, its media; a file outside is
    left out, with a warning.
    ``filters`` is the site's allow-list: the read filters the document chooses run
    after pandoc's (see :mod:`para.filters`).
    ``extra_options`` are the page's own pandoc options (its language, its primary's
    front matter, see :mod:`para.lang`); ``conversion``, an OpenCC conversion of its
    text, applied last.
    """
    assert len(inputs) == 1
    path = inputs[0]
    ext = path.suffix

    with open(path, "r") as f:
        text = f.read()
    input_format = (markdown_from or "markdown") if ext in MARKDOWN_EXTS else ext[1:]
    # the front matter as written, before a theme's preprocess
    written = front_matter_text(text) if ext in MARKDOWN_EXTS else None
    source_media: Mapping[str, bytes] = {}
    if preprocess is not None and (ext in MARKDOWN_EXTS or ext == ".ipynb"):
        # the theme's: Markdown, or a notebook made Markdown (text and its format)
        made = preprocess(text, path)
        text, input_format, *more = made if isinstance(made, tuple) else (made, input_format)
        # (and the media the text names that are in the source: a notebook's image outputs)
        source_media = more[0] if more else {}
    front = front_matter_text(text) if input_format.startswith("markdown") else None
    if front is not None and re.search(r"^from\s*:", front, re.M):
        # the source's own reader, with its extensions (front matter `from`, as Quarto reads it)
        meta = convert_text(text, input_format=input_format, standalone=True, extra_args=SANDBOX).get_metadata("from", None)
        if isinstance(meta, str) and meta.strip():
            try:
                # one of pandoc's formats: a path would be a custom reader, a program
                input_format = trust.format_name(meta.strip())
            except trust.Refused as e:
                logger.warning("%s: from: %s: read as %s", path, e, input_format)
    # comments in a source are notes, not content: and commented-out drafts
    # (`<!-- … -- … -->`) would make the page ill-formed. pandoc's sandbox: the reader
    # reads the source alone (no include of rst's, org's or LaTeX's), and fetches nothing
    # (set last on the call, below: an option before it cannot turn it off)
    options = ["--strip-comments"] + pandoc_options(ext) + list(extra_options)
    if citeproc_auto and front is not None and re.search(r"^bibliography\s*:", front, re.M):
        # citations resolved where the source has a bibliography (Quarto's), which is
        # named from the source's folder (pandoc reads the text from stdin), and linked
        # to their references (Quarto's link-citations)
        options += ["--citeproc", f"--resource-path={path.parent}{os.pathsep}.", "--metadata=link-citations:true"]
    if not pandoc_filters:
        # e.g. to list the media of every output of a source with content per profile
        options, _ = split_filter_options(options)
    # a notebook made Markdown (the theme's preprocess) embeds nothing
    embedded = ext in EMBEDDED_MEDIA_EXTS and input_format == ext[1:]
    extra_args = options if out_dir is None or not embedded else options + extract_media_options(ext, out_dir)
    if embedded:
        # pandoc reads the text from stdin: what the source links to is from its folder
        # (then the site's), as for a file pandoc reads itself
        extra_args = extra_args + [f"--resource-path={path.parent}{os.pathsep}."]
    if select is not None and input_format != "ipynb":
        # the output's own citation style (format: NAME: csl:), from the source's folder
        if input_format.startswith("markdown") and (csl := format_csl(text).get(select.name)):
            # (else from the site's folder, as Quarto finds it)
            if (file := _citation_file(csl, path, "csl", [path.parent, Path(".")])) is not None:
                extra_args = [*extra_args, f"--csl={file}"]
        text = select_text(text, select)
    # the reader first, then pandoc's filters (crossref, citeproc) in a call of their own
    # on what it read: between them, what the document's metadata may not say is taken out
    notebook = select is not None and input_format == "ipynb"
    reader, after = split_filter_options(extra_args, metadata=notebook)
    doc = convert_text(text, input_format=input_format, standalone=True, extra_args=[*reader, *SANDBOX])
    if notebook:
        # a notebook's cells are JSON: selected on its AST, before pandoc's filters
        doc = select_content(doc, select)
        # (the options that set its metadata in a call of their own, so that what they
        # say is checked below before a filter reads it)
        own, after = split_filter_options(after, metadata=False)
        if own:
            doc = convert_text(doc, input_format="panflute", output_format="panflute", standalone=True, extra_args=[*own, *SANDBOX])
    for key in RENDER_KEYS:
        if key in doc.metadata.content:
            logger.warning("%s: %s is a render filter's to set, not a document's: left out", path, key)
            del doc.metadata[key]
    # the files named for citeproc (whichever call runs it, this read's or an output's),
    # by the metadata and by the options: those a page may read, by their resolved
    # paths, from where pandoc finds a document's resources; and those the
    # configuration names by a full path, checked when it was loaded
    resource_path = [o for o in reader if o.startswith("--resource-path=")][-1:]
    bases = [Path(b) for b in resource_path[0].partition("=")[2].split(os.pathsep)] if resource_path else [Path(".")]
    after = _citation_options(after, path, bases, citation_files)
    allowed = {*citation_files, *trust.named_files(after)}
    _check_citation_files(doc, path, bases, allowed)
    if after:
        doc = convert_text(doc, input_format="panflute", output_format="panflute", standalone=True, extra_args=[*after, *resource_path, *SANDBOX])
        # (and what those options' own metadata added: a notebook's are read here)
        _check_citation_files(doc, path, bases, allowed)
    shift_headings(doc)
    # the page's own include files (Quarto's keys), from its folder: kept apart, put after
    # the profile's when the page is rendered
    for key, part in PAGE_INCLUDES.items():
        value = doc.get_metadata(key, None)
        files = value if isinstance(value, list) else [value] if isinstance(value, str) else []
        texts = []
        for name in files:
            if isinstance(name, str) and (file := _page_file(name, path, key)) is not None:
                touch(file)
                if file.is_file():
                    texts.append(file.read_text(encoding="utf-8"))
        if texts:
            doc.metadata[f"page-{part}"] = pf.MetaList(*(pf.MetaBlocks(pf.RawBlock(t, format="html")) for t in texts))
    if front is not None and re.search(r"^title\s*:\s*\S", front, re.M):
        # the source names its title (not a filter: github-docs.lua's first heading)
        doc.metadata["source-title"] = pf.MetaBool(True)
    if out_dir is not None:
        doc = localize_extracted_media(doc, out_dir, convert_pdf=convert_pdf_media, claim=claim)
        if source_media:
            doc = place_source_media(doc, source_media, out_dir, convert_pdf=convert_pdf_media, claim=claim)
        doc = rebase_relative_urls(
            doc,
            path,
            out_dir,
            output_dir,
            files_folders,
            image_extension=default_image_extension(options),
            convert_pdf=convert_pdf_media,
            claim=claim,
        )

    context = LuaContext(str(path.resolve()), str(Path.cwd()), lua_api)
    chain = chosen(filters, "read", doc.get_metadata("filters"), str(path), ext=ext)
    if out_dir is None or not any(f.lua for f in chain):
        doc = run(chain, doc, context, sandbox=sandbox)
    else:
        # what its Lua filters leave in pandoc's media bag (a notebook's outputs that an
        # include read): the images the document still names, next to the page
        with tempfile.TemporaryDirectory() as bag:
            doc = run(chain, doc, context, media_dir=Path(bag), sandbox=sandbox)
            doc = localize_bag_media(doc, Path(bag), out_dir, convert_pdf=convert_pdf_media, claim=claim)
    if out_dir is not None:
        doc = relative_root_urls(doc, out_dir, output_dir)
    if conversion:
        doc = convert(doc, conversion)
    if (written := written if written is not None else front) is not None and written.strip():
        # the front matter as written, for what must not be read as Markdown (a theme's:
        # Quarto's format: NAME: include-in-header text)
        doc.metadata["source-front-matter"] = pf.MetaString(written)
    return doc


def _page_file(name: str, page: Path, key: str, bases: Optional[Sequence[Path]] = None) -> Optional[Path]:
    """The file ``name`` that ``page`` names under ``key``, resolved, if it is one a page
    may read: not a URL (nothing is fetched), and inside the site's read roots
    (:func:`para.trust.readable`) from the page's folder, or from the first of ``bases``
    where it exists (as pandoc looks for a resource), none before it leading outside. Else
    None, with a warning naming the page, the key and the path as written."""
    if trust.remote(name):
        logger.warning("%s: %s: %s is a URL: nothing is fetched during a build, left out", page, key, name)
        return None
    file = None
    try:
        for base in bases or [page.parent]:
            file = trust.readable(name, base)
            if file.exists():
                break
    except trust.Outside as e:
        logger.warning("%s: %s: %s: %s, left out", page, key, name, e)
        return None
    return file


def _citation_file(name: str, page: Path, key: str, bases: Sequence[Path], allowed: Collection[str] = (), own: bool = False) -> Optional[str]:
    """The file ``name`` as citeproc may read it for ``page``: one of ``allowed`` (the
    configuration's, by a full path); else the resolved path of a file a page may read
    (:func:`_page_file`; ``bases``, where pandoc looks for it), so that what was judged is
    what is read: the file of the name pandoc reads (:func:`para.trust.citation_name`:
    a style without its extension), and never a dependent style, whose parent citeproc
    would look for and fetch. A name that is no file there: a bibliography's stays
    (pandoc says it is missing); a style's or an abbreviation list's stays only if it is
    the configuration's ``own`` (one of pandoc's data directory, the builder's), for a
    page names the site's files. None, with a warning, for what is left out."""
    if name in allowed:
        return name
    read = trust.citation_name(key, name)
    file = _page_file(read, page, key, bases)
    if file is None:
        return None
    if not file.exists():
        if key in trust.EXTENSIONS:
            if own and not os.path.dirname(name):
                return name
            logger.warning("%s: %s: %s is no file the page may read (%s), left out", page, key, name, read)
            return None
        return str(file) if os.path.dirname(name) else name
    if key in trust.STYLE_KEYS and trust.dependent_style(file):
        logger.warning("%s: %s: %s is a dependent citation style (citeproc would look for its parent style, and fetch it): left out", page, key, name)
        return None
    return str(file)


def _citation_options(options: Sequence[str], page: Path, bases: Sequence[Path], allowed: Collection[str] = ()) -> list[str]:
    """``options`` (the filters' call's) with the files they name for citeproc as
    ``page`` may read them (:func:`_citation_file`): a name the configuration gives
    without a folder is a file of each page's folder, or of the site's."""
    res = []
    for option in options:
        name, eq, value = option.partition("=")
        if name in trust.CITATION_OPTIONS and eq and not os.path.isabs(value):
            file = _citation_file(value, page, name[2:], bases, allowed, own=True)
            if file is None:
                continue
            option = f"{name}={file}"
        res.append(option)
    return res


def _check_citation_files(doc: pf.Doc, page: Path, bases: Sequence[Path], allowed: Collection[str] = ()) -> None:
    """In ``doc``'s metadata, the bibliography, citation style and abbreviations (and
    pandoc-crossref's settings file) as citeproc may read them for ``page``
    (:func:`_citation_file`); one outside the read roots, or a URL, taken out. citeproc
    and a filter read, and fetch, outside pandoc's sandbox."""
    for key in CITATION_KEYS:
        value = doc.metadata.content.get(key)
        if value is None:
            continue
        kept: list[pf.MetaValue] = []
        for item in list(value.content) if isinstance(value, pf.MetaList) else [value]:
            if isinstance(item, (pf.MetaMap, pf.MetaList)):
                # (not a file's name: citeproc reads no such value)
                kept.append(item)
                continue
            name = pf.stringify(item)
            if not name.strip():
                # (a key with no value names no file)
                continue
            file = _citation_file(name, page, key, bases, allowed)
            if file is not None:
                kept.append(item if file == name else pf.MetaString(file))
        if kept:
            doc.metadata[key] = pf.MetaList(*kept) if isinstance(value, pf.MetaList) else kept[0]
        else:
            del doc.metadata[key]


def shift_headings(doc: pf.Doc) -> None:
    """pandoc's ``--shift-heading-level-by``, from the front matter (as Quarto reads it):
    headings shifted by N, those shifted below level 1 paragraphs, but that a shift by
    -N makes a level-N heading first in the document its title."""
    value = doc.get_metadata("shift-heading-level-by", None)
    try:
        n = int(value) if value is not None else 0
    except (TypeError, ValueError):
        return
    if n == 0:
        return
    first = doc.content[0] if doc.content else None
    if n < 0 and isinstance(first, pf.Header) and first.level + n == 0:
        doc.metadata["title"] = pf.MetaInlines(*first.content)
        # (a theme may tell it from a title the source names: Quarto's page is untitled)
        doc.metadata["shifted-title"] = pf.MetaBool(True)
        del doc.content[0]

    def shift(elem: pf.Element, doc: pf.Doc):
        if isinstance(elem, pf.Header):
            if elem.level + n > 0:
                elem.level += n
            else:
                return pf.Para(*elem.content)
        return None

    doc.walk(shift)


def pre_render(ast: pf.Doc, profile: Profile, out_path: Path, config: Config, context: Optional[LuaContext], fmt: str) -> pf.Doc:
    """``ast`` through its ``pre-render`` filters (Quarto's pre-ast): before the profile's
    render filters, a site's own seeing the output's format ``fmt`` as ``FORMAT``."""
    chain = chosen(config.filters, "pre-render", ast.get_metadata("filters"), str(out_path), profile=profile.filters)
    if not chain:
        return ast
    return run(chain, ast, dataclasses.replace(context, format=fmt) if context is not None else None, sandbox=config.sandbox)


def render_options(ast: pf.Doc) -> List[str]:
    """pandoc's options a render filter added for this output (``output-options``, a
    theme's: its highlighting style, a PDF's engine), taken out of the metadata."""
    extra = ast.metadata.content.get("output-options")
    if extra is None:
        return []
    del ast.metadata["output-options"]
    return [pf.stringify(o) for o in extra.content] if isinstance(extra, pf.MetaList) else []


def final_metadata(ast: pf.Doc, where: Path, allowed: Collection[str] = ()) -> None:
    """The one place, immediately before an output's render filters run, where ``ast``'s
    metadata is made what the writer's call may trust, whatever put a key there (front
    matter, a metadata block of the body, a folder's metadata file, ``format: NAME:
    metadata:``, the theme's variables, the configuration's ``--metadata``, a notebook's
    metadata, a pre-render filter): without the keys that are a render filter's to set
    (:data:`RENDER_KEYS`), and with the files citeproc would read checked
    (:func:`_check_citation_files`: an output's options may run it; ``allowed``, those the
    configuration names)."""
    for key in RENDER_KEYS:
        if key in ast.metadata.content:
            logger.warning("%s: %s is a render filter's to set (at = \"render\"), no one else's: left out", where, key)
            del ast.metadata[key]
    _check_citation_files(ast, where, [Path(".")], allowed)


def pdf_images(ast: pf.Doc, out_path: Path, output_dir: Path) -> None:
    """Before a PDF is written: pandoc itself reads every image ``ast`` names (and would
    fetch one from the network). One that is not a file inside the output folder or the
    site's read roots, from the page's folder, is left out: its text stays."""

    def action(elem: pf.Element, doc: pf.Doc):
        if not isinstance(elem, pf.Image) or elem.url.startswith("data:"):
            return None
        from urllib.parse import unquote, urlsplit

        if trust.remote(elem.url):
            logger.warning("%s: the image %s is not fetched (nothing is, during a build): left out", out_path, elem.url)
        else:
            try:
                # (pandoc reads it as written: judged inside however it is resolved)
                trust.readable(unquote(urlsplit(elem.url).path), out_path.parent, also=[output_dir])
                return None
            except trust.Outside as e:
                logger.warning("%s: the image %s: %s, left out", out_path, elem.url, e)
        return pf.Span(*elem.content)

    ast.walk(action)


# a proxy that is not there (the discard port of this machine): what Typst would fetch
# fails at once
NO_NETWORK = {name: "http://127.0.0.1:9" for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")}


def page_engine(options: List[str], engine: str, where: Path) -> List[str]:
    """``options`` (a render filter's for a page: Quarto's ``format: pdf: pdf-engine:``)
    without a choice of LuaLaTeX, unless the profile's ``engine`` is LuaLaTeX already:
    the other engines are kept from reading outside the site's folder
    (:func:`engine_environment`) and LuaLaTeX cannot be, so that the configuration's
    choice of a confined engine is not a page's to undo."""
    if engine == "lualatex" or "--pdf-engine=lualatex" not in options:
        return options
    logger.warning("%s: pdf-engine: a page chooses lualatex only where the profile's engine is lualatex already: %s is used", where, engine)
    return [o for o in options if o != "--pdf-engine=lualatex"]


def engine_environment(engine: str, sandbox: bool, where: Path) -> dict[str, str]:
    """The environment a PDF engine runs in. LaTeX writes only below its output folder
    (``openout_any``, TeX Live's default made sure of) and runs no program; pdfLaTeX and
    XeLaTeX read only below the working directory and in TeX's own trees
    (``openin_any``: no absolute path, no ``..``). LuaLaTeX cannot run so (its font
    loader reads its own files by their full paths, under the same rule): it reads what
    the document's LaTeX names, so under ``sandbox`` it is refused. Typst reads inside
    the working directory, its root (pandoc compiles a file it writes there); it
    downloads a package a document imports (``@preview/…``) that is not on its package
    path or in its cache, which under ``sandbox`` it is kept from (:data:`NO_NETWORK`)."""
    if engine not in trust.LATEX_ENGINES:
        return dict(NO_NETWORK) if sandbox else {}
    if engine == "lualatex":
        if sandbox:
            raise RuntimeError(f"{where}: --sandbox: LuaLaTeX cannot be kept from reading files outside the site's folder (use pdflatex, xelatex or typst)")
        return {"openout_any": "p"}
    return {"openout_any": "p", "openin_any": "p"}


def profile_metadata(ast: pf.elements.Doc, name: str, handled: Sequence[str] = ()) -> None:
    """The document's metadata for its output in profile ``name``: ``format``'s
    ``NAME: {metadata: …}`` (pandoc's defaults-file key) over the document's own;
    ``handled``, the other keys the theme reads itself (no warning)."""
    fmt = ast.metadata.content.get("format")
    if not isinstance(fmt, pf.MetaMap):
        return
    over = fmt.content.get(name)
    if not isinstance(over, pf.MetaMap):
        return
    unknown = sorted(set(over.content) - {"metadata", "output-file", "variables", *handled})
    if unknown:
        logger.warning("format: %s: only metadata, variables and output-file are supported, not %s", name, ", ".join(unknown))
    metadata = over.content.get("metadata")
    if isinstance(metadata, pf.MetaMap):
        for key, value in list(metadata.content.items()):
            ast.metadata[key] = value


def variables(ast: pf.elements.Doc, name: str) -> List[str]:
    """pandoc's ``--variable`` options from ``format``'s ``NAME: {variables: …}`` (a list
    is the variable given once per item)."""
    fmt = ast.metadata.content.get("format")
    over = fmt.content.get(name) if isinstance(fmt, pf.MetaMap) else None
    table = over.content.get("variables") if isinstance(over, pf.MetaMap) else None
    if not isinstance(table, pf.MetaMap):
        return []
    res = []
    for key, value in table.content.items():
        items = value.content if isinstance(value, pf.MetaList) else [value]
        for item in items:
            text = str(item.boolean).lower() if isinstance(item, pf.MetaBool) else pf.stringify(item)
            res.append(f"--variable={key}:{text}")
    return res


def post_to_pdf(
    ast: pf.elements.Doc,
    profile: Profile,
    out_path: Path,
    config: Config,
    /,
    *,
    epoch: int = 0,
    output: Optional[Output] = None,
    owner: str = "",
    context: Optional[LuaContext] = None,
    lang: str = "",
) -> None:
    """Write ``ast`` as a PDF in profile ``profile`` (its engine, its template or pandoc's).
    Its images are found from its folder in the output (``out_path``'s), where they are
    copied, and it is dated ``epoch`` (``SOURCE_DATE_EPOCH``), its page's date, so that
    the same page gives the same bytes. It changes ``ast`` (the render filters)."""
    profile_metadata(ast, profile.name, config.settings["theme"].get("format-options", {}).get(profile.name, ()))
    if lang:
        # (its language, for a filter: a template's lang is the page's own)
        ast.metadata["page-lang"] = pf.MetaString(lang)
    # (the format a pre-render filter sees: the engine's)
    fmt = "typst" if profile.engine == "typst" else "latex"
    ast = pre_render(ast, profile, out_path, config, context, fmt)
    # the theme's variables a filter reads (its date-format), unless the page sets its own
    for name, value in config.theme_vars.items():
        if name not in ast.metadata.content and isinstance(value, (bool, str)):
            ast.metadata[name] = pf.MetaBool(value) if isinstance(value, bool) else pf.MetaString(value)
    # the profile's raw header, after the page's own and before the render filters'
    if header := config.part(profile, "header_includes", lang):
        meta_append(ast.metadata, "header-includes", header, fmt)
    chain = chosen(config.filters, "render", ast.get_metadata("filters"), str(out_path), profile=profile.filters)
    final_metadata(ast, out_path, config.named_citation_files)
    ast = run([f for f in chain if not f.lua], ast)
    # options a render filter adds for this output (Quarto's format: pdf: options)
    args = list(profile.options) + page_engine(render_options(ast), profile.engine, out_path) + variables(ast, profile.name)
    if profile.template is not None:
        args.append(f"--template={profile.template}")
    # the engine that runs: the profile's, or the one its filter chose for the page
    engine = ([a.partition("=")[2] for a in args if a.startswith("--pdf-engine=")] or [profile.engine])[-1]
    env = engine_environment(engine, config.sandbox, out_path)
    if config.sandbox and (link := trust.link_outside(Path("."), [config.output_dir])) is not None:
        raise RuntimeError(f"{out_path}: --sandbox: a PDF engine reads the site's folder itself, which holds a symbolic link leading outside it ({link})")
    pdf_images(ast, out_path, config.output_dir)
    with tempfile.TemporaryDirectory() as tmp:
        # (a site's own Lua filters with the theme's Lua API)
        args += lua_filter_args([f for f in chain if f.lua], context, Path(tmp))
        if config.sandbox:
            # pandoc's own, last (it does not limit what an engine reads: the lines
            # above do)
            args += SANDBOX
        pdf = Path(tmp) / "out.pdf"
        if os.environ.get("PARA_DEBUG_PDF"):
            subprocess.run(["pandoc", "--from=json", f"--output={out_path.with_suffix('.debug.txt')}", *[a for a in args if not a.startswith("--pdf-engine")], "--to=" + ("typst-citations" if profile.engine == "typst" else "latex")], input=json.dumps(ast.to_json()), text=True)  # nosec
        res = subprocess.run(  # nosec
            ["pandoc", "--from=json", f"--output={pdf}", f"--resource-path={out_path.parent}", *args],
            input=json.dumps(ast.to_json()),
            text=True,
            capture_output=True,
            env={**os.environ, **env, "SOURCE_DATE_EPOCH": str(epoch)},
        )
        if res.returncode != 0:
            raise RuntimeError(f"{out_path}: pandoc failed to write the PDF:\n{res.stderr}")
        data = pdf.read_bytes()
    if output is None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(data)
    else:
        output.write(out_path, data, owner)


def post_to_html(
    ast: pf.elements.Doc,
    root: str,
    lang: str,
    profile: Profile,
    out_path: Path,
    config: Config,
    /,
    *,
    template: Optional[Path] = None,
    years: str = "",
    output: Optional[Output] = None,
    owner: str = "",
    context: Optional[LuaContext] = None,
) -> None:
    """Write ``ast`` as a standalone page in output profile ``profile`` (its template,
    or ``template``), with the page's parts from ``config``. ``{root}`` and ``{years}``
    in the parts become ``root`` and ``years``.

    It changes ``ast`` (the includes, the output filters): render an AST once, after
    everything that reads it.
    """
    template = template or profile.template

    def part(name: str) -> str:
        return config.part(profile, name, lang).replace("{root}", root).replace("{years}", years)

    profile_metadata(ast, profile.name, config.settings["theme"].get("format-options", {}).get(profile.name, ()))
    ast = pre_render(ast, profile, out_path, config, context, profile.to if profile.to in ("revealjs", "slidy") else "html")
    if "lang" not in ast.metadata.content:
        ast.metadata["lang"] = lang
    # (how many header-includes are the page's own, before the profile's: for a theme)
    own = ast.metadata.content.get("header-includes")
    ast.metadata["own-header-includes"] = pf.MetaString(str(len(own.content) if isinstance(own, pf.MetaList) else int(own is not None)))
    meta_append(ast.metadata, "header-includes", part("header_includes"))
    meta_append(ast.metadata, "include-before", part("include_before"))
    meta_append(ast.metadata, "include-after", part("include_after"))
    # the page's own include files, after the profile's
    for page_part in PAGE_INCLUDES.values():
        if (own := ast.metadata.content.get(f"page-{page_part}")) is not None:
            del ast.metadata[f"page-{page_part}"]
            current = ast.metadata.content[page_part]
            items = current.content if isinstance(current, pf.MetaList) else [current]
            ast.metadata[page_part] = pf.MetaList(*items, *own.content)
    if config.write_graph:
        # the post graph: the local graph on every page (it does nothing on a page
        # that is not in the graph), the full one at /graph/
        meta_append(
            ast.metadata,
            "header-includes",
            f'<link rel="stylesheet" href="{root}/paragraphic.css" />',
        )
        meta_append(
            ast.metadata,
            "include-after",
            f'<script src="{root}/paragraphic-local.js" data-src="{root}/graph.json"'
            f' data-page="{root}/graph/" data-after="article" defer="defer"></script>',
        )
    for url in profile.js:
        meta_append(ast.metadata, "js-include-after", url.replace("{root}", root))
    meta_append(ast.metadata, "script-include-after", part("script_include_after"))

    if profile.show_image:
        ast.metadata["show-image-in-post"] = "true"
    # <meta name="description"> falls back to the subtitle, as listings do
    if "description" not in ast.metadata.content and "subtitle" in ast.metadata.content:
        ast.metadata["description-meta"] = pf.MetaString(pf.stringify(ast.metadata.content["subtitle"]))
    # set even when empty, as before
    ast.metadata["content-footer"] = pf.RawBlock(part("footer"))
    if config.mathjax_config:
        ast.metadata["mathjax-config"] = pf.RawBlock(config.mathjax_config)
    ast.metadata["search-form"] = pf.RawBlock(part("search_form"))
    if config.blog_title:
        # text, escaped by the writer ("CV & Cover Letter")
        ast.metadata["title-prefix"] = pf.MetaString(config.localized(config.blog_title, lang))
    if config.logo_url:
        ast.metadata["logo-url"] = config.logo_url
    ast.metadata["nav"] = pf.RawBlock(part("nav"))
    if root:
        ast.metadata["root"] = root
    # the root as a prefix of paths ("", "../"), and as a folder ("./", "../"); the
    # output's file name without its extension
    ast.metadata["root-prefix"] = pf.MetaString("" if root in ("", ".") else root + "/")
    ast.metadata["root-slash"] = pf.MetaString((root or ".") + "/")
    ast.metadata["page-stem"] = pf.MetaString(out_path.stem)
    # the theme's variables, unless the page sets its own
    for name, value in config.theme_vars.items():
        if name in ast.metadata.content:
            continue
        if isinstance(value, (bool, dict, list)):
            # (a table or a list as metadata: a theme's options, giscus' say)
            ast.metadata[name] = _meta_value(value)
        else:
            ast.metadata[name] = pf.MetaInlines(pf.RawInline(str(value).replace("{root}", root), format="html"))

    prefix = "" if root in ("", ".") else root + "/"
    extra_args = list(profile.options) + [f"--css={c.replace('{root}', root).replace('{prefix}', prefix)}" for c in profile.css]
    extra_args += variables(ast, profile.name)
    if template is not None:
        extra_args.append(f"--template={template}")

    # the render filters: Python here, Lua in the call writing the output (its FORMAT)
    chain = chosen(config.filters, "render", ast.get_metadata("filters"), str(out_path), profile=profile.filters)
    final_metadata(ast, out_path, config.named_citation_files)
    ast = run([f for f in chain if not f.lua], ast)
    # options a render filter adds for this output (a theme's: its highlighting style)
    extra_args += render_options(ast)
    extra_args += [f"--lua-filter={f.path}" for f in chain if f.lua]
    if not config.local_code:
        # pandoc's own, last: a writer that embeds the files a document names (rtf, fb2,
        # ipynb) reads none. (With local-code, the site's options are its own:
        # --embed-resources. Under --sandbox no site has local-code.)
        extra_args += SANDBOX
    html = convert_text(
        ast,
        input_format="panflute",
        output_format="html",
        standalone=True,
        extra_args=extra_args,
    )
    if (post := trust.theme_hook(config.settings, "postprocess")) is not None:
        html = post(html)
    html = xml_safe(html)
    if output is None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w") as f:
            f.write(html)
    else:
        output.write(out_path, html, owner)
