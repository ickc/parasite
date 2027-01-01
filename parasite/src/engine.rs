//! The engine: what reads a source into a document and writes a document
//! into an output. A trait, so that the core does not name pandoc's binding;
//! [`Libpandoc`] (pandoc in this process) and, with the `webview` feature,
//! [`crate::webview::WebView`] (pandoc in a page, libpandoc.wasm).

use std::borrow::Cow;
use std::collections::BTreeMap;
#[cfg(feature = "libpandoc")]
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;

#[cfg(feature = "libpandoc")]
use libpandoc::wasm::WasmFilter;
use serde::Deserialize;
use serde_json::{Value, json};

use crate::config::{EmailObfuscation, PdfEngine};
use crate::{Error, Result, paths};

/// A document: pandoc's AST.
pub type Document = panir::Pandoc;

/// Whether the site directory is trusted (DESIGN, "Trust"). Given by the
/// caller: nothing in a site can grant it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Trust {
    Untrusted,
    Trusted,
}

/// A program para.site may start, of one of two classes (DESIGN, "Trust").
/// Both are declared dependencies (`pixi.toml`), trusted as programs; they
/// differ in what the site can make them do.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Program {
    /// A tool para.site itself chooses and feeds one file it has already
    /// confined, by its resolved path, in an empty working directory
    /// (pdf2svg): run for untrusted sites too.
    Tool,
    /// A program the site names (an external filter), or one whose input
    /// can make it read other files or run commands (LaTeX; Typst until
    /// shown otherwise): trusted sites only.
    Steered,
}

/// Where the programs a build starts are found, and what they are given
/// (DESIGN, "Trust": programs): the builder's choice
/// ([`Options::programs`](crate::Options), as `--config` and `-o` are),
/// never read from the site. Used for every program a build starts: the
/// external filters, pdf2svg and the PDF engines. The default is the
/// process's own `PATH` and environment, as `para` runs inside `pixi run`.
/// Per site: two sites opened in one process may each have their own.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Programs {
    /// Directories searched first, in order, for a program named without
    /// a `/` (`pandoc-crossref`, `pdf2svg`), then the process's `PATH`; and
    /// put first on the `PATH` each program is given, so that what it
    /// starts in turn (a script's `#!/usr/bin/env python3`, a filter
    /// running `pandoc`) is found there too.
    pub path: Vec<PathBuf>,
    /// Variables set for every program the build starts (an environment's
    /// `CONDA_PREFIX`), over the process's own.
    pub env: Vec<(std::ffi::OsString, std::ffi::OsString)>,
}

impl Programs {
    /// The command that starts `program` (a name without `/` found in
    /// [`Programs::path`] first, else as given), with this environment.
    pub fn command(&self, program: &Path) -> std::process::Command {
        let bare = program.components().count() == 1;
        let found = bare.then(|| {
            let own = self.path.iter().find_map(|d| executable(&d.join(program)));
            own.or_else(|| self.on_windows_path(program))
        });
        let found = found.flatten();
        let mut c = std::process::Command::new(found.as_deref().unwrap_or(program));
        c.envs(self.env.iter().map(|(k, v)| (k, v)));
        if !self.path.is_empty() {
            let base = self.base_path();
            let dirs = self.path.iter().cloned().chain(std::env::split_paths(&base));
            if let Ok(joined) = std::env::join_paths(dirs) {
                c.env("PATH", joined);
            }
        }
        c
    }

    /// The file of a filter given by its name alone, as pandoc finds one:
    /// in `filters/` of pandoc's data directories (`PANDOC_DATA_DIRS`, and
    /// `share/pandoc` of the environment `CONDA_PREFIX` names, whose
    /// packages put it there), where `NAME` is also `NAME.<extension>`.
    pub(crate) fn installed_filter(&self, name: &Path, extension: &str) -> Option<PathBuf> {
        if name.components().count() != 1 {
            return None;
        }
        let var = |k: &str| {
            let own = self.env.iter().rev().find(|(own, _)| own == k);
            own.map(|(_, v)| v.clone())
                .or_else(|| std::env::var_os(k))
                .unwrap_or_default()
        };
        let prefix = var("CONDA_PREFIX");
        let conda = (!prefix.is_empty()).then(|| Path::new(&prefix).join("share/pandoc"));
        let file = match name.extension() {
            Some(_) => name.to_path_buf(),
            None => name.with_extension(extension),
        };
        std::env::split_paths(&var("PANDOC_DATA_DIRS"))
            .chain(conda)
            // (an empty one would be the working directory)
            .filter(|dir| dir.is_absolute())
            .map(|dir| dir.join("filters").join(&file))
            .find(|f| f.is_file())
    }

    /// The `PATH` a program is given, before [`Programs::path`] is put
    /// first: the environment's here, else the process's.
    fn base_path(&self) -> std::ffi::OsString {
        // (Windows: `Path`, `PATH`, one variable)
        let path = |k: &std::ffi::OsStr| match cfg!(windows) {
            true => k.eq_ignore_ascii_case("PATH"),
            false => k == "PATH",
        };
        (self.env.iter().rev().find(|(k, _)| path(k)))
            .map(|(_, v)| v.clone())
            .or_else(|| std::env::var_os("PATH"))
            .unwrap_or_default()
    }

