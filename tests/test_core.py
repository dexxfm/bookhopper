import json
import struct
import zipfile
from pathlib import Path

from bookhopper import calibre, detect
from bookhopper.config import Settings
from bookhopper.models import (ADD, ATTENTION, CONVERT, DEDRM, DONE, Book, Call, Cmd, JobError,
                               Result, Stage, Update)
from bookhopper.pipeline import plan

# ---- calibre output parsing ---------------------------------------------------


def test_parse_added_ids():
    assert calibre.parse_added_ids("Added book ids: 12") == [12]
    assert calibre.parse_added_ids("Added book ids: 3, 4") == [3, 4]
    assert calibre.parse_added_ids("The following books were not added") == []


def test_progress_and_errors():
    assert calibre.parse_progress("34% Converting input to HTML...") == 34
    assert calibre.parse_progress("Output saved to x") is None
    assert calibre.is_drm_error("calibre.ebooks.DRMError: This book is locked by DRM")
    assert calibre.is_library_locked("Another calibre program such as calibre-server ...")


REAL_LIST = """Type                  Name                                                  Version        Disabled       Site Customization

Conversion output     CBZ Output                                            (1, 1, 0)      False          
\t Extracts page images from a book, in reading order, and packages them as a CBZ comic archive.

File type             DeDRM                                                 (10, 0, 9)     True           
\t Removes DRM from Amazon Kindle, Adobe Adept and more.
"""


def test_parse_customize_list_real_format():
    from bookhopper.plugins import parse_customize_list
    rows = parse_customize_list(REAL_LIST)
    assert set(rows) == {"cbz output", "dedrm"}
    assert (rows["cbz output"].version, rows["cbz output"].disabled) == ("1.1.0", False)
    assert rows["dedrm"].disabled is True


def test_render_template():
    t = "{author}/{series} {series_index} - {title}.{ext}"
    assert calibre.render_template(t, title="Nemo", author="McCay", ext="cbz",
                                   series="Little Nemo", series_index=1.0) == Path("McCay/Little Nemo 1 - Nemo.cbz")
    # no series: the separator drops out
    assert calibre.render_template(t, title="Dracula", author="Stoker", ext="epub") == Path("Stoker/Dracula.epub")
    assert calibre.render_template("{author}/{title}.{ext}", title='A/B: "C"?', author="", ext="EPUB") \
        == Path("Unknown/A_B_ _C.epub")


def test_parse_ebook_meta_and_list():
    meta = calibre.parse_ebook_meta("Title  : Moby-Dick\nAuthor(s) : Herman Melville [Melville, Herman]\n"
                                    "Tags : Classics, Sea\nSeries : Whales #2\n")
    assert meta == {"title": "Moby-Dick", "authors": "Herman Melville", "tags": ["Classics", "Sea"],
                    "series": "Whales", "series_index": 2.0}
    rec = calibre.parse_list_record('[{"id": 1, "title": "X", "formats": ["/l/1/a.kfx-zip"]}]')
    assert rec["formats"] == ["/l/1/a.kfx-zip"]
    assert calibre.first_author("A & B") == "A"


# ---- detecting books -----------------------------------------------------------


def _mobi(path: Path, title: str, encrypted: bool):
    rec0 = 80
    header = bytearray(400)
    struct.pack_into(">H", header, 12, 2 if encrypted else 0)
    struct.pack_into(">I", header, 0x24, 6)
    struct.pack_into(">II", header, 0x54, 300, len(title))
    header[300:300 + len(title)] = title.encode()
    data = bytearray(rec0) + header
    data[60:68] = b"BOOKMOBI"
    struct.pack_into(">I", data, 78, rec0)
    path.write_bytes(bytes(data))


def test_scan_kindle_folder(tmp_path):
    a = tmp_path / "B00ABCDEFG_EBOK"
    a.mkdir()
    (a / "B00ABCDEFG_EBOK.azw").write_bytes(b"\xeaDRMION\xee" + b"x" * 100)
    (a / "B00ABCDEFG_EBOK.azw.res").write_bytes(b"res")
    (a / "B00ABCDEFG_EBOK.voucher").write_bytes(b"v")
    b = tmp_path / "B00ZZZZZZZ_EBOK"
    b.mkdir()
    _mobi(b / "B00ZZZZZZZ_EBOK.azw", "Pride and Prejudice", encrypted=False)
    (tmp_path / "notes.txt").write_text("not a book")
    (tmp_path / "empty_folder").mkdir()

    found = detect.scan(tmp_path)
    assert [f.asin for f in found] == ["B00ABCDEFG", "B00ZZZZZZZ"]
    assert (found[0].fmt, found[0].drm, found[0].title) == ("KFX", "present", "B00ABCDEFG")
    assert (found[1].fmt, found[1].drm, found[1].title) == ("AZW", "none", "Pride and Prejudice")


