//! Responsive images (DESIGN, "Images"): what a page says of its images,
//! the resize stage and its cache, AVIF where libavif is, and the build's
//! threads.

use std::fs;
use std::io::Cursor;
use std::path::{Path, PathBuf};

use image::ImageEncoder;
use parasite::{Options, Site, Stats, Trust};
use tempfile::TempDir;

/// A JPEG `w` by `h` as stored (a gradient), with an EXIF orientation.
fn jpeg(w: u32, h: u32, orientation: Option<u16>) -> Vec<u8> {
    let mut rgb = Vec::with_capacity((w * h * 3) as usize);
    for y in 0..h {
        for x in 0..w {
            rgb.extend([(x * 255 / w) as u8, (y * 255 / h) as u8, ((x + y) % 256) as u8]);
        }
    }
    let mut out = Vec::new();
    let mut e = jpeg_encoder::Encoder::new(&mut out, 90);
    if let Some(o) = orientation {
        // TIFF, big-endian: its header, then one IFD of one entry, the
        // orientation (0x0112, a SHORT)
        let mut tiff = b"MM\0\x2a\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01".to_vec();
        tiff.extend(o.to_be_bytes());
        tiff.extend([0; 6]);
        e.add_exif_metadata(&tiff).unwrap();
    }
    e.encode(&rgb, w as u16, h as u16, jpeg_encoder::ColorType::Rgb)
        .unwrap();
    out
}

/// A PNG `w` by `h`, half transparent.
fn png(w: u32, h: u32) -> Vec<u8> {
    let rgba: Vec<u8> = (0..w * h)
        .flat_map(|i| [(i % 251) as u8, 90, 200, (i % 2 * 255) as u8])
        .collect();
    let mut out = Vec::new();
    image::codecs::png::PngEncoder::new(&mut out)
        .write_image(&rgba, w, h, image::ExtendedColorType::Rgba8)
        .unwrap();
    out
}

/// A picture's size and whether it has transparency, decoded.
fn decoded(bytes: &[u8]) -> (u32, u32, bool) {
    let img = image::ImageReader::new(Cursor::new(bytes))
        .with_guessed_format()
        .unwrap()
        .decode()
        .unwrap();
    (img.width(), img.height(), img.color().has_alpha())
}

struct Fixture {
    tmp: TempDir,
}

const PAGE: &str = "---
title: A
image: media/wide.jpg
---

![A wide one](media/wide.jpg)

Text ![turned](media/turned.jpg) and ![clear](media/clear.png){width=300px}
and ![small](media/small.jpg) and ![moving](media/moving.gif).

<img src=\"media/wide.jpg\" alt=\"raw\" />
";

impl Fixture {
    fn new(config: &str) -> Fixture {
        let f = Fixture {
            tmp: tempfile::tempdir().unwrap(),
        };
        let site = f.site();
        fs::create_dir_all(site.join("media")).unwrap();
        let toml = format!("[media]\n\"media\" = \"media\"\n\n{config}");
        fs::write(site.join("parasite.toml"), toml).unwrap();
        fs::write(site.join("a.md"), PAGE).unwrap();
        fs::write(site.join("media/wide.jpg"), jpeg(2000, 1000, None)).unwrap();
        // stored on its side, shown 1000 × 600
        fs::write(site.join("media/turned.jpg"), jpeg(600, 1000, Some(6))).unwrap();
        fs::write(site.join("media/clear.png"), png(1000, 500)).unwrap();
        fs::write(site.join("media/small.jpg"), jpeg(700, 400, None)).unwrap();
        // a GIF's header: its size alone is read
        let gif = [&b"GIF89a"[..], &[0x40, 0x01, 0xf0, 0x00, 0, 0, 0], &[0x3b]].concat();
        fs::write(site.join("media/moving.gif"), gif).unwrap();
        f
    }

    fn site(&self) -> PathBuf {
        self.tmp.path().join("site")
    }

    fn open(&self) -> parasite::Result<Site> {
        self.open_jobs(None)
    }

    fn open_jobs(&self, jobs: Option<usize>) -> parasite::Result<Site> {
        let options = Options {
            cache: Some(self.tmp.path().join("cache")),
            jobs,
            ..Options::default()
        };
        Site::open(self.site(), Trust::Untrusted, options)
    }

    fn out(&self, path: &str) -> PathBuf {
        self.site().join("output").join(path)
    }

    fn page(&self) -> String {
        fs::read_to_string(self.out("a/index.html")).unwrap()
    }

    /// The output's files whose names start with `prefix` (in `media/`).
    fn made(&self, prefix: &str) -> Vec<String> {
        let mut names: Vec<String> = fs::read_dir(self.out("media"))
            .unwrap()
            .map(|e| e.unwrap().file_name().into_string().unwrap())
            .filter(|n| n.starts_with(prefix))
            .collect();
        names.sort();
        names
    }
}

/// The `srcset` of the `<img>` whose `src` ends with `src`.
fn srcset<'a>(page: &'a str, src: &str) -> Option<&'a str> {
    let at = page.find(&format!("{src}\""))?;
    let tag = &page[at..at + page[at..].find('>')?];
    let start = tag.find(" srcset=\"")? + 9;
    Some(&tag[start..start + tag[start..].find('"')?])
}

