//! The pixel work of responsive images (DESIGN, "Images"): one pure
//! function, a source's bytes, a width and a format to a derivative's
//! bytes. Pure Rust but AVIF: `image` decodes (JPEG, PNG), `qcms` converts
//! an embedded ICC profile to sRGB, `fast_image_resize` shrinks (Lanczos3,
//! no sharpening), `jpeg-encoder` and `image`'s PNG encoder write; AVIF is
//! libavif's (`avif.rs`). One thread: the build's pool runs one task a core.

use std::io::{BufRead, Cursor, Read, Seek};

use fast_image_resize::{FilterType, ResizeAlg, ResizeOptions, Resizer};
use image::codecs::jpeg::JpegDecoder;
use image::codecs::png::{CompressionType, FilterType as PngFilter, PngDecoder, PngEncoder};
use image::metadata::Orientation;
use image::{DynamicImage, ImageDecoder, ImageEncoder, Limits};

/// What a derivative is written as.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub(crate) enum Format {
    Jpeg,
    Png,
    Avif,
}

impl Format {
    pub(crate) fn ext(self) -> &'static str {
        match self {
            Format::Jpeg => "jpg",
            Format::Png => "png",
            Format::Avif => "avif",
        }
    }
}

/// The encoders' settings (`[images]`).
#[derive(Clone, Copy, Debug)]
pub(crate) struct Quality {
    pub(crate) jpeg: u8,
    /// A JPEG's AVIF (4:2:0).
    pub(crate) avif: u8,
    /// A PNG's AVIF (4:4:4, its alpha kept).
    pub(crate) avif_png: u8,
    pub(crate) speed: u8,
}

/// The version of this function: a change to what it makes (a step, a
/// setting, a library's output) is a new one, and every derivative is made
/// again (its cache key holds it).
pub(crate) const ALGORITHM: &str = "1";

/// The most pixels an image may have to be decoded (a decoding bomb, or a
/// panorama no page needs whole). Measured (DESIGN, "Images"): a phone's
/// 200-megapixel photo takes 1 GB and 3 s for its JPEG rungs, 4.1 GB and
/// 90 s with its AVIFs.
pub(crate) const MAX_PIXELS: u64 = 200_000_000;

/// Which of the two formats decoded `bytes` are, by their signature.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Source {
    Jpeg,
    Png,
}

pub(crate) fn sniff(bytes: &[u8]) -> Option<Source> {
    match bytes {
        [0xFF, 0xD8, 0xFF, ..] => Some(Source::Jpeg),
        [0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A, ..] => Some(Source::Png),
        _ => None,
    }
}

/// Which of the two the image `bytes` is, if its header can be read and it
/// is still: a PNG with more frames (an APNG) is not.
pub(crate) fn still(bytes: &[u8]) -> Option<Source> {
    let source = sniff(bytes)?;
    let still = match source {
        Source::Jpeg => JpegDecoder::new(Cursor::new(bytes)).is_ok(),
        Source::Png => !PngDecoder::new(Cursor::new(bytes)).ok()?.is_apng().ok()?,
    };
    still.then_some(source)
}

/// The size of the image `r`, from its start, as shown: EXIF's orientation
/// applied to a JPEG's and a PNG's (5 to 8 swap the sides; one that cannot
/// be read is none). Its header alone is read, and of a JPEG's only its
/// segments' lengths, its frame's size and its EXIF.
pub(crate) fn size(r: &mut (impl BufRead + Seek)) -> Option<(u32, u32)> {
    let mut start = Vec::new();
    r.by_ref().take(8).read_to_end(&mut start).ok()?;
    // (what is buffered, kept)
    r.seek_relative(-(start.len() as i64)).ok()?;
    let read = match sniff(&start) {
        Some(Source::Jpeg) => jpeg_size(r),
        Some(Source::Png) => png_size(r),
        None => None,
    };
    read.or_else(|| {
        r.rewind().ok()?;
        let s = imagesize::reader_size(r).ok()?;
        Some((s.width.try_into().ok()?, s.height.try_into().ok()?))
    })
}

