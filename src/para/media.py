"""Resolve media and relative URLs of a page against its output location.

A source file refers to media in ways that need help to work from the output page:

- relative paths written relative to the source file, e.g. ``../../media/fig.svg``,
  which only work if the page is output at the same depth as its source;
- relative paths to files outside the folders copied to the output, which are not
  in the output at all;
- media embedded in the source (e.g. notebook outputs), which pandoc keeps in its media
  bag and never writes out unless asked to;
- media a Lua filter leaves in pandoc's media bag (a notebook's outputs that an include
  read into the page), which are gone with the pandoc call that ran the filter.
"""

from __future__ import annotations

import hashlib
import os
import posixpath
import re
import subprocess  # nosec
import threading
from logging import getLogger
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote, unquote, urlsplit

from panflute.elements import Image, Link, RawBlock, RawInline

from . import trust
from .deps import touch
from .output import place

if TYPE_CHECKING:
    from typing import Callable, Dict, List, Mapping, Optional

    from panflute.elements import Doc, Element

logger = getLogger(__name__)

# formats whose embedded media pandoc can extract
EMBEDDED_MEDIA_EXTS = {".ipynb"}


def extract_media_options(ext: str, out_dir: Path) -> List[str]:
    """pandoc options to write the embedded media of a source into the page output directory."""
    return [f"--extract-media={out_dir}"] if ext in EMBEDDED_MEDIA_EXTS else []


def default_image_extension(pandoc_options: List[str]) -> str:
    """The value of ``--default-image-extension`` in pandoc options, with a leading dot, or ''."""
    prefix = "--default-image-extension="
    for option in reversed(pandoc_options):
        if option.startswith(prefix):
            ext = option[len(prefix) :]
            return ext if ext.startswith(".") else f".{ext}"
    return ""


def pdf_to_svg(path: Path) -> Path:
    """Convert a single page PDF to SVG with pdf2svg, which browsers can display."""
    out_path = path.with_suffix(".svg")
    cmd = ["pdf2svg", str(path), str(out_path)]
    logger.debug("Running %s", " ".join(cmd))
    subprocess.run(cmd, check=True)  # nosec
    return out_path


def localize_extracted_media(
    doc: Doc, out_dir: Path, convert_pdf: bool = True, claim: Optional[Callable[[Path], None]] = None
) -> Doc:
    """Make URLs of media extracted into ``out_dir`` relative to the page in ``out_dir``.

    PDFs are converted to SVG if ``convert_pdf``, as an HTML page can only embed them.
    ``claim`` is told each file written.
    """
    prefix = f"{out_dir}{os.sep}"

    def action(elem: Element, doc: Doc) -> None:
        if isinstance(elem, Image) and elem.url.startswith(prefix):
            path = Path(elem.url)
            if claim is not None:
                claim(path)
            if convert_pdf and path.suffix == ".pdf":
                path = pdf_to_svg(path)
                if claim is not None:
                    claim(path)
            elem.url = path.name

    return doc.walk(action)


