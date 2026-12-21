//! Responsive images (DESIGN, "Images"): what a page says of its images,
//! planned from their headers (pages never wait on pixels), and the resize
//! stage after the pages, whose derivatives are kept in the cache by the
//! hash of what made them.
//!
//! A Markdown image of a local JPEG or PNG (still, not over
//! [`pixels::MAX_PIXELS`]) at least the ladder's second width wide gets
//! `srcset` (the ladder's widths below its own, never larger, and the
//! image itself last), `sizes` (the theme's, by where it is), and with
//! AVIF a `<picture>` whose AVIF `<source>` is over it; every local raster
//! image `width`, `height` (as shown) and `loading="lazy"`. A derivative
//! is beside the image in the output, `NAME.800w.HASH.jpg`.

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Condvar, Mutex};

use panir::{Block, Inline, VisitMut};
use rayon::prelude::*;
use serde::{Deserialize, Serialize};

use crate::files::{confined, copy_file};
use crate::pixels::{self, Format, Quality};
use crate::record::{page_dir, relative};
use crate::{Document, Record, Site, key, stamp};

/// What a preview (a page's `image`: listings, Open Graph's) is shown at:
/// the rung this wide, as JPEG or PNG (never AVIF), when there is one.
pub(crate) const PREVIEW: u32 = 1200;
/// The attribute a page's image carries its AVIF `srcset` in, from its
/// planning to its `<picture>` (made from the page's HTML).
pub(crate) const AVIF_ATTR: &str = "data-para-avif";

