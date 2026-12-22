from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, fields
from logging import getLogger
from pathlib import Path
from typing import TYPE_CHECKING, Any

import defopt
import panflute as pf

from .apps import post_to_html, post_to_pdf, profile_metadata, read_md_to_ast
from .data import Pages, Posts, format_years, front_matter, root_of
from .filters import LuaContext
from .helpers import report_urls, to_feed, to_sitemap
from . import deps, navigation, trust
from .config import SettingsError
from .lang import lookup, matches
from .lang import name as lang_name
from .live import Config as LiveConfig
from .media import media_source, referenced_media
from .output import MEDIA, Output, OutputClash
from .record import Record, by_category, by_tag, by_year, site_years
from .store import Store, hash_key, site_key, source_hash
from .to_ast import (
    posts_to_archive_ast,
    posts_to_archive_index_ast,
    posts_to_index_ast,
    posts_to_tag_ast,
)
from .util import TimeElapse, inherit_args, setup_logging

if TYPE_CHECKING:
    from typing import Callable, Iterable, Iterator, List, TypeVar

    from .config import Profile
    from .data import Page

    PagesOrPosts = TypeVar("PagesOrPosts", Pages, Posts)

setup_logging()
logger = getLogger(__name__)


def bundle(inputs: List[str], output_path: str, output: Output) -> None:
    """Concatenate ``inputs`` into ``output_path``; written only if changed."""
    data = "\n".join(Path(i).read_text(encoding="utf-8") for i in inputs).encode("utf-8")
    output.write(Path(output_path), data, "bundle")


def page_resources(records: Iterable["Record"]) -> dict[str, Path]:
    """The files of the pages' own (their ``resources``, paths or globs from their
    folders, and their local ``image``): by its path from the site's folder, in it, the
    file to copy there. One outside the site's folder, a glob with ``..``, or a file that
    a symbolic link leads out of the site's read roots, is left out with a warning."""
    import posixpath
    from urllib.parse import urlsplit

    res = {}
    for record in records:
        folder = Path(record.source).parent
        specs = [(spec, "resources") for spec in record.resources]
        if record.image and not urlsplit(record.image).scheme and not record.image.startswith("/"):
            specs.append((record.image, "image"))
        for spec, key in specs:
            is_glob = isinstance(spec, str) and any(c in spec for c in "*?[")
            outside = isinstance(spec, str) and posixpath.normpath((folder / spec).as_posix()).startswith("../")
            if not isinstance(spec, str) or "\0" in spec or spec.startswith("/") or outside or (is_glob and ".." in spec.split("/")):
                # (before any glob: one with .. would walk the folders above the site)
                logger.warning("%s: %s: %s: a path inside the site's folder, or a glob below the page's, left out", record.source, key, spec)
                continue
            for src in sorted(folder.glob(spec)) if is_glob else [folder / spec]:
                rel = posixpath.normpath(src.as_posix())
                if (file := trust.inside(src)) is None:
                    if src.is_file():
                        logger.warning("%s: %s: %s: a symbolic link leads outside the site's read roots, left out", record.source, key, spec)
                    continue
                if file.is_file():
                    res[rel] = file
    return res


def resource_files(globs: Iterable[str], skip: set[Path]) -> dict[Path, Path]:
    """The files matching ``globs`` (from the working directory; ``!glob`` leaves out
    what it matches), sorted: by its path, the file to copy. Nothing under ``skip``, nor
    in a hidden folder that no glob names."""
    import fnmatch

    keep = [g for g in globs if not g.startswith("!")]
    drop = [g[1:] for g in globs if g.startswith("!")]
    if not keep:
        return {}
    res = {}
    def named(rel: str) -> bool:
        """A hidden folder is entered only if a glob names it (.github/workflows/x.yml)."""
        return any(g.startswith(rel + "/") for g in keep)

    for dirpath, dirnames, filenames in os.walk("."):
        here = Path(dirpath)
        dirnames[:] = [
            n
            for n in dirnames
            if (not n.startswith(".") or named((here / n).as_posix().removeprefix("./")))
            and (here / n).resolve() not in skip
        ]
        for n in filenames:
            rel = (here / n).as_posix().removeprefix("./")
            if any(fnmatch.fnmatchcase(rel, g) for g in keep) and not any(fnmatch.fnmatchcase(rel, g) for g in drop):
                if (file := trust.inside(rel)) is None:
                    logger.warning("[resources] %s: a symbolic link leads outside the site's read roots, left out", rel)
                    continue
                res[Path(rel)] = file
    return dict(sorted(res.items()))


def cites(doc: pf.Doc) -> bool:
    """Whether a document cites (its bibliography matters to it)."""
    if "nocite" in doc.metadata.content:
        return True
    found = []

    def action(elem: pf.Element, doc: pf.Doc) -> None:
        if isinstance(elem, pf.Cite):
            found.append(elem)

    doc.walk(action)
    return bool(found)


# pandoc's options naming a file the read uses: those of citations, and the others
CITATION_OPTIONS = ("--bibliography", "--csl", "--citation-abbreviations")
FILE_OPTIONS = ("--metadata-file", "--include-in-header", "--include-before-body", "--include-after-body",
                "--abbreviations", "--syntax-definition", "--defaults", "--lua-filter", "--filter", "--template")


def option_files(options: Iterable[str], names: Iterable[str]) -> list[str]:
    """The values of ``--NAME=VALUE`` (or ``--NAME VALUE``) options in ``names`` that are
    files of the site."""
    names = tuple(names)
    options = list(options)
    res = []
    for i, option in enumerate(options):
        name, eq, value = option.partition("=")
        if not eq and i + 1 < len(options):
            value = options[i + 1]
        if name in names and value and Path(value).is_file():
            res.append(value)
    return res


