from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from para.check import check_links

pytestmark = pytest.mark.skipif(shutil.which("lychee") is None, reason="lychee is not installed")


def test_check_links(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.png").write_bytes(b"")
    (tmp_path / "a" / "index.html").write_text(
        '<html><body><img src="x.png"><a href="../b/">b</a><img src="y.png">'
        '<a href="https://example.invalid/">out</a><style>div { background: url(z.svg); }</style></body></html>'
    )
    assert check_links(tmp_path) == 3
    assert check_links(tmp_path, exclude=[r"/b/?$"]) == 2
    assert check_links(tmp_path, exclude_path=["index"]) == 0


def test_lychee_reads_no_configuration_of_the_sites_folder(tmp_path, monkeypatch):
    # (lychee obeys a lychee.toml of the folder it runs in: here, to write its report
    # over a file, and to leave a file out)
    site = tmp_path / "site"
    (site / "output/a").mkdir(parents=True)
    (site / "output/a/index.html").write_text('<html><body><img src="y.png"><a href="../b/">b</a></body></html>')
    marker = tmp_path / "CANARY-written.json"
    (site / "lychee.toml").write_text(f'output = "{marker}"\nexclude_path = ["index"]\n')
    (site / ".lycheeignore").write_text("y.png\n")
    monkeypatch.chdir(site)
    assert check_links(Path("output")) == 2
    assert not marker.exists()
    # its table in another tool's file
    (site / "lychee.toml").unlink()
    (site / "pyproject.toml").write_text(f'[tool.lychee]\noutput = "{marker}"\n')
    assert check_links(Path("output")) == 2
    assert not marker.exists()
    # nor does a site's file say which pages are checked
    (site / ".ignore").write_text("a/\n")
    (site / "output/.ignore").write_text("*.html\n")
    assert check_links(Path("output")) == 2


def test_a_report_that_is_not_json_is_a_message(tmp_path, monkeypatch):
    fake = tmp_path / "lychee"
    fake.write_text("#!/bin/sh\necho 'no report here'\n")
    fake.chmod(0o755)
    monkeypatch.setattr(shutil, "which", lambda name: str(fake))
    (tmp_path / "output").mkdir()
    with pytest.raises(RuntimeError, match="not the JSON expected"):
        check_links(tmp_path / "output")