/// What the header of an image a page shows says (the build's cache, by
/// the file's size and time).
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub(crate) struct Facts {
    pub(crate) size: u64,
    pub(crate) mtime: u128,
    pub(crate) kind: Kind,
    /// As shown (EXIF's orientation applied).
    pub(crate) width: u32,
    pub(crate) height: u32,
    /// Its bytes' hash (a JPEG's or a PNG's): its derivatives' names and
    /// keys.
    #[serde(default)]
    pub(crate) hash: String,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub(crate) enum Kind {
    /// Resized as JPEG (and AVIF).
    Jpeg,
    /// Resized as PNG.
    Png,
    /// Shown as it is (a GIF, a WebP, an APNG): its size alone.
    Fixed,
    /// Over [`pixels::MAX_PIXELS`]: shown as it is, an error each build.
    TooBig,
}

/// The facts of the image at `real` (resolved), `size` and `mtime` its
/// stat; none if no header of it is read (an SVG, a broken file).
pub(crate) fn facts(real: &Path, size: u64, mtime: u128) -> Option<Facts> {
    let bytes = std::fs::read(real).ok()?;
    // (a JPEG's or a PNG's size as its header says, before any decoder
    // reads further)
    let said = imagesize::blob_size(&bytes)
        .ok()
        .filter(|_| pixels::sniff(&bytes).is_some());
    let (kind, width, height, hash) = match pixels::header(&bytes) {
        _ if said.is_some_and(|s| (s.width as u64).saturating_mul(s.height as u64) > pixels::MAX_PIXELS) => {
            let s = said.expect("said");
            (Kind::TooBig, s.width as u32, s.height as u32, String::new())
        }
        Some(h) if h.still => {
            let kind = match h.source {
                pixels::Source::Jpeg => Kind::Jpeg,
                pixels::Source::Png => Kind::Png,
            };
            (kind, h.width, h.height, blake3::hash(&bytes).to_hex().to_string())
        }
        Some(h) => (Kind::Fixed, h.width, h.height, String::new()),
        None => {
            let s = imagesize::blob_size(&bytes).ok()?;
            let (w, h) = (u32::try_from(s.width).ok()?, u32::try_from(s.height).ok()?);
            (Kind::Fixed, w, h, String::new())
        }
    };
    Some(Facts {
        size,
        mtime,
        kind,
        width,
        height,
        hash,
    })
}

/// `sizes` by where an image is shown: a theme's (DESIGN, "Images").
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct Sizes {
    /// In the text column.
    pub(crate) body: String,
    /// In a figure.
    pub(crate) figure: String,
    /// A gallery's cell.
    pub(crate) gallery: String,
    /// A listing's card (a page's preview, in a template that shows it).
    pub(crate) card: String,
}

impl Sizes {
    /// The `para` theme's: its column `--measure` (46rem) within 1rem of
    /// padding a side; a gallery's cells about 11rem (`minmax(9rem, 1fr)`),
    /// two a row on a phone.
    pub(crate) fn para() -> Sizes {
        let body = "(max-width: 48rem) calc(100vw - 2rem), 46rem";
        Sizes {
            body: body.into(),
            figure: body.into(),
            gallery: "(max-width: 48rem) 50vw, 12rem".into(),
            // (no card of its own: one in its column is the column's at most)
            card: body.into(),
        }
    }

    /// The `ink` theme's: its column 38rem within 1.25rem a side.
    pub(crate) fn ink() -> Sizes {
        let body = "(max-width: 40.5rem) calc(100vw - 2.5rem), 38rem";
        Sizes {
            body: body.into(),
            figure: body.into(),
            gallery: "(max-width: 40.5rem) 50vw, 10rem".into(),
            card: body.into(),
        }
    }

    /// A site's own theme's, unless its config says (`[images.sizes]`):
    /// the window's width.
    pub(crate) fn window() -> Sizes {
        Sizes {
            body: "100vw".into(),
            figure: "100vw".into(),
            gallery: "100vw".into(),
            card: "100vw".into(),
        }
    }
}

/// How this build makes images: `[images]`, the theme's sizes, and
/// whether AVIF can be made here.
#[derive(Clone, Debug)]
pub(crate) struct Settings {
    pub(crate) resize: bool,
    /// Asked for, and libavif is here.
    pub(crate) avif: bool,
    pub(crate) widths: Vec<u32>,
    pub(crate) quality: Quality,
    pub(crate) sizes: Sizes,
    /// libavif's and libaom's versions (AVIF's cache keys).
    pub(crate) versions: String,
}

impl Settings {
    /// What a page's render depends on of these.
    pub(crate) fn key(&self) -> String {
        format!(
            "{} {} {:?} {:?} {:?} {}",
            self.resize,
            self.avif,
            self.widths,
            self.quality,
            self.sizes,
            pixels::ALGORITHM
        )
    }

    /// The widths below its own an image is made at (its uses asking for
    /// `need` pixels at most: [`need`]), in the format it keeps; none
    /// when it passes through as it is (narrower than the ladder's second
    /// width, not a still JPEG or PNG, resizing off).
    pub(crate) fn rungs(&self, f: &Facts, need: u32) -> Vec<u32> {
        let floor = self
            .widths
            .get(1)
            .or(self.widths.first())
            .copied()
            .unwrap_or(u32::MAX);
        if !self.resize || !matches!(f.kind, Kind::Jpeg | Kind::Png) || f.width < floor {
            return vec![];
        }
        // the ladder up to the first width covering what is asked
        let cap = self
            .widths
            .iter()
            .copied()
            .find(|w| *w >= need)
            .unwrap_or(u32::MAX);
        let below = self.widths.iter().copied().filter(|w| *w < f.width && *w <= cap);
        below.collect()
    }

    /// Whether an image with `rungs` has AVIF too (a JPEG's and a PNG's:
    /// the PNG's rungs stay its fallback, lossless).
    pub(crate) fn avif_of(&self, f: &Facts, rungs: &[u32]) -> bool {
        self.avif && matches!(f.kind, Kind::Jpeg | Kind::Png) && !rungs.is_empty()
    }

    /// Every derivative an image needs, `(width, format)`: its rungs in its
    /// own format, and with AVIF each rung and its own width in AVIF.
    pub(crate) fn derivatives(&self, f: &Facts, need: u32) -> Vec<(u32, Format)> {
        let rungs = self.rungs(f, need);
        let mut all: Vec<(u32, Format)> = rungs.iter().map(|w| (*w, fallback(f))).collect();
        if self.avif_of(f, &rungs) {
            all.extend(rungs.iter().chain([&f.width]).map(|w| (*w, Format::Avif)));
        }
        all
    }

    /// What makes a derivative, but the libraries' versions: in its name.
    fn made_of(&self, f: &Facts, width: u32, format: Format) -> Vec<String> {
        let q = &self.quality;
        let settings = match format {
            Format::Jpeg => format!("q{}", q.jpeg),
            Format::Png => String::new(),
            // (a PNG's: 4:4:4 at its own quality, alpha kept)
            Format::Avif if f.kind == Kind::Png => format!("q{} s{} 444", q.avif_png, q.speed),
            Format::Avif => format!("q{} s{}", q.avif, q.speed),
        };
        let parts = [
            &f.hash,
            &width.to_string(),
            format.ext(),
            &settings,
            pixels::ALGORITHM,
        ];
        parts.map(String::from).into()
    }

    /// A derivative's place in the output, beside the image's (`out`):
    /// `a/b.jpg` → `a/b.800w.HASH.jpg`.
    pub(crate) fn name(&self, out: &str, f: &Facts, width: u32, format: Format) -> String {
        let short = key(&self.made_of(f, width, format));
        let stem = match out.rsplit_once('.') {
            Some((stem, ext)) if !ext.contains('/') => stem,
            _ => out,
        };
        format!("{stem}.{width}w.{}.{}", &short[..10], format.ext())
    }

    /// A derivative's key in the cache: what made it, AVIF's libraries'
    /// versions too.
    pub(crate) fn cache_key(&self, f: &Facts, width: u32, format: Format) -> String {
        let mut parts = self.made_of(f, width, format);
        if format == Format::Avif {
            parts.push(self.versions.clone());
        }
        key(&parts)
    }

    /// Where a preview of the image at `out` is: its [`PREVIEW`] rung, or
    /// the image.
    pub(crate) fn preview(&self, out: &str, f: &Facts) -> String {
        match self.rungs(f, PREVIEW).contains(&PREVIEW) {
            true => self.name(out, f, PREVIEW, fallback(f)),
            false => out.into(),
        }
    }

    /// The widths a listing's card of a preview shows it at: its rungs up
    /// to [`PREVIEW`], and the image itself when narrower than that (the
    /// card's `src` is the preview: the top of the set).
    fn card_widths(&self, f: &Facts) -> (Vec<u32>, bool) {
        let rungs = self.rungs(f, PREVIEW);
        let own = !rungs.is_empty() && !rungs.contains(&PREVIEW);
        (rungs, own)
    }

    /// The derivatives a card of the image needs (all among a page's of
    /// it, whose preview asks for [`PREVIEW`] at least): its rungs, and
    /// with AVIF those and, when it tops the set, itself.
    pub(crate) fn card_derivatives(&self, f: &Facts) -> Vec<(u32, Format)> {
        let (rungs, own) = self.card_widths(f);
        let mut all: Vec<(u32, Format)> = rungs.iter().map(|w| (*w, fallback(f))).collect();
        if self.avif_of(f, &rungs) {
            let avif = rungs.iter().copied().chain(own.then_some(f.width));
            all.extend(avif.map(|w| (w, Format::Avif)));
        }
        all
    }

    /// A card of the image at `out`: its `srcset`s by the derivatives'
    /// places (`there`: whether one is made, all of a set or the set is
    /// left out), its size as shown and the theme's `sizes`.
    pub(crate) fn card(&self, out: &str, f: &Facts, there: impl Fn(&str) -> bool) -> Card {
        let (rungs, own) = self.card_widths(f);
        let set = |format: Format| {
            let mut set: Vec<(String, u32)> = rungs
                .iter()
                .map(|w| (self.name(out, f, *w, format), *w))
                .collect();
            if own {
                let top = match format == fallback(f) {
                    true => out.to_string(),
                    false => self.name(out, f, f.width, format),
                };
                set.push((top, f.width));
            }
            let made = set.iter().all(|(o, _)| o == out || there(o));
            if made { set } else { vec![] }
        };
        let srcset = set(fallback(f));
        let avif = match self.avif_of(f, &rungs) && !srcset.is_empty() {
            true => set(Format::Avif),
            false => vec![],
        };
        Card {
            srcset,
            avif,
            width: f.width,
            height: f.height,
            sizes: self.sizes.card.clone(),
        }
    }
}

/// What a listing's card shows of a page's preview (DESIGN, "Images"):
/// its `srcset` (the fallback's, and AVIF's when made: places in the
/// output, with their widths; empty: the preview alone), its size, and
/// the `sizes` of a card.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub(crate) struct Card {
    pub(crate) srcset: Vec<(String, u32)>,
    pub(crate) avif: Vec<(String, u32)>,
    pub(crate) width: u32,
    pub(crate) height: u32,
    pub(crate) sizes: String,
}

