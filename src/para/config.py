"""A site's configuration: what a build reads from parasite.toml (see :mod:`para.settings`).

:class:`Config`'s fields are the settings a command line may override; everything else
(collections, output profiles, filters, the page's parts) is read from
:attr:`Config.settings`, the site's parasite.toml merged over para.site's defaults.
"""

from __future__ import annotations

import json
import os
import subprocess  # nosec
import tomllib
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from importlib import resources
from logging import getLogger
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar


from . import trust
from .filters import Filter, FilterError
from .helpers import nav as nav_html
from .lang import convert_text, lookup, tag
from .lang import name as lang_name
from . import themes

if TYPE_CHECKING:
    from typing import Dict, List, Optional

    from .data import Page


class SettingsError(ValueError):
    pass


def defaults() -> dict[str, Any]:
    """para.site's defaults (defaults.toml), without a theme's (see :mod:`para.themes`)."""
    return tomllib.loads(resources.files(__package__).joinpath("defaults.toml").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def pandoc_version() -> tuple[int, ...]:
    out = subprocess.run(["pandoc", "--version"], capture_output=True, text=True, check=True).stdout  # nosec
    return tuple(int(part) for part in out.split()[1].split(".") if part.isdigit())


# pandoc 3.11 replaced these with --math-method=NAME[:URL], and warns about each
MATH_FLAGS = ("--mathjax", "--mathml", "--katex", "--webtex", "--gladtex")


def math_method(options: tuple[str, ...]) -> tuple[str, ...]:
    """``options`` with the math flags pandoc ≥ 3.11 deprecates in its new form."""
    if pandoc_version() < (3, 11):
        return options
    res = []
    for option in options:
        name, eq, url = option.partition("=")
        if name in MATH_FLAGS:
            res.append(f"--math-method={name[2:]}" + (f":{url}" if eq else ""))
        else:
            res.append(option)
    return tuple(res)


def writer_options(p: dict[str, Any]) -> tuple[str, ...]:
    """pandoc's options for a profile's writer: a PDF's by its engine (the file's
    extension says PDF), any other by name (HTML is pandoc's default here)."""
    if p["to"] == "pdf":
        return (f"--pdf-engine={p.get('engine', 'typst')}",)
    return () if p["to"] == "html" else (f"--to={p['to']}",)


def by_lang(value: Any, lang: str, default_lang: str) -> Any:
    """A value, or a table of values by language (see :func:`para.lang.lookup`)."""
    if isinstance(value, dict):
        return lookup(value, lang, default_lang)
    return value


def _nav_data(items: list[dict[str, Any]]) -> tuple:
    res = []
    for item in items:
        if "menu" in item:
            res.append((_nav_data(item["menu"]), item["text"]))
        else:
            res.append((item["href"], item["text"]))
    return tuple(res)


@dataclass(frozen=True)
class Collection:
    """A folder of sources (``[[sources]]``)."""

    dir: Path
    out: Path
    ext: tuple[str, ...]
    listed: bool
    format: tuple[str, ...]
    exclude: tuple[str, ...]


@dataclass(frozen=True)
class Profile:
    """An output profile (``[profiles.NAME]``). Its strings keep ``{root}`` and
    ``{years}``, replaced per page."""

    name: str
    to: str
    # None: pandoc's own (a PDF's)
    template: Optional[Path]
    # what links from its other outputs call it (``format-links``)
    label: str
    url: str
    options: tuple[str, ...]
    # the render filters it names (para.filters)
    filters: tuple[str, ...]
    # a PDF's engine (pandoc's --pdf-engine)
    engine: str
    show_image: bool
    css: tuple[str, ...]
    js: tuple[str, ...]
    header_includes: Any
    include_before: Any
    include_after: Any
    script_include_after: Any
    nav: Any
    footer: Any
    search_form: Any

    @property
    def pretty(self) -> bool:
        """Its outputs are folders: ``{stem}/`` is ``{stem}/index.html``."""
        return self.url == "{stem}/"

    def out_path(self, parent: Path, stem: str) -> Path:
        if self.pretty:
            # 404 is special: a server serves 404.html, not 404/index.html
            if stem == "404" and parent == Path(""):
                return Path("404.html")
            # an index source is its folder's page
            if stem == "index":
                return parent / "index.html"
            return parent / stem / "index.html"
        return parent / self.url.format(stem=stem)

    def matches(self, name: str) -> bool:
        """Whether a ``when-format`` names this profile: by its name or its writer."""
        return name in (self.name, self.to)


@dataclass
class Config:
    """Configure static site.

    Args:
        site_url: the site's URL.
        blog_email: the author's email.
        n_jumbotron: posts shown large on the front page.
        n_grid: posts in a grid on the front page after those.
        index_include_jumbotron: list those in the front page's list too.
        tag_cloud_font_size_min: the smallest tag in the tag cloud, in %.
        tag_cloud_font_size_max: the largest tag in the tag cloud, in %.
        logo_url: the site's logo.
        output_dir: the output directory.
        date_format: how dates are written.
        mathjax_config: the MathJax config, a <script>.
        default_lang: the site's language.
        timezone: the time zone of dates without one.
        convert_pdf_media: convert PDF media embedded in sources (e.g. notebook outputs) to SVG.
        write_search: write the search index and page (Pagefind).
        search_page: the search page's path: a folder ("search/") or a file.
        check_links: check the output's links (lychee), failing the build on broken ones.
        write_rss: write RSS feed.
        write_atom: write atom feed.
        write_sitemap: write sitemap.
        include_draft: output draft posts as well.
        index_length: how many posts the front page shows; older ones are in the archive.
        feed_length: how many of the newest posts the feeds carry.
        write_listings: write the listings: the front page, categories, tags, the archive.
        write_graph: write the post graph (graph.json and its viewer, needs paragraphic).
        graph_uncoloured: tags never coloured in the graph (they say what form a post takes).
        graph_colours: how many tags the graph colours at first.
        sandbox: trust neither the site's content nor its configuration: no code of the site's whatever its local-code says, nothing read outside the site's folder, pandoc's own --sandbox on its calls.
    """

    # the merged parasite.toml (see para.settings); a site's class sets its own
    settings: ClassVar[dict[str, Any]] = themes.apply(defaults(), {})
    # the output folder the configuration names: the very object that is output_dir's
    # default, so that one given on the command line (or by a caller) is told from it
    configured_output: ClassVar[Path | None] = None

    site_url: str = ""
    blog_email: str = ""
    n_jumbotron: int = 1
    n_grid: int = 2
    index_include_jumbotron: bool = True
    tag_cloud_font_size_min: int = 70
    tag_cloud_font_size_max: int = 280
    logo_url: str = ""
    output_dir: Path = Path("output")
    date_format: str = r"%Y-%m-%d"
    mathjax_config: str = ""
    default_lang: str = "en"
    timezone: str = r"America/Los_Angeles"

    convert_pdf_media: bool = True

    write_search: bool = True
    search_page: str = "search/"
    check_links: bool = True
    write_rss: bool = True
    write_atom: bool = True
    write_sitemap: bool = True
    include_draft: bool = False
    index_length: int = 10
    feed_length: int = 10

    write_listings: bool = True
    write_graph: bool = False
    graph_uncoloured: list[str] = field(default_factory=list)
    graph_colours: int = 7

    sandbox: bool = False

    # trust (see para.trust) ##################################################

    def __post_init__(self) -> None:
        if self.sandbox:
            # whatever the configuration says: no code of the site's, no other root
            site = {**self.settings["site"], "local-code": False, "roots": []}
            self.settings = {**self.settings, "site": site}
        self.check()

    @property
    def local_code(self) -> bool:
        """Whether the site runs code of its own: its ``[site] local-code``, unless the
        build is sandboxed."""
        return bool(self.settings["site"].get("local-code", False))

    @property
    def roots(self) -> list[Path]:
        """The site's read roots: its folder, and those ``[site] roots`` names."""
        return [Path.cwd(), *(Path(root) for root in self.settings["site"].get("roots", []))]

    def _options(self, given: Any, key: str, reading: bool = False) -> list[str]:
        """pandoc's options under ``key``: as they are for a site with local-code, else
        through the allow-list (:func:`para.trust.options`)."""
        if self.local_code:
            return list(given)
        checked = self.__dict__.setdefault("_checked_options", {})
        if (key, tuple(given)) not in checked:
            try:
                checked[key, tuple(given)] = trust.options(list(given), key, self.sandbox, reading)
            except trust.Refused as e:
                raise SettingsError(str(e)) from e
        return list(checked[key, tuple(given)])

    @cached_property
    def named_citation_files(self) -> frozenset[str]:
        """The files the configuration names for citeproc (its options', by a full path,
        checked when it was loaded; for a site with local-code, as it wrote them): a
        page's metadata may name these, wherever they are."""
        s = self.settings
        given = self._options(s["read"]["options"], "[read] options", True)
        for ext, table in s["read"].items():
            if isinstance(table, dict):
                given += self._options(table.get("options", []), f"[read.{ext}] options", True)
        for name, p in s["profiles"].items():
            given += self._options(p["options"], f"[profiles.{name}] options")
        # (and its theme's variables', by a full path too: a bare name is each page's)
        named = [str(v) for k, value in s["theme"].get("vars", {}).items() if k in trust.FILE_KEYS for v in (value if isinstance(value, list) else [value])]
        return frozenset(trust.named_files(given, raw=self.local_code) | {v for v in named if Path(v).is_absolute()})

    def check(self) -> None:
        """That the configuration asks for nothing it may not (:mod:`para.trust`), before
        anything is built: a :class:`SettingsError` naming the key."""
        s, strict = self.settings, self.sandbox
        try:
            self._check_output()
            self.settings = s = self._named_paths()
            if "macros-file" in s["mathjax"]:
                self.mathjax_config = mathjax_config(s["mathjax"])
            for table in ("vars", "page-vars"):
                for name in trust.RENDER_KEYS:
                    if name in s["theme"].get(table, {}):
                        raise trust.Refused(f"[theme.{table}] {name}: a render filter's to set, not the configuration's")
            if self.local_code:
                return
            read = s["read"]
            if value := str(read.get("from", "")):
                try:
                    trust.format_name(value)
                except trust.Refused as e:
                    raise trust.Refused(f"[read] from: {e} (a custom reader runs only with [site] local-code = true)") from e
            self._options(read["options"], "[read] options", True)
            for ext, table in read.items():
                if isinstance(table, dict):
                    self._options(table.get("options", []), f"[read.{ext}] options", True)
            for name, p in s["profiles"].items():
                key = f"[profiles.{name}]"
                self._options(p["options"], f"{key} options")
                try:
                    if p["to"] == "pdf":
                        trust.engine_name(p.get("engine", "typst"))
                    elif p["to"] != "html":
                        trust.format_name(p["to"], "output")
                except trust.Refused as e:
                    raise trust.Refused(f"{key}: {e} (another runs only with [site] local-code = true)") from e
                if p["template"] and p["template"] not in self.templates:
                    try:
                        trust.readable(p["template"], also=self.roots)
                    except trust.Outside as e:
                        raise trust.Refused(f"{key} template = {p['template']!r}: {e}") from e
            for name in trust.THEME_HOOKS:
                trust.theme_hook(s, name)
        except trust.Refused as e:
            raise SettingsError(str(e)) from e

    def _check_output(self) -> None:
        """The output folder is never the site's folder, nor one that holds it or its
        sources; and one outside the site's folder is given on the command line, not by
        the configuration."""
        import os

        out, site = os.path.realpath(self.output_dir), os.path.realpath(".")
        inside = out != site and out.startswith(site.rstrip(os.sep) + os.sep)
        holds = [site, *(os.path.realpath(c["dir"]) for c in self.settings["sources"])]
        if any(folder == out or folder.startswith(out.rstrip(os.sep) + os.sep) for folder in holds):
            raise trust.Refused(f"the output folder {self.output_dir} is the site's folder, or holds it or its sources: a build would write over them")
        if self.output_dir is self.configured_output and not inside and not self._own_link():
            raise trust.Refused(
                f"[site] output = {str(self.output_dir)!r} is outside the site's folder (its links resolved):"
                " an output folder elsewhere is given on the command line (-o), not by the configuration"
            )
        written = os.path.normpath(os.path.join(site, self.output_dir))
        if not inside and written.startswith(site.rstrip(os.sep) + os.sep):
            # (the person building named it: allowed, and told where it leads)
            getLogger(__name__).info("the output folder %s is a symbolic link out of the site's folder: this build writes to %s", self.output_dir, out)

    def _own_link(self) -> bool:
        """Whether the configured output folder is a symbolic link the person building
        made, not the site's: the last part of its path, in a git work tree that does not
        track it (one a repository ships is the site's, and so is any link of a site
        without git). Never under ``--sandbox``."""
        import os
        import subprocess  # nosec

        path = os.path.normpath(self.output_dir)
        site = os.path.realpath(".")
        if self.sandbox or not os.path.islink(path) or os.path.isabs(path) or path.startswith(os.pardir):
            return False
        parent = os.path.realpath(os.path.dirname(path) or ".")
        if parent != site and not parent.startswith(site.rstrip(os.sep) + os.sep):
            return False

        def git(*args: str) -> bool:
            try:
                return subprocess.run(["git", *args], capture_output=True, check=False).returncode == 0  # nosec
            except OSError:
                return False

        return git("rev-parse", "--is-inside-work-tree") and not git("ls-files", "--error-unmatch", "--", path)

    def _named_paths(self) -> dict[str, Any]:
        """The settings, every file and folder they name checked
        (:func:`para.trust.config_path`): inside the site's read roots (or para.site's
        own themes), its symbolic links followed, unless the configuration itself writes
        a path outside them; under ``--sandbox``, inside the site's folder. A file is
        named from here on by the path that was checked, the one to read; a folder keeps
        its name (the output's paths come from it), and each file under it is checked
        when it is read."""
        s, strict = self.settings, self.sandbox
        roots = self.roots[1:]

        def path(value: Any, key: str, *more: Path) -> str:
            if not isinstance(value, (str, Path)):
                raise trust.Refused(f"{key}: {value!r}: a path")
            return trust.config_path(value, key, strict, also=[*roots, *more])

        def template(value: Any, key: str, *more: Path) -> str:
            if not os.path.splitext(str(value))[1]:
                # (pandoc would read another file: this name with the output format's extension)
                raise trust.Refused(f"{key}: {value!r}: a template's file is named with its extension")
            checked = path(value, key, *more)
            if strict and not Path(checked).is_relative_to(os.path.realpath(themes.HERE)):
                raise trust.Refused(f"{key}: {value!r}: {trust.OWN_TEMPLATE}")
            return checked

        def is_file(value: Any) -> bool:
            # (a sidebar is its items, the word "auto", or a YAML file of them)
            return isinstance(value, str) and value.endswith((".yml", ".yaml"))

        theme = dict(s["theme"])
        theme["dir"] = path(theme["dir"], "[site] theme", themes.HERE)
        for folder in theme["files"]:
            path(folder, "[theme.files]", themes.HERE)
        theme["templates"] = {k: template(v, f"[theme.templates] {k}", themes.HERE) for k, v in theme["templates"].items()}
        if "lua-api" in theme:
            theme["lua-api"] = path(theme["lua-api"], "[theme] lua-api", themes.HERE)
        for folder in s["files"]:
            path(folder, "[files]")
        for folder in s["media"].get("folders", {}):
            path(folder, "[media.folders]")
        for collection in s["sources"]:
            path(collection["dir"], "[[sources]] dir")
        # a style sheet or script to bundle: the site's own file, else the theme's
        bundles = {
            kind: {
                out: [path(i if kind == "js" or Path(i).exists() else Path(theme["dir"]) / i, f"[bundle.{kind}]", themes.HERE) for i in inputs]
                for out, inputs in s["bundle"].get(kind, {}).items()
            }
            for kind in ("css", "js")
        }
        mathjax = dict(s["mathjax"])
        if "macros-file" in mathjax:
            mathjax["macros-file"] = path(mathjax["macros-file"], "[mathjax] macros-file")
        navigation = dict(s["navigation"])
        if is_file(navigation.get("sidebar")):
            navigation["sidebar"] = path(navigation["sidebar"], "[navigation] sidebar")
        navigation["sidebars"] = [
            {**one, "contents": path(one["contents"], "[navigation] sidebars")} if is_file(one.get("contents")) else one
            for one in navigation.get("sidebars", [])
        ]
        profiles = {}
        for name, p in s["profiles"].items():
            p = profiles[name] = dict(p)
            for key in INCLUDE_FILES:
                if key in p:
                    p[key] = [path(i, f"[profiles.{name}] {key}") for i in p[key]]
            if p["template"] and p["template"] not in theme["templates"]:
                p["template"] = template(p["template"], f"[profiles.{name}] template")
        if strict:
            # (what the theme's variables say citeproc reads: the configuration's own)
            for key in trust.FILE_KEYS:
                value = theme.get("vars", {}).get(key)
                for item in value if isinstance(value, list) else [] if value is None else [value]:
                    path(item, f"[theme.vars] {key}")
        return {**s, "theme": theme, "bundle": {**s["bundle"], **bundles}, "mathjax": mathjax, "navigation": navigation, "profiles": profiles}

    # site ####################################################################

    def _per_lang(self, value: Any) -> Dict[str, str]:
        """A value by language, its keys BCP 47 tags (see :mod:`para.lang`)."""
        return {tag(k): v for k, v in value.items()} if isinstance(value, dict) else {self.default_lang: value}

    @property
    def blog_author(self) -> Dict[str, str]:
        return self._per_lang(self.settings["site"]["author"])

    @property
    def blog_title(self) -> Dict[str, str]:
        return self._per_lang(self.settings["site"]["title"])

    @property
    def blog_description(self) -> Dict[str, str]:
        return self._per_lang(self.settings["site"]["description"])

    @property
    def copyright(self) -> str:
        """The site's copyright line; ``{years}`` becomes its first and last year."""
        return self.settings["site"]["copyright"].replace("{author}", lookup(self.blog_author, self.default_lang) or "")

    @property
    def files_folders(self) -> Dict[str, str]:
        """Folders of site files, copied whole: source → output folder; the theme's
        first."""
        return {**self.settings["theme"]["files"], **self.settings["files"]}

    @property
    def resources(self) -> List[str]:
        """Globs of files copied as they are (``[resources]``)."""
        return list(self.settings["resources"]["globs"])

    @property
    def navigation(self) -> Dict[str, Any]:
        return dict(self.settings["navigation"])

    @property
    def theme_vars(self) -> Dict[str, Any]:
        return dict(self.settings["theme"]["vars"])

    @property
    def media_folders(self) -> Dict[str, str]:
        """Folders of media, copied by reference: source → output folder."""
        return dict(self.settings["media"].get("folders", {}))

    @property
    def bundle_css(self) -> Dict[str, List[str]]:  # output file, input files
        """Style sheets to bundle: a site's own file, else the theme's."""
        return {f"{self.output_dir}/{k}": v for k, v in self.settings["bundle"].get("css", {}).items()}

    @property
    def bundle_js(self) -> Dict[str, List[str]]:  # output file, input files
        return {f"{self.output_dir}/{k}": v for k, v in self.settings["bundle"].get("js", {}).items()}

    @property
    def theme_dir(self) -> Path:
        """The folder of the site's theme (see :mod:`para.themes`)."""
        return Path(self.settings["theme"]["dir"])

    @property
    def templates(self) -> Dict[str, Path]:
        """The theme's templates, by name."""
        return {k: Path(v) for k, v in self.settings["theme"]["templates"].items()}

    @property
    def index_template(self) -> Optional[Path]:
        return self.templates.get("index")

    # sources and profiles ####################################################

    @cached_property
    def collections(self) -> list[Collection]:
        res = []
        for c in self.settings["sources"]:
            for name in c["format"]:
                if name not in self.settings["profiles"]:
                    raise SettingsError(f"[[sources]] {c['dir']}: no profile {name!r} in [profiles]")
            res.append(
                Collection(
                    dir=Path(c["dir"]),
                    out=Path(c.get("out", "")),
                    ext=tuple(c["ext"]),
                    listed=c.get("listed", False),
                    format=tuple(c["format"]),
                    exclude=tuple(c.get("exclude", ())),
                )
            )
        return res

    @cached_property
    def filters(self) -> dict[str, Filter]:
        """The site's filters (``[filters.NAME]``, see :mod:`para.filters`), in order."""
        try:
            res = {name: Filter.from_spec(name, spec, self.local_code) for name, spec in self.settings["filters"].items()}
            for f in res.values():
                f.check()
        except (FilterError, ImportError, AttributeError) as e:
            # (a module in the site's folder is the site's code)
            hint = " (a module of the site's folder is imported only with [site] local-code = true)" if isinstance(e, ImportError) and not self.local_code else ""
            raise SettingsError(f"[filters]: {e}{hint}") from e
        return res

    @cached_property
    def translations(self) -> dict[str, dict[str, str]]:
        """The site's other languages (``[translations]``), by BCP 47 tag: each one's
        ``name`` (its own, see :data:`para.lang.NAMES`), and ``convert``, an OpenCC
        conversion making a page's translation from a page in ``from`` (the site's
        language), when it has none written."""
        res = {}
        for key, value in self.settings.get("translations", {}).items():
            lang = tag(key)
            value = dict(value)
            unknown = set(value) - {"name", "convert", "from"}
            if unknown:
                raise SettingsError(f"[translations.{key}]: unknown keys {sorted(unknown)}")
            res[lang] = {
                "name": value.get("name") or lang_name(lang),
                "convert": value.get("convert", ""),
                "from": tag(value.get("from", self.default_lang)),
            }
        return res

    @cached_property
    def profiles(self) -> dict[str, Profile]:
        res = {}
        for name, p in self.settings["profiles"].items():
            missing = [f for f in p["filters"] if f not in self.filters]
            if missing:
                raise SettingsError(f"[profiles.{name}]: filters {missing} are not in [filters]")
            if read := [f for f in p["filters"] if self.filters[f].at == "read"]:
                raise SettingsError(f"[profiles.{name}]: filters {read} are not at = \"render\" or \"pre-render\"")
            navs = p["nav"] if isinstance(p["nav"], dict) else {self.default_lang: p["nav"]}
            res[name] = Profile(
                name=name,
                to=p["to"],
                label=p.get("label") or name.title(),
                template=self.templates.get(p["template"]) or (Path(p["template"]) if p["template"] else None),
                url=p["url"],
                options=math_method(tuple(self._options(p["options"], f"[profiles.{name}] options")) + writer_options(p)),
                filters=tuple(p["filters"]),
                engine=p.get("engine", "typst") if p["to"] == "pdf" else "",
                show_image=p["show-image"],
                css=tuple(p["css"]),
                js=tuple(p["js"]),
                header_includes=with_files(p["header-includes"], p.get("include-in-header", [])),
                include_before=with_files(p["include-before"], p.get("include-before-body", [])),
                include_after=with_files(p["include-after"], p.get("include-after-body", [])),
                script_include_after=p["script-include-after"],
                nav={
                    lang: nav_html(_nav_data(items), **self.settings["theme"]["nav"]) if items else ""
                    for lang, items in navs.items()
                },
                footer=p["footer"],
                search_form=p["search-form"],
            )
        return res

    @property
    def listing_profile(self) -> Profile:
        """The profile of the derived pages (listings, archive, graph)."""
        return self.profiles[self.settings["listing"]["profile"]]

    def part(self, profile: Profile, name: str, lang: str) -> str:
        """A part of a page (``header_includes``, ``nav``, …) in ``lang``; in the footer,
        ``{email}`` and ``{author}`` are the site's."""
        res = self.localized(getattr(profile, name), lang) or ""
        if name == "footer":
            res = res.replace("{email}", self.blog_email).replace("{author}", self.localized(self.blog_author, lang) or "")
        return res

    def localized(self, value: Any, lang: str) -> Any:
        """A value, or a table of values by language, in ``lang``. A language made by
        conversion (``[translations]``) without its own value has its source's,
        converted."""
        res = by_lang(value, lang, self.default_lang)
        spec = self.translations.get(tag(lang))
        if isinstance(value, dict) and isinstance(res, str) and spec and spec["convert"] and lookup(value, lang) is None:
            res = convert_text(res, spec["convert"])
        return res

    # reading #################################################################

    def pandoc_input_options(self, ext: str) -> List[str]:
        read = self.settings["read"]
        name = ext.lstrip(".")
        return self._options(read["options"], "[read] options", True) + self._options(read.get(name, {}).get("options", []), f"[read.{name}] options", True)

    def media_options(self, page: Page) -> Dict[str, Any]:
        """Options of :func:`para.apps.read_md_to_ast` resolving media for ``page``."""
        return {
            "out_dir": self.output_dir / page.media_dir,
            "output_dir": self.output_dir,
            # a URL into either kind of folder works from the page
            "files_folders": {**self.files_folders, **self.media_folders},
            "convert_pdf_media": self.convert_pdf_media,
        }


INCLUDE_FILES = ("include-in-header", "include-before-body", "include-after-body")


def with_files(value: Any, files: List[str]) -> Any:
    """A part (a string, or a table of them by language) with the files ``files`` (Quarto's
    ``include-in-header``, …) appended, each on its own line."""
    if not files:
        return value
    extra = "\n".join(Path(f).read_text(encoding="utf-8").rstrip("\n") for f in files)

    def add(text: str) -> str:
        return f"{text}\n{extra}" if text else extra

    return {k: add(v) for k, v in value.items()} if isinstance(value, dict) else add(value)


def mathjax_config(table: dict[str, Any]) -> str:
    """The MathJax config <script> from ``[mathjax]``; ``macros-file`` (JSON) is merged
    into ``tex.macros``."""
    if not table:
        return ""
    table = dict(table)
    macros_file = table.pop("macros-file", None)
    if macros_file is not None:
        with open(macros_file, encoding="utf-8") as f:
            table["tex"] = {**table.get("tex", {}), "macros": json.load(f)}
    return f"<script>\nwindow.MathJax = {json.dumps(table, indent=4, ensure_ascii=False)};\n</script>"