@contextmanager
def page_options(page: Page) -> Iterator[list[str]]:
    """The page's own pandoc options: its language from its file name or conversion,
    and for a translation its primary's front matter, which its own overrides."""
    options = [f"--metadata=lang:{lang}"] if (lang := page.lang_option) else []
    front = None
    if page.translation and not page.convert and page.primary is not None:
        front = front_matter(page.primary)
    if front is None:
        yield options
        return
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "primary.yaml"
        path.write_text(front, encoding="utf-8")
        yield [*options, f"--metadata-file={path}"]


@dataclass(frozen=True)
class SitePage:
    """A page as a theme's site hook sees it: its source (from its collection's folder),
    its file, and its URL (from the site's root)."""

    source: str
    path: Path
    url: str
    # a draft built but linked nowhere (``[site] draft-mode = "unlinked"``)
    draft: bool = False
    # its outputs, from the site's root (its URL's first)
    outputs: tuple = ()


def hook_meta(value: Any) -> pf.MetaValue:
    """A site hook's variable as metadata: a string is raw HTML."""
    if isinstance(value, bool):
        return pf.MetaBool(value)
    if isinstance(value, dict):
        return pf.MetaMap(**{k: hook_meta(v) for k, v in value.items()})
    if isinstance(value, list):
        return pf.MetaList(*(hook_meta(v) for v in value))
    return pf.MetaInlines(pf.RawInline(str(value), format="html"))


