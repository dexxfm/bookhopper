"""Titles from KFX books, built here in each layout Kindle uses (see kfxmeta.py)."""
import json
import lzma
import sqlite3
import zipfile
from pathlib import Path

from bookhopper import detect, kfxmeta
from bookhopper.config import Settings
from bookhopper.models import DONE, Book, Result
from bookhopper.pipeline import plan

# ---- a tiny binary Ion writer ------------------------------------------------------------


def varuint(n: int) -> bytes:
    out = [0x80 | (n & 0x7F)]
    n >>= 7
    while n:
        out.insert(0, n & 0x7F)
        n >>= 7
    return bytes(out)


def tl(t: int, body: bytes) -> bytes:
    n = len(body)
    return bytes([t << 4 | n]) + body if n < 14 else bytes([t << 4 | 14]) + varuint(n) + body


def s(text: str) -> bytes:
    return tl(0x8, text.encode())


def blob(b: bytes) -> bytes:
    return tl(0xA, b)


def lst(*items: bytes) -> bytes:
    return tl(0xB, b"".join(items))


def struct(*fields: tuple[int, bytes]) -> bytes:
    return tl(0xD, b"".join(varuint(sid) + v for sid, v in fields))


def annotated(sid: int, value: bytes) -> bytes:
    sids = varuint(sid)
    ann = varuint(len(sids)) + sids
    return tl(0xE, ann + value)


BVM = kfxmeta.BVM
# Symbol ids as in KFX: book_metadata 490, categorised_metadata 491, key 492, category 495,
# metadata 258, value 307. The reader doesn't rely on them.
def meta_entry(key, value):
    return struct((492, s(key)), (307, s(value)))


def book_metadata(title="Little Nemo in Slumberland", authors=("Winsor McCay",)):
    title_meta = struct((495, s("kindle_title_metadata")),
                        (258, lst(meta_entry("ASIN", "B00NEMO001"), meta_entry("title", title),
                                  *[meta_entry("author", a) for a in authors],
                                  meta_entry("language", "en"))))
    other = struct((495, s("kindle_ebook_metadata")), (258, lst(meta_entry("title", "not this"))))
    symtab = annotated(3, struct((7, lst(s("yj.custom")))))         # a local symbol table
    return BVM + symtab + annotated(490, struct((491, lst(other, title_meta))))


def cont(*entities: bytes) -> bytes:
    """A CONT container: header, then entities that each hold an Ion stream."""
    out = b"CONT\x02\x00" + b"\x00" * 26
    for e in entities:
        out += b"ENTY\x01\x00" + b"\x00" * 4 + e
    return out


DRMION = kfxmeta.ENVELOPE_MAGIC


def encrypted_envelope() -> bytes:
    return DRMION + BVM + struct((10, blob(b"\x11" * 16)), (11, blob(b"\x99" * 96)))


def plain_envelope(payload: bytes) -> bytes:
    page = b"\x00" + lzma.compress(payload, format=lzma.FORMAT_ALONE)
    assert page[:2] == kfxmeta.PAGE_PREFIX
    return DRMION + BVM + struct((10, blob(page)))


def relational(tmp: Path, *payloads: bytes) -> bytes:
    db = tmp / "c.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE fragments (id BLOB, payload_type BLOB, payload_value BLOB)")
    for i, p in enumerate(payloads):
        con.execute("INSERT INTO fragments VALUES (?, 'blob', ?)", (f"f{i}".encode(), p))
    con.commit()
    con.close()
    image = db.read_bytes()
    db.unlink()
    # The 1 KB fingerprint record Kindle puts at offset 1024.
    record = kfxmeta.FINGERPRINT + b"\x00" * (kfxmeta.FINGERPRINT_LEN - 4)
    return image[:1024] + record + image[1024:]


# ---- the reader ------------------------------------------------------------------------------

def test_reads_metadata_from_ion():
    meta = kfxmeta.metadata_from(kfxmeta.ion_in(book_metadata(authors=("Winsor McCay", "Other"))))
    assert meta == {"title": "Little Nemo in Slumberland", "authors": ["Winsor McCay", "Other"]}
    # long strings use the extended length form
    long = "A" * 200
    assert kfxmeta.metadata_from(kfxmeta.ion_in(book_metadata(title=long)))["title"] == long