def write_media(
    data: bytes,
    suffix: str,
    out_dir: Path,
    convert_pdf: bool = True,
    claim: Optional[Callable[[Path], None]] = None,
    src: Optional[Path] = None,
) -> Path:
    """Put a media file of bytes ``data`` next to the page in ``out_dir``, named by its
    content hash as pandoc names extracted media (so written once, whatever names it),
    converting PDF to SVG if ``convert_pdf``. ``src``, a file with those bytes, is placed
    there (:func:`para.output.place`) rather than written. ``claim`` is told each file
    written."""
    dest = out_dir / (hashlib.sha1(data, usedforsecurity=False).hexdigest() + suffix)
    if claim is not None:
        claim(dest)
    if not dest.exists():
        out_dir.mkdir(parents=True, exist_ok=True)
        if src is not None:
            place(src, dest)
        else:
            # a new file renamed over it, as every write of the output
            tmp = dest.with_name(f".{dest.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            try:
                tmp.write_bytes(data)
                os.replace(tmp, dest)
            finally:
                tmp.unlink(missing_ok=True)
    if convert_pdf and dest.suffix == ".pdf":
        dest = pdf_to_svg(dest)
        if claim is not None:
            claim(dest)
    return dest


def copy_media(
    path: Path, out_dir: Path, convert_pdf: bool = True, claim: Optional[Callable[[Path], None]] = None, suffix: Optional[str] = None
) -> Path:
    """Copy a local media file next to the page in ``out_dir`` (:func:`write_media`);
    ``suffix``, its name's where ``path`` is the file a link leads to."""
    return write_media(path.read_bytes(), path.suffix if suffix is None else suffix, out_dir, convert_pdf=convert_pdf, claim=claim, src=path)


# The last Lua filter of a pandoc call that runs a page's Lua filters: pandoc's media bag
# (a notebook's outputs an include read, a figure a filter drew) lives only in that call,
# so each image the document still names from the bag is written into a folder, under its
# content's hash, and named by that path. It reads the bag only: nothing is fetched.
MEDIA_BAG_LUA = """local dir = {dir}
return {{{{
  Image = function(image)
    local _, data = pandoc.mediabag.lookup(image.src)
    if not data then return nil end
    local path = dir .. '/' .. pandoc.utils.sha1(data) .. (image.src:match('%.%w+$') or '')
    local file = assert(io.open(path, 'wb'))
    file:write(data)
    file:close()
    image.src = path
    return image
  end,
}}}}
"""


def media_bag_filter(bag_dir: Path, folder: Path) -> Path:
    """A Lua filter in ``folder`` that writes the media-bag images a document names into
    ``bag_dir``, and names them by those paths (:data:`MEDIA_BAG_LUA`)."""
    literal = '"' + str(bag_dir).replace("\\", "\\\\").replace('"', '\\"') + '"'
    out = folder / "para-media-bag.lua"
    out.write_text(MEDIA_BAG_LUA.format(dir=literal), encoding="utf-8")
    return out


def localize_bag_media(
    doc: Doc, bag_dir: Path, out_dir: Path, convert_pdf: bool = True, claim: Optional[Callable[[Path], None]] = None
) -> Doc:
    """Put the images written into ``bag_dir`` (:func:`media_bag_filter`) next to the page
    in ``out_dir`` (:func:`copy_media`): those the document names, so what a filter
    brought into the media bag and the page does not use is not published."""
    prefix = f"{bag_dir}/"

    def action(elem: Element, doc: Doc) -> None:
        if isinstance(elem, Image) and elem.url.startswith(prefix):
            elem.url = copy_media(Path(elem.url), out_dir, convert_pdf=convert_pdf, claim=claim).name

    return doc.walk(action)


def place_source_media(
    doc: Doc,
    media: Mapping[str, bytes],
    out_dir: Path,
    convert_pdf: bool = True,
    claim: Optional[Callable[[Path], None]] = None,
) -> Doc:
    """Put the media a theme's preprocess found in the source (``media``: an image's URL
    in the text it gave, and its bytes: a notebook's image outputs) next to the page in
    ``out_dir`` (:func:`write_media`): those the document names."""

    def action(elem: Element, doc: Doc) -> None:
        if isinstance(elem, Image) and (data := media.get(elem.url)) is not None:
            elem.url = write_media(data, Path(elem.url).suffix, out_dir, convert_pdf=convert_pdf, claim=claim).name

    return doc.walk(action)


def rebase_relative_urls(
    doc: Doc,
    source: Path,
    out_dir: Path,
    output_dir: Path,
    files_folders: Dict[str, str],
    image_extension: str = "",
    convert_pdf: bool = True,
    claim: Optional[Callable[[Path], None]] = None,
) -> Doc:
    """Rewrite relative URLs of local files to work from the page in ``out_dir``.

    A relative URL is resolved against the directory of ``source`` first, then against
    the working directory (pandoc's default resource path, as used when the source is
    converted by pandoc directly, e.g. to PDF). If it resolves to an existing file:

    - inside one of ``files_folders`` (copied to the output as is): the URL is rewritten
      relative to ``out_dir``;
    - elsewhere, for an image: the file is copied next to the page (see :func:`copy_media`).

    Anything else, e.g. links to other pages written as output URLs, is left untouched
    (a URL from the site's root: :func:`relative_root_urls`).

    Args:
        source: path of the source file, relative to the site root (the working directory).
        out_dir: output directory of the page.
        output_dir: output directory of the site.
        files_folders: input directory -> output sub-directory, see ``Config.files_folders``.
        image_extension: pandoc's ``--default-image-extension`` for images without one.
        convert_pdf: convert copied PDF images to SVG.
        claim: told each file copied into the output.
    """
    folders = {Path(in_dir): output_dir / out_sub_dir for in_dir, out_sub_dir in files_folders.items()}
    refused: list[str] = []

    def resolve(url_path: str, is_image: bool) -> Optional[tuple[Path, Path, str]]:
        """Return (path as written, the file to read, its name's suffix) for the first
        base the URL resolves in."""
        outside = False
        for base in (source.parent.as_posix(), "."):
            path = Path(posixpath.normpath(posixpath.join(base, url_path)))
            candidates = [path]
            if is_image and not path.suffix and image_extension:
                candidates.append(path.with_name(path.name + image_extension))
            for candidate in candidates:
                # inside the site's read roots, or a folder the configuration names
                # (as written, and by its symbolic links): else not read, nor copied
                if (file := trust.inside(candidate, also=folders)) is None:
                    outside = outside or candidate.is_file()
                    continue
                # the read depends on it, there or not (para.deps)
                touch(candidate)
                if file.is_file():
                    return path, file, candidate.suffix
        # (said of an image that is a file there, which would have been copied beside
        # its page)
        if outside and is_image:
            refused.append(url_path)
        return None

    def rebase(url: str, is_image: bool) -> Optional[str]:
        parts = urlsplit(url)
        if parts.scheme or parts.netloc or not parts.path or parts.path.startswith("/"):
            return None
        url_path = unquote(parts.path)
        resolved = resolve(url_path, is_image)
        if resolved is None:
            return None
        path, file, suffix = resolved
        for in_dir, out_sub_dir in folders.items():
            if path.is_relative_to(in_dir):
                new = Path(os.path.relpath(out_sub_dir / path.relative_to(in_dir), out_dir)).as_posix()
                break
        else:
            if not is_image:
                return None
            new = copy_media(file, out_dir, convert_pdf=convert_pdf, claim=claim, suffix=suffix).name
        # (the URL as written if it names the same file: ./a.svg stays ./a.svg)
        if new in (url_path, posixpath.normpath(url_path)):
            return None
        # keep the quoting style of the original
        return parts._replace(path=quote(new) if "%" in parts.path else new).geturl()

    def action(elem: Element, doc: Doc) -> None:
        if isinstance(elem, (Image, Link)):
            new = rebase(elem.url, isinstance(elem, Image))
            if new is not None:
                logger.debug("Rebased %s to %s in %s", elem.url, new, source)
                elem.url = new

    doc = doc.walk(action)
    for url in dict.fromkeys(refused):
        logger.warning("%s: %s is outside the site's read roots (as written, or by a symbolic link): not copied", source, url)
    return doc


def relative_root_urls(doc: Doc, out_dir: Path, output_dir: Path) -> Doc:
    """Rewrite URLs from the site's root (``/about/``) relative to the page in
    ``out_dir``, so that the site works under any path (a GitHub project site, a path on
    a shared server), not only at a host's root. Run after the read filters, which may
    make such URLs too."""

    def from_root(url_path: str) -> str:
        new = Path(os.path.relpath(output_dir / url_path.lstrip("/"), out_dir)).as_posix()
        if url_path.endswith("/") and not new.endswith("/"):
            new = "./" if new == "." else new + "/"
        return new

    def action(elem: Element, doc: Doc) -> None:
        if isinstance(elem, (Image, Link)):
            parts = urlsplit(elem.url)
            if not parts.scheme and not parts.netloc and parts.path.startswith("/"):
                elem.url = parts._replace(path=from_root(parts.path)).geturl()

    return doc.walk(action)


# references in raw HTML, SVG and CSS: attributes and url(…)
_RAW_REF = re.compile(r"""(?:\b(?:href|src|data|poster|xlink:href)\s*=\s*["']([^"']+)["']|url\(\s*["']?([^)"']+?)["']?\s*\))""")
# media whose own references are followed
_CONTAINERS = {".html", ".htm", ".svg", ".css"}


def _local(url: str) -> Optional[str]:
    """The path of a local URL, or None."""
    parts = urlsplit(url.strip())
    if parts.scheme or parts.netloc or not parts.path:
        return None
    return unquote(parts.path)


def media_source(dest: str, folders: Dict[str, str]) -> Optional[Path]:
    """The source file of ``dest`` (relative to the output directory), if it is in one
    of the media ``folders`` (source folder → output folder): the file to read, its
    symbolic links followed."""
    for src, out in folders.items():
        # "." is the root, as "" is
        prefix = f"{out}/" if out and out != "." else ""
        if dest.startswith(prefix):
            candidate = Path(src) / dest[len(prefix):]
            # (inside the folder the configuration names, or the read roots)
            if (file := trust.inside(candidate, also=[src])) is None:
                logger.warning("%s: a symbolic link leads outside the site's read roots: not copied", candidate)
                continue
            touch(candidate)
            if file.is_file():
                return file
    return None


def referenced_media(doc: Doc, out_dir: Path, output_dir: Path, folders: Dict[str, str]) -> List[str]:
    """The media files (paths in the output directory) the document references, from a
    page in ``out_dir``: its images and links, its raw HTML, its ``image``, and what those
    files reference in turn (an HTML plot's scripts, an SVG's images, a style sheet's)."""
    urls: List[str] = []

    def action(elem: Element, doc: Doc) -> None:
        if isinstance(elem, (Image, Link)):
            urls.append(elem.url)
        elif isinstance(elem, (RawBlock, RawInline)) and elem.format == "html":
            urls.extend(a or b for a, b in _RAW_REF.findall(elem.text))

    doc.walk(action)
    image = doc.get_metadata("image")
    found: dict[str, Path] = {}

    def add(path: str, base: str) -> None:
        dest = posixpath.normpath(path.lstrip("/") if path.startswith("/") else posixpath.join(base, path))
        if dest.startswith("../") or dest in found:
            return
        src = media_source(dest, folders)
        if src is None:
            return
        found[dest] = src
        if posixpath.splitext(dest)[1].lower() in _CONTAINERS:
            text = src.read_text(encoding="utf-8", errors="replace")
            for a, b in _RAW_REF.findall(text):
                if (p := _local(a or b)) is not None:
                    add(p, posixpath.dirname(dest))

    base = Path(os.path.relpath(out_dir, output_dir)).as_posix()
    for url in urls:
        if (p := _local(url)) is not None:
            add(p, "" if base == "." else base)
    if isinstance(image, str) and (p := _local(image)) is not None:
        # a thumbnail is written from the site's root
        add(p.lstrip("/"), "")
    return sorted(found)