/// The tag of the `<img>` whose `src` ends with `src`.
fn img<'a>(page: &'a str, src: &str) -> &'a str {
    let at = page.find(&format!("{src}\"")).unwrap();
    let start = page[..at].rfind('<').unwrap();
    &page[start..at + page[at..].find('>').unwrap() + 1]
}

#[test]
fn images_have_rungs_made_once() {
    let f = Fixture::new("");
    let mut site = f.open().unwrap();
    let first = site.build().unwrap();
    assert_eq!(site.check().unwrap().faults, vec![]);
    let page = f.page();
    // the ladder below each image's width, never larger, the image last
    let wide = srcset(&page, "media/wide.jpg").unwrap();
    let rungs: Vec<&str> = wide.split(", ").collect();
    assert_eq!(rungs.len(), 5, "{wide}");
    for (r, w) in rungs.iter().zip(["480w", "800w", "1200w", "1600w"]) {
        assert!(
            r.starts_with("../media/wide.") && r.ends_with(&format!(".jpg {w}")),
            "{r}"
        );
    }
    assert_eq!(rungs[4], "../media/wide.jpg 2000w");
    let figure = img(&page, "media/wide.jpg");
    for attr in [
        r#"loading="lazy""#,
        r#"width="2000""#,
        r#"height="1000""#,
        r#"sizes="(max-width: 48rem) calc(100vw - 2rem), 46rem""#,
        r#"alt="A wide one""#,
    ] {
        assert!(figure.contains(attr), "{figure}");
    }
    // as shown: EXIF's orientation applied
    let turned = img(&page, "media/turned.jpg");
    assert!(turned.contains(r#"width="1000" height="600""#), "{turned}");
    assert_eq!(f.made("turned.").len(), 3);
    for (name, size) in f.made("turned.").iter().zip([(480, 288), (800, 480)]) {
        let (w, h, _) = decoded(&fs::read(f.out(&format!("media/{name}"))).unwrap());
        assert_eq!((w, h), size, "{name}");
    }
    // an author's 300px: the rungs for twice that, its width kept, and
    // its sizes; a PNG stays a PNG, transparent
    let clear = img(&page, "media/clear.png");
    assert!(
        clear.contains(r#"sizes="(max-width: 300px) 100vw, 300px""#),
        "{clear}"
    );
    assert!(!clear.contains(r#"height="500""#), "{clear}");
    assert_eq!(
        srcset(&page, "media/clear.png").unwrap().matches(".png ").count(),
        3
    );
    let png480 = &f.made("clear.480w.")[0];
    assert!(png480.ends_with(".png"));
    assert_eq!(
        decoded(&fs::read(f.out(&format!("media/{png480}"))).unwrap()),
        (480, 240, true)
    );
    // narrower than 800, a GIF: their size alone
    for (src, size) in [
        ("media/small.jpg", r#"width="700" height="400""#),
        ("media/moving.gif", r#"width="320" height="240""#),
    ] {
        let tag = img(&page, src);
        assert!(
            tag.contains(size) && tag.contains("lazy") && !tag.contains("srcset"),
            "{tag}"
        );
    }
    assert_eq!(f.made("small."), ["small.jpg"]);
    // raw HTML's is left alone
    assert!(
        page.contains(r#"<img src="media/wide.jpg" alt="raw" />"#),
        "{page}"
    );
    assert_eq!((first.resized, first.derivatives), (4 + 2 + 2, 4 + 2 + 2));

    // nothing changed: no pixel work, nothing copied
    assert_eq!(site.build().unwrap(), Stats::default());
    let mut site = f.open().unwrap();
    assert_eq!(site.build().unwrap(), Stats::default());
    // a derivative gone from the output: copied from the cache
    let gone = f.made("wide.480w.")[0].clone();
    fs::remove_file(f.out(&format!("media/{gone}"))).unwrap();
    let again = site.build().unwrap();
    assert_eq!((again.render, again.resized, again.derivatives), (0, 0, 1));
    // an editor's update renders the page alone, naming the rungs there
    fs::write(f.site().join("a.md"), format!("{PAGE}\nMore.\n")).unwrap();
    let updated = site.update(&["a.md".into()]).unwrap();
    assert_eq!((updated.render, updated.resized), (1, 0));
    assert!(srcset(&f.page(), "media/wide.jpg").is_some());
    // a preview keeps the images as written
    let preview = String::from_utf8(site.preview(Path::new("a.md"), PAGE).unwrap()).unwrap();
    assert!(
        !preview.contains("srcset") && preview.contains("media/wide.jpg"),
        "{preview}"
    );
    // an image changed: its derivatives made again, the old ones removed
    fs::write(f.site().join("media/turned.jpg"), jpeg(1000, 600, None)).unwrap();
    let changed = site.build().unwrap();
    assert_eq!((changed.render, changed.resized, changed.derivatives), (1, 2, 2));
    assert_eq!(f.made("turned.").len(), 3);
    // resizing off: the images as they are, their derivatives gone
    let toml = fs::read_to_string(f.site().join("parasite.toml")).unwrap();
    fs::write(
        f.site().join("parasite.toml"),
        format!("{toml}\n[images]\nresize = false\n"),
    )
    .unwrap();
    let mut site = f.open().unwrap();
    site.build().unwrap();
    assert!(!f.page().contains("srcset"));
    assert!(img(&f.page(), "media/wide.jpg").contains(r#"width="2000""#));
    assert_eq!(f.made("wide."), ["wide.jpg"]);
}

#[test]
fn a_preview_is_its_1200_rung() {
    let f = Fixture::new("[site]\nurl = \"https://example.org\"\nopen-graph = true\n");
    f.open().unwrap().build().unwrap();
    let page = f.page();
    let og = page.split("og:image\" content=\"").nth(1).unwrap();
    let og = &og[..og.find('"').unwrap()];
    assert!(
        og.starts_with("https://example.org/media/wide.1200w.") && og.ends_with(".jpg"),
        "{og}"
    );
    assert!(!og.contains("avif"));
}

#[test]
fn a_decoding_bomb_is_refused() {
    let f = Fixture::new("");
    // a PNG's header saying 20,000 × 12,000
    let mut huge = b"\x89PNG\r\n\x1a\n\0\0\0\x0dIHDR".to_vec();
    huge.extend(20_000u32.to_be_bytes());
    huge.extend(12_000u32.to_be_bytes());
    huge.extend([8, 6, 0, 0, 0, 0, 0, 0, 0]);
    fs::write(f.site().join("media/huge.png"), huge).unwrap();
    fs::write(f.site().join("b.md"), "![huge](media/huge.png)\n").unwrap();
    let e = f.open().unwrap().build().unwrap_err().to_string();
    assert!(e.contains("media/huge.png") && e.contains("20000 × 12000"), "{e}");
    // the page is built, its image as it is
    let b = fs::read_to_string(f.out("b/index.html")).unwrap();
    assert!(b.contains(r#"width="20000""#) && !b.contains("srcset"), "{b}");
}

/// The AVIF item's size in an AVIF file (its `ispe` property).
fn ispe(avif: &[u8]) -> (u32, u32) {
    let at = avif.windows(4).position(|w| w == b"ispe").unwrap() + 8;
    let n = |i: usize| u32::from_be_bytes(avif[i..i + 4].try_into().unwrap());
    (n(at), n(at + 4))
}

#[test]
fn avif_where_libavif_is() {
    let f = Fixture::new("[images]\navif = true\n");
    let mut site = f.open().unwrap();
    site.build().unwrap();
    if let Some(w) = site.warnings().iter().find(|w| w.starts_with("images.avif:")) {
        // (scripts/ci-local runs this with pixi's environment, and
        // PARA_TEST_AVIF: a skip there is a failure)
        assert!(std::env::var_os("PARA_TEST_AVIF").is_none(), "{w}");
        eprintln!("skipped: {w}");
        assert!(!f.page().contains("<picture>"));
        return;
    }
    assert_eq!(site.check().unwrap().faults, vec![]);
    let page = f.page();
    // a JPEG's: a <picture>, its AVIF source over the image
    let at = page
        .find("<picture><source type=\"image/avif\" srcset=\"../media/wide.480w.")
        .unwrap();
    let picture = &page[at..at + page[at..].find("</picture>").unwrap()];
    assert!(picture.contains(r#"alt="A wide one""#), "{picture}");
    assert!(
        picture.contains(".avif 2000w\" sizes=\"(max-width: 48rem)"),
        "{picture}"
    );
    let avif = f.made("wide.").into_iter().filter(|n| n.ends_with(".avif"));
    let avif: Vec<String> = avif.collect();
    assert_eq!(avif.len(), 5, "{avif:?}");
    for (name, size) in avif.iter().map(|n| (n, n.split('.').nth(1).unwrap())) {
        let bytes = fs::read(f.out(&format!("media/{name}"))).unwrap();
        assert_eq!(&bytes[4..12], b"ftypavif", "{name}");
        let w: u32 = size.trim_end_matches('w').parse().unwrap();
        assert_eq!(ispe(&bytes), (w, w / 2), "{name}");
    }
    // a PNG keeps to PNG; the 1200 px preview is never AVIF
    assert!(f.made("clear.").iter().all(|n| !n.ends_with(".avif")));
    assert!(
        !page.contains("og:image\" content=\"https://example.org/media/wide.1200w.")
            || !page.contains(".avif\" />")
    );
    assert_eq!(site.build().unwrap(), Stats::default());
}

#[test]
fn the_build_threads() {
    let f = Fixture::new("[build]\njobs = 3\n");
    assert_eq!(f.open().unwrap().jobs(), 3);
    assert_eq!(f.open_jobs(Some(2)).unwrap().jobs(), 2);
    assert!(f.open_jobs(Some(0)).is_err());
    assert!(parasite::default_jobs() >= 1);
    let g = Fixture::new("[images]\nwidths = [800, 480]\n");
    assert!(g.open().err().unwrap().to_string().contains("ascending"));
}