@inherit_args
@dataclass
class Config(LiveConfig):
    """Configure static site.

    Args:
        jobs: number of pages processed at once (default: the number of CPUs).
        prune: remove the files in the output directory that the build did not produce.
        full: read and render everything, ignoring the record store.
        store_path: the record store (see para.store).
    """

    jobs: int = 0
    prune: bool = False
    full: bool = False
    store_path: Path = Path(".para/store.sqlite")

    def output_repr(self) -> str:
        """The config's fields that change the output, for the site key."""
        ignore = {"jobs", "prune", "full", "store_path", "check_links"}
        own = [(f.name, getattr(self, f.name)) for f in fields(self) if f.name not in ignore and not f.name.startswith(("watch", "serve"))]
        # and the rest of parasite.toml (its profiles, filters, read options, page parts)
        return repr(own) + json.dumps(self.settings, sort_keys=True, default=str)

    def site_files(self) -> list[str]:
        """The site's files every page depends on: those [read]'s and the profiles'
        options name (but the bibliography's, which only a page that cites depends on,
        see para.deps), the profiles' templates, and pandoc-crossref's configuration."""
        read = self.settings["read"]
        options = [*read["options"], *(o for v in read.values() if isinstance(v, dict) for o in v.get("options", []))]
        options += [o for p in self.profiles.values() for o in p.options]
        res = option_files(options, FILE_OPTIONS)
        # the Lua filters (a site's own file is edited like any other)
        res += [str(f.path) for f in self.filters.values() if f.lua]
        # para.site's own templates are in the code stamp too: counted twice is harmless
        res += [str(p.template) for p in self.profiles.values() if p.template is not None]
        # the files the profiles include (include-in-header, …)
        from .config import INCLUDE_FILES

        res += [f for p in self.settings["profiles"].values() for key in INCLUDE_FILES for f in p.get(key, [])]
        res.append("pandoc-crossref.yaml")
        return sorted(set(res))

    def citation_files(self, page: Page) -> list[str]:
        """The bibliography and style of a page that cites: from [read]'s options and its
        own metadata."""
        res = option_files(self.pandoc_input_options(page.ext), CITATION_OPTIONS)
        for key in ("bibliography", "csl", "citation-abbreviations"):
            value = page.ast.get_metadata(key)
            for item in value if isinstance(value, list) else [value] if value else []:
                res.append(str(item))
        return res

    def versions(self, records: List[Record]) -> dict[str, list[dict[str, str]]]:
        """The versions of each page that has more than one (see :mod:`para.lang`): its
        primary first, then its translations by language. Each is its language, the
        language's name, and its outputs by profile (and ``""``, its first)."""
        groups: dict[str, list[Record]] = {}
        for record in records:
            groups.setdefault(record.group, []).append(record)
        res = {}
        for group in groups.values():
            if len(group) < 2:
                continue
            group.sort(key=lambda r: (bool(r.translation), r.translation))
            links = []
            for record in group:
                spec = self.translations.get(record.lang)
                links.append(
                    {
                        "lang": record.lang,
                        "name": spec["name"] if spec else lang_name(record.lang),
                        "url": record.url,
                        "": record.out_path,
                        **record.outputs,
                    }
                )
            for record in group:
                res[record.source] = links
        return res

    def version_links(self, ast: pf.Doc, links: list[dict[str, str]], profile: str, out_path: Path, record: Record) -> None:
        """Link the output ``out_path`` (in ``profile``) of ``record`` to its other
        versions: ``translations`` for the template, each one's output in the same
        profile, else its first; and ``self-href``, a translation's own file."""
        items = []
        for link in links:
            target = Path(link.get(profile) or link[""])
            href = Path(os.path.relpath(target, out_path.parent)).as_posix()
            if target.name == "index.html":
                # its folder, as the site links to it
                href = href.removesuffix("index.html") or "./"
            item = {
                "lang": pf.MetaString(link["lang"]),
                "name": pf.MetaString(link["name"]),
                "href": pf.MetaString(href),
                # hreflang wants the absolute URL
                "url": pf.MetaString(self.site_url + link["url"] if self.site_url else href),
            }
            if target == out_path:
                item["current"] = pf.MetaBool(True)
            items.append(pf.MetaMap(**item))
        ast.metadata["translations"] = pf.MetaList(*items)
        if record.translation:
            ast.metadata["self-href"] = pf.MetaString(out_path.name)

    def output_links(self, ast: pf.Doc, profile: Profile, outputs: list[tuple[Profile, Path]], out_path: Path, report: bool) -> None:
        """Link the output ``out_path`` (in ``profile``) to the page's other outputs, as its
        ``format-links`` says (Quarto's key): ``true`` all of them, ``false`` none, or a
        list of profile names; ``output-links`` for the templates, each with its
        profile's ``label``. Without it, as before: slides link to the page beside them
        (``report``, slidy's Report)."""
        profile_metadata(ast, profile.name, self.settings["theme"].get("format-options", {}).get(profile.name, ()))
        value = ast.get_metadata("format-links")
        if value is None:
            # the theme's default (the quarto theme's: true, as Quarto's)
            value = self.settings["theme"].get("format-links")
        if value is None:
            if report:
                ast.metadata["report-url"] = "index.html"
            return
        others = [(other, path) for other, path in outputs if other is not profile]
        if value is True:
            names = [other.name for other, _ in others]
        elif value is False or value in ("false", "no"):
            names = []
        else:
            names = [str(name) for name in (value if isinstance(value, list) else [value])]
            known = {other.name for other, _ in outputs}
            if unknown := [name for name in names if name not in known]:
                logger.warning("%s: format-links %s are not its outputs", out_path, unknown)
        items = []
        for other, path in others:
            if other.name not in names:
                continue
            href = Path(os.path.relpath(path, out_path.parent)).as_posix()
            if path.name == "index.html":
                href = href.removesuffix("index.html") or "./"
            items.append(pf.MetaMap(label=pf.MetaString(other.label), href=pf.MetaString(href), name=pf.MetaString(other.name)))
        if items:
            ast.metadata["output-links"] = pf.MetaList(*items)

    def post_render(self) -> None:
        self.hook("post-render")

    def hook(self, stage: str) -> None:
        """Run ``[hooks] STAGE`` (pre-render, before the sources are found; post-render,
        after the build): commands (lists of arguments, no shell) run in the site's
        folder, ``{output}`` in them the output folder, which is also in the environment
        as ``PARASITE_OUTPUT_DIR`` (and ``QUARTO_PROJECT_OUTPUT_DIR`` with
        ``QUARTO_PROJECT_DIR``, for scripts written for Quarto). After the build,
        ``PARASITE_OUTPUT_FILES`` (and ``QUARTO_PROJECT_OUTPUT_FILES``) lists the pages'
        outputs this build wrote, one path a line. They are the site's own code: they run
        only with ``[site] local-code = true``."""
        import subprocess  # nosec

        commands = self.settings.get("hooks", {}).get(stage, [])
        if not commands:
            return
        if not self.local_code:
            raise SystemExit(f"[hooks] {stage}: commands of the site's run only with [site] local-code = true" + (" (--sandbox: never)" if self.sandbox else ""))
        out = str(self.output_dir)
        env = {**os.environ, "PARASITE_OUTPUT_DIR": out, "QUARTO_PROJECT_OUTPUT_DIR": out, "QUARTO_PROJECT_DIR": "."}
        if stage == "post-render":
            files = "\n".join(sorted(str(path) for path in getattr(self, "written", ())))
            env |= {"PARASITE_OUTPUT_FILES": files, "QUARTO_PROJECT_OUTPUT_FILES": files}
        for command in commands:
            argv = [arg.replace("{output}", out) for arg in command]
            logger.info("%s: %s", stage, " ".join(argv))
            subprocess.run(argv, check=True, env=env)  # nosec

    def read_ast(self, page: Page, select: Profile | None, claim: Callable[[Path], None] | None = None, pandoc_filters: bool = True) -> pf.Doc:
        """The page's AST, as ``select``'s output sees it (for a source with content per
        profile); ``claim`` is told each media file written. The one read of a page: a
        build's, and a watch rebuild's."""
        directory_metadata = str(self.settings["read"].get("directory-metadata", ""))
        # the theme's preprocess of a Markdown source's text (Quarto's includes)
        preprocess = trust.theme_hook(self.settings, "preprocess")
        with page_options(page) as extra:
            if directory_metadata:
                # the folders' metadata, the outer first; the page's own wins (pandoc)
                files = []
                top = page.collection.dir.resolve()
                folder = page.path.parent.resolve()
                for parent in [folder, *folder.parents]:
                    candidate = parent / directory_metadata
                    # (there or not: one added later is read then)
                    deps.touch(os.path.relpath(candidate))
                    if candidate.is_file():
                        if (file := trust.inside(candidate, also=[top])) is not None:
                            files.append(file)
                        else:
                            logger.warning("%s: %s: a symbolic link leads outside the site's read roots, left out", page.path, candidate)
                    if parent == top:
                        break
                extra = [*(f"--metadata-file={f}" for f in reversed(files)), *extra]
            return read_md_to_ast(
                self.pandoc_input_options,
                self.filters,
                inputs=[page.path],
                **self.media_options(page),
                claim=claim,
                select=select,
                pandoc_filters=pandoc_filters,
                extra_options=extra,
                conversion=page.convert,
                preprocess=preprocess,
                lua_api=str(self.settings["theme"].get("lua-api", "")),
                citeproc_auto=self.settings["read"].get("citeproc") == "auto",
                markdown_from=str(self.settings["read"].get("from", "")),
                sandbox=self.sandbox,
                citation_files=self.named_citation_files,
            )

    def exec(self) -> None:
        """Build the site."""
        # the pages' outputs this build writes, for the post-render hooks
        self.written: list[Path] = []
        # what the pages may read (para.trust), for this build
        trust.set_roots(self.roots)
        if self.local_code and os.getcwd() not in sys.path:
            # a site's own Python (a filter of its folder) is importable only so
            sys.path.append(os.getcwd())
        try:
            self.hook("pre-render")
            with ThreadPoolExecutor(max_workers=self.jobs or os.cpu_count()) as pool:
                self._exec(pool)
        finally:
            trust.set_roots(None)

    def _exec(self, pool: ThreadPoolExecutor) -> None:
        time_elapse = TimeElapse(logger)
        # a folder is pruned only if this site's builds made it: it was empty or absent
        # when one began, as the store records (never a folder of someone else's files)
        # (--sandbox: not on the word of a store that came with the site's folder)
        made = set() if self.sandbox else Store.made(self.store_path)
        out_real = os.path.realpath(self.output_dir)
        ours = out_real in made or not os.path.isdir(out_real) or not os.listdir(out_real)
        if self.prune and not ours:
            raise SystemExit(
                f"--prune: {self.output_dir} holds files, and the store ({self.store_path}) has no record that this site's builds made it:"
                " nothing is removed there (build into a new or an empty folder, which then can be pruned)"
            )
        output = Output(self.output_dir)
        # the pages and derived pages that failed: reported, and the build fails at its end
        failures: list[str] = []

        def failed(what: object, error: Exception) -> None:
            if isinstance(error, SettingsError):
                raise error
            reason = str(error).strip() or type(error).__name__
            failures.append(str(what))
            logger.error("%s: not built: %s", what, reason if isinstance(error, (RuntimeError, ValueError)) else f"{type(error).__name__}: {reason}")

        # claimed now, so that a page writing one of these paths is the clash
        files = [
            (src, dest, f"files_folders {in_dir}")
            for in_dir, out_sub_dir in self.files_folders.items()
            for src, dest in output.claim_tree(Path(in_dir), self.output_dir / out_sub_dir, f"files_folders {in_dir}")
        ]
        # resources: files copied as they are, to the same path
        resources = resource_files(self.resources, skip={self.output_dir.resolve(), self.store_path.parent.resolve()})
        for rel, src in resources.items():
            dest = self.output_dir / rel
            output.claim(dest, "resources")
            files.append((src, dest, "resources"))
        bundles = [
            pool.submit(bundle, paths, out_path, output)
            for out_path, paths in {**self.bundle_css, **self.bundle_js}.items()
        ]
        file_copies = [pool.submit(output.copy, src, dest, owner) for src, dest, owner in files]
        time_elapse.report("staging for bundles and files.")

        pages = Pages.from_config(self)
        posts = Posts.from_config(self)
        time_elapse.report("glob pages/posts from file system.")

        # the record store (para.store): what is read and rendered under the same key as
        # last time is not done again
        if self.write_atom or self.write_rss:
            import feedgen.feed  # noqa: F401  (in the code stamp)
        if self.write_graph:
            import paragraphic.extract  # noqa: F401
        if self.write_search:
            try:
                import pagefind.index  # noqa: F401
            except ImportError:
                # like lychee: an optional tool, a warning without it
                logger.warning("pagefind is not installed (pandoc-para[search]): no search")
                self.write_search = False
        deps.fresh(ignored=[self.output_dir, self.store_path.parent])
        key = site_key(self.output_repr(), self.site_files())
        store = Store(self.store_path, load=not self.full)
        if ours:
            store.made_folders = made | {out_real}
        time_elapse.report("site key.")

        def read_ast(page: Page, select: Profile | None, claimed: list[str], pandoc_filters: bool = True) -> pf.Doc:
            def claim(path: Path) -> None:
                output.claim(path, MEDIA)
                claimed.append(Path(os.path.relpath(path, self.output_dir)).as_posix())

            return self.read_ast(page, select, claim, pandoc_filters)

        def read(page: Page, post: bool) -> Record:
            """Step 2 and 3: the page's AST, then its record, and the files its read
            touched (para.deps). A source with content per profile is read as its first
            output sees it."""
            with deps.recording() as touched:
                record = read_page(page, post)
                deps.mentioned(page.path, page.path.read_text(encoding="utf-8", errors="replace"))
                if page.translation and not page.convert and page.primary is not None:
                    deps.touch(page.primary)
                if cites(page.ast):
                    deps.touch_all(self.citation_files(page))
            page.deps = touched
            return record

        def read_page(page: Page, post: bool) -> Record:
            claimed: list[str] = []
            select = page.profiles[0] if page.per_profile else None
            page.ast = read_ast(page, select, claimed)
            page.check_metadata()
            page.set_profiles()
            if select is not None and page.profiles[0] is not select:
                # its own format puts another profile first
                page.ast = read_ast(page, page.profiles[0], claimed)
                page.set_profiles()
            page.ast_profile = page.profiles[0] if page.per_profile else None
            # the media every output uses: a source with content per profile is read whole
            # for them (its other outputs are read when rendered)
            whole = read_ast(page, None, claimed, pandoc_filters=False) if page.per_profile else page.ast
            media = referenced_media(whole, self.output_dir / page.media_dir, self.output_dir, self.media_folders)
            record = Record.from_page(page, post, media)
            page.claims = claimed
            return record

        def cached(page: Page) -> Record | None:
            """The page's record from the store, if read under the same key and what the
            read wrote is still there."""
            record = store.record(page.key, page.read_key)
            if record is None or not deps.unchanged(store.deps(page.key)):
                return None
            claims = store.claims(record.source)
            if not all((self.output_dir / claim).exists() for claim in claims):
                return None
            for claim in claims:
                output.claim(self.output_dir / claim, MEDIA)
            page.claims = claims
            page.profiles = [self.profiles[name] for name in record.outputs]
            page.output_files = dict(record.output_files)
            return record

        def read_all(batch: list[tuple[Page, bool]]) -> int:
            """Each page's record, from the store or read; how many were read."""
            read_futures = []
            for page, post in batch:
                inputs_ = [source_hash(page.path)]
                if page.translation and not page.convert and page.primary is not None:
                    # its front matter falls back to its primary's
                    inputs_.append(source_hash(page.primary))
                page.read_key = hash_key(key, page.key, page.out_path.as_posix(), *inputs_, page.convert)
                if (record := cached(page)) is not None:
                    page.record = record
                else:
                    read_futures.append((page, pool.submit(read, page, post)))
            for page, future in read_futures:
                try:
                    page.record = future.result()
                except Exception as e:
                    # this page alone: the others are built
                    failed(page.path, e)
                    unread.add(id(page))
                    continue
                store.put_read(page.record.source, page.read_key, page.record, page.claims, page.deps)
            return len(read_futures)

        unread: set[int] = set()
        n_read = read_all([*((p, False) for p in pages.pages), *((p, True) for p in posts.pages)])
        pages.pages = [page for page in pages.pages if id(page) not in unread]
        posts.pages = [page for page in posts.pages if id(page) not in unread]
        # translations made by OpenCC, of the pages in the language they convert from (known
        # once read) that have none written
        written = {(page.group, page.translation) for page in [*pages.pages, *posts.pages] if page.translation}
        converted: list[tuple[Page, bool]] = []
        for lang, spec in self.translations.items():
            if not spec["convert"]:
                continue
            for collection, post in ((pages, False), (posts, True)):
                for page in list(collection.pages):
                    if page.translation or not matches(page.record.lang, spec["from"]) or (page.group, lang) in written:
                        continue
                    version = page.version(lang, spec["convert"])
                    collection.pages.append(version)
                    converted.append((version, post))
        n_read += read_all(converted)
        pages.pages = [page for page in pages.pages if id(page) not in unread]
        posts.pages = [page for page in posts.pages if id(page) not in unread]
        n_sources = len(pages.pages) + len(posts.pages) + len(unread)
        store.keep_only(page.key for page in [*pages.pages, *posts.pages])
        logger.info("read %s of %s sources (the rest unchanged)", n_read, n_sources)
        time_elapse.report("got all ASTs and records.")

        # drafts: "gone" (not built), "unlinked" (built, in no listing, feed, search, graph or
        # sitemap: Quarto's draft-mode), "visible" (as any page; --include-draft)
        draft_mode = "visible" if self.include_draft else str(self.settings["site"].get("draft-mode", "gone"))
        if draft_mode == "gone":
            pages = Pages([page for page in pages.pages if not page.record.draft])
            posts = Posts([page for page in posts.pages if not page.record.draft])
            time_elapse.report("filter out drafts.")
        unlinked = draft_mode == "unlinked"

        # newest first; sorted() is stable, so posts of the same date stay in path order
        posts.pages = sorted(posts.pages, key=lambda page: page.record.time, reverse=True)
        time_elapse.report("sorting posts.")

        all_pages: List[Page] = list(pages.pages) + list(posts.pages)
        all_records = [page.record for page in all_pages]
        # media, by reference: what the pages built use
        # a source that is built is not also copied (a media folder may hold sources),
        # nor a resource (copied already)
        sources = {record.source for record in all_records} | {p.as_posix() for p in resources}
        media = sorted({dest for record in all_records for dest in record.media} - sources)
        media_copies = [
            pool.submit(output.copy, src, self.output_dir / dest, "media folders")
            for dest in media
            if (src := media_source(dest, self.media_folders)) is not None
        ]
        # a page's own resources (front matter `resources`) and its local image, as Quarto
        # copies them: to the same paths
        own = page_resources(all_records)
        media_copies += [pool.submit(output.copy, own[rel], self.output_dir / rel, "page resources") for rel in sorted(set(own) - sources - set(media))]
        # listings, feeds and the graph show a page once: its primary version
        post_records = [page.record for page in posts.pages if not page.record.translation and not (unlinked and page.record.draft)]
        primaries = [record for record in all_records if not record.translation]
        versions = self.versions(all_records)
        reports = report_urls(all_records)
        years = site_years(all_records)
        years_str = format_years(years)
        # links to sources and the sidebar: a page's render depends on the URLs of the
        # sources it links to, and on the whole sidebar if there is one
        urls = {record.source: record.url for record in primaries}
        nav = self.navigation
        by_source = {r.source: r for r in primaries}
        # Quarto's names of the pages: from their Markdown
        titles = (
            {page.record.source: t for page in all_pages if (t := navigation.markdown_title(page.path.read_text(encoding="utf-8")))}
            if nav.get("titles") == "markdown"
            else {}
        )
        markdown_text = bool(nav.get("text-markdown", False))
        sidebar = navigation.resolve(nav["sidebar"], by_source, titles, markdown_text) if nav["sidebar"] else []
        # the named sidebars (Quarto's website.sidebar as a list): a page has the one
        # that lists it (else none), and a navbar item "sidebar:id" is a menu of one
        sidebars = {
            str(one["id"]): (
                navigation.resolve(one.get("contents", []), by_source, titles, markdown_text),
                navigation.smart(str(one.get("title", one["id"]))) if markdown_text else str(one.get("title", one["id"])),
                int(one.get("collapse-level", nav["collapse-level"])),
            )
            for one in nav.get("sidebars", [])
        }

        def navbar_side(spec: list[Any]) -> list[navigation.Item]:
            out: list[navigation.Item] = []
            for value in spec:
                ref = value if isinstance(value, str) else value.get("href", value.get("text", "")) if isinstance(value, dict) else ""
                if isinstance(ref, str) and ref.startswith("sidebar:") and ref[len("sidebar:") :] in sidebars:
                    items, title, _ = sidebars[ref[len("sidebar:") :]]
                    out.append(navigation.sidebar_menu(items, title))
                else:
                    out += navigation.resolve([value], by_source, titles, markdown_text)
            return out

        navbar = {side: navbar_side(nav["navbar"].get(side, [])) for side in ("left", "right")}
        tools = navigation.resolve(nav.get("tools", []), by_source, titles, markdown_text)
        navbar = navbar if any(navbar.values()) else {}
        sidebar_urls = {name: set(navigation.page_urls(items)) for name, (items, _, _) in sidebars.items()}

        def page_sidebar(url: str) -> tuple[list[navigation.Item], int]:
            if sidebar or not sidebars:
                return sidebar, nav["collapse-level"]
            name = next((n for n, urls in sidebar_urls.items() if url in urls), None)
            return (sidebars[name][0], sidebars[name][2]) if name is not None else ([], nav["collapse-level"])

        nav_key = json.dumps(
            [
                [i.to_json() for i in sidebar],
                {k: [i.to_json() for i in v[0]] for k, v in sidebars.items()},
                {k: [i.to_json() for i in v] for k, v in navbar.items()},
                [i.to_json() for i in tools],
                nav["page-navigation"],
                nav["collapse-level"],
            ]
        )

        page_vars = self.settings["theme"].get("page-vars", {})
        # the theme's site hook: variables of pages made from other pages (a listing),
        # and files of the site's
        hook_vars: dict[str, dict[str, Any]] = {}
        hook_finish = None
        if (site_hook := trust.theme_hook(self.settings, "site-hook")) is not None:
            primary_pages = [p for p in all_pages if not p.record.translation]
            made = site_hook([SitePage(p.record.source, p.path, p.record.url, unlinked and p.record.draft, tuple(p.record.outputs.values())) for p in primary_pages], self)
            hook_vars = made.get("pages", {})
            # what the hook does to the output once every page is written
            hook_finish = made.get("finish")
            for rel, data in sorted(made.get("files", {}).items()):
                try:
                    output.write(self.output_dir / rel, data, "theme")
                except OutputClash as e:
                    # (a page's alias above the site's root)
                    failed(rel, e)

        def navigate(ast: pf.Doc, url: str, root: str) -> None:
            if not sidebar and not sidebars and not navbar:
                return
            items, collapse_level = page_sidebar(url)
            # a page without the sidebar (its front matter's sidebar: false, Quarto's)
            if ast.get_metadata("sidebar", None) is False:
                items = []
            meta = navigation.page_metadata(items, url, root, collapse_level, navbar, tools if items else ())
            # the navigation's text is Markdown (a theme's breadcrumbs too)
            meta["navigation-markdown"] = markdown_text
            if nav["page-navigation"] and items:
                meta["page-navigation"] = True
            else:
                meta.pop("prev", None)
                meta.pop("next", None)
            navigation.annotate(ast, meta)
        # Step 4: what crosses pages comes from the records alone. Step 5 renders the
        # derived pages, and each page in its own task; rendering changes the page's AST
        # (includes, output filters), and nothing else reads it any more.
        output_futures = []
        listing_profile = self.listing_profile
        # the index template for listings of posts, the profile's for the rest
        inputs = None
        index_inputs = self.index_template
        renders: dict[str, str] = {}

        def derived(ast: pf.Doc, root: str, out_path: Path, owner: str, template: Path | None) -> None:
            """Render a derived page, unless it was rendered from the same AST last time."""
            rel = Path(os.path.relpath(out_path, self.output_dir)).as_posix()
            url = rel.removesuffix("index.html") if listing_profile.pretty else rel
            navigate(ast, url, root)
            renders[rel] = render_key = hash_key(key, rel, root, years_str, json.dumps(ast.to_json(), sort_keys=True))
            if store.renders.get(rel) == render_key and out_path.exists():
                output.claim(out_path, owner)
                return
            output_futures.append((
                rel,
                pool.submit(
                    post_to_html,
                    ast,
                    root,
                    self.default_lang,
                    listing_profile,
                    out_path,
                    self,
                    template=template,
                    output=output,
                    owner=owner,
                    years=years_str,
                ),
            ))

        # the listings of posts (none without posts)
        if self.write_listings and post_records:
            # categories and tags
            for case, dict_ in (
                ("categories", by_category(post_records)),
                ("tags", by_tag(post_records)),
            ):
                for name, cat_posts in dict_.items():
                    # categories/a/b/index.html is 3 levels down
                    root = "/".join([".."] * (1 + len(Path(name).parts)))
                    index_ast = posts_to_index_ast(
                        cat_posts,
                        name,
                        n_jumbotron=self.n_jumbotron,
                        n_grid=self.n_grid,
                        index_include_jumbotron=self.index_include_jumbotron,
                        lang=self.default_lang,
                    )
                    derived(index_ast, root, self.output_dir / case / name / "index.html", f"{case} {name}", index_inputs)
            # the same overview at /categories/ and /tags/, an AST each: rendering mutates it
            for case in ("categories", "tags"):
                tag_ast = posts_to_tag_ast(
                    by_category(post_records),
                    by_tag(post_records),
                    font_size_min=self.tag_cloud_font_size_min,
                    font_size_max=self.tag_cloud_font_size_max,
                    root="..",
                    lang=self.default_lang,
                )
                derived(tag_ast, "..", self.output_dir / case / "index.html", f"{case} overview", inputs)
            # archive: a page per year, and one linking them
            years_posts = by_year(post_records)
            for year, year_posts in years_posts.items():
                archive_ast = posts_to_archive_ast(year_posts, root="../..", lang=self.default_lang, title=str(year))
                derived(archive_ast, "../..", self.output_dir / "archive" / str(year) / "index.html", f"archive {year}", inputs)
            archive_index = posts_to_archive_index_ast(years_posts, lang=self.default_lang)
            derived(archive_index, "..", self.output_dir / "archive" / "index.html", "archive", inputs)
            # the front page
            index_ast = posts_to_index_ast(
                post_records,
                (lookup(self.blog_title, self.default_lang) or ""),
                n_jumbotron=self.n_jumbotron,
                n_grid=self.n_grid,
                index_include_jumbotron=self.index_include_jumbotron,
                lang=self.default_lang,
                length=self.index_length,
                older_url="archive/",
            )
            derived(index_ast, ".", self.output_dir / "index.html", "front page", index_inputs)
        if self.write_graph:
            from .graph import graph_page_ast

            derived(graph_page_ast(lang=self.default_lang), "..", self.output_dir / "graph" / "index.html", "graph page", inputs)
        if self.write_search:
            from .search import search_page_ast

            search = Path(self.search_page + "index.html" if self.search_page.endswith("/") else self.search_page)
            search_root = root_of(search)
            derived(search_page_ast(search_root, lang=self.default_lang), search_root, self.output_dir / search, "search page", inputs)
        # a site without a front page: index.html sends the reader to the sidebar's first
        if nav["index-redirect"] and "index.html" not in {r.out_path for r in all_records}:
            first = next((u for u in navigation.page_urls(sidebar)), None)
            if first is not None:
                html = navigation.redirect_page(first)
                output.write(self.output_dir / "index.html", html, "index redirect")
        time_elapse.report("staging derived pages.")

        feed = {post.out_path for post in post_records[: self.feed_length]} if self.write_atom or self.write_rss else set()

        def render(page: Page) -> tuple[str | None, int]:
            """Step 5 for a page: each of its outputs, unless rendered under the same key
            last time. Returns its HTML fragment if a feed carries it (from the AST as
            read), and how many outputs were rendered. The AST is dropped afterwards."""
            record = page.record
            years_ = format_years(record.years or years)
            in_feed = record.out_path in feed
            fragment = store.fragment(record.source) if in_feed else None
            todo = []
            links = versions.get(record.source, [])
            targets = navigation.linked_targets(record, urls)
            if sidebar or sidebars or navbar:
                targets.append(nav_key)
            if record.source in hook_vars:
                targets.append(json.dumps(hook_vars[record.source], sort_keys=True))
            for profile, out_path in page.outputs:
                report = out_path.as_posix() in reports
                render_key = hash_key(page.read_key, profile.name, years_, report, json.dumps(links), *targets)
                if store.rendered(record.source, profile.name, render_key) and (self.output_dir / out_path).exists():
                    output.claim(self.output_dir / out_path, record.source)
                else:
                    todo.append((profile, out_path, report, render_key))
            if not todo and (fragment is not None or not in_feed):
                return fragment, 0
            if not hasattr(page, "_ast"):
                read(page, record.post)
            if in_feed:
                fragment = page.html
            for i, (profile, out_path, report, render_key) in enumerate(todo):
                if page.per_profile and profile is not page.ast_profile:
                    # its content per profile: read as this output sees it
                    ast = read_ast(page, profile, [])
                elif i == len(todo) - 1 or page.per_profile:
                    ast = page.ast
                else:
                    # rendering changes the AST: a copy for all but the last output
                    ast = pf.load(io.StringIO(json.dumps(page.ast.to_json())))
                navigation.rewrite_links(ast, record.source, root_of(out_path), urls)
                navigate(ast, record.url, root_of(out_path))
                # the theme's variables of this source, over the theme's (a page's own win)
                for name, value in page_vars.get(record.source, {}).items():
                    if name not in ast.metadata.content:
                        ast.metadata[name] = pf.MetaInlines(pf.RawInline(str(value).replace("{root}", root_of(out_path)), format="html"))
                for name, value in hook_vars.get(record.source, {}).items():
                    if name not in ast.metadata.content:
                        ast.metadata[name] = hook_meta(value)
                self.output_links(ast, profile, page.outputs, out_path, report)
                if links:
                    self.version_links(ast, links, profile.name, out_path, record)
                if profile.to == "pdf":
                    # its images, from the output tree: the media and the site's files are
                    # copied first (queued before any page, so this waits on no page)
                    for future in [*file_copies, *media_copies]:
                        future.result()
                    updated = record.updated
                    post_to_pdf(
                        ast,
                        profile,
                        self.output_dir / out_path,
                        self,
                        epoch=0 if updated is None else int(updated.timestamp()),
                        output=output,
                        owner=record.source,
                        context=lua_context(page),
                        lang=page.lang,
                    )
                    store.put_render(record.source, profile.name, render_key)
                    self.written.append((self.output_dir / out_path).resolve())
                    continue
                post_to_html(
                    ast,
                    root_of(out_path),
                    page.lang,
                    profile,
                    self.output_dir / out_path,
                    self,
                    output=output,
                    owner=record.source,
                    years=years_,
                    context=lua_context(page),
                )
                store.put_render(record.source, profile.name, render_key)
                self.written.append((self.output_dir / out_path).resolve())
            store.put_fragment(record.source, fragment)
            del page.ast
            return fragment, len(todo)

        lua_api = str(self.settings["theme"].get("lua-api", ""))

        def lua_context(page: Page) -> LuaContext:
            """What a site's own pre-render Lua filters run with."""
            return LuaContext(str(page.path.resolve()), str(Path.cwd()), lua_api)

        page_futures = [pool.submit(render, page) for page in all_pages]
        time_elapse.report("staging pages/posts HTML output.")

        if self.write_search:
            from .search import write_pagefind

            # a conversion is the same text in another script: not searched twice
            write_pagefind([r for r in all_records if not r.converted and r.search and not (unlinked and r.draft)], self.output_dir, output, self.default_lang)
            time_elapse.report("wrote the search index.")
        if self.write_sitemap:
            to_sitemap(
                self.site_url,
                all_records,
                output_dir=self.output_dir,
                output=output,
            )
        if self.write_graph:
            from .graph import records, write_graph

            write_graph(
                records([r for r in primaries if not (unlinked and r.draft)], {post.out_path for post in post_records}, self.site_url or None),
                self.output_dir,
                site_url=self.site_url or None,
                uncoloured=self.graph_uncoloured,
                colours=self.graph_colours,
                output=output,
            )
            time_elapse.report("wrote the post graph.")

        fragments = {}
        rendered = 0
        for page, future in zip(all_pages, page_futures):
            try:
                fragment, done = future.result()
            except Exception as e:
                failed(page.path, e)
                continue
            rendered += done
            if fragment is not None:
                fragments[page.record.out_path] = fragment
        logger.info("rendered %s of %s outputs (the rest unchanged)", rendered, sum(len(page.outputs) for page in all_pages))
        time_elapse.report("pages/posts rendered.")
        # feeds of no posts: none (a site of pages only)
        # (a post that failed above has no fragment: the build fails at its end)
        fed = [record for record in post_records if record.out_path in fragments]
        if (self.write_atom or self.write_rss) and fed:
            to_feed(
                fed[: self.feed_length],
                fragments,
                (lookup(self.blog_title, self.default_lang) or ""),
                (lookup(self.blog_description, self.default_lang) or ""),
                (lookup(self.blog_author, self.default_lang) or ""),
                self.blog_email,
                self.site_url,
                self.logo_url,
                self.default_lang,
                self.copyright.format(years=years_str),
                self.timezone,
                output_dir=self.output_dir,
                write_atom=self.write_atom,
                write_rss=self.write_rss,
                output=output,
            )
            time_elapse.report("wrote rss and/or atom feed.")

        for rel, future in output_futures:
            try:
                future.result()
            except Exception as e:
                failed(self.output_dir / rel, e)
        for future in file_copies:
            future.result()
        for future in bundles:
            future.result()
        copied = sum(future.result() for future in media_copies)
        logger.info("media: %s files used, %s copied (the rest unchanged)", len(media_copies), copied)
        logger.info("rendered %s of %s derived pages (the rest unchanged)", len(output_futures), len(renders))
        time_elapse.report("collecting all futures.")
        if hook_finish is not None:
            try:
                hook_finish(self.output_dir)
            except Exception as e:
                failed("the theme's site hook", e)
            time_elapse.report("the theme's site hook finished.")
        # (a derived page that failed is rendered again next time)
        store.renders = {rel: key for rel, key in renders.items() if str(self.output_dir / rel) not in failures}
        store.save()
        # (nothing is removed after a failure: a page that failed keeps its last output)
        output.finish(prune=self.prune and not failures)
        if failures:
            message = f"{len(failures)} failed (see above): {', '.join(failures[:10])}{', …' if len(failures) > 10 else ''}"
            # a build that serves or watches goes on: the failures are in its log
            if not (self.watch or self.serve):
                raise SystemExit(message)
            logger.error(message)
        self.post_render()
        if self.check_links:
            from .check import check_links

            check = self.settings.get("check", {})
            try:
                broken = check_links(self.output_dir, check.get("exclude", []), check.get("exclude-path", []))
            except RuntimeError as e:
                if not (self.watch or self.serve):
                    raise SystemExit(f"the links were not checked: {e}") from None
                logger.error("the links were not checked: %s", e)
                broken = 0
            time_elapse.report("checked the links.")
            # a build that serves or watches goes on: the links are in its log
            if broken and not (self.watch or self.serve):
                raise SystemExit(f"{broken} broken links (see above), or [check] exclude them")
        self.live(all_pages)


DEPRECATED = (
    "parasite: this is the last release of para.site in Python (pandoc-para); "
    "its successor is para, in Rust: https://github.com/ickc/parasite"
)


def cli(Config: type[Config] | None = None) -> None:
    """Build the site in the working directory, configured by its parasite.toml (or by
    ``Config``, from a site's own script)."""
    print(DEPRECATED, file=sys.stderr)
    if Config is None:
        from .settings import FILE, load

        try:
            Config = load() if Path(FILE).exists() else globals()["Config"]
        except SettingsError as e:
            raise SystemExit(f"{FILE}: {e}") from e
    try:
        config = defopt.run(Config, show_types=True, cli_options="has_default")
        config.exec()
    except SettingsError as e:
        raise SystemExit(f"parasite.toml: {e}") from e


if __name__ == "__main__":
    cli()
