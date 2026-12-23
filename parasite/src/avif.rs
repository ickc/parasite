//! AVIF by libavif's C API (DESIGN, "Images"): the shared library opened at
//! run time (`dlopen`, the `avif` feature), our own thin binding of the few
//! functions and the leading fields of the structs used, as libavif 1.x
//! (`libavif.so.16`) lays them out. libavif's structs grow only at their
//! ends within a major version, and every struct but `avifRGBImage` is
//! allocated by the library; that one is given room to spare. Encoding is
//! libaom's, asked for by name, on one thread.

use std::sync::OnceLock;

/// What a missing library, or one that cannot encode, says.
pub(crate) type Why = String;

/// libavif opened, with libaom to encode.
pub(crate) struct Avif {
    #[cfg(feature = "avif")]
    lib: ffi::Lib,
    /// libavif's version and its codecs' (`aom [enc/dec]:3.9.1`), for the
    /// cache's key.
    pub(crate) versions: String,
}

/// libavif, opened once per process (none: why not).
pub(crate) fn avif() -> Result<&'static Avif, &'static Why> {
    static AVIF: OnceLock<Result<Avif, Why>> = OnceLock::new();
    AVIF.get_or_init(open).as_ref()
}

#[cfg(not(feature = "avif"))]
fn open() -> Result<Avif, Why> {
    Err("this build has no AVIF (the `avif` feature)".into())
}

#[cfg(feature = "avif")]
fn open() -> Result<Avif, Why> {
    let lib = ffi::Lib::open()?;
    let versions = lib.versions();
    Ok(Avif { lib, versions })
}

impl Avif {
    /// `pixels` (8-bit RGB, or RGBA not premultiplied: `p.alpha`;
    /// `p.width` × `p.height`) as AVIF: sRGB's CICP (BT.709 primaries,
    /// sRGB transfer, BT.601 matrix, full range, as avifenc writes a JPEG
    /// or a PNG), RGBA's alpha in its own plane at the same quality,
    /// `quality` 0–100 and `speed` 0–10, by libaom on one thread.
    #[cfg(feature = "avif")]
    pub(crate) fn encode(&self, pixels: &[u8], p: Pixels, quality: u8, speed: u8) -> Result<Vec<u8>, String> {
        self.lib.encode(pixels, p, quality, speed)
    }

    #[cfg(not(feature = "avif"))]
    pub(crate) fn encode(&self, _: &[u8], _: Pixels, _: u8, _: u8) -> Result<Vec<u8>, String> {
        Err("this build has no AVIF".into())
    }
}

/// What [`Avif::encode`] is given, and the chroma it keeps.
#[derive(Clone, Copy, Debug)]
#[cfg_attr(not(feature = "avif"), allow(dead_code))]
pub(crate) struct Pixels {
    pub(crate) width: u32,
    pub(crate) height: u32,
    /// RGBA (else RGB).
    pub(crate) alpha: bool,
    /// 4:4:4, full chroma (a plot's thin coloured lines, text); else 4:2:0
    /// (a photo's).
    pub(crate) full_chroma: bool,
}

#[cfg(feature = "avif")]
mod ffi {
    use std::ffi::{CStr, c_char, c_int};
    use std::path::{Path, PathBuf};

    use libloading::Library;

    use super::Pixels;

    #[repr(C)]
    struct RwData {
        data: *mut u8,
        size: usize,
    }

    /// `avifImage`'s leading fields (unchanged since 1.0.0).
    #[repr(C)]
    struct Image {
        width: u32,
        height: u32,
        depth: u32,
        yuv_format: c_int,
        yuv_range: c_int,
        yuv_chroma_sample_position: c_int,
        yuv_planes: [*mut u8; 3],
        yuv_row_bytes: [u32; 3],
        image_owns_yuv_planes: c_int,
        alpha_plane: *mut u8,
        alpha_row_bytes: u32,
        image_owns_alpha_plane: c_int,
        alpha_premultiplied: c_int,
        icc: RwData,
        color_primaries: u16,
        transfer_characteristics: u16,
        matrix_coefficients: u16,
    }

    /// `avifRGBImage` as 1.x lays it out (unchanged since 1.0.0).
    #[repr(C)]
    struct RgbImage {
        width: u32,
        height: u32,
        depth: u32,
        format: c_int,
        chroma_upsampling: c_int,
        chroma_downsampling: c_int,
        avoid_lib_yuv: c_int,
        ignore_alpha: c_int,
        alpha_premultiplied: c_int,
        is_float: c_int,
        max_threads: c_int,
        pixels: *mut u8,
        row_bytes: u32,
    }