fn png_size(r: &mut (impl BufRead + Seek)) -> Option<(u32, u32)> {
    let mut d = PngDecoder::new(r).ok()?;
    Some(oriented(d.dimensions(), d.orientation().ok()?))
}

/// (By hand, as `JpegDecoder` reads the whole file first. Bytes between
/// segments, and a second EXIF, are taken as it takes them.)
fn jpeg_size(r: &mut (impl BufRead + Seek)) -> Option<(u32, u32)> {
    fn read<const N: usize>(r: &mut impl BufRead) -> Option<[u8; N]> {
        let mut b = [0; N];
        r.read_exact(&mut b).ok()?;
        Some(b)
    }
    let (mut dims, mut orientation) = (None, Orientation::NoTransforms);
    loop {
        // a marker: 0xFF (or several), then its code
        while read(r)? != [0xFF] {}
        let mut code = 0xFF;
        while code == 0xFF {
            [code] = read(r)?;
        }
        // (not a marker, or one of no segment)
        if matches!(code, 0x00 | 0x01 | 0xD0..=0xD8) {
            continue;
        }
        let len = u16::from_be_bytes(read(r)?).checked_sub(2)?;
        let mut skip = i64::from(len);
        match code {
            // the pixels
            0xD9 | 0xDA => return Some(oriented(dims?, orientation)),
            0xC4 | 0xC8 | 0xCC => {}
            // a frame: its precision, height and width
            0xC0..=0xCF => {
                let [_, a, b, c, d] = read(r)?;
                dims = Some((
                    u16::from_be_bytes([c, d]).into(),
                    u16::from_be_bytes([a, b]).into(),
                ));
                skip -= 5;
            }
            0xE1 => {
                let mut segment = vec![0; len.into()];
                r.read_exact(&mut segment).ok()?;
                if let Some(exif) = segment.strip_prefix(b"Exif\0\0") {
                    orientation = Orientation::from_exif_chunk(exif).unwrap_or(Orientation::NoTransforms);
                }
                skip = 0;
            }
            _ => {}
        }
        r.seek_relative(skip).ok()?;
    }
}

/// A size as `orientation` shows it.
fn oriented((w, h): (u32, u32), orientation: Orientation) -> (u32, u32) {
    match orientation {
        Orientation::Rotate90
        | Orientation::Rotate270
        | Orientation::Rotate90FlipH
        | Orientation::Rotate270FlipH => (h, w),
        _ => (w, h),
    }
}

