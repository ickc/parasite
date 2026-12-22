# shellcheck shell=bash
# Sourced from the repository's root: libpandoc as libpandoc-rs finds it,
# LIBPANDOC_PREFIX (an unpacked release) and LIBPANDOC_WASM (libpandoc.wasm,
# for the directory sandbox untrusted sites build in). Unset, libpandoc's
# release below is fetched once into .libpandoc/ (git-ignored) and checked:
# its SHA256SUMS against the checksum here, and the files against that. (CI
# reads the two lines too.)
libpandoc_release=v0.1.0
libpandoc_sums=0cf10e980495099a682f304f364653815455487c5e7978ee0f81965189fa6e9e
if [ -z "${LIBPANDOC_PREFIX:-}" ]; then
    case "$(uname -s)-$(uname -m)" in
        Linux-x86_64) subdir=linux-64 ;;
        Linux-aarch64) subdir=linux-aarch64 ;;
        Darwin-x86_64) subdir=osx-64 ;;
        Darwin-arm64) subdir=osx-arm64 ;;
        *) echo "libpandoc.sh: set LIBPANDOC_PREFIX" >&2; exit 1 ;;
    esac
    if [ ! -d ".libpandoc/$libpandoc_release/$subdir" ]; then
        mkdir -p ".libpandoc/$libpandoc_release"
        (
            cd ".libpandoc/$libpandoc_release"
            gh release download "$libpandoc_release" -R ickc/libpandoc --clobber \
                -p "libpandoc-$subdir.tar.gz" -p libpandoc.wasm -p SHA256SUMS
            if ! command -v sha256sum > /dev/null; then sha256sum() { shasum -a 256 "$@"; }; fi
            echo "$libpandoc_sums  SHA256SUMS" | sha256sum -c -
            sha256sum -c --ignore-missing SHA256SUMS
            mkdir "$subdir.tmp"
            tar -xzf "libpandoc-$subdir.tar.gz" -C "$subdir.tmp"
            mv "$subdir.tmp" "$subdir"
        )
    fi
    export LIBPANDOC_PREFIX="$PWD/.libpandoc/$libpandoc_release/$subdir"
    export LIBPANDOC_WASM="${LIBPANDOC_WASM:-$PWD/.libpandoc/$libpandoc_release/libpandoc.wasm}"
fi