/// The format a resized image keeps: its own.
pub(crate) fn fallback(f: &Facts) -> Format {
    match f.kind {
        Kind::Png => Format::Png,
        _ => Format::Jpeg,
    }
}

/// How wide an image's use asks for, at most: twice an author's width in
/// pixels (`{width=600px}`, `{width=600}`: a screen of two pixels a point),
/// else the whole ladder.
pub(crate) fn need(attr: &panir::Attr) -> u32 {
    author_width(attr).map_or(u32::MAX, |w| w.saturating_mul(2))
}

/// An author's width in pixels.
fn author_width(attr: &panir::Attr) -> Option<u32> {
    let w = attr.get("width")?;
    w.strip_suffix("px")
        .unwrap_or(w)
        .trim()
        .parse()
        .ok()
        .filter(|w| *w > 0)
}

/// An image as a page shows it: where it is in the output, its facts, its
/// rungs, and whether it has AVIF.
pub(crate) struct Shown<'a> {
    pub(crate) out: String,
    pub(crate) facts: &'a Facts,
    pub(crate) rungs: Vec<u32>,
    pub(crate) avif: bool,
}

/// Every image of `doc` that `shown` knows by its URL given its size,
/// `loading="lazy"`, and where it has rungs `srcset` and `sizes` (and its
/// AVIF `srcset` in [`AVIF_ATTR`]), the URLs from the page at `from`. An
/// author's `width` or `height`, `loading` and `srcset` are kept. Whether
/// any has AVIF.
pub(crate) fn rewrite<'a>(
    doc: &mut Document,
    shown: impl Fn(&str) -> Option<Shown<'a>>,
    from: &str,
    s: &Settings,
) -> bool {
    struct R<'s, F> {
        shown: F,
        from: &'s str,
        s: &'s Settings,
        figure: usize,
        gallery: usize,
        avif: bool,
    }
    impl<'a, F: Fn(&str) -> Option<Shown<'a>>> VisitMut for R<'_, F> {
        fn visit_block(&mut self, x: &mut Block) {
            let (figure, gallery) = match x {
                Block::Figure(_) => (1, 0),
                Block::Div(d) if d.attr.classes.iter().any(|c| c.as_str() == "gallery") => (0, 1),
                _ => (0, 0),
            };
            self.figure += figure;
            self.gallery += gallery;
            panir::walk_block(self, x);
            self.figure -= figure;
            self.gallery -= gallery;
        }

        fn visit_inline(&mut self, x: &mut Inline) {
            if let Inline::Image(i) = x
                && let Some(shown) = (self.shown)(i.target.url.as_str())
            {
                let f = shown.facts;
                let attr = &mut i.attr;
                let author = author_width(attr);
                let has = |attr: &panir::Attr, k: &str| attr.get(k).is_some();
                if !has(attr, "width") && !has(attr, "height") {
                    attr.attributes.push(("width".into(), f.width.to_string().into()));
                    attr.attributes
                        .push(("height".into(), f.height.to_string().into()));
                }
                if !has(attr, "loading") {
                    attr.attributes.push(("loading".into(), "lazy".into()));
                }
                if !shown.rungs.is_empty() && !has(attr, "srcset") {
                    let url = |out: &str| relative(self.from, out).replace(',', "%2C");
                    let set = |format: Option<Format>| {
                        let rungs = shown.rungs.iter().map(|w| {
                            let format = format.unwrap_or(fallback(f));
                            format!("{} {w}w", url(&self.s.name(&shown.out, f, *w, format)))
                        });
                        let own = match format {
                            Some(format) => url(&self.s.name(&shown.out, f, f.width, format)),
                            None => url(&shown.out),
                        };
                        let all: Vec<String> = rungs.chain([format!("{own} {}w", f.width)]).collect();
                        all.join(", ")
                    };
                    let sizes = match author {
                        Some(w) => format!("(max-width: {w}px) 100vw, {w}px"),
                        None if self.gallery > 0 => self.s.sizes.gallery.clone(),
                        None if self.figure > 0 => self.s.sizes.figure.clone(),
                        None => self.s.sizes.body.clone(),
                    };
                    attr.attributes.push(("srcset".into(), set(None).into()));
                    attr.attributes.push(("sizes".into(), sizes.into()));
                    if shown.avif {
                        attr.attributes
                            .push((AVIF_ATTR.into(), set(Some(Format::Avif)).into()));
                        self.avif = true;
                    }
                }
            }
            panir::walk_inline(self, x);
        }
    }
    let mut r = R {
        shown,
        from,
        s,
        figure: 0,
        gallery: 0,
        avif: false,
    };
    r.visit_pandoc(doc);
    r.avif
}