/// The derivative of the image `bytes` (a JPEG or a PNG) `width` pixels
/// wide as shown (its height in proportion), in `format`: EXIF's
/// orientation applied, then dropped; an ICC profile converted to sRGB
/// (none left, as none is needed); no other metadata. `width` at the
/// image's own is the image itself in another format (AVIF). A JPEG's AVIF
/// is 4:2:0 at `quality.avif`; a PNG's 4:4:4 at `quality.avif_png`, its
/// alpha kept where any pixel is not opaque.
pub(crate) fn derive(bytes: &[u8], width: u32, format: Format, quality: Quality) -> Result<Vec<u8>, String> {
    let source = sniff(bytes).ok_or("neither a JPEG nor a PNG")?;
    let mut limits = Limits::default();
    // (8 bytes a pixel: 16-bit RGBA, the most a PNG decodes to)
    limits.max_alloc = Some(MAX_PIXELS * 8);
    let e = |e: image::ImageError| e.to_string();
    let (img, orientation, icc) = match source {
        Source::Jpeg => {
            let mut d = JpegDecoder::new(Cursor::new(bytes)).map_err(e)?;
            check(d.dimensions())?;
            d.set_limits(limits).map_err(e)?;
            let (o, icc) = (d.orientation().map_err(e)?, d.icc_profile().map_err(e)?);
            (DynamicImage::from_decoder(d).map_err(e)?, o, icc)
        }
        Source::Png => {
            let mut d = PngDecoder::new(Cursor::new(bytes)).map_err(e)?;
            check(d.dimensions())?;
            d.set_limits(limits).map_err(e)?;
            let (o, icc) = (d.orientation().map_err(e)?, d.icc_profile().map_err(e)?);
            (DynamicImage::from_decoder(d).map_err(e)?, o, icc)
        }
    };
    // 8 bits a channel; AVIF from RGB, or a PNG's from RGBA
    let img = match (format, img) {
        (Format::Avif, img) if source == Source::Png && img.color().has_alpha() => {
            DynamicImage::ImageRgba8(img.into_rgba8())
        }
        (Format::Avif, img) => DynamicImage::ImageRgb8(img.into_rgb8()),
        (_, img @ (DynamicImage::ImageLuma8(_) | DynamicImage::ImageRgb8(_))) => img,
        (Format::Png, img @ (DynamicImage::ImageLumaA8(_) | DynamicImage::ImageRgba8(_))) => img,
        (_, DynamicImage::ImageLuma16(i)) => {
            DynamicImage::ImageLuma8(DynamicImage::ImageLuma16(i).into_luma8())
        }
        (Format::Png, DynamicImage::ImageLumaA16(i)) => {
            DynamicImage::ImageLumaA8(DynamicImage::ImageLumaA16(i).into_luma_alpha8())
        }
        (Format::Png, img) if img.color().has_alpha() => DynamicImage::ImageRgba8(img.into_rgba8()),
        (_, img) => DynamicImage::ImageRgb8(img.into_rgb8()),
    };
    // the size wanted, as shown, then as stored (rotated back)
    let (w, h) = oriented((img.width(), img.height()), orientation);
    let width = width.clamp(1, w);
    let height = ((u64::from(h) * u64::from(width) + u64::from(w) / 2) / u64::from(w)).max(1) as u32;
    let (sw, sh) = oriented((width, height), orientation);
    let mut img = match (sw, sh) == (img.width(), img.height()) {
        true => img,
        false => {
            let mut small = DynamicImage::new(sw, sh, img.color());
            let options = ResizeOptions::new().resize_alg(ResizeAlg::Convolution(FilterType::Lanczos3));
            Resizer::new()
                .resize(&img, &mut small, &options)
                .map_err(|e| e.to_string())?;
            small
        }
    };
    img.apply_orientation(orientation);
    if let Some(icc) = icc {
        to_srgb(&mut img, &icc);
    }
    let (w, h) = (img.width(), img.height());
    let mut out = Vec::new();
    match format {
        Format::Jpeg => {
            let (data, color) = match &img {
                DynamicImage::ImageLuma8(i) => (i.as_raw(), jpeg_encoder::ColorType::Luma),
                DynamicImage::ImageRgb8(i) => (i.as_raw(), jpeg_encoder::ColorType::Rgb),
                _ => return Err("JPEG: not 8-bit grey or RGB".into()),
            };
            let (w, h) = (u16::try_from(w), u16::try_from(h));
            let (Ok(w), Ok(h)) = (w, h) else {
                return Err("JPEG: more than 65,535 pixels a side".into());
            };
            let mut encoder = jpeg_encoder::Encoder::new(&mut out, quality.jpeg);
            encoder.set_progressive(true);
            encoder.set_optimized_huffman_tables(true);
            encoder.encode(data, w, h, color).map_err(|e| e.to_string())?;
        }
        Format::Png => {
            let encoder =
                PngEncoder::new_with_quality(&mut out, CompressionType::Default, PngFilter::Adaptive);
            encoder
                .write_image(img.as_bytes(), w, h, img.color().into())
                .map_err(e)?;
        }
        Format::Avif => {
            let avif = crate::avif::avif().map_err(|why| why.clone())?;
            // (an alpha channel all opaque is none)
            let img = match img {
                DynamicImage::ImageRgba8(i) if i.pixels().all(|p| p.0[3] == u8::MAX) => {
                    DynamicImage::ImageRgb8(DynamicImage::ImageRgba8(i).into_rgb8())
                }
                img => img,
            };
            let png = source == Source::Png;
            let p = crate::avif::Pixels {
                width: w,
                height: h,
                alpha: img.color().has_alpha(),
                full_chroma: png,
            };
            let q = if png { quality.avif_png } else { quality.avif };
            out = avif.encode(img.as_bytes(), p, q, quality.speed)?;
        }
    }
    Ok(out)
}