    /// Room for an `avifRGBImage` of a later 1.x, which the library's
    /// `avifRGBImageSetDefaults` fills whole.
    #[repr(C)]
    union RgbRoom {
        rgb: std::mem::ManuallyDrop<RgbImage>,
        _room: [u64; 64],
    }

    /// `avifEncoder`'s leading fields (unchanged since 1.0.0).
    #[repr(C)]
    struct Encoder {
        codec_choice: c_int,
        max_threads: c_int,
        speed: c_int,
        keyframe_interval: c_int,
        timescale: u64,
        repetition_count: c_int,
        extra_layer_count: u32,
        quality: c_int,
        quality_alpha: c_int,
    }

    const RESULT_OK: c_int = 0;
    const PIXEL_FORMAT_YUV444: c_int = 1;
    const PIXEL_FORMAT_YUV420: c_int = 3;
    const RANGE_FULL: c_int = 1;
    const RGB_FORMAT_RGB: c_int = 0;
    const RGB_FORMAT_RGBA: c_int = 1;
    const CODEC_CHOICE_AOM: c_int = 1;
    const CODEC_FLAG_CAN_ENCODE: u32 = 1 << 1;
    const COLOR_PRIMARIES_BT709: u16 = 1;
    const TRANSFER_SRGB: u16 = 13;
    const MATRIX_BT601: u16 = 6;

    type Version = unsafe extern "C" fn() -> *const c_char;
    type CodecVersions = unsafe extern "C" fn(*mut c_char);
    type CodecName = unsafe extern "C" fn(c_int, u32) -> *const c_char;
    type ResultToString = unsafe extern "C" fn(c_int) -> *const c_char;
    type ImageCreate = unsafe extern "C" fn(u32, u32, u32, c_int) -> *mut Image;
    type ImageDestroy = unsafe extern "C" fn(*mut Image);
    type RgbDefaults = unsafe extern "C" fn(*mut RgbImage, *const Image);
    type RgbToYuv = unsafe extern "C" fn(*mut Image, *const RgbImage) -> c_int;
    type EncoderCreate = unsafe extern "C" fn() -> *mut Encoder;
    type EncoderDestroy = unsafe extern "C" fn(*mut Encoder);
    type EncoderWrite = unsafe extern "C" fn(*mut Encoder, *const Image, *mut RwData) -> c_int;
    type RwDataFree = unsafe extern "C" fn(*mut RwData);

    pub(super) struct Lib {
        // (the functions below point into it: kept open for the process)
        _lib: Library,
        version: Version,
        codec_versions: CodecVersions,
        result_to_string: ResultToString,
        image_create: ImageCreate,
        image_destroy: ImageDestroy,
        rgb_defaults: RgbDefaults,
        rgb_to_yuv: RgbToYuv,
        encoder_create: EncoderCreate,
        encoder_destroy: EncoderDestroy,
        encoder_write: EncoderWrite,
        rw_data_free: RwDataFree,
    }

    /// libavif's file names, by its major version 1 (SONAME 16; Windows'
    /// builds name none: conda's, vcpkg's, MSYS2's).
    const NAMES: &[&str] = if cfg!(windows) {
        &["avif.dll", "libavif.dll", "libavif-16.dll"]
    } else if cfg!(target_os = "macos") {
        &["libavif.16.dylib"]
    } else {
        &["libavif.so.16"]
    };

    /// Where libavif is looked for. Linux: by its name, as the system's
    /// loader finds it (`LD_LIBRARY_PATH`, the system's directories), then
    /// in the environment the builder runs in (`CONDA_PREFIX/lib`: `pixi
    /// run`, an activated conda environment). macOS and Windows, whose
    /// loaders also look for a name in the working directory, which may be
    /// a site: full paths alone, in `DYLD_LIBRARY_PATH`'s directories,
    /// `CONDA_PREFIX/lib` and Homebrew's; in `CONDA_PREFIX/Library/bin` and
    /// the `PATH`'s directories. Never in the site.
    fn candidates() -> Vec<PathBuf> {
        let listed = |var| std::env::var_os(var).unwrap_or_default();
        let conda = std::env::var_os("CONDA_PREFIX").map(PathBuf::from);
        let mut dirs: Vec<PathBuf> = Vec::new();
        if cfg!(windows) {
            dirs.extend(conda.map(|p| p.join("Library").join("bin")));
            dirs.extend(std::env::split_paths(&listed("PATH")));
        } else if cfg!(target_os = "macos") {
            dirs.extend(std::env::split_paths(&listed("DYLD_LIBRARY_PATH")));
            dirs.extend(conda.map(|p| p.join("lib")));
            dirs.extend(["/opt/homebrew/lib", "/usr/local/lib"].map(PathBuf::from));
        } else {
            dirs.extend(conda.map(|p| p.join("lib")));
        }
        let by_name = !cfg!(any(windows, target_os = "macos"));
        let mut all: Vec<PathBuf> = match by_name {
            true => NAMES.iter().map(PathBuf::from).collect(),
            false => vec![],
        };
        let full =
            (dirs.iter().filter(|d| d.is_absolute())).flat_map(|d| NAMES.iter().map(move |n| d.join(n)));
        // (a full path the system has not is not asked of it)
        all.extend(full.filter(|f| by_name || f.is_file()));
        all
    }