    /// Windows looks only for `NAME.exe` on the `PATH`; a script of the
    /// kinds it also starts (`.cmd`, as npm installs) is looked for here,
    /// and never in the working directory, which is the site's.
    fn on_windows_path(&self, program: &Path) -> Option<PathBuf> {
        if !cfg!(windows) {
            return None;
        }
        std::env::split_paths(&self.base_path())
            .filter(|d| d.is_absolute())
            .find_map(|d| executable(&d.join(program)))
    }
}

/// What Windows starts as a program, by its extension, in the order it
/// looks for them (`PATHEXT`'s, of those a process is made from).
#[cfg(any(not(unix), all(feature = "subprocess", feature = "libpandoc")))]
const WINDOWS_PROGRAMS: [&str; 4] = ["com", "exe", "bat", "cmd"];

/// `p` if it is a program that can be started: a file, on Unix one with an
/// execute bit; on Windows one of [`WINDOWS_PROGRAMS`], whose extension is
/// added if `p` has none of them. A `.bat` or `.cmd` file is run by
/// `cmd.exe`, for which Rust's `Command` quotes each argument, and fails
/// rather than pass one it cannot quote.
fn executable(p: &Path) -> Option<PathBuf> {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt as _;
        let m = std::fs::metadata(p).ok()?;
        (m.is_file() && m.permissions().mode() & 0o111 != 0).then(|| p.to_path_buf())
    }
    #[cfg(not(unix))]
    {
        let extension = p.extension().and_then(|e| e.to_str());
        if extension.is_some_and(|e| WINDOWS_PROGRAMS.iter().any(|w| e.eq_ignore_ascii_case(w))) {
            return p.is_file().then(|| p.to_path_buf());
        }
        WINDOWS_PROGRAMS.iter().find_map(|w| {
            let mut name = p.as_os_str().to_owned();
            name.push(".");
            name.push(w);
            let q = PathBuf::from(name);
            q.is_file().then_some(q)
        })
    }
}

/// pandoc's rule for a filter that is a script and no program (on Windows
/// no script is one): the file `program` run by the interpreter of its
/// extension.
#[cfg(all(feature = "subprocess", feature = "libpandoc"))]
fn interpreter(program: &Path) -> Option<&'static str> {
    let runs = match cfg!(windows) {
        true => (program.extension().and_then(|e| e.to_str()))
            .is_some_and(|e| WINDOWS_PROGRAMS.iter().any(|w| e.eq_ignore_ascii_case(w))),
        false => executable(program).is_some(),
    };
    // (a name alone is looked for on the `PATH`, as it is)
    if program.components().count() == 1 || runs || !program.is_file() {
        return None;
    }
    let extension = program.extension()?.to_str()?.to_ascii_lowercase();
    Some(match extension.as_str() {
        "py" => "python",
        "hs" => "runhaskell",
        "pl" => "perl",
        "rb" => "ruby",
        "php" => "php",
        "js" => "node",
        "r" => "Rscript",
        _ => return None,
    })
}

/// Whether this build may start a program of the class `p`, and if not,
/// why: the one place that decides, for an untrusted site and for a build
/// without the `subprocess` feature (which runs none).
pub fn programs(p: Program, trust: Trust) -> Result<(), &'static str> {
    match (cfg!(feature = "subprocess"), p, trust) {
        (false, _, _) => Err("this build cannot run programs"),
        (true, Program::Steered, Trust::Untrusted) => Err("an untrusted site cannot run programs"),
        (true, _, _) => Ok(()),
    }
}

/// Whether this build may run the site's filter `f`, and if not, why: the
/// one place that decides which of a site's code runs (DESIGN, "Trust").
pub fn may_run(f: &Filter, trust: Trust) -> Result<(), &'static str> {
    match f {
        Filter::Builtin(_) | Filter::Wasm(_) => Ok(()),
        Filter::Lua(_) if trust == Trust::Trusted => Ok(()),
        Filter::Lua(_) => Err("an untrusted site's Lua filters are not run"),
        Filter::External(..) => programs(Program::Steered, trust),
    }
}

/// A filter of the site's (DESIGN, "Filters"), as the config names it
/// (`{ wasm = "f.wasm" }`): a path from the site's root, or a built-in
/// one's name.
#[derive(Clone, Debug, PartialEq, Eq, Hash, Deserialize)]
#[serde(try_from = "FilterEntry")]
pub enum Filter {
    /// A filter linked into para.site, which changes the document it is
    /// given and reads nothing else: run untrusted too.
    Builtin(Builtin),
    /// A wasm filter (a WASI command), given no directory: run untrusted
    /// too.
    Wasm(PathBuf),
    /// A Lua filter, run by pandoc: trusted sites only.
    Lua(PathBuf),
    /// A program reading and writing pandoc's JSON (a name without `/` is
    /// found on `PATH`), run in the directory its `cwd` says, else in the
    /// site's for the read's and a profile's filters and in the page's for
    /// a filter a page names: trusted sites only, and with the
    /// `subprocess` feature.
    External(PathBuf, Option<Cwd>),
}