def test_garbage_and_encrypted_data_give_nothing():
    assert kfxmeta.metadata_from(kfxmeta.ion_in(b"\xff" * 5000)) == {}
    assert kfxmeta.metadata_from(kfxmeta.ion_in(encrypted_envelope())) == {}
    assert kfxmeta.metadata_from(kfxmeta.ion_in(BVM + b"\xde\xff\xff")) == {}


def test_kindle_folder_book_reads_its_md_sidecar(tmp_path):
    d = tmp_path / "B00NEMO001_EBOK"
    d.mkdir()
    book = d / "B00NEMO001_EBOK.azw"
    book.write_bytes(DRMION + b"\x00" * 3000)                 # the encrypted text
    (d / "B00NEMO001_EBOK.azw.md").write_bytes(cont(BVM + struct((1, s("junk"))), book_metadata()))
    (d / "B00NEMO001_EBOK.azw.res").write_bytes(cont(encrypted_envelope()))
    (d / "B00NEMO001_EBOK.voucher").write_bytes(b"v")
    found = detect.inspect(book)
    assert (found.title, found.author, found.asin, found.fmt) == \
        ("Little Nemo in Slumberland", "Winsor McCay", "B00NEMO001", "KFX")


def test_cont_book_file_itself(tmp_path):
    book = tmp_path / "B00NEMO001_EBOK.azw"
    book.write_bytes(cont(encrypted_envelope(), book_metadata()))
    assert detect.inspect(book).title == "Little Nemo in Slumberland"


def test_archived_kfx_zip(tmp_path):
    z = tmp_path / "B00NEMO001_EBOK.kfx-zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("B00NEMO001_EBOK.azw", DRMION + b"\x00" * 3000)
        zf.writestr("B00NEMO001_EBOK.azw.res", cont(encrypted_envelope()))
        zf.writestr("B00NEMO001_EBOK.azw.md", cont(book_metadata()))
        zf.writestr("B00NEMO001_EBOK.voucher", b"v")
    found = detect.inspect(z)
    assert (found.title, found.author, found.fmt) == ("Little Nemo in Slumberland", "Winsor McCay", "KFX-ZIP")


def test_relational_container(tmp_path):
    data = relational(tmp_path, encrypted_envelope(), BVM + struct((1, s("capabilities"))),
                      plain_envelope(book_metadata()))
    assert data[1024:1028] == kfxmeta.FINGERPRINT
    book = tmp_path / "B00NEMO001_EBOK.azw"
    book.write_bytes(data)
    assert detect.sniff(book)[0] == "KFX"
    found = detect.inspect(book)
    assert (found.title, found.author) == ("Little Nemo in Slumberland", "Winsor McCay")


def test_no_metadata_keeps_the_asin(tmp_path):
    book = tmp_path / "B00NEMO001_EBOK.azw"
    book.write_bytes(cont(encrypted_envelope()))
    found = detect.inspect(book)
    assert found.title == "B00NEMO001" and found.author == ""


LIBRARY = """<?xml version="1.0" encoding="UTF-8"?>
<response><sync_time>2026-12-01T00:00:00+0000</sync_time><add_update_list>
<meta_data><ASIN>B00MOBY001</ASIN><title pronunciation="moby dick">Moby-Dick</title>
<authors><author pronunciation="melville, herman">Herman Melville</author></authors>
<publishers><publisher>Penguin</publisher></publishers><cde_contenttype>EBOK</cde_contenttype></meta_data>
<meta_data><ASIN>B00NOTITLE</ASIN><title></title></meta_data>
</add_update_list></response>"""


