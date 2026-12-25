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

/// Whether an AVIF has an alpha item (its auxiliary type's URN).
fn has_alpha(avif: &[u8]) -> bool {
    let urn = b"urn:mpeg:mpegB:cicp:systems:auxiliary:alpha";
    avif.windows(urn.len()).any(|w| w == urn)
}

/// The chroma subsampling (x, y) of each colour item of an AVIF (its
/// `av1C` boxes but monochrome ones: an alpha item's).
fn chroma(avif: &[u8]) -> Vec<(bool, bool)> {
    let at = avif.windows(4).enumerate().filter(|(_, w)| *w == b"av1C");
    let flags = at.map(|(i, _)| avif[i + 6]);
    let colour = flags.filter(|b| b & 0x10 == 0);
    colour.map(|b| (b & 0x08 != 0, b & 0x04 != 0)).collect()
}

#[test]
fn avif_where_libavif_is() {
    let f = Fixture::new("[images]\navif = true\n");
    let flat = image::RgbaImage::from_pixel(1000, 500, image::Rgba([10, 20, 30, 255]));
    let mut png = Vec::new();
    image::codecs::png::PngEncoder::new(&mut png)
        .write_image(flat.as_raw(), 1000, 500, image::ExtendedColorType::Rgba8)
        .unwrap();
    fs::write(f.site().join("media/flat.png"), png).unwrap();
    fs::write(f.site().join("b.md"), "![flat](media/flat.png)\n").unwrap();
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
    // a PNG's: its PNG rungs, and AVIF 4:4:4 with its alpha
    let clear = f.made("clear.").into_iter().filter(|n| n.ends_with(".avif"));
    let clear: Vec<String> = clear.collect();
    assert_eq!(clear.len(), 3, "{clear:?}");
    for name in &clear {
        let bytes = fs::read(f.out(&format!("media/{name}"))).unwrap();
        assert!(has_alpha(&bytes), "{name}");
        assert_eq!(chroma(&bytes), [(false, false)], "{name}");
    }
    assert!(page.contains(r#".avif 1000w" sizes="(max-width: 300px) 100vw, 300px""#));
    // an opaque PNG's AVIF has no alpha; a JPEG's is 4:2:0
    let flat = f
        .made("flat.")
        .into_iter()
        .find(|n| n.ends_with(".avif"))
        .unwrap();
    let flat = fs::read(f.out(&format!("media/{flat}"))).unwrap();
    assert!(!has_alpha(&flat) && chroma(&flat) == [(false, false)]);
    let photo = fs::read(f.out(&format!("media/{}", avif[0]))).unwrap();
    assert!(!has_alpha(&photo) && chroma(&photo) == [(true, true)]);
    // the 1200 px preview is never AVIF
    assert!(
        !page.contains("og:image\" content=\"https://example.org/media/wide.1200w.")
            || !page.contains(".avif\" />")
    );
    assert_eq!(site.build().unwrap(), Stats::default());
}

/// A site's own theme whose front page shows its newest posts as cards,
/// each its preview with the card's `srcset`s, size and `sizes`.
const CARDS: &str = r#"<html><body>
$if(listing)$
$for(grid)$
<div class="card">$if(grid.image-avif)$<picture><source type="image/avif" srcset="$grid.image-avif$" sizes="$grid.image-sizes$" />$endif$<img src="$grid.image$"$if(grid.image-srcset)$ srcset="$grid.image-srcset$" sizes="$grid.image-sizes$"$endif$$if(grid.image-width)$ width="$grid.image-width$" height="$grid.image-height$"$endif$ alt="" loading="lazy" />$if(grid.image-avif)$</picture>$endif$</div>
$endfor$
$endif$
$body$
</body></html>
"#;

/// A listing's card of a post's preview: its rungs up to 1200 px (the
/// preview, its `src`, on top), or the image itself on top when narrower;
/// `sizes` from `[images.sizes] card`; AVIF in a `<picture>` where made.
/// The preview alone is made for a card (no Markdown image shows it).
#[test]
fn a_card_has_a_srcset() {
    for avif in [false, true] {
        let f = Fixture::new("");
        let site = f.site();
        fs::create_dir_all(site.join("posts")).unwrap();
        fs::create_dir_all(site.join("theme")).unwrap();
        fs::write(site.join("theme/page.html"), CARDS).unwrap();
        fs::write(site.join("media/mid.jpg"), jpeg(1000, 500, None)).unwrap();
        let config = format!(
            "[site]\ntheme = \"theme\"\ngrid = 3\n\n[[collections]]\ndir = \"posts\"\nlisted = true\n\n\
             [media]\n\"media\" = \"media\"\n\n[images]\navif = {avif}\n\n[images.sizes]\ncard = \"(max-width: 40rem) 100vw, 20rem\"\n"
        );
        fs::write(site.join("parasite.toml"), config).unwrap();
        for (i, image) in ["wide.jpg", "mid.jpg", "small.jpg"].iter().enumerate() {
            let text = format!(
                "---\ntitle: P{i}\ndate: 2000-01-0{}\nimage: ../media/{image}\n---\n\nText.\n",
                i + 1
            );
            fs::write(site.join(format!("posts/p{i}.md")), text).unwrap();
        }
        let mut s = f.open().unwrap();
        s.build().unwrap();
        let has_avif = avif && !s.warnings().iter().any(|w| w.starts_with("images.avif:"));
        if avif && !has_avif {
            assert!(std::env::var_os("PARA_TEST_AVIF").is_none());
        }
        assert_eq!(s.check().unwrap().faults, vec![]);
        let front = fs::read_to_string(f.out("index.html")).unwrap();
        let cards: Vec<&str> = front.split("<div class=\"card\">").skip(1).collect();
        assert_eq!(cards.len(), 3, "{front}");
        let card = |name: &str| {
            *cards
                .iter()
                .find(|c| c.contains(&format!("media/{name}.")))
                .unwrap()
        };
        // a 2000 px photo: 480, 800 and 1200, the preview its src
        let wide = card("wide");
        let set = srcset(wide, ".jpg").unwrap();
        let rungs: Vec<&str> = set.split(", ").collect();
        assert_eq!(rungs.len(), 3, "{wide}");
        assert!(
            rungs[2].starts_with("media/wide.1200w.") && rungs[2].ends_with(".jpg 1200w"),
            "{wide}"
        );
        assert!(
            wide.contains(&format!("src=\"{}\"", rungs[2].trim_end_matches(" 1200w"))),
            "{wide}"
        );
        for attr in [
            r#"sizes="(max-width: 40rem) 100vw, 20rem""#,
            r#"width="2000" height="1000""#,
        ] {
            assert!(wide.contains(attr), "{wide}");
        }
        // 1000 px: 480, 800, and itself
        let mid = card("mid");
        assert!(
            srcset(mid, "media/mid.jpg")
                .unwrap()
                .ends_with(".jpg 800w, media/mid.jpg 1000w"),
            "{mid}"
        );
        // narrower than the second rung: its size alone
        let small = card("small");
        assert!(
            !small.contains("srcset") && small.contains(r#"width="700" height="400""#),
            "{small}"
        );
        // AVIF: a <picture> over the cards with rungs
        assert_eq!(
            front.matches("<picture><source type=\"image/avif\"").count(),
            if has_avif { 2 } else { 0 }
        );
        if has_avif {
            assert!(
                wide.contains(".avif 1200w\" sizes=\"(max-width: 40rem)"),
                "{wide}"
            );
            assert!(mid.contains(".avif 1000w\""), "{mid}");
            // (the 1000 px AVIF of mid.jpg, made for its card alone)
            assert_eq!(f.made("mid.").iter().filter(|n| n.ends_with(".avif")).count(), 3);
        }
        assert_eq!(f.made("mid.").iter().filter(|n| n.ends_with(".jpg")).count(), 3);
        assert_eq!(s.build().unwrap(), Stats::default());
    }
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

/// A gallery's link says the size its picture is shown at (EXIF's
/// orientation applied), as the picture itself does.
#[test]
fn a_gallery_s_photograph_as_shown() {
    let f = Fixture::new("");
    let photos = f.site().join("media/photos");
    fs::create_dir_all(&photos).unwrap();
    for o in 1..=8 {
        fs::write(photos.join(format!("{o}.jpg")), jpeg(40, 30, Some(o))).unwrap();
    }
    fs::write(f.site().join("a.md"), "::: {gallery=media/photos}\n:::\n").unwrap();
    f.open().unwrap().build().unwrap();
    let page = f.page();
    for o in 1..=8 {
        let (w, h) = if o < 5 { (40, 30) } else { (30, 40) };
        let link = format!(r#"/{o}.jpg" data-pswp-width="{w}" data-pswp-height="{h}">"#);
        assert!(page.contains(&link), "{o}: {page}");
        let size = format!(r#"width="{w}" height="{h}""#);
        let picture = img(&page, &format!("photos/{o}.jpg\" loading=\"lazy"));
        assert!(picture.contains(&size), "{picture}");
    }
}
