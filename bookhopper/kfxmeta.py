"""Reading a KFX book's title and author without Calibre, and without decrypting anything.

Kindle for PC/Mac stores a KFX book as several files, and only the text and images are
encrypted. The book's metadata (title, author, ...) sits in parts that aren't, as
`categorised_metadata` entries: small Ion structs of a string key and a string value, e.g.
{key: "title", value: "Little Nemo"}, grouped under a category "kindle_title_metadata".

Where those parts are, depending on how the book was downloaded:

  CONT container        `B0..._EBOK.azw` and its `.azw.md` / `.azw.res` sidecars (Kindle 1.x):
                        entities, each a binary Ion stream starting with the Ion version marker.
  relational container  a SQLite database ("SQLite format 3\\0") with a `fragments` table whose
                        payloads are Ion, or "envelopes" of LZMA pages. Encrypted pages carry
                        an IV and are skipped; plain pages are just LZMA-compressed. Every
                        megabyte the file has a 1 KB fingerprint record that SQLite must not see.
  .kfx-zip              all of the above zipped together (Calibre's KFX Input, DeDRM's archiver).

Kindle's own library list, KindleSyncMetadataCache.xml, has titles for everything in the
account, when the app keeps one.
"""
from __future__ import annotations

import lzma
import os
import sqlite3
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

BVM = b"\xe0\x01\x00\xea"                     # Ion 1.0 version marker
ENVELOPE_MAGIC = b"\xeaDRMION\xee"
SQLITE_MAGIC = b"SQLite format 3\x00"
CONT_MAGIC = b"CONT"
PAGE_PREFIX = b"\x00\x5d"                     # container tag + LZMA-alone properties byte
FINGERPRINT = b"\xfa\x50\x0a\x5f"
FINGERPRINT_LEN, FINGERPRINT_STRIDE = 1024, 1024 * 1024

MAX_FILE = 64 * 1024 * 1024                   # don't read bigger files whole (comics can be 500 MB)
MAX_PAYLOAD = 4 * 1024 * 1024                 # metadata fragments are small
_KEYS = {"title", "author", "asin", "language", "publisher", "cde_content_type", "issue_date",
         "content_id", "book_id"}


# ---- a small binary Ion reader -------------------------------------------------------------
# Values come back as Python objects: struct -> list of (field sid, value), list/sexp -> list,
# string -> str, symbol -> Sym, blob/clob -> bytes, everything else -> None.

class Sym(int):
    pass


class _IonError(ValueError):
    pass


class _Reader:
    def __init__(self, data: bytes, pos: int = 0, end: int | None = None):
        self.data, self.pos = data, pos
        self.end = len(data) if end is None else end

    def byte(self) -> int:
        if self.pos >= self.end:
            raise _IonError("end of data")
        b = self.data[self.pos]
        self.pos += 1
        return b

    def take(self, n: int) -> bytes:
        if n < 0 or self.pos + n > self.end:
            raise _IonError("value runs past the end")
        out = self.data[self.pos:self.pos + n]
        self.pos += n
        return out

    def varuint(self) -> int:
        value = 0
        for _ in range(10):
            b = self.byte()
            value = (value << 7) | (b & 0x7F)
            if b & 0x80:
                return value
        raise _IonError("bad VarUInt")

    def length(self, nibble: int) -> int:
        return self.varuint() if nibble == 0x0E else nibble

    def value(self, depth: int = 0):
        """Next value; raises _IonError at the end or on bad data. Returns _SKIP for NOP pads."""
        if depth > 64:
            raise _IonError("too deep")
        d = self.byte()
        t, nib = d >> 4, d & 0x0F
        if d == 0xE0:                                   # version marker
            if self.take(3) != BVM[1:]:
                raise _IonError("bad version marker")
            return _SKIP
        if nib == 0x0F and t not in (0xE,):             # typed null
            return None
        if t == 0x0:                                    # NOP padding
            self.take(self.length(nib))
            return _SKIP
        if t == 0x1:                                    # bool
            return None
        if t == 0xE:                                    # annotation wrapper
            n = self.length(nib)
            end = self.pos + n
            n = self.varuint()
            self.pos += n                               # skip the annotation symbols
            if self.pos > end or end > self.end:
                raise _IonError("bad annotation wrapper")
            v = self.value(depth + 1)
            self.pos = end
            return v
        if t == 0xD:                                    # struct
            n = self.varuint() if nib == 1 else self.length(nib)
            end = self.pos + n
            if end > self.end:
                raise _IonError("struct runs past the end")
            fields = []
            while self.pos < end:
                sid = self.varuint()
                v = self.value(depth + 1)
                if v is not _SKIP:
                    fields.append((sid, v))
            if self.pos != end:
                raise _IonError("struct length mismatch")
            return fields
        n = self.length(nib)
        if t in (0xB, 0xC):                             # list, sexp
            end = self.pos + n
            if end > self.end:
                raise _IonError("list runs past the end")
            items = []
            while self.pos < end:
                v = self.value(depth + 1)
                if v is not _SKIP:
                    items.append(v)
            if self.pos != end:
                raise _IonError("list length mismatch")
            return items
        raw = self.take(n)
        if t == 0x8:
            return raw.decode("utf-8", "replace")
        if t == 0x7:
            return Sym(int.from_bytes(raw, "big"))
        if t in (0x9, 0xA):
            return raw
        if t == 0xF:
            raise _IonError("reserved type")
        return None                                     # ints, floats, decimals, timestamps