/// The page's HTML `html` with each `<img …>` carrying [`AVIF_ATTR`] in a
/// `<picture>`, an AVIF `<source>` (that `srcset`, the image's `sizes`)
/// over it. pandoc writes an attribute's `"`, `<` and `>` as references,
/// so a tag ends at the first `>` and a value at the next `"`.
pub(crate) fn pictures(html: &[u8]) -> Vec<u8> {
    let Ok(text) = std::str::from_utf8(html) else {
        return html.to_vec();
    };
    let marker = format!(" {AVIF_ATTR}=\"");
    let mut out = String::with_capacity(text.len() + 1024);
    let mut rest = text;
    while let Some(at) = rest.find("<img ") {
        let (before, tag_on) = rest.split_at(at);
        out.push_str(before);
        let Some(end) = tag_on.find('>') else {
            rest = tag_on;
            break;
        };
        let (tag, after) = tag_on.split_at(end + 1);
        rest = after;
        let value = |tag: &str, name: &str| {
            let start = tag.find(name)? + name.len();
            let len = tag[start..].find('"')?;
            Some((start, len))
        };
        let Some((start, len)) = value(tag, &marker) else {
            out.push_str(tag);
            continue;
        };
        let avif = &tag[start..start + len];
        let img = format!("{}{}", &tag[..start - marker.len()], &tag[start + len + 1..]);
        let sizes = value(&img, " sizes=\"").map(|(s, l)| &img[s..s + l]);
        out.push_str("<picture><source type=\"image/avif\" srcset=\"");
        out.push_str(avif);
        out.push('"');
        if let Some(sizes) = sizes {
            out.push_str(" sizes=\"");
            out.push_str(sizes);
            out.push('"');
        }
        out.push_str(" />");
        out.push_str(&img);
        out.push_str("</picture>");
    }
    out.push_str(rest);
    out.into_bytes()
}