/// An image over [`MAX_PIXELS`] is not decoded.
fn check((w, h): (u32, u32)) -> Result<(), String> {
    match u64::from(w) * u64::from(h) > MAX_PIXELS {
        true => Err(too_big(w, h)),
        false => Ok(()),
    }
}

/// What an image over [`MAX_PIXELS`] is told.
pub(crate) fn too_big(w: u32, h: u32) -> String {
    format!(
        "{w} × {h} pixels, more than the {} million para decodes: not resized (make it smaller)",
        MAX_PIXELS / 1_000_000
    )
}

/// `img` (8-bit grey or colour) from its ICC profile's colours to sRGB's,
/// where the profile is an RGB one qcms reads and not sRGB already; else
/// as decoded (a grey or CMYK profile, one qcms refuses).
fn to_srgb(img: &mut DynamicImage, icc: &[u8]) {
    let Some(from) = qcms::Profile::new_from_slice(icc, false) else {
        return;
    };
    if from.is_sRGB() {
        return;
    }
    let mut to = qcms::Profile::new_sRGB();
    to.precache_output_transform();
    let (ty, data) = match img {
        DynamicImage::ImageRgb8(i) => (qcms::DataType::RGB8, &mut **i),
        DynamicImage::ImageRgba8(i) => (qcms::DataType::RGBA8, &mut **i),
        _ => return,
    };
    if let Some(t) = qcms::Transform::new(&from, &to, ty, qcms::Intent::default()) {
        t.apply(data);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use image::{ImageBuffer, Rgb, Rgba};

    fn jpeg(w: u32, h: u32) -> Vec<u8> {
        let img = ImageBuffer::from_fn(w, h, |x, y| Rgb([(x % 256) as u8, (y % 256) as u8, 128]));
        let mut out = Vec::new();
        let e = jpeg_encoder::Encoder::new(&mut out, 90);
        e.encode(img.as_raw(), w as u16, h as u16, jpeg_encoder::ColorType::Rgb)
            .unwrap();
        out
    }

    #[test]
    fn a_jpeg_shrinks_in_proportion() {
        let src = jpeg(1000, 500);
        assert_eq!(still(&src), Some(Source::Jpeg));
        assert_eq!(size(&mut Cursor::new(&src)), Some((1000, 500)));
        let q = Quality {
            jpeg: 80,
            avif: 60,
            avif_png: 80,
            speed: 6,
        };
        let out = derive(&src, 480, Format::Jpeg, q).unwrap();
        assert_eq!(size(&mut Cursor::new(&out)), Some((480, 240)));
        // the same bytes, the same derivative
        assert_eq!(derive(&src, 480, Format::Jpeg, q).unwrap(), out);
    }

    #[test]
    fn a_png_keeps_its_transparency() {
        let img = ImageBuffer::from_fn(900, 300, |x, _| Rgba([0, 0, 0, (x % 256) as u8]));
        let mut src = Vec::new();
        PngEncoder::new(&mut src)
            .write_image(img.as_raw(), 900, 300, image::ExtendedColorType::Rgba8)
            .unwrap();
        let q = Quality {
            jpeg: 80,
            avif: 60,
            avif_png: 80,
            speed: 6,
        };
        let out = derive(&src, 450, Format::Png, q).unwrap();
        let back = image::load_from_memory(&out).unwrap();
        assert_eq!((back.width(), back.height()), (450, 150));
        assert!(back.color().has_alpha());
    }

    #[test]
    fn orientation_swaps_the_sides() {
        assert_eq!(oriented((4, 3), Orientation::Rotate90), (3, 4));
        assert_eq!(oriented((4, 3), Orientation::FlipVertical), (4, 3));
        assert!(sniff(b"GIF89a").is_none());
        assert!(check((20_001, 10_000)).is_err() && check((20_000, 10_000)).is_ok());
    }

    /// An EXIF block of one entry, the orientation, in either byte order.
    fn exif(orientation: u16, big: bool) -> Vec<u8> {
        let two = |n: u16| if big { n.to_be_bytes() } else { n.to_le_bytes() };
        let four = |n: u32| if big { n.to_be_bytes() } else { n.to_le_bytes() };
        let mut out = if big { b"MM".to_vec() } else { b"II".to_vec() };
        out.extend(two(42));
        out.extend(four(8));
        // its one entry: the tag, a SHORT, one of it, its value
        for n in [1, 0x112, 3] {
            out.extend(two(n));
        }
        out.extend(four(1));
        out.extend(two(orientation));
        out.extend([0; 6]);
        out
    }

    fn app1(start: &[u8], rest: &[u8]) -> Vec<u8> {
        let len = (2 + start.len() + rest.len()) as u16;
        [&[0xFF, 0xE1], &len.to_be_bytes()[..], start, rest].concat()
    }

    const EXIF: &[u8] = b"Exif\0\0";

    /// The size read of `jpeg` with `segments` after its first two bytes;
    /// the decoder says the same.
    fn size_with(jpeg: &[u8], segments: &[u8]) -> (u32, u32) {
        let bytes = [&jpeg[..2], segments, &jpeg[2..]].concat();
        let read = size(&mut Cursor::new(&bytes)).unwrap();
        let mut d = JpegDecoder::new(Cursor::new(&bytes)).unwrap();
        let o = d.orientation().unwrap();
        assert_eq!(read, oriented(d.dimensions(), o));
        read
    }

    #[test]
    fn a_size_as_shown() {
        let plain = jpeg(40, 30);
        for o in 1..=8 {
            let shown = if o < 5 { (40, 30) } else { (30, 40) };
            for big in [true, false] {
                assert_eq!(size_with(&plain, &app1(EXIF, &exif(o, big))), shown, "{o}");
            }
        }
        // a PNG's too; another's as `imagesize` reads it
        let mut png = Vec::new();
        let mut e = PngEncoder::new(&mut png);
        e.set_exif_metadata(exif(6, true)).unwrap();
        e.write_image(&[0; 12], 4, 3, image::ExtendedColorType::L8)
            .unwrap();
        assert_eq!(size(&mut Cursor::new(&png)), Some((3, 4)));
        let gif = b"GIF89a\x04\0\x03\0\0\0\0;";
        assert_eq!(size(&mut Cursor::new(gif)), Some((4, 3)));
        assert_eq!(size(&mut Cursor::new(b"not a picture at all")), None);
    }

    #[test]
    fn a_broken_exif_is_none() {
        let plain = jpeg(40, 30);
        let whole = exif(6, true);
        let mut far = whole.clone();
        far[4..8].fill(0xFF);
        let blocks = [
            b"",
            &b"MM"[..],
            b"nonsense",
            &whole[..12],
            &whole[..18],
            &far,
            &exif(9, true),
        ];
        for block in blocks {
            assert_eq!(size_with(&plain, &app1(EXIF, block)), (40, 30), "{block:?}");
        }
        // another APP1, fill bytes and bytes of no segment are passed
        let odd = [
            &app1(b"http://ns.adobe.com/xap/1.0/\0", b"<x/>")[..],
            b"\xFF\xFF",
            &app1(EXIF, &whole),
            b"ab",
        ];
        assert_eq!(size_with(&plain, &odd.concat()), (30, 40));
        // cut short before its frame: none
        assert!((0..20).all(|n| size(&mut Cursor::new(&plain[..n])).is_none()));
    }
}
