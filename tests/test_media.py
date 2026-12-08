"""URLs in a page, rebased to work from the page's output directory."""

from pathlib import Path

import panflute as pf

from para.media import relative_root_urls


def urls(markdown: str, out_dir: str) -> list[str]:
    doc = pf.convert_text(markdown, standalone=True)
    doc = relative_root_urls(doc, Path("output") / out_dir, Path("output"))
    found = []
    doc.walk(lambda e, d: found.append(e.url) if isinstance(e, (pf.Link, pf.Image)) else None)
    return found


def test_urls_from_the_root_are_relative_to_the_page():
    """A site works under any path: /about/ from journal/x/ is ../../about/."""
    md = "[a](/about/) [b](/rss.xml) [c](/) [d](/journal/y/#top) [e](//cdn.example/x.js) [f](https://example.org/a)"
    assert urls(md, "journal/x") == ["../../about/", "../../rss.xml", "../../", "../y/#top", "//cdn.example/x.js", "https://example.org/a"]
    assert urls("[a](/about/) [c](/) [r](/rss.xml)", "") == ["about/", "./", "rss.xml"]


# a site's own filter that, as an include does, reads the file an image names into
# pandoc's media bag, with another image the page does not use
BAG_FILTER = """function Image(image)
  local path = image.attributes.bag
  if not path then return nil end
  local file = assert(io.open(path, 'rb'))
  local data = file:read('a')
  file:close()
  pandoc.mediabag.insert('used.svg', 'image/svg+xml', data)
  pandoc.mediabag.insert('unused.svg', 'image/svg+xml', '<svg xmlns="http://www.w3.org/2000/svg" id="unused"/>')
  image.attributes.bag = nil
  image.src = 'used.svg'
  return image
end
"""
UNUSED = b'<svg xmlns="http://www.w3.org/2000/svg" id="unused"/>'


def sha1(data: bytes) -> str:
    import hashlib

    return hashlib.sha1(data, usedforsecurity=False).hexdigest()


def tree(root: Path) -> dict[str, int]:
    return {str(p.relative_to(root)): p.stat().st_mtime_ns for p in sorted(root.rglob("*")) if p.is_file()}


def test_media_bag_images_of_a_markdown_page(tmp_path, monkeypatch, caplog):
    """What a Lua read filter leaves in pandoc's media bag: the image the page names is
    written beside it, the other is not; nothing is written again; the file the page
    names is one its read depends on."""
    import logging

    from para.settings import load

    monkeypatch.chdir(tmp_path)
    (tmp_path / "parasite.toml").write_text(
        '[site]\nurl = "https://example.org/"\nlocal-code = true\n[files]\n[search]\nenabled = false\n[check]\nlinks = false\n'
        '[filters.bag]\nlua = "./filters/bag.lua"\ndefault = true\n'
    )
    (tmp_path / "filters").mkdir()
    (tmp_path / "filters/bag.lua").write_text(BAG_FILTER)
    (tmp_path / "data").mkdir()
    first = b'<svg xmlns="http://www.w3.org/2000/svg" id="first"/>'
    (tmp_path / "data/fig.svg").write_bytes(first)
    (tmp_path / "pages").mkdir()
    (tmp_path / "pages/a.md").write_text('---\ntitle: A\n---\n\n![A figure](#fig){bag="../data/fig.svg"}\n')
    config = load(tmp_path / "parasite.toml")
    out = tmp_path / "output"

    config().exec()
    assert (out / "a" / f"{sha1(first)}.svg").read_bytes() == first
    assert f'src="{sha1(first)}.svg"' in (out / "a/index.html").read_text()
    # the image the page does not name is nowhere in the output
    assert not list(out.rglob(f"{sha1(UNUSED)}.svg")) and not list(out.rglob("unused.svg"))
    assert all(UNUSED not in p.read_bytes() for p in out.rglob("*.svg"))

    # built again: the page is not read, and no file is written
    before = tree(out)
    with caplog.at_level(logging.INFO, logger="para"):
        config().exec()
    assert "read 0 of 1 sources" in caplog.text
    assert tree(out) == before

    # the file the page names is edited: the page is read again, its figure the new one
    second = b'<svg xmlns="http://www.w3.org/2000/svg" id="the-second"/>'
    (tmp_path / "data/fig.svg").write_bytes(second)
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="para"):
        config().exec()
    assert "read 1 of 1 sources" in caplog.text
    assert (out / "a" / f"{sha1(second)}.svg").read_bytes() == second
    assert f'src="{sha1(second)}.svg"' in (out / "a/index.html").read_text()


def test_media_bag_filter_fetches_nothing(tmp_path, monkeypatch):
    """The media-bag step reads the bag only: an image that is not in it (a file, a URL)
    is left as it is, where pandoc's --extract-media would fetch it."""
    from para import filters as F
    from para.filters import Filter, run
    from para.media import localize_bag_media

    folder = tmp_path / "installed"
    folder.mkdir()
    (folder / "bag.lua").write_text(BAG_FILTER)
    monkeypatch.setattr(F, "lua_dirs", lambda: (folder,))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "fig.svg").write_bytes(b"<svg/>")
    doc = pf.convert_text('![a](#x){bag="fig.svg"} ![b](https://example.invalid/b.png) ![c](local.png)', standalone=True)
    bag, out = tmp_path / "bag", tmp_path / "out"
    bag.mkdir()
    claimed = []
    doc = run([Filter("bag", lua="bag")], doc, media_dir=bag)
    doc = localize_bag_media(doc, bag, out, claim=claimed.append)
    found = []
    doc.walk(lambda e, d: found.append(e.url) if isinstance(e, pf.Image) else None)
    assert found == [f"{sha1(b'<svg/>')}.svg", "https://example.invalid/b.png", "local.png"]
    assert claimed == [out / f"{sha1(b'<svg/>')}.svg"] and [p.name for p in out.iterdir()] == [f"{sha1(b'<svg/>')}.svg"]