/// A derivative to make: the image (resolved), its bytes' hash, its
/// pixels, and the width and format wanted, into the cache's `file`.
pub(crate) struct Task {
    pub(crate) src: PathBuf,
    pub(crate) hash: String,
    pub(crate) pixels: u64,
    pub(crate) width: u32,
    pub(crate) format: Format,
    pub(crate) file: PathBuf,
}

/// The decoded pixels in flight at once, at most: a task waits for its
/// image's share, and one image larger than it takes it all, alone.
/// Measured (DESIGN, "Images"): a 12-megapixel camera's photos on 32
/// threads never wait (32 × 12 = 384), and a site of 100-megapixel ones
/// makes four at once, about 7.6 GB at worst (an AVIF of the whole image,
/// some 19 bytes a pixel).
pub(crate) const BUDGET: u64 = 400_000_000;

/// Make `tasks` (largest first, as given) on the pool's threads, one task
/// a thread, no more than [`BUDGET`] pixels decoded at once: each task's
/// result, in their order.
pub(crate) fn stage(tasks: &[Task], quality: Quality) -> Vec<Result<(), String>> {
    let next = AtomicUsize::new(0);
    let results = Mutex::new(Vec::with_capacity(tasks.len()));
    let budget = Budget::new(BUDGET);
    let threads = rayon::current_num_threads().max(1);
    rayon::scope(|s| {
        for _ in 0..threads.min(tasks.len()) {
            s.spawn(|_| {
                loop {
                    let i = next.fetch_add(1, Ordering::Relaxed);
                    let Some(t) = tasks.get(i) else { break };
                    let held = budget.take(t.pixels);
                    let r = make(t, quality);
                    budget.give(held);
                    results.lock().expect("no panic").push((i, r));
                }
            });
        }
    });
    let mut results = results.into_inner().expect("no panic");
    results.sort_by_key(|r| r.0);
    results.into_iter().map(|r| r.1).collect()
}

/// One derivative, written into the cache whole. A JPEG or PNG rung that
/// would weigh more than the image (a flat PNG's: Lanczos's soft edges
/// compress worse than the original's hard ones) is the image's bytes: the
/// browser shows it at the size the page gives.
fn make(t: &Task, quality: Quality) -> Result<(), String> {
    let bytes = std::fs::read(&t.src).map_err(|e| e.to_string())?;
    if blake3::hash(&bytes).to_hex().as_str() != t.hash {
        return Err("changed while the site was built: build again".into());
    }
    let mut out = pixels::derive(&bytes, t.width, t.format, quality)?;
    if t.format != Format::Avif && out.len() >= bytes.len() {
        out = bytes;
    }
    if let Some(dir) = t.file.parent() {
        std::fs::create_dir_all(dir).map_err(|e| format!("{}: {e}", dir.display()))?;
    }
    crate::files::write_once(&t.file, &out).map_err(|e| e.to_string())
}

/// A counting semaphore of pixels.
struct Budget {
    left: Mutex<u64>,
    freed: Condvar,
    whole: u64,
}

impl Budget {
    fn new(whole: u64) -> Budget {
        Budget {
            left: Mutex::new(whole),
            freed: Condvar::new(),
            whole,
        }
    }

    /// Wait for `n` pixels (the whole budget at most): what was taken.
    fn take(&self, n: u64) -> u64 {
        let n = n.min(self.whole);
        let mut left = self.left.lock().expect("no panic");
        while *left < n {
            left = self.freed.wait(left).expect("no panic");
        }
        *left -= n;
        n
    }

    fn give(&self, n: u64) {
        *self.left.lock().expect("no panic") += n;
        self.freed.notify_all();
    }
}

/// How many threads a build runs by default: the processors this process
/// may use, as the standard library finds them (the CPU affinity, and a
/// cgroup's quota on Linux). Logical ones, not cores: measured, AVIF's
/// encoder gains a third from SMT (DESIGN, "Images").
pub fn default_jobs() -> usize {
    std::thread::available_parallelism().map_or(1, |n| n.get())
}

/// The image of a page's URL `url` in the output: a file it names, or one
/// beside it (by its hash).
pub(crate) fn image_out(r: &Record, url: &str) -> Option<String> {
    match r.files.get(url) {
        Some((out, _)) => Some(out.clone()),
        None => r
            .own
            .iter()
            .any(|o| o == url)
            .then(|| format!("{}{url}", page_dir(&r.url))),
    }
}

