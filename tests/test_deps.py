from __future__ import annotations

import os

from para import deps


def test_recording_and_stamps(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "posts").mkdir()
    (tmp_path / "data").mkdir()
    (tmp_path / "data/t.csv").write_text("a,b\n")
    (tmp_path / "gallery").mkdir()
    (tmp_path / "gallery/1.jpg").write_text("")
    source = tmp_path / "posts/a.md"
    source.write_text("A table from ../data/t.csv, photos in gallery/ and e.g. 3.14, http://x.org/y.html\n")
    deps.fresh()
    with deps.recording() as touched:
        deps.mentioned(source.relative_to(tmp_path), source.read_text())
        deps.touch("media/missing.png")
    assert set(touched) == {"data/t.csv", "gallery", "media/missing.png"}
    assert touched["media/missing.png"] == "missing"
    assert deps.unchanged(touched)
    # a photo added to the folder, a file appearing, a file edited: changed
    for change in (
        lambda: (tmp_path / "gallery/2.jpg").write_text(""),
        lambda: (tmp_path / "media").mkdir() or (tmp_path / "media/missing.png").write_text(""),
        lambda: os.utime(tmp_path / "data/t.csv", ns=(1, 1)),
    ):
        deps.fresh()
        assert deps.unchanged(touched)
        change()
        deps.fresh()
        assert not deps.unchanged(touched)
        with deps.recording() as touched:
            deps.mentioned(source.relative_to(tmp_path), source.read_text())
            deps.touch("media/missing.png")


def test_touch_outside_a_read_does_nothing():
    with deps.recording() as touched:
        pass
    # no read is recording any more: nothing is recorded, and nothing fails
    deps.touch("x")
    assert touched == {}


def test_a_sites_lua_filter_and_a_new_directory_metadata_file_are_read_again(tmp_path, monkeypatch, caplog):
    """What every page depends on (the site's own Lua filter), and what a page would have
    read had it been there (its folder's metadata file)."""
    from para.settings import load

    monkeypatch.chdir(tmp_path)
    (tmp_path / "parasite.toml").write_text(
        '[site]\ntitle = "T"\nlocal-code = true\n[files]\n[search]\nenabled = false\n[check]\nlinks = false\n[feeds]\nrss = false\natom = false\n'
        '[read]\ndirectory-metadata = "_metadata.yml"\n[filters.own]\nlua = "./own.lua"\ndefault = true\n'
    )
    (tmp_path / "own.lua").write_text('function Str(s) if s.text == "WORD" then return pandoc.Str("first") end end\n')
    (tmp_path / "pages/sub").mkdir(parents=True)
    (tmp_path / "pages/sub/a.md").write_text("---\ntitle: A\n---\n\nWORD\n")
    (tmp_path / "pages/b.md").write_text("---\ntitle: B\n---\n\nWORD\n")

    def build() -> str:
        caplog.clear()
        load(tmp_path / "parasite.toml")().exec()
        return (tmp_path / "output/sub/a/index.html").read_text()

    assert "<p>first</p>" in build()
    build()
    assert "read 0 of 2 sources" in caplog.text
    (tmp_path / "own.lua").write_text('function Str(s) if s.text == "WORD" then return pandoc.Str("second") end end\n')
    assert "<p>second</p>" in build() and "read 2 of 2 sources" in caplog.text
    # a metadata file added to a page's folder: that page is read again, with it
    (tmp_path / "pages/sub/_metadata.yml").write_text("subtitle: ADDED-SUBTITLE\n")
    assert "ADDED-SUBTITLE" in build() and "read 1 of 2 sources" in caplog.text