def test_kindle_library_list(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    cache = tmp_path / "Local" / "Amazon" / "Kindle" / "Cache"
    cache.mkdir(parents=True)
    (cache / "KindleSyncMetadataCache.xml").write_text(LIBRARY)
    assert kfxmeta.from_library("B00MOBY001") == {"title": "Moby-Dick", "authors": ["Herman Melville"]}
    assert kfxmeta.from_library("B00NOTITLE") == {} and kfxmeta.from_library("") == {}
    # The Store app keeps it inside its package.
    store = (tmp_path / "Local/Packages/AMZNKindle.AmazonKindleReadingApp_m1sc522ngdk36/LocalState/Classic")
    store.mkdir(parents=True)
    (cache / "KindleSyncMetadataCache.xml").unlink()
    (store / "KindleSyncMetadataCache.xml").write_text(LIBRARY)
    assert kfxmeta.library_files() == [store / "KindleSyncMetadataCache.xml"]
    # A KFX book with nothing readable in it still gets its title from the list.
    d = tmp_path / "B00MOBY001_EBOK"
    d.mkdir()
    (d / "B00MOBY001_EBOK.azw").write_bytes(DRMION + b"\x00" * 100)
    found = detect.inspect(d / "B00MOBY001_EBOK.azw")
    assert (found.title, found.author) == ("Moby-Dick", "Herman Melville")
    # So does an AZW whose header only holds the ID; a real header title is kept.
    from tests.test_core import _mobi
    _mobi(d / "B00MOBY001_EBOK.azw", "B00MOBY001_EBOK", encrypted=True)
    assert detect.inspect(d / "B00MOBY001_EBOK.azw").title == "Moby-Dick"
    _mobi(d / "B00MOBY001_EBOK.azw", "Moby Dick; or, The Whale", encrypted=True)
    assert detect.inspect(d / "B00MOBY001_EBOK.azw").title == "Moby Dick; or, The Whale"


def test_looks_like_id():
    for t in ("B00NEMO001", "B00NEMO001_EBOK", "B00NEMO001 EBOK", "b00nemo001_ebok", "", "  "):
        assert detect.looks_like_id(t, "B00NEMO001"), t
    for t in ("Little Nemo", "B00NEMO001 comic", "Bram Stoker"):
        assert not detect.looks_like_id(t, "B00NEMO001"), t
    assert detect.looks_like_id("B0ABCDEFGH_EBOK")


def test_book_title_unknown():
    b = Book(path=Path("x.azw"), title="B00NEMO001", source_fmt="KFX", asin="B00NEMO001")
    assert b.title_unknown
    b.title = "Little Nemo"
    assert not b.title_unknown


# ---- after import ----------------------------------------------------------------------------

def test_import_keeps_the_scanned_title_when_calibre_only_has_the_id(tmp_path):
    from tests.test_core import _convert_ok, book_ref, drive
    src = tmp_path / "B00NEMO001_EBOK.azw"
    src.write_bytes(b"x")
    stored = tmp_path / "lib" / "1" / "book.kfx-zip"
    stored.parent.mkdir(parents=True)
    stored.write_bytes(b"CONT")
    s = Settings(library=str(tmp_path / "lib"), output_dir=str(tmp_path / "out"), output_mode="epub")
    b = Book(path=src, title="Little Nemo", author="Winsor McCay", source_fmt="KFX",
             asin="B00NEMO001", drm="present")
    book_ref[0] = b
    listing = Result(0, json.dumps([{"title": "B00NEMO001_EBOK", "authors": "Unknown", "tags": [],
                                     "series": "", "series_index": 1, "formats": [str(stored)]}]))
    status, cmds, events = drive(plan(b, s, "/scratch"), {
        "add": Result(0, "Added book ids: 1"), "list": listing, "set_metadata": Result(0, ""),
        "ebook-convert": _convert_ok, "add_format": Result(0, ""), "remove_format": Result(0, ""),
    })
    meta = next(c for c in cmds if c.tool == "calibredb" and c.args[0] == "set_metadata")
    assert meta.args[:6] == ["set_metadata", "1", "--field", "title:Little Nemo",
                             "--field", "authors:Winsor McCay"]
    assert b.title == "Little Nemo" and b.author == "Winsor McCay" and status == DONE
    conv = next(c for c in cmds if c.tool == "ebook-convert")
    assert conv.args[1].endswith("Little Nemo.epub")

    # When Calibre read a real title, it wins and nothing is set.
    b2 = Book(path=src, title="B00NEMO001", source_fmt="KFX", asin="B00NEMO001", drm="present")
    book_ref[0] = b2
    good = Result(0, json.dumps([{"title": "Little Nemo (Calibre)", "authors": "W. McCay", "tags": [],
                                  "series": "", "series_index": 1, "formats": [str(stored)]}]))
    status, cmds, _ = drive(plan(b2, s, "/scratch"), {
        "add": Result(0, "Added book ids: 1"), "list": good,
        "ebook-convert": _convert_ok, "add_format": Result(0, ""), "remove_format": Result(0, ""),
    })
    assert not any(c.args[0] == "set_metadata" for c in cmds if c.tool == "calibredb")
    assert b2.title == "Little Nemo (Calibre)"