/// A derivative the pages need.
struct Wanted<'a> {
    key: String,
    file: PathBuf,
    path: &'a str,
    facts: &'a Facts,
    width: u32,
    format: Format,
}

impl Site {
    /// The facts of every image a page shows, read where its file changed
    /// (headers and a hash, no pixels), and where each preview is. The
    /// errors: images over [`pixels::MAX_PIXELS`], named. An editor's
    /// update reads nothing: the last build's facts, and the previews it
    /// made.
    pub(crate) fn image_facts(&mut self) -> Vec<String> {
        let sources = &self.index.sources;
        let records = sources.values().map(|s| &s.record).filter(|r| !r.draft);
        if !self.resizing {
            let previews = records.clone().filter_map(|r| {
                let (path, _) = r.images.get(&r.image)?;
                let (out, f) = (&r.files.get(&r.image)?.0, self.index.images.get(path)?);
                let p = self.images.preview(out, f);
                (p != *out && self.index.derivatives.contains_key(&p)).then(|| (out.clone(), p))
            });
            self.previews = previews.collect();
            let there = |o: &str| self.index.derivatives.contains_key(o);
            let cards = records.filter_map(|r| {
                let (path, _) = r.images.get(&r.image)?;
                let (out, f) = (&r.files.get(&r.image)?.0, self.index.images.get(path)?);
                Some((out.clone(), self.images.card(out, f, there)))
            });
            self.cards = cards.collect();
            return vec![];
        }
        let wanted: BTreeSet<&String> = records
            .clone()
            .flat_map(|r| r.images.values().map(|i| &i.0))
            .collect();
        let old = &self.index.images;
        let (root, trust) = (&self.root, self.trust);
        let found: Vec<(String, Option<Facts>)> = wanted
            .into_par_iter()
            .map(|p| {
                let f = confined(root, &root.join(p), trust).ok().and_then(|real| {
                    let m = std::fs::metadata(&real).ok()?;
                    let (size, time) = (m.len(), crate::mtime(&m));
                    match old.get(p) {
                        Some(f) if (f.size, f.mtime) == (size, time) => Some(f.clone()),
                        _ => facts(&real, size, time),
                    }
                });
                (p.clone(), f)
            })
            .collect();
        let mut errors = Vec::new();
        let mut all = BTreeMap::new();
        for (p, f) in found {
            if let Some(f) = f {
                if f.kind == Kind::TooBig {
                    errors.push(format!("{p}: {}", pixels::too_big(f.width, f.height)));
                }
                all.insert(p, f);
            }
        }
        let previews = records.clone().filter_map(|r| {
            let (path, _) = r.images.get(&r.image)?;
            let (out, f) = (&r.files.get(&r.image)?.0, all.get(path)?);
            let p = self.images.preview(out, f);
            (p != *out).then(|| (out.clone(), p))
        });
        self.previews = previews.collect();
        let cards = records.filter_map(|r| {
            let (path, _) = r.images.get(&r.image)?;
            let (out, f) = (&r.files.get(&r.image)?.0, all.get(path)?);
            Some((out.clone(), self.images.card(out, f, |_| true)))
        });
        self.cards = cards.collect();
        self.index.images = all;
        errors
    }

    /// What a page's render depends on of its images: how each is shown
    /// (the same in a build and an update, where the derivatives are
    /// there, so an update renders no page a build did not).
    pub(crate) fn image_key(&self, r: &Record) -> String {
        let mut k = vec![self.images.key()];
        for url in r.images.keys() {
            let s = self.shown(r, url);
            let s = s.map(|s| {
                (
                    s.out,
                    s.facts.kind,
                    s.facts.width,
                    s.facts.height,
                    &s.facts.hash,
                    s.rungs,
                    s.avif,
                )
            });
            k.push(format!("{url}\n{s:?}"));
        }
        key(&k)
    }