impl Filter {
    /// As the config names it.
    pub(crate) fn name(&self) -> String {
        match self {
            Filter::Builtin(b) => b.name().into(),
            Filter::Wasm(p) | Filter::Lua(p) | Filter::External(p, _) => p.display().to_string(),
        }
    }
}

/// The filters linked into para.site.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Deserialize)]
pub enum Builtin {
    /// [pandoc-xref](https://github.com/ickc/pandoc-xref): numbers, and
    /// references to them.
    #[serde(rename = "pandoc-xref")]
    PandocXref,
}

impl Builtin {
    pub fn name(self) -> &'static str {
        match self {
            Builtin::PandocXref => "pandoc-xref",
        }
    }

    /// Which version is linked, for the caches' keys: the release and the
    /// commit, as `Cargo.lock` has them (`the_built_in_versions`).
    pub(crate) fn version(self) -> &'static str {
        match self {
            Builtin::PandocXref => "pandoc-xref 0.3.1 383328dc2e4513262fb464b1f182166f1181f793",
        }
    }

    /// Runs on `doc`, told what every other filter is told: the output
    /// format's name, without its extensions, and pandoc's options for the
    /// call (`number-sections`, `top-level-division`, the variables).
    pub(crate) fn run(self, doc: &mut Document, options: &Value) -> Result<()> {
        let mut conversion = panir::Conversion::default();
        let to = options["to"].as_str().unwrap_or_default();
        conversion.format = to.split(['+', '-']).next().map(String::from);
        conversion.options = Some(options.clone());
        match self {
            Builtin::PandocXref => pandoc_xref::xref(doc, &conversion),
        }
        .map_err(|e| Error(format!("{}: {e}", self.name())))
    }
}

/// Where an external filter runs: the site's directory or the page's
/// source's.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum Cwd {
    Site,
    Page,
}

/// A filter as written in the config: one of its kinds, and for an
/// external one its `cwd`.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct FilterEntry {
    builtin: Option<Builtin>,
    wasm: Option<PathBuf>,
    lua: Option<PathBuf>,
    external: Option<PathBuf>,
    cwd: Option<Cwd>,
}

impl TryFrom<FilterEntry> for Filter {
    type Error = &'static str;
    fn try_from(e: FilterEntry) -> Result<Filter, Self::Error> {
        match (e.builtin, e.wasm, e.lua, e.external, e.cwd) {
            (Some(b), None, None, None, None) => Ok(Filter::Builtin(b)),
            (None, Some(p), None, None, None) => Ok(Filter::Wasm(p)),
            (None, None, Some(p), None, None) => Ok(Filter::Lua(p)),
            (None, None, None, Some(p), cwd) => Ok(Filter::External(p, cwd)),
            _ => Err(
                "a filter is one of `builtin`, `wasm`, `lua` or `external`; `cwd` is an external filter's",
            ),
        }
    }
}

/// How a source is read.
#[derive(Clone, Debug)]
pub struct Reader {
    /// pandoc's input format.
    pub format: String,
    /// Run on the document read, in order.
    pub filters: Vec<Filter>,
    /// pandoc's `--default-image-extension` and `--ipynb-output`.
    pub default_image_extension: Option<String>,
    pub ipynb_output: Option<String>,
    /// The include step (panclude), first, reading inside these roots (the
    /// first the site, from which an `include` starting with `/` is read);
    /// and the source's directory, from which another is read.
    pub include: Option<(Vec<PathBuf>, PathBuf)>,
    /// The source: what a Lua filter finds in `PANDOC_STATE.input_files`;
    /// an external filter with `cwd = "page"` runs in its directory (none:
    /// the site's).
    pub input: Option<PathBuf>,
    /// pandoc's `--metadata-file`: its keys under the document's own.
    pub metadata_file: Option<PathBuf>,
    /// What the page is written with (the [`Writer`]'s), for the filters:
    /// pandoc's readers do not look at them.
    pub number_sections: bool,
    pub top_level_division: Option<String>,
}

impl Reader {
    /// `format`, alone: no filter, no option.
    pub fn plain(format: &str) -> Reader {
        Reader {
            format: format.into(),
            filters: vec![],
            default_image_extension: None,
            ipynb_output: None,
            include: None,
            input: None,
            metadata_file: None,
            number_sections: false,
            top_level_division: None,
        }
    }
}

impl Reader {
    /// The same, its paths as libpandoc.wasm names them ([`paths::guest`]).
    #[cfg(any(feature = "libpandoc", feature = "webview"))]
    pub(crate) fn in_wasm(&self) -> Cow<'_, Reader> {
        if !cfg!(windows) {
            return Cow::Borrowed(self);
        }
        let guest = |p: &PathBuf| paths::guest(p);
        Cow::Owned(Reader {
            include: (self.include.as_ref())
                .map(|(roots, dir)| (roots.iter().map(guest).collect(), guest(dir))),
            input: self.input.as_ref().map(guest),
            metadata_file: self.metadata_file.as_ref().map(guest),
            ..self.clone()
        })
    }
}

