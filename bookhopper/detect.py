"""Finding books on disk, sniffing their format and DRM, and telling comics from books."""
from __future__ import annotations

import re
import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import kfxmeta

# Files that can be a book. `.azw.res`, `.md`, `.voucher` etc. are Kindle sidecars.
BOOK_EXTS = {".kfx", ".kfx-zip", ".azw", ".azw3", ".azw4", ".mobi", ".prc", ".epub", ".cbz"}
FORMAT_PREFERENCE = [".kfx-zip", ".kfx", ".azw", ".azw3", ".azw4", ".mobi", ".prc", ".epub", ".cbz"]
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".jxr"}

_ASIN = re.compile(r"\b(B[0-9A-Z]{9})")


@dataclass
class Found:
    path: Path
    title: str
    asin: str
    fmt: str          # KFX, KFX-ZIP, AZW3, MOBI, EPUB, ...
    drm: str          # present | none | unknown
    author: str = ""


def suffix(path: Path) -> str:
    name = path.name.lower()
    return ".kfx-zip" if name.endswith(".kfx-zip") else path.suffix.lower()


def is_book_file(path: Path) -> bool:
    return path.is_file() and suffix(path) in BOOK_EXTS


def pick_main_file(folder: Path) -> Path | None:
    """Kindle for PC/Mac keeps each book in a folder such as `B00ABC1234_EBOK/`."""
    files = [p for p in folder.iterdir() if is_book_file(p)]
    if not files:
        return None
    same_name = [p for p in files if p.stem == folder.name]
    if same_name:
        files = same_name
    files.sort(key=lambda p: (FORMAT_PREFERENCE.index(suffix(p)), -p.stat().st_size))
    return files[0]


def looks_like_id(title: str, asin: str = "") -> bool:
    """True when a "title" is just the book's Amazon ID or file name, like B00ABC1234_EBOK."""
    t = (title or "").strip()
    if not t:
        return True
    if asin and t.upper().startswith(asin):
        return not t[len(asin):].strip(" _-").upper() or \
            t[len(asin):].strip(" _-").upper() in ("EBOK", "EBSP", "PDOC", "SAMPLE")
    return bool(re.fullmatch(r"B[0-9A-Z]{9}([ _-](EBOK|EBSP|PDOC|sample))?", t, re.IGNORECASE))


def inspect(path: Path) -> Found:
    fmt, drm, title = sniff(path)
    asin_m = _ASIN.search(path.parent.name) or _ASIN.search(path.name)
    asin = asin_m.group(1) if asin_m else ""
    author = ""
    if looks_like_id(title, asin):
        # KFX keeps no title in its header, and some headers only hold the ID:
        # ask Kindle's library list, then (for KFX) the book's own metadata.
        meta = kfxmeta.from_library(asin) or (kfxmeta.read(path) if fmt.startswith("KFX") else {})
        if meta.get("title"):
            title = meta["title"]
            author = " & ".join(meta.get("authors") or [])
    if not title:
        stem = path.name[: -len(suffix(path))] if suffix(path) else path.stem
        title = asin if asin and _ASIN.fullmatch(stem.split("_")[0]) else stem.replace("_", " ")
    if drm == "unknown" and any(path.parent.glob("*.voucher")):
        drm = "present"
    return Found(path=path, title=title, asin=asin, fmt=fmt, drm=drm, author=author)