_SKIP = object()


def ion_values(data: bytes, start: int = 0, limit: int = 10_000) -> list:
    """Top-level values from `start` until the data ends or stops being Ion."""
    r = _Reader(data, start)
    out = []
    while r.pos < r.end and len(out) < limit:
        try:
            v = r.value()
        except (_IonError, RecursionError):
            break
        if v is not _SKIP:
            out.append(v)
    return out


# ---- finding the Ion in each kind of container ----------------------------------------------

def unwrap_fingerprints(data: bytes) -> bytes:
    """Take out the 1 KB records a relational container has at 1 KB and then every MB."""
    off = FINGERPRINT_LEN
    if data[off:off + 4] != FINGERPRINT:
        return data
    out = bytearray(data)
    while len(out) >= off + FINGERPRINT_LEN and out[off:off + 4] == FINGERPRINT:
        del out[off:off + FINGERPRINT_LEN]
        off += FINGERPRINT_STRIDE
    return bytes(out)


def _plain_pages(data: bytes) -> bytes:
    """An envelope's unencrypted pages, expanded. Encrypted pages (with an IV) are skipped."""
    out = bytearray()

    def walk(v):
        if isinstance(v, list) and v and isinstance(v[0], tuple):          # struct
            blobs = [x for _sid, x in v if isinstance(x, bytes)]
            if len(blobs) == 1 and blobs[0][:2] == PAGE_PREFIX:
                try:
                    out.extend(lzma.LZMADecompressor(format=lzma.FORMAT_ALONE).decompress(blobs[0][1:]))
                except lzma.LZMAError:
                    pass
            for _sid, x in v:
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    for v in ion_values(data, len(ENVELOPE_MAGIC)):
        walk(v)
    return bytes(out)


def _fragments(data: bytes) -> list[bytes]:
    image = unwrap_fingerprints(data)
    if not image.startswith(SQLITE_MAGIC):
        return []
    con = sqlite3.connect(":memory:")
    try:
        con.deserialize(image)
        rows = con.execute("SELECT payload_value FROM fragments "
                           "WHERE length(payload_value) <= ?", (MAX_PAYLOAD,)).fetchall()
    except (sqlite3.Error, AttributeError):
        return []
    finally:
        con.close()
    return [bytes(r[0]) for r in rows if isinstance(r[0], (bytes, memoryview))]


def ion_in(data: bytes, depth: int = 0) -> list:
    """Every Ion value we can read in one file or payload, without any key."""
    if depth > 3 or not data:
        return []
    if data.startswith(ENVELOPE_MAGIC):
        return ion_in(_plain_pages(data), depth + 1)
    if data.startswith(SQLITE_MAGIC):
        out = []
        for payload in _fragments(data):
            out += ion_in(payload, depth + 1)
        return out
    out = []
    if data.startswith(BVM):
        out += ion_values(data)
    # CONT containers (and pages that hold them): each entity is an Ion stream.
    pos = data.find(BVM, 1)
    while pos >= 0:
        out += ion_values(data, pos)
        pos = data.find(BVM, pos + 4)
    return out


# ---- metadata ---------------------------------------------------------------------------------