/// How a document is written.
#[derive(Clone, Debug)]
pub struct Writer {
    /// pandoc's output format.
    pub format: String,
    /// pandoc's template, a file (none: pandoc's own).
    pub template: Option<PathBuf>,
    /// The template's variables.
    pub variables: BTreeMap<String, String>,
    /// The filters the page names (Quarto's), run first, by default in
    /// `dir`.
    pub page_filters: Vec<Filter>,
    /// Then the profile's, by default in the site's directory (the Python
    /// generator's).
    pub filters: Vec<Filter>,
    /// A table of contents, this deep (pandoc's `--toc-depth`).
    pub toc: Option<u8>,
    /// citeproc runs after the filters, with these bibliographies and
    /// this style.
    pub bibliography: Vec<PathBuf>,
    pub csl: Option<PathBuf>,
    pub email_obfuscation: EmailObfuscation,
    /// pandoc's `--number-sections` and `--top-level-division`.
    pub number_sections: bool,
    pub top_level_division: Option<String>,
    /// pandoc's `--slide-level` (a deck's headings: which make slides).
    pub slide_level: Option<u8>,
    /// The page's source, as the [`Reader`]'s: its own external filters run
    /// in its directory by default (Quarto's), and those with `cwd = "page"`.
    pub input: Option<PathBuf>,
    /// A transform after the filters, before citeproc: the theme's own,
    /// as Quarto's processing follows the user's filters.
    pub post: Option<fn(&mut Document)>,
}

impl Writer {
    /// The same, its paths as libpandoc.wasm names them ([`paths::guest`]).
    #[cfg(any(feature = "libpandoc", feature = "webview"))]
    pub(crate) fn in_wasm(&self) -> Cow<'_, Writer> {
        if !cfg!(windows) {
            return Cow::Borrowed(self);
        }
        let guest = |p: &PathBuf| paths::guest(p);
        Cow::Owned(Writer {
            template: self.template.as_ref().map(guest),
            bibliography: self.bibliography.iter().map(guest).collect(),
            csl: self.csl.as_ref().map(guest),
            input: self.input.as_ref().map(guest),
            ..self.clone()
        })
    }
}

pub trait Engine: Send + Sync {
    fn read(&self, source: &[u8], from: &Reader, trust: Trust) -> Result<Document>;
    fn write(&self, doc: &Document, to: &Writer, trust: Trust) -> Result<Vec<u8>>;
    /// What the outputs depend on besides the inputs (pandoc's version): a
    /// new one rebuilds everything.
    fn version(&self) -> String;
}

/// What makes a site's engine when it is opened (`Options::engine`): given
/// the directories pandoc may read in an untrusted site (the site first,
/// then the theme) and every filter the site names (those that may run).
#[derive(Clone)]
pub struct MakeEngine(pub(crate) Arc<MakeEngineFn>);

/// [`MakeEngine`]'s function.
pub(crate) type MakeEngineFn = dyn Fn(Vec<PathBuf>, &[&Filter]) -> Result<Box<dyn Engine>> + Send + Sync;

impl std::fmt::Debug for MakeEngine {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("MakeEngine")
    }
}

/// pandoc in this process, through libpandoc-rs. Untrusted, every call runs
/// in libpandoc's directory sandbox (pandoc whole in libpandoc.wasm), which
/// sees only `dirs`, read-only: the site and the theme.
#[cfg(feature = "libpandoc")]
pub struct Libpandoc {
    /// The site (where external filters run), then the theme.
    dirs: Vec<PathBuf>,
    /// The wasm filters, compiled once.
    wasm: HashMap<PathBuf, WasmFilter>,
    /// Where the external filters are found, and what they are given.
    programs: Programs,
}

#[cfg(feature = "libpandoc")]
impl Libpandoc {
    /// pandoc seeing `dirs` (the site first) when untrusted, with the wasm
    /// filters among `filters` compiled, and the external ones started as
    /// `programs` says.
    pub fn new<'a>(
        dirs: Vec<PathBuf>,
        filters: impl Iterator<Item = &'a Filter>,
        programs: Programs,
    ) -> Result<Self> {
        let mut wasm = HashMap::new();
        for f in filters {
            if let Filter::Wasm(p) = f
                && !wasm.contains_key(p)
            {
                let w = WasmFilter::from_file(p).map_err(|e| Error(e.to_string()))?;
                wasm.insert(p.clone(), w.no_files().no_env());
            }
        }
        Ok(Libpandoc { dirs, wasm, programs })
    }

    /// Every pandoc call passes here, so the trust mode holds by
    /// construction. `filters` have passed [`may_run`].
    /// Each external filter runs in the site's directory or in `source`'s, as
    /// its `cwd` says, else as given with it; `post` after the filters.
    #[allow(clippy::too_many_arguments)]
    fn pandoc<'a>(
        &self,
        mut options: Value,
        input: &[u8],
        mut run: Vec<libpandoc::Filter<'a>>,
        filters: impl Iterator<Item = (&'a Filter, Cwd)>,
        source: Option<&Path>,
        post: Option<fn(&mut Document)>,
        trust: Trust,
    ) -> Result<Vec<u8>> {
        if trust == Trust::Untrusted {
            options["sandbox"] = json!({ "read": self.dirs });
        }
        let site = self.dirs[0].as_path();
        let told = options.clone();
        for (f, default) in filters {
            run.push(match f {
                Filter::Builtin(b) => {
                    let (b, told) = (*b, told.clone());
                    libpandoc::Filter::func(move |doc, _| Ok(b.run(doc, &told)?))
                }
                Filter::Wasm(p) => libpandoc::Filter::Wasm(self.wasm[p].clone()),
                Filter::Lua(p) => libpandoc::Filter::lua(&p.to_string_lossy()),
                Filter::External(p, cwd) => match cwd.unwrap_or(default) {
                    Cwd::Page => external(p, source.and_then(Path::parent).unwrap_or(site), &self.programs)?,
                    Cwd::Site => external(p, site, &self.programs)?,
                },
            });
        }
        if let Some(f) = post {
            run.push(libpandoc::Filter::func(move |doc, _| {
                f(doc);
                Ok(())
            }));
        }
        if options.get("bibliography").is_some() {
            run.push(libpandoc::Filter::citeproc());
        }
        Ok(libpandoc::convert_with(&options, Some(input), run)?.bytes)
    }
}