    /// The library at `path`.
    fn load(path: &Path) -> Result<Library, libloading::Error> {
        // SAFETY: libavif's initialisers do nothing but set up its codec
        // table; the library is the builder's (trusted, as a declared
        // dependency is).
        #[cfg(not(windows))]
        unsafe {
            Library::new(path)
        }
        // SAFETY: as above. What it needs (libaom) is looked for beside it
        // and in the system's directories, not in the working directory.
        #[cfg(windows)]
        unsafe {
            use libloading::os::windows as os;
            let flags = os::LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | os::LOAD_LIBRARY_SEARCH_DEFAULT_DIRS;
            os::Library::load_with_flags(path, flags).map(Library::from)
        }
    }

    impl Lib {
        pub(super) fn open() -> Result<Lib, String> {
            let mut tried = Vec::new();
            for c in candidates() {
                match load(&c) {
                    Ok(lib) => return Lib::bind(lib),
                    Err(_) => tried.push(c.display().to_string()),
                }
            }
            Err(match tried.is_empty() {
                true => format!("libavif not found ({})", NAMES.join(", ")),
                false => format!("libavif not found (tried {})", tried.join(", ")),
            })
        }

        fn bind(lib: Library) -> Result<Lib, String> {
            // SAFETY: each symbol's type is libavif 1.x's prototype (avif.h).
            unsafe {
                fn get<T: Copy>(lib: &Library, name: &str) -> Result<T, String> {
                    // SAFETY: as the caller says
                    unsafe { lib.get::<T>(name.as_bytes()) }
                        .map(|s| *s)
                        .map_err(|e| format!("libavif: {name}: {e}"))
                }
                let version: Version = get(&lib, "avifVersion")?;
                let v = CStr::from_ptr(version()).to_string_lossy().into_owned();
                if !v.starts_with("1.") {
                    return Err(format!("libavif {v}: version 1 wanted"));
                }
                let codec_name: CodecName = get(&lib, "avifCodecName")?;
                let aom = codec_name(CODEC_CHOICE_AOM, CODEC_FLAG_CAN_ENCODE);
                if aom.is_null() {
                    return Err(format!("libavif {v} has no libaom to encode with"));
                }
                Ok(Lib {
                    version,
                    codec_versions: get(&lib, "avifCodecVersions")?,
                    result_to_string: get(&lib, "avifResultToString")?,
                    image_create: get(&lib, "avifImageCreate")?,
                    image_destroy: get(&lib, "avifImageDestroy")?,
                    rgb_defaults: get(&lib, "avifRGBImageSetDefaults")?,
                    rgb_to_yuv: get(&lib, "avifImageRGBToYUV")?,
                    encoder_create: get(&lib, "avifEncoderCreate")?,
                    encoder_destroy: get(&lib, "avifEncoderDestroy")?,
                    encoder_write: get(&lib, "avifEncoderWrite")?,
                    rw_data_free: get(&lib, "avifRWDataFree")?,
                    _lib: lib,
                })
            }
        }

        /// `libavif 1.4.2 (aom [enc/dec]:3.15.3 …)`.
        pub(super) fn versions(&self) -> String {
            let mut buf = [0 as c_char; 256];
            // SAFETY: avifCodecVersions writes a NUL-terminated string of
            // at most 256 bytes; avifVersion returns a static string.
            unsafe {
                (self.codec_versions)(buf.as_mut_ptr());
                let v = CStr::from_ptr((self.version)()).to_string_lossy();
                let codecs = CStr::from_ptr(buf.as_ptr()).to_string_lossy();
                format!("libavif {v} ({codecs})")
            }
        }

