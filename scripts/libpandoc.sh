# shellcheck shell=bash
# Sourced from the repository's root: libpandoc as libpandoc-rs finds it,
# LIBPANDOC_PREFIX (an unpacked release) and LIBPANDOC_WASM (libpandoc.wasm,
# for the directory sandbox untrusted sites build in). Unset, libpandoc's
# release below is fetched once into .libpandoc/ (git-ignored) and checked:
# its SHA256SUMS against the checksum here, and the files against that. (CI
# reads the two lines too.) On Windows (Git's bash) the library's directory
# is put on PATH, where its DLL is found. On musl (Alpine) it is the musl
# build. LIBPANDOC_SUBDIR names another platform's to fetch (CI, for a
# container without `gh`).
libpandoc_release=v0.1.0
libpandoc_sums=0cf10e980495099a682f304f364653815455487c5e7978ee0f81965189fa6e9e
if [ -z "${LIBPANDOC_PREFIX:-}" ]; then
    case "$(uname -s)-$(uname -m)" in
        Linux-x86_64) subdir=linux-64 ;;
        Linux-aarch64) subdir=linux-aarch64 ;;
        Darwin-x86_64) subdir=osx-64 ;;
        Darwin-arm64) subdir=osx-arm64 ;;
        MINGW64_NT-*-x86_64 | MSYS_NT-*-x86_64) subdir=win-64 ;;
        *) echo "libpandoc.sh: set LIBPANDOC_PREFIX" >&2; exit 1 ;;
    esac
    case "$subdir" in
        # (musl's `ldd --version` exits 1: no pipe, under `pipefail`)
        linux-*) if [[ "$(ldd --version 2>&1 || :)" == *musl* ]]; then subdir="$subdir-musl"; fi ;;
    esac
    subdir=${LIBPANDOC_SUBDIR:-$subdir}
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
    here=$PWD
    # as a Windows program reads it (`D:/…`, not `/d/…`)
    if [ "$subdir" = win-64 ]; then here=$(cygpath -m "$PWD"); fi
    export LIBPANDOC_PREFIX="$here/.libpandoc/$libpandoc_release/$subdir"
    export LIBPANDOC_WASM="${LIBPANDOC_WASM:-$here/.libpandoc/$libpandoc_release/libpandoc.wasm}"
    if [ "$subdir" = win-64 ]; then
        PATH="$(cygpath -u "$LIBPANDOC_PREFIX")/bin:$PATH"
    fi
fi