/// A JSON filter: the program, run in `dir` (pandoc would run it in the
/// working directory, which a library does not choose), given the
/// document on its standard input, the output format as its argument and the
/// writer's options as libpandoc gives them to the programs it runs
/// (`PANDOC_WRITER_OPTIONS`, which pandoc has for Lua filters only); found and given its environment as `programs` says.
#[cfg(all(feature = "subprocess", feature = "libpandoc"))]
fn external<'a>(program: &Path, dir: &Path, programs: &Programs) -> Result<libpandoc::Filter<'a>> {
    use std::io::Write as _;
    use std::process::Stdio;
    let (program, dir, programs) = (program.to_path_buf(), dir.to_path_buf(), programs.clone());
    Ok(libpandoc::Filter::raw(move |json, conversion| {
        let name = program.display();
        let mut command = match interpreter(&program) {
            Some(with) => {
                let mut c = programs.command(Path::new(with));
                c.arg(&program);
                c
            }
            None => programs.command(&program),
        };
        if let Some(w) = &conversion.writer_options {
            command.env("PANDOC_WRITER_OPTIONS", w.to_string());
        }
        let mut child = command
            .arg(conversion.format.as_deref().unwrap_or_default())
            .current_dir(&dir)
            .env("PANDOC_VERSION", libpandoc::pandoc_version()?)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .map_err(|e| format!("{name}: {e}"))?;
        let mut stdin = child.stdin.take().expect("piped");
        let json = json.to_vec();
        let feed = std::thread::spawn(move || stdin.write_all(&json));
        let out = child.wait_with_output().map_err(|e| format!("{name}: {e}"))?;
        if !out.status.success() {
            return Err(format!("{name}: {}", out.status).into());
        }
        feed.join()
            .expect("no panic")
            .map_err(|e| format!("{name}: {e}"))?;
        Ok(out.stdout)
    }))
}

#[cfg(all(not(feature = "subprocess"), feature = "libpandoc"))]
fn external<'a>(_: &Path, _: &Path, _: &Programs) -> Result<libpandoc::Filter<'a>> {
    Err(Error(
        programs(Program::Steered, Trust::Trusted).unwrap_err().into(),
    ))
}

/// A PDF as SVG, by pdf2svg (a [`Program::Tool`]): what a page shows of a
/// PDF image, as browsers show no PDF in `<img>`. `pdf` is a file para.site
/// wrote (the bytes of a confined file of the site's), given by its
/// resolved path; pdf2svg runs in `empty`, an empty directory, found and
/// given its environment as `programs` says.
#[cfg(feature = "subprocess")]
pub(crate) fn pdf2svg(pdf: &Path, svg: &Path, empty: &Path, programs: &Programs) -> Result<()> {
    let pdf = crate::paths::real(pdf).map_err(crate::files::io(pdf))?;
    let out = programs
        .command(Path::new("pdf2svg"))
        .arg(&pdf)
        .arg(svg)
        .current_dir(empty)
        .output()
        .map_err(|e| Error(format!("pdf2svg: {e}")))?;
    match out.status.success() {
        true => Ok(()),
        false => Err(Error(format!("pdf2svg {}: {}", pdf.display(), out.status))),
    }
}

#[cfg(not(feature = "subprocess"))]
pub(crate) fn pdf2svg(_: &Path, _: &Path, _: &Path, _: &Programs) -> Result<()> {
    Err(Error(programs(Program::Tool, Trust::Trusted).unwrap_err().into()))
}

