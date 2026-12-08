"""A PDF profile (Typst), built end to end."""

from __future__ import annotations

import shutil
import struct
import zlib

import pytest

from para.config import pandoc_version
from para.settings import load

pytestmark = [
    pytest.mark.skipif(shutil.which("typst") is None, reason="typst is not installed"),
    pytest.mark.skipif(pandoc_version() < (3, 1, 2), reason="pandoc below 3.1.2 refuses --pdf-engine=typst"),
]


def png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + b"\xff\x00\x00" * 4 for _ in range(4))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def test_pdf(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "parasite.toml").write_text(
        '[site]\nurl = "https://example.org/"\ntitle = "T"\n[files]\n[search]\nenabled = false\n[check]\nlinks = false\n'
    )
    (tmp_path / "media").mkdir()
    (tmp_path / "media/a.png").write_bytes(png())
    (tmp_path / "posts").mkdir()
    (tmp_path / "posts/a.md").write_text(
        "---\ntitle: A\ndate: 2020-01-01\nformat:\n  html: default\n  pdf:\n    variables:\n      papersize: a5\n"
        "format-links: [pdf]\n---\n\n# One\n\n$x^2$ and ![a plot](../media/a.png)\n"
    )
    config = load(tmp_path / "parasite.toml")
    config().exec()
    pdf = tmp_path / "output/a/index.pdf"
    first = pdf.read_bytes()
    assert first.startswith(b"%PDF") and b"/Subtype/Image" in first.replace(b" ", b"")
    assert '<a href="index.pdf">PDF</a>' in (tmp_path / "output/a/index.html").read_text()
    # dated by the page, not the clock: a full build gives the same bytes
    shutil.rmtree(tmp_path / ".para")
    pdf.unlink()
    config().exec()
    assert pdf.read_bytes() == first


def test_sandbox_keeps_typst_from_downloading_a_package(tmp_path, monkeypatch, caplog):
    # a page's raw Typst imports a package that is not on this machine: Typst would
    # download it. Under --sandbox it is given a proxy that is not there
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TYPST_PACKAGE_CACHE_PATH", str(tmp_path / "cache"))
    (tmp_path / "parasite.toml").write_text('[site]\nurl = "https://example.org/"\ntitle = "T"\n[files]\n[search]\nenabled = false\n[check]\nlinks = false\n')
    (tmp_path / "posts").mkdir()
    (tmp_path / "posts/a.md").write_text(
        "---\ntitle: A\ndate: 2020-01-01\nformat:\n  html: default\n  pdf: default\n---\n\nText.\n\n"
        '```{=typst}\n#import "@preview/canary-not-a-package:0.0.1": *\n```\n'
    )
    # (its page alone fails, and the build says so at its end: the feed is written without it)
    with pytest.raises(SystemExit, match="posts/a.md"):
        load(tmp_path / "parasite.toml")(sandbox=True).exec()
    assert "failed to download package" in caplog.text and "127.0.0.1" not in caplog.text.replace("Proxy", "")
    assert not (tmp_path / "cache").exists() or not list((tmp_path / "cache").rglob("*.typ"))