def _jpeg(size: int) -> bytes:
    return b"\xff\xd8\xff\xe0" + b"\x11" * size + b"\xff\xd9"


def test_classify(tmp_path):
    kw = ["comic", "manga"]
    text = tmp_path / "novel.kfx"
    text.write_bytes(b"CONT" + b"words " * 50_000 + _jpeg(20_000))
    assert detect.classify(text, {"title": "Moby-Dick"}, kw)[0] == "book"
    assert detect.classify(text, {"title": "X", "tags": ["Manga"]}, kw)[0] == "comic"

    comic = tmp_path / "comic.kfx"
    comic.write_bytes(b"CONT" + b"".join(_jpeg(30_000) + b"meta" for _ in range(20)))
    kind, reason = detect.classify(comic, {"title": "Little Nemo"}, kw)
    assert kind == "comic", reason

    z = tmp_path / "pages.epub"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("OEBPS/content.opf", "<package/>")
        for i in range(12):
            zf.writestr(f"OEBPS/images/{i}.jpg", b"\x00" * 10_000)
    assert detect.classify(z, {"title": "Krazy Kat"}, kw)[0] == "comic"


# ---- the pipeline plan, driven with fake results ------------------------------------


def drive(gen, responses):
    """Run a plan. `responses` maps tool/command to a Result or callable(Cmd)."""
    cmds, events = [], []
    value = None
    try:
        while True:
            item = gen.send(value)
            value = None
            if isinstance(item, Cmd):
                cmds.append(item)
                key = item.tool if item.tool != "calibredb" else item.args[0]
                r = responses[key]
                value = r(item) if callable(r) else r
            elif isinstance(item, Call):
                value = item.fn(*item.args)
            else:
                events.append(item)
                if isinstance(item, Update):
                    for k, v in item.values.items():
                        setattr(book_ref[0], k, v)
    except StopIteration as e:
        return e.value, cmds, events


book_ref = [None]


def _convert_ok(cmd):
    Path(cmd.args[1]).write_bytes(b"converted")
    return Result(0, "100% done")


def _setup(tmp_path, **kw):
    src = tmp_path / "B00NEMO001_EBOK.azw"
    src.write_bytes(b"x")
    stored = tmp_path / "lib" / "1" / "book.kfx-zip"
    stored.parent.mkdir(parents=True)
    stored.write_bytes(b"CONT" + b"".join(_jpeg(30_000) for _ in range(12)))
    s = Settings(library=str(tmp_path / "lib"), output_dir=str(tmp_path / "out"), **kw)
    b = Book(path=src, title="B00NEMO001", source_fmt="KFX", drm="present")
    book_ref[0] = b
    listing = Result(0, '[{"title": "Little Nemo", "authors": "Winsor McCay", "tags": [], '
                        f'"series": "", "series_index": 1, "formats": [{json.dumps(str(stored))}]}}]')
    return b, s, listing


def test_plan_full_path(tmp_path):
    b, s, listing = _setup(tmp_path)
    status, cmds, events = drive(plan(b, s, "/scratch"), {
        "add": Result(0, "Added book ids: 1"), "list": listing,
        "ebook-convert": _convert_ok, "add_format": Result(0, ""), "remove_format": Result(0, ""),
    })
    assert status == DONE
    assert [c.args[0] if c.tool == "calibredb" else c.tool for c in cmds] == \
        ["add", "list", "ebook-convert", "add_format", "remove_format"]
    assert all(c.lock == s.library for c in cmds if c.tool == "calibredb")
    assert b.kind == "comic" and b.output_fmt == "cbz" and b.drm == "removed"
    assert b.output_path == tmp_path / "out" / "Winsor McCay" / "Little Nemo.cbz"
    assert b.output_path.read_bytes() == b"converted"
    assert Stage(ADD, "done", "Added CBZ to book #1") in events