/// A PDF typeset by `engine` from `source` (pandoc's LaTeX, or its Typst
/// for Typst), in `dir`, a scratch directory holding that file alone
/// (made and removed here): a [`Program::Steered`] (LaTeX's `\input`,
/// `\write18`; Typst's reads). LaTeX runs again while its log asks
/// (cross-references, contents), three times at most, as pandoc does.
#[cfg(feature = "subprocess")]
pub(crate) fn typeset(
    source: &[u8],
    engine: PdfEngine,
    opts: &[String],
    pictures: &[(PathBuf, String)],
    dir: &Path,
    programs: &Programs,
) -> Result<Vec<u8>> {
    let io = crate::files::io;
    let _ = std::fs::remove_dir_all(dir);
    std::fs::create_dir_all(dir).map_err(io(dir))?;
    let (name, input) = match engine {
        PdfEngine::Lualatex => ("lualatex", "doc.tex"),
        PdfEngine::Xelatex => ("xelatex", "doc.tex"),
        PdfEngine::Pdflatex => ("pdflatex", "doc.tex"),
        PdfEngine::Typst => ("typst", "doc.typ"),
    };
    std::fs::write(dir.join(input), source).map_err(io(dir))?;
    // the pictures it names, at their places in the output
    for (from, to) in pictures {
        let to = dir.join(to);
        if let Some(parent) = to.parent() {
            std::fs::create_dir_all(parent).map_err(io(parent))?;
        }
        std::fs::copy(from, &to).map_err(io(from))?;
    }
    for _ in 0..3 {
        let mut c = programs.command(Path::new(name));
        match engine {
            PdfEngine::Typst => c.args(["compile"]).args(opts).args([input, "doc.pdf"]),
            _ => c
                .args(["-interaction=nonstopmode", "-halt-on-error"])
                .args(opts)
                .arg(input),
        };
        let out = c
            .current_dir(dir)
            .output()
            .map_err(|e| Error(format!("{name}: {e}")))?;
        let log = String::from_utf8_lossy(&out.stdout) + String::from_utf8_lossy(&out.stderr);
        if !out.status.success() {
            let tail: Vec<&str> = log.lines().rev().take(15).collect();
            let tail: Vec<&str> = tail.into_iter().rev().collect();
            return Err(Error(format!("{name}: {}\n{}", out.status, tail.join("\n"))));
        }
        if engine == PdfEngine::Typst || !log.contains("Rerun") {
            break;
        }
    }
    let pdf = std::fs::read(dir.join("doc.pdf")).map_err(io(dir));
    let _ = std::fs::remove_dir_all(dir);
    pdf
}

#[cfg(not(feature = "subprocess"))]
pub(crate) fn typeset(
    _: &[u8],
    _: PdfEngine,
    _: &[String],
    _: &[(PathBuf, String)],
    _: &Path,
    _: &Programs,
) -> Result<Vec<u8>> {
    Err(Error(
        programs(Program::Steered, Trust::Trusted).unwrap_err().into(),
    ))
}

/// pandoc's options for reading as `from` says, to pandoc's JSON (the
/// filters apart): the same for every engine.
pub(crate) fn read_options(from: &Reader) -> Value {
    let mut options = json!({"from": from.format, "to": "json"});
    if let Some(e) = &from.default_image_extension {
        options["default-image-extension"] = json!(e);
    }
    if let Some(o) = &from.ipynb_output {
        // (pandoc's options as JSON name it by its constructor)
        let (first, rest) = o.split_at(o.len().min(1));
        options["ipynb-output"] = json!(format!("IpynbOutput{}{rest}", first.to_uppercase()));
    }
    if let Some(f) = &from.metadata_file {
        options["metadata-files"] = json!([f]);
    }
    if let Some(i) = &from.input {
        options["input-name"] = json!(i);
    }
    if from.number_sections {
        options["number-sections"] = json!(true);
    }
    if let Some(d) = &from.top_level_division {
        options["top-level-division"] = json!(d);
    }
    options
}

/// pandoc's options for writing as `to` says (the filters and `post`
/// apart): the same for every engine.
pub(crate) fn write_options(to: &Writer) -> Value {
    let mut options = json!({
        "from": "json",
        "to": to.format,
        "standalone": true,
        "wrap": "none",
        // TeX in the page, typeset by MathJax (DESIGN, "Maths")
        "html-math-method": {"method": "mathjax"},
        "variables": to.variables,
        "number-sections": to.number_sections,
    });
    if let Some(i) = &to.input {
        options["input-name"] = json!(i);
    }
    if let Some(t) = &to.template {
        options["template"] = json!(t);
    }
    if let Some(d) = &to.top_level_division {
        options["top-level-division"] = json!(d);
    }
    if let Some(l) = to.slide_level {
        options["slide-level"] = json!(l);
    }
    if !to.bibliography.is_empty() {
        options["bibliography"] = json!(to.bibliography);
    }
    if let Some(c) = &to.csl {
        options["csl"] = json!(c);
    }
    options["email-obfuscation"] = json!(match to.email_obfuscation {
        EmailObfuscation::None => "none",
        EmailObfuscation::References => "references",
        EmailObfuscation::Javascript => "javascript",
    });
    if let Some(depth) = to.toc {
        options["table-of-contents"] = json!(true);
        options["toc-depth"] = json!(depth);
    }
    options
}

/// A read's filters in two: those of the pandoc call, and the built-in ones
/// after the last other, which [`read_document`] runs on the document the
/// call gave. So they cost no pass through JSON, as they would inside it.
#[cfg(any(feature = "libpandoc", feature = "webview"))]
pub(crate) fn read_filters(from: &Reader) -> (&[Filter], &[Filter]) {
    let other = |f: &Filter| !matches!(f, Filter::Builtin(_));
    let n = from.filters.iter().rposition(other).map_or(0, |i| i + 1);
    from.filters.split_at(n)
}