def _pairs(v, under_title: bool, out: list):
    """Collect (key, value, in_kindle_title_metadata) from {key: str, value: str} structs."""
    if isinstance(v, list) and v and all(isinstance(x, tuple) and len(x) == 2 for x in v):
        strings = [x for _sid, x in v if isinstance(x, str)]
        here = under_title or "kindle_title_metadata" in strings
        if len(v) == 2 and len(strings) == 2:
            a, b = strings
            if a.lower() in _KEYS and b.lower() not in _KEYS:
                out.append((a.lower(), b, here))
            elif b.lower() in _KEYS and a.lower() not in _KEYS:
                out.append((b.lower(), a, here))
        for _sid, x in v:
            _pairs(x, here, out)
    elif isinstance(v, list):
        for x in v:
            _pairs(x, under_title, out)


def metadata_from(values: list) -> dict:
    pairs: list = []
    for v in values:
        _pairs(v, False, pairs)
    if any(here for _k, _v, here in pairs):
        pairs = [p for p in pairs if p[2]]
    title = next((val.strip() for k, val, _h in pairs if k == "title" and val.strip()), "")
    authors = []
    for k, val, _h in pairs:
        if k == "author" and val.strip() and val.strip() not in authors:
            authors.append(val.strip())
    out = {}
    if title:
        out["title"] = title
    if authors:
        out["authors"] = authors
    return out


def _read(path: Path) -> bytes:
    try:
        if path.stat().st_size > MAX_FILE:
            return b""
        return path.read_bytes()
    except OSError:
        return b""


def read(path: Path) -> dict:
    """{"title": ..., "authors": [...]} from a KFX book's unencrypted parts; {} if none found.

    For a book in a Kindle folder the small sidecars (`.md`) are read first, then the book
    file itself. For a .kfx-zip, its members the same way.
    """
    name = path.name.lower()
    if name.endswith(".kfx-zip") or (path.suffix.lower() == ".zip"):
        try:
            with zipfile.ZipFile(path) as z:
                infos = sorted((i for i in z.infolist() if not i.is_dir() and i.file_size <= MAX_FILE),
                               key=lambda i: (not i.filename.lower().endswith(".md"), i.file_size))
                for info in infos:
                    meta = metadata_from(ion_in(z.read(info)))
                    if meta.get("title"):
                        return meta
        except (zipfile.BadZipFile, OSError):
            return {}
        return {}
    folder = path.parent
    stem = path.name.split(".")[0]
    sidecars = sorted(p for p in folder.glob(f"{stem}*.md") if p.is_file()) if folder.is_dir() else []
    for p in [*sidecars, path]:
        meta = metadata_from(ion_in(_read(p)))
        if meta.get("title"):
            return meta
    return {}


# ---- Kindle's own library list ---------------------------------------------------------------

def library_files() -> list[Path]:
    """Where Kindle for PC/Mac keeps KindleSyncMetadataCache.xml, when it does."""
    out: list[Path] = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        out.append(Path(local) / "Amazon" / "Kindle" / "Cache" / "KindleSyncMetadataCache.xml")
        for pkg in (Path(local) / "Packages").glob("AMZNKindle.AmazonKindleReadingApp_*"):
            state = pkg / "LocalState"
            out += sorted(state.glob("KindleSyncMetadataCache.xml"))
            out += sorted(state.glob("*/KindleSyncMetadataCache.xml"))
            out += sorted(state.glob("*/*/KindleSyncMetadataCache.xml"))
    out.append(Path.home() / "Library/Containers/com.amazon.Kindle/Data/Library/Application Support/"
                             "Kindle/Cache/KindleSyncMetadataCache.xml")
    return [p for p in out if p.is_file()]


_library_cache: dict[str, tuple[float, dict]] = {}


def parse_library(path: Path) -> dict[str, dict]:
    """ASIN -> {"title", "authors"} from a KindleSyncMetadataCache.xml."""
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    hit = _library_cache.get(str(path))
    if hit and hit[0] == mtime:
        return hit[1]
    books: dict[str, dict] = {}
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return {}
    for meta in root.iter("meta_data"):
        asin = (meta.findtext("ASIN") or "").strip()
        title = (meta.findtext("title") or "").strip()
        if not asin or not title:
            continue
        authors = [a.text.strip() for a in meta.iter("author") if a.text and a.text.strip()]
        books[asin] = {"title": title, "authors": authors}
    _library_cache[str(path)] = (mtime, books)
    return books


def from_library(asin: str) -> dict:
    if not asin:
        return {}
    for f in library_files():
        hit = parse_library(f).get(asin)
        if hit:
            return dict(hit)
    return {}