        fn error(&self, what: &str, r: c_int) -> String {
            // SAFETY: a static string for any value
            let text = unsafe { CStr::from_ptr((self.result_to_string)(r)) };
            format!("libavif: {what}: {}", text.to_string_lossy())
        }

        pub(super) fn encode(
            &self,
            pixels: &[u8],
            p: Pixels,
            quality: u8,
            speed: u8,
        ) -> Result<Vec<u8>, String> {
            let (width, height) = (p.width, p.height);
            let row = width as usize * if p.alpha { 4 } else { 3 };
            if width == 0 || height == 0 || pixels.len() != row * height as usize {
                return Err("AVIF: not an RGB(A) image of its size".into());
            }
            let yuv = match p.full_chroma {
                true => PIXEL_FORMAT_YUV444,
                false => PIXEL_FORMAT_YUV420,
            };
            // Each pointer below is checked, freed on every path, and used
            // only within this call; the fields written are those of the
            // structs' 1.0.0 prefix.
            unsafe {
                let image = (self.image_create)(width, height, 8, yuv);
                if image.is_null() {
                    return Err("libavif: avifImageCreate: out of memory".into());
                }
                let free_image = Guard(move || (self.image_destroy)(image));
                (*image).yuv_range = RANGE_FULL;
                (*image).color_primaries = COLOR_PRIMARIES_BT709;
                (*image).transfer_characteristics = TRANSFER_SRGB;
                (*image).matrix_coefficients = MATRIX_BT601;
                // (straight alpha, as a PNG's is: avifImageCreate's default)
                (*image).alpha_premultiplied = 0;
                let mut room: RgbRoom = std::mem::zeroed();
                let rgb_image = &raw mut room.rgb as *mut RgbImage;
                (self.rgb_defaults)(rgb_image, image);
                // RGBA: avifImageRGBToYUV makes the image's alpha plane
                (*rgb_image).format = if p.alpha { RGB_FORMAT_RGBA } else { RGB_FORMAT_RGB };
                (*rgb_image).depth = 8;
                (*rgb_image).ignore_alpha = 0;
                (*rgb_image).alpha_premultiplied = 0;
                // (read only: avifImageRGBToYUV takes a const avifRGBImage)
                (*rgb_image).pixels = pixels.as_ptr() as *mut u8;
                (*rgb_image).row_bytes = row as u32;
                let r = (self.rgb_to_yuv)(image, rgb_image);
                if r != RESULT_OK {
                    return Err(self.error("avifImageRGBToYUV", r));
                }
                if p.alpha && (*image).alpha_plane.is_null() {
                    return Err("libavif: avifImageRGBToYUV made no alpha plane".into());
                }
                let encoder = (self.encoder_create)();
                if encoder.is_null() {
                    return Err("libavif: avifEncoderCreate: out of memory".into());
                }
                let free_encoder = Guard(move || (self.encoder_destroy)(encoder));
                (*encoder).codec_choice = CODEC_CHOICE_AOM;
                (*encoder).max_threads = 1;
                (*encoder).speed = c_int::from(speed.min(10));
                (*encoder).quality = c_int::from(quality.min(100));
                (*encoder).quality_alpha = c_int::from(quality.min(100));
                let mut out = RwData {
                    data: std::ptr::null_mut(),
                    size: 0,
                };
                let r = (self.encoder_write)(encoder, image, &mut out);
                drop(free_encoder);
                drop(free_image);
                if r != RESULT_OK {
                    (self.rw_data_free)(&mut out);
                    return Err(self.error("avifEncoderWrite", r));
                }
                let bytes = match out.data.is_null() {
                    true => Vec::new(),
                    false => std::slice::from_raw_parts(out.data, out.size).to_vec(),
                };
                (self.rw_data_free)(&mut out);
                Ok(bytes)
            }
        }
    }

    /// Runs its function when dropped (a C object freed on every path).
    struct Guard<F: FnMut()>(F);

    impl<F: FnMut()> Drop for Guard<F> {
        fn drop(&mut self) {
            (self.0)()
        }
    }

    // SAFETY: the functions are plain C functions, safe to call from any
    // thread (libavif keeps no global state an encode shares).
    unsafe impl Send for Lib {}
    unsafe impl Sync for Lib {}

    #[cfg(test)]
    mod tests {
        /// macOS and Windows look for a name alone in the working directory
        /// too, which may be a site: nothing is asked of them by name.
        #[test]
        fn looked_for_outside_the_site() {
            let by_name = !cfg!(any(windows, target_os = "macos"));
            for c in super::candidates() {
                assert!(c.is_absolute() || by_name && c.components().count() == 1, "{c:?}");
            }
        }
    }
}