/// The document a read's pandoc call gave (`json`), after the filters that
/// [`read_filters`] left for here, told the call's `options`.
#[cfg(any(feature = "libpandoc", feature = "webview"))]
pub(crate) fn read_document(json: &[u8], after: &[Filter], options: &Value) -> Result<Document> {
    let mut doc = panir::from_slice(json).map_err(|e| Error(e.to_string()))?;
    for f in after {
        if let Filter::Builtin(b) = f {
            b.run(&mut doc, options)?;
        }
    }
    Ok(doc)
}

/// What of a write is left for its pandoc call.
#[cfg(any(feature = "libpandoc", feature = "webview"))]
pub(crate) struct Call<'a> {
    /// The document, as JSON.
    pub input: String,
    /// The filters, each with where an external one runs by default.
    pub filters: Vec<(&'a Filter, Cwd)>,
    pub post: Option<fn(&mut Document)>,
}

/// The write of `doc` as `to` says, its first steps done: the built-in
/// filters before any other, and `post` if no filter is left, run here, on
/// the document before it goes in, not as filters inside the call: the same
/// document, without pandoc writing it out and reading it back (on 1.4 MB
/// of JSON, 0.16 s of a 0.73 s call in the sandbox, 0.06 s natively).
/// `options` are the call's ([`write_options`]).
#[cfg(any(feature = "libpandoc", feature = "webview"))]
pub(crate) fn write_call<'a>(doc: &Document, to: &'a Writer, options: &Value) -> Result<Call<'a>> {
    let mut filters =
        (to.page_filters.iter().map(|f| (f, Cwd::Page))).chain(to.filters.iter().map(|f| (f, Cwd::Site)));
    let (mut first, mut rest) = (vec![], vec![]);
    for f in filters.by_ref() {
        match f.0 {
            Filter::Builtin(b) => first.push(*b),
            _ => {
                rest.push(f);
                break;
            }
        }
    }
    rest.extend(filters);
    let (now, post) = match rest.is_empty() {
        true => (to.post, None),
        false => (None, to.post),
    };
    let input = if first.is_empty() && now.is_none() {
        panir::to_string(doc)
    } else {
        let mut doc = doc.clone();
        for b in first {
            b.run(&mut doc, options)?;
        }
        if let Some(f) = now {
            f(&mut doc);
        }
        panir::to_string(&doc)
    };
    Ok(Call {
        input,
        filters: rest,
        post,
    })
}

#[cfg(feature = "libpandoc")]
impl Engine for Libpandoc {
    fn read(&self, source: &[u8], from: &Reader, trust: Trust) -> Result<Document> {
        // (untrusted, pandoc is libpandoc.wasm)
        let from = match trust {
            Trust::Untrusted => from.in_wasm(),
            Trust::Trusted => Cow::Borrowed(from),
        };
        let options = read_options(&from);
        let mut first = Vec::new();
        if let Some((roots, dir)) = &from.include {
            first.push(libpandoc::Filter::func(move |doc, _| {
                crate::quarto::includes(doc, dir, &roots[0]);
                Ok(())
            }));
            let names = roots.iter().map(|r| r.to_string_lossy().into_owned());
            first.push(libpandoc::Filter::panclude_roots(names));
            first.push(libpandoc::Filter::func(move |doc, _| {
                crate::quarto::unwrap(doc, dir, &roots[0]);
                Ok(())
            }));
        }
        let (filters, after) = read_filters(&from);
        let filters = filters.iter().map(|f| (f, Cwd::Site));
        let json = self.pandoc(
            options.clone(),
            source,
            first,
            filters,
            from.input.as_deref(),
            None,
            trust,
        )?;
        read_document(&json, after, &options)
    }

    fn write(&self, doc: &Document, to: &Writer, trust: Trust) -> Result<Vec<u8>> {
        let to = match trust {
            Trust::Untrusted => to.in_wasm(),
            Trust::Trusted => Cow::Borrowed(to),
        };
        let options = write_options(&to);
        let call = write_call(doc, &to, &options)?;
        self.pandoc(
            options,
            call.input.as_bytes(),
            vec![],
            call.filters.into_iter(),
            to.input.as_deref(),
            call.post,
            trust,
        )
    }

    fn version(&self) -> String {
        libpandoc::pandoc_version().unwrap_or_default()
    }
}

#[cfg(all(test, feature = "libpandoc"))]
pub(crate) mod tests {
    use super::*;

    pub(crate) fn writer(filters: Vec<Filter>) -> Writer {
        Writer {
            format: "html5".into(),
            template: None,
            variables: BTreeMap::new(),
            page_filters: vec![],
            filters,
            toc: None,
            bibliography: vec![],
            csl: None,
            email_obfuscation: Default::default(),
            number_sections: false,
            top_level_division: None,
            slide_level: None,
            input: None,
            post: Some(|doc| doc.blocks.push(panir::Block::HorizontalRule)),
        }
    }