def scan(source: Path) -> list[Found]:
    """Every book in a folder: book folders one level down, plus loose book files."""
    out: list[Found] = []
    if not source.is_dir():
        return out
    for entry in sorted(source.iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            main = pick_main_file(entry)
            if main:
                out.append(inspect(main))
        elif is_book_file(entry):
            out.append(inspect(entry))
    return out


def collect(paths: list[Path]) -> list[Found]:
    """Turn dropped files and folders into books."""
    out: list[Found] = []
    for p in paths:
        if p.is_dir():
            main = pick_main_file(p)
            out.extend([inspect(main)] if main else scan(p))
        elif is_book_file(p):
            out.append(inspect(p))
    return out


# ---- format, DRM and title sniffing -----------------------------------------

def sniff(path: Path) -> tuple[str, str, str]:
    """Return (format, drm, title) from the file's own bytes."""
    ext = suffix(path)
    try:
        with path.open("rb") as f:
            head = f.read(4096)
    except OSError:
        return ext.lstrip(".").upper(), "unknown", ""
    if head.startswith(b"\xeaDRMION\xee"):
        return "KFX", "present", ""
    if head.startswith(b"CONT"):
        return "KFX", "unknown", ""
    if head.startswith(kfxmeta.SQLITE_MAGIC):
        # Newer Kindle downloads: a SQLite "relational container" of KFX fragments.
        return "KFX", "unknown", ""
    if head.startswith(b"PK"):
        return ext.lstrip(".").upper() or "ZIP", _zip_drm(path), ""
    if head[60:68] in (b"BOOKMOBI", b"TEXtREAd"):
        return _mobi_info(path, ext)
    return ext.lstrip(".").upper(), "unknown", ""


def _zip_drm(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
    except (zipfile.BadZipFile, OSError):
        return "unknown"
    if "META-INF/encryption.xml" in names or "META-INF/rights.xml" in names:
        return "present"
    if any(n.endswith(".voucher") for n in names):
        return "unknown"
    return "none"


def _mobi_info(path: Path, ext: str) -> tuple[str, str, str]:
    fmt = {".azw3": "AZW3", ".azw4": "AZW4", ".azw": "AZW", ".prc": "PRC"}.get(ext, "MOBI")
    try:
        with path.open("rb") as f:
            data = f.read(1_000_000)
        rec0 = struct.unpack(">I", data[78:82])[0]
        encryption = struct.unpack(">H", data[rec0 + 12: rec0 + 14])[0]
        name_off, name_len = struct.unpack(">II", data[rec0 + 0x54: rec0 + 0x5C])
        title = data[rec0 + name_off: rec0 + name_off + name_len].decode("utf-8", "replace")
        version = struct.unpack(">I", data[rec0 + 0x24: rec0 + 0x28])[0]
        if version >= 8 and fmt in ("MOBI", "AZW"):
            fmt = "AZW3"
    except (struct.error, OSError, IndexError):
        return fmt, "unknown", ""
    return fmt, ("present" if encryption else "none"), title.strip()


# ---- comic or book? ----------------------------------------------------------

def keyword_hit(meta: dict, keywords: list[str]) -> str | None:
    hay = " ".join([
        str(meta.get("title", "")),
        str(meta.get("series", "") or ""),
        " ".join(meta.get("tags") or []),
    ]).lower()
    for kw in keywords:
        if kw and re.search(r"\b" + re.escape(kw.lower()) + r"\b", hay):
            return kw
    return None


def image_stats(path: Path, limit: int = 600_000_000) -> tuple[int, int, int]:
    """(image_bytes, image_count, total_bytes) for a book file.

    Zip-based books count image members. Other containers (KFX, AZW3) are scanned for
    embedded JPEG and PNG data, which is how Kindle stores comic pages.
    """
    if zipfile.is_zipfile(path):
        img = count = total = 0
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                total += info.file_size
                if Path(info.filename).suffix.lower() in IMAGE_EXTS:
                    img += info.file_size
                    count += 1
                elif info.file_size and suffix(Path(info.filename)) not in (".xhtml", ".html", ".css", ".opf", ".ncx", ".xml"):
                    i, c = _embedded_images(z.read(info)[:limit])
                    img, count = img + i, count + c
        return img, count, total
    with path.open("rb") as f:
        data = f.read(limit)
    i, c = _embedded_images(data)
    return i, c, len(data)


def _embedded_images(data: bytes) -> tuple[int, int]:
    img = count = 0
    pos = 0
    while True:
        start = data.find(b"\xff\xd8\xff", pos)
        if start < 0:
            break
        end = data.find(b"\xff\xd9", start + 3)
        if end < 0:
            break
        size = end + 2 - start
        if size > 2048:
            img += size
            count += 1
        pos = end + 2
    pos = 0
    while True:
        start = data.find(b"\x89PNG\r\n\x1a\n", pos)
        if start < 0:
            break
        end = data.find(b"IEND", start)
        if end < 0:
            break
        size = end + 8 - start
        if size > 2048:
            img += size
            count += 1
        pos = end + 8
    return img, count


def classify(path: Path, meta: dict, keywords: list[str], ratio: float = 0.85) -> tuple[str, str]:
    """Return ("comic" | "book", reason)."""
    kw = keyword_hit(meta, keywords)
    if kw:
        return "comic", f'tag, series or title mentions "{kw}"'
    try:
        img, count, total = image_stats(path)
    except (OSError, zipfile.BadZipFile) as e:
        return "book", f"could not read file for image check ({e})"
    if total and count >= 10 and img / total >= ratio:
        return "comic", f"{count} images make up {img / total:.0%} of the file"
    share = f"{img / total:.0%}" if total else "0%"
    return "book", f"images are {share} of the file ({count} found)"