def test_plan_drm_still_present(tmp_path):
    b, s, listing = _setup(tmp_path)
    responses = {"add": Result(0, "Added book ids: 1"), "list": listing, "remove": Result(0, ""),
                 "ebook-convert": Result(1, "calibre.ebooks.DRMError: locked by DRM")}
    gen = plan(b, s, "/scratch")
    try:
        drive(gen, responses)
        raise AssertionError("expected JobError")
    except JobError as e:
        assert e.status == ATTENTION and "DRM" in e.message
    assert b.drm == "failed"


def test_plan_without_dedrm_or_library(tmp_path):
    b, s, _ = _setup(tmp_path, remove_drm=False, add_to_library=False, output_mode="epub")
    status, cmds, events = drive(plan(b, s, "/scratch"), {
        "ebook-meta": Result(0, "Title : Dracula\nAuthor(s) : Bram Stoker\n"),
        "ebook-convert": _convert_ok,
    })
    assert status == DONE
    assert [c.tool for c in cmds] == ["ebook-meta", "ebook-convert"]
    assert cmds[1].args[0] == str(b.path)       # converts the file as it is
    assert Stage(DEDRM, "skipped", "Turned off: using the file as it is") in events
    assert b.output_path == tmp_path / "out" / "Bram Stoker" / "Dracula.epub"


def test_plan_library_open_in_calibre(tmp_path):
    b, s, _ = _setup(tmp_path)
    try:
        drive(plan(b, s, "/scratch"), {"add": Result(1, "Another calibre program is running")})
        raise AssertionError("expected JobError")
    except JobError as e:
        assert e.status == ATTENTION and "Close Calibre" in e.message


def test_plan_override_and_options(tmp_path):
    b, s, listing = _setup(tmp_path, epub_options="--epub-version 3", keep_originals=True)
    b.output_override = "epub"
    status, cmds, _ = drive(plan(b, s, "/scratch"), {
        "add": Result(0, "Added book ids: 1"), "list": listing,
        "ebook-convert": _convert_ok, "add_format": Result(0, ""),
    })
    conv = next(c for c in cmds if c.tool == "ebook-convert")
    assert conv.args[1].endswith(".epub") and conv.args[2:] == ["--epub-version", "3"]
    assert not any(c.args[0] == "remove_format" for c in cmds if c.tool == "calibredb")
    assert status == DONE and CONVERT == 2


def test_cbz_args_only_non_defaults():
    from bookhopper.config import cbz_args
    assert cbz_args(Settings()) == []
    s = Settings(cbz_image_format="jpeg", cbz_jpeg_quality=80, cbz_max_height=2400,
                 cbz_grayscale=True, cbz_comicinfo=True)
    assert cbz_args(s) == ["--cbz-image-format", "jpeg", "--cbz-jpeg-quality", "80",
                           "--cbz-max-height", "2400", "--cbz-grayscale", "--cbz-comicinfo"]


def test_plan_passes_cbz_controls_then_extra_flags(tmp_path):
    b, s, listing = _setup(tmp_path, cbz_image_format="png", cbz_include_cover=True,
                           cbz_options="--verbose")
    status, cmds, _ = drive(plan(b, s, "/scratch"), {
        "add": Result(0, "Added book ids: 1"), "list": listing,
        "ebook-convert": _convert_ok, "add_format": Result(0, ""), "remove_format": Result(0, ""),
    })
    conv = next(c for c in cmds if c.tool == "ebook-convert")
    assert conv.args[1].endswith(".cbz")
    assert conv.args[2:] == ["--cbz-image-format", "png", "--cbz-include-cover", "--verbose"]
    assert status == DONE


def test_plan_uses_books_own_cbz_options(tmp_path):
    b, s, listing = _setup(tmp_path, cbz_image_format="png", cbz_include_cover=True,
                           cbz_options="--verbose")
    b.output_override = "cbz"
    b.cbz_options = {"cbz_grayscale": True, "cbz_max_height": 1200}   # missing keys = plugin defaults
    status, cmds, _ = drive(plan(b, s, "/scratch"), {
        "add": Result(0, "Added book ids: 1"), "list": listing,
        "ebook-convert": _convert_ok, "add_format": Result(0, ""), "remove_format": Result(0, ""),
    })
    conv = next(c for c in cmds if c.tool == "ebook-convert")
    # The book's options replace the Settings controls; extra flags from Settings still apply.
    assert conv.args[2:] == ["--cbz-max-height", "1200", "--cbz-grayscale", "--verbose"]
    assert status == DONE