    /// `post` run before the call (no filter) or inside it (after a
    /// filter): the same page.
    #[test]
    fn post_before_the_call_is_post_inside_it() {
        let dir = tempfile::tempdir().unwrap();
        let lua = dir.path().join("identity.lua");
        std::fs::write(&lua, "return {}\n").unwrap();
        let engine = Libpandoc::new(
            vec![dir.path().to_path_buf()],
            std::iter::empty(),
            Programs::default(),
        )
        .unwrap();
        let doc = engine
            .read(b"*hello*", &Reader::plain("markdown"), Trust::Trusted)
            .unwrap();
        let inside = engine
            .write(&doc, &writer(vec![Filter::Lua(lua)]), Trust::Trusted)
            .unwrap();
        assert!(String::from_utf8_lossy(&inside).contains("<hr />"));
        for trust in [Trust::Trusted, Trust::Untrusted] {
            assert_eq!(engine.write(&doc, &writer(vec![]), trust).unwrap(), inside);
        }
        assert_eq!(doc.blocks.len(), 1, "the caller's document is left as it was");
    }

    pub(crate) const XREF: Filter = Filter::Builtin(Builtin::PandocXref);

    /// pandoc-xref's own examples, by name.
    pub(crate) fn examples() -> Vec<(String, Vec<u8>)> {
        let dir = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/xref");
        let files = std::fs::read_dir(dir).unwrap().map(|e| e.unwrap().path());
        let pages = files.filter(|p| p.extension().is_some_and(|e| e == "md"));
        let all: Vec<_> = pages
            .map(|p| (p.display().to_string(), std::fs::read(&p).unwrap()))
            .collect();
        assert_eq!(all.len(), 9);
        all
    }

    /// The built-in pandoc-xref makes of its examples what the program
    /// does, in HTML and LaTeX, sections numbered or not: at the write
    /// before the call and inside it (after a Lua filter), and at the read
    /// after the call and inside it; in an untrusted site too.
    #[test]
    fn the_built_in_xref_is_the_program() {
        let dir = tempfile::tempdir().unwrap();
        let lua = dir.path().join("identity.lua");
        std::fs::write(&lua, "return {}\n").unwrap();
        let lua = Filter::Lua(lua);
        // (cargo makes it with the tests, in `examples` of a folder above theirs)
        let program = cfg!(feature = "subprocess").then(|| {
            let name = format!("examples/pandoc-xref{}", std::env::consts::EXE_SUFFIX);
            let tests = std::env::current_exe().unwrap();
            let program = tests.ancestors().map(|d| d.join(&name)).find(|p| p.is_file());
            Filter::External(
                program.expect("cargo build -p parasite --example pandoc-xref"),
                None,
            )
        });
        let dirs = vec![dir.path().to_path_buf()];
        let engine = Libpandoc::new(dirs, std::iter::empty(), Programs::default()).unwrap();
        let (trusted, untrusted) = (Trust::Trusted, Trust::Untrusted);
        for (name, text) in examples() {
            let doc = (engine.read(&text, &Reader::plain("markdown"), trusted)).unwrap();
            for (to, number_sections) in [("html5", false), ("html5", true), ("latex", true)] {
                let write = |filters, trust| {
                    let mut w = writer(filters);
                    (w.format, w.number_sections) = (to.into(), number_sections);
                    String::from_utf8(engine.write(&doc, &w, trust).unwrap()).unwrap()
                };
                let plain = write(vec![], trusted);
                let ours = write(vec![XREF], trusted);
                assert_ne!(ours, plain, "{name}");
                if let Some(p) = &program {
                    assert_eq!(ours, write(vec![p.clone()], trusted), "{name} {to}");
                }
                assert_eq!(ours, write(vec![lua.clone(), XREF], trusted), "{name} {to}");
                assert_eq!(ours, write(vec![XREF, lua.clone()], trusted), "{name} {to}");
                assert_eq!(ours, write(vec![XREF], untrusted), "{name} {to}");
            }
            for number_sections in [false, true] {
                let read = |filters, trust| {
                    let from = Reader {
                        filters,
                        number_sections,
                        ..Reader::plain("markdown")
                    };
                    engine.read(&text, &from, trust).unwrap()
                };
                let ours = read(vec![XREF], trusted);
                assert_ne!(ours, doc, "{name}");
                if let Some(p) = &program {
                    assert_eq!(ours, read(vec![p.clone()], trusted), "{name}");
                }
                assert_eq!(ours, read(vec![XREF, lua.clone()], trusted), "{name}");
                assert_eq!(ours, read(vec![XREF], untrusted), "{name}");
            }
        }
    }

    /// The caches' keys say the version that is linked.
    #[test]
    fn the_built_in_versions() {
        let lock = include_str!("../../Cargo.lock").replace("\r\n", "\n");
        let version = Builtin::PandocXref.version();
        let [name, number, commit] = version.split(' ').collect::<Vec<_>>()[..] else {
            panic!("{version}");
        };
        let package = format!("name = \"{name}\"\nversion = \"{number}\"\n");
        let (_, rest) = lock.split_once(&package).expect(version);
        assert!(
            rest.lines().next().unwrap().ends_with(&format!("#{commit}\"")),
            "{version}"
        );
    }
}