    /// An image of the page `r` as shown: its place, facts and rungs. In
    /// an editor's update, rungs only where each derivative is there.
    pub(crate) fn shown<'a>(&'a self, r: &Record, url: &str) -> Option<Shown<'a>> {
        let (path, need) = r.images.get(url)?;
        let facts = self.index.images.get(path)?;
        let out = image_out(r, url)?;
        let mut rungs = self.images.rungs(facts, *need);
        let mut avif = self.images.avif_of(facts, &rungs);
        if !self.resizing {
            let there = |w: &u32, format| {
                self.index
                    .derivatives
                    .contains_key(&self.images.name(&out, facts, *w, format))
            };
            let all_there = rungs.iter().all(|w| there(w, fallback(facts)));
            let avif_there = rungs.iter().chain([&facts.width]).all(|w| there(w, Format::Avif));
            if !all_there {
                rungs.clear();
            }
            avif = avif && all_there && avif_there;
        }
        Some(Shown {
            out,
            avif,
            facts,
            rungs,
        })
    }

    /// The resize stage, after the pages: every derivative the pages name
    /// (a page's, in an HTML profile; a preview's), made where neither the
    /// output nor the cache has it, largest first, then copied from the
    /// cache into the output; those no longer named removed (if still the
    /// files para.site left), and the cache's that no page names (of the
    /// formats this build makes). The errors.
    pub(crate) fn derivatives(&mut self, stats: &mut crate::Stats) -> Vec<String> {
        let s = &self.images;
        let mut want: BTreeMap<String, Wanted> = BTreeMap::new();
        for src in self.index.sources.values().filter(|s| !s.record.draft) {
            let r = &src.record;
            let html = self.outputs(r).iter().any(|o| crate::writes_html(&o.1.writer));
            for (url, (path, need)) in &r.images {
                let (Some(out), Some(f)) = (image_out(r, url), self.index.images.get(path)) else {
                    continue;
                };
                let made = match (html, *url == r.image) {
                    (true, _) => s.derivatives(f, *need),
                    // (a page in no HTML profile: its preview's card, for
                    // listings; the preview is its top)
                    (false, true) => s.card_derivatives(f),
                    (false, _) => continue,
                };
                for (width, format) in made {
                    let key = s.cache_key(f, width, format);
                    let name = format!("{key}.{}", format.ext());
                    let file = self.cache.join("images").join(&key[..2]).join(name);
                    let w = Wanted {
                        key,
                        file,
                        path,
                        facts: f,
                        width,
                        format,
                    };
                    want.insert(s.name(&out, f, width, format), w);
                }
            }
        }
        let old = std::mem::take(&mut self.index.derivatives);
        let output = &self.output;
        let left = |o: &str, k: &str| {
            let there = || stamp(&output.join(o));
            old.get(o).is_some_and(|(ok, at)| ok == k && there() == Some(*at))
        };
        let mut errors = Vec::new();
        // the pixel work: once a key, for what neither place has
        let mut tasks: BTreeMap<&str, (Task, &str)> = BTreeMap::new();
        for (o, w) in &want {
            if left(o, &w.key) || w.file.is_file() || tasks.contains_key(w.key.as_str()) {
                continue;
            }
            match confined(&self.root, &self.root.join(w.path), self.trust) {
                Ok(src) => {
                    let task = Task {
                        src,
                        hash: w.facts.hash.clone(),
                        pixels: u64::from(w.facts.width) * u64::from(w.facts.height),
                        width: w.width,
                        format: w.format,
                        file: w.file.clone(),
                    };
                    tasks.insert(&w.key, (task, w.path));
                }
                Err(e) => errors.push(format!("{}: {e}", w.path)),
            }
        }
        let mut tasks: Vec<(Task, &str)> = tasks.into_values().collect();
        tasks.sort_by_key(|(t, _)| (std::cmp::Reverse(t.pixels), std::cmp::Reverse(t.width), t.format));
        let (tasks, paths): (Vec<Task>, Vec<&str>) = tasks.into_iter().unzip();
        for ((t, p), r) in tasks.iter().zip(&paths).zip(stage(&tasks, s.quality)) {
            match r {
                Ok(()) => stats.resized += 1,
                Err(e) => errors.push(format!("{p}: {} px {}: {e}", t.width, t.format.ext())),
            }
        }
        // the copies into the output
        let copied: Vec<(&String, Option<crate::Result<crate::Stamp>>)> = want
            .par_iter()
            .map(|(o, w)| {
                if left(o, &w.key) {
                    return (o, None);
                }
                if !w.file.is_file() {
                    // (its task failed, and said so)
                    return (o, Some(Err(crate::Error(String::new()))));
                }
                let copy = (self.below_output(o)).and_then(|()| copy_file(&w.file, &output.join(o)));
                (o, Some(copy.map(|()| self.stamp(o))))
            })
            .collect();
        let mut made = BTreeMap::new();
        for (o, r) in copied {
            let k = want[o].key.clone();
            match r {
                None => drop(made.insert(o.clone(), (k, old[o].1))),
                Some(Ok(at)) => {
                    stats.derivatives += 1;
                    made.insert(o.clone(), (k, at));
                }
                Some(Err(e)) if e.0.is_empty() => {}
                Some(Err(e)) => errors.push(format!("{o}: {e}")),
            }
        }
        for (o, (_, at)) in old.iter().filter(|o| !want.contains_key(o.0)) {
            self.remove_own(o, *at);
        }
        // the cache: what no page names goes, but AVIF while it is off
        if s.resize {
            let keep: BTreeSet<&str> = want.values().map(|w| w.key.as_str()).collect();
            let kept = |name: &str| {
                let (stem, ext) = name.rsplit_once('.').unwrap_or((name, ""));
                keep.contains(stem) || (ext == "avif" && !s.avif)
            };
            let dirs = std::fs::read_dir(self.cache.join("images")).into_iter().flatten();
            for d in dirs.flatten() {
                for f in std::fs::read_dir(d.path()).into_iter().flatten().flatten() {
                    if !f.file_name().to_str().is_some_and(kept) {
                        let _ = std::fs::remove_file(f.path());
                    }
                }
            }
        }
        self.index.derivatives = made;
        errors
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn settings(avif: bool) -> Settings {
        Settings {
            resize: true,
            avif,
            widths: vec![480, 800, 1200, 1600],
            quality: Quality {
                jpeg: 80,
                avif: 60,
                avif_png: 80,
                speed: 6,
            },
            sizes: Sizes::para(),
            versions: "test".into(),
        }
    }

    fn facts(kind: Kind, width: u32) -> Facts {
        Facts {
            size: 1,
            mtime: 1,
            kind,
            width,
            height: width / 2,
            hash: "ab".repeat(32),
        }
    }

    #[test]
    fn the_ladder() {
        let s = settings(true);
        let big = facts(Kind::Jpeg, 4000);
        assert_eq!(s.rungs(&big, u32::MAX), [480, 800, 1200, 1600]);
        // never larger than the image
        assert_eq!(s.rungs(&facts(Kind::Jpeg, 1000), u32::MAX), [480, 800]);
        // under the second rung: as it is
        assert!(s.rungs(&facts(Kind::Jpeg, 799), u32::MAX).is_empty());
        assert_eq!(s.rungs(&facts(Kind::Jpeg, 800), u32::MAX), [480]);
        // an author's 300px: 600 at most, so up to 800
        assert_eq!(s.rungs(&big, 600), [480, 800]);
        assert_eq!(s.rungs(&big, PREVIEW), [480, 800, 1200]);
        assert!(s.rungs(&facts(Kind::Fixed, 4000), u32::MAX).is_empty());
        // AVIF: a JPEG's rungs and itself; a PNG's too, beside its PNG rungs
        let d = s.derivatives(&big, u32::MAX);
        assert_eq!(d.len(), 4 + 5);
        assert!(d.contains(&(4000, Format::Avif)));
        let png = facts(Kind::Png, 2000);
        let d = s.derivatives(&png, u32::MAX);
        assert_eq!(d.iter().filter(|d| d.1 == Format::Png).count(), 4);
        assert_eq!(d.iter().filter(|d| d.1 == Format::Avif).count(), 5);
        assert!(s.derivatives(&png, u32::MAX).contains(&(2000, Format::Avif)));
        assert!(
            settings(false)
                .derivatives(&png, u32::MAX)
                .iter()
                .all(|d| d.1 == Format::Png)
        );
        // a PNG's AVIF is not a JPEG's of the same bytes
        assert_ne!(
            s.cache_key(&png, 800, Format::Avif),
            s.cache_key(&facts(Kind::Jpeg, 2000), 800, Format::Avif)
        );
        assert!(s.preview("a/b.jpg", &big).starts_with("a/b.1200w."));
        assert_eq!(s.preview("a/b.jpg", &facts(Kind::Jpeg, 1000)), "a/b.jpg");
        let name = s.name("a.b/c.JPG", &big, 800, Format::Jpeg);
        assert!(
            name.starts_with("a.b/c.800w.") && name.ends_with(".jpg"),
            "{name}"
        );
        assert_eq!(s.name("a.b/c", &big, 800, Format::Avif).matches('.').count(), 4);
        assert_ne!(s.cache_key(&big, 800, Format::Avif), {
            let mut t = settings(true);
            t.versions = "other".into();
            t.cache_key(&big, 800, Format::Avif)
        });
    }

    #[test]
    fn a_picture_for_avif() {
        let html = format!(
            r#"<p><img src="a.jpg" alt="x &gt; y" srcset="a.480w.h.jpg 480w, a.jpg 900w" sizes="100vw" {AVIF_ATTR}="a.480w.h.avif 480w, a.900w.h.avif 900w" /></p><img src="b.png" />"#
        );
        let out = String::from_utf8(pictures(html.as_bytes())).unwrap();
        assert_eq!(
            out,
            r#"<p><picture><source type="image/avif" srcset="a.480w.h.avif 480w, a.900w.h.avif 900w" sizes="100vw" /><img src="a.jpg" alt="x &gt; y" srcset="a.480w.h.jpg 480w, a.jpg 900w" sizes="100vw" /></picture></p><img src="b.png" />"#
        );
    }

    #[test]
    fn a_budget_waits() {
        let b = Budget::new(10);
        assert_eq!(b.take(25), 10);
        b.give(10);
        assert_eq!(b.take(4), 4);
        assert_eq!(b.take(6), 6);
    }
}
