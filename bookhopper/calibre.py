"""Finding Calibre's command-line tools and reading what they print."""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

TOOLS = ("calibredb", "ebook-convert", "ebook-meta", "calibre-customize", "fetch-ebook-metadata")


def install_dirs() -> list[str]:
    if sys.platform == "win32":
        return [r"C:\Program Files\Calibre2", r"C:\Program Files (x86)\Calibre2"]
    if sys.platform == "darwin":
        return ["/Applications/calibre.app/Contents/MacOS"]
    return ["/opt/calibre", "/usr/bin", "/usr/local/bin"]


def find_tools(bin_dir: str = "") -> dict[str, str | None]:
    """Map each tool name to its full path, or None when it can't be found."""
    found: dict[str, str | None] = {}
    for name in TOOLS:
        path = None
        if bin_dir:
            path = shutil.which(name, path=bin_dir)
        if not path:
            path = shutil.which(name)
        if not path:
            for d in install_dirs():
                path = shutil.which(name, path=d)
                if path:
                    break
        found[name] = path
    return found


_ADDED = re.compile(r"Added book ids?:\s*([\d,\s]+)", re.IGNORECASE)


def parse_added_ids(out: str) -> list[int]:
    m = _ADDED.search(out)
    if not m:
        return []
    return [int(x) for x in re.findall(r"\d+", m.group(1))]


def already_exists(out: str) -> bool:
    return "already exist" in out.lower()


_PROGRESS = re.compile(r"^\s*(\d{1,3})%\s")


def parse_progress(line: str) -> int | None:
    """ebook-convert reports progress as lines like `34% Converting input to HTML...`."""
    m = _PROGRESS.match(line)
    if not m:
        return None
    return max(0, min(100, int(m.group(1))))


def is_drm_error(out: str) -> bool:
    low = out.lower()
    return "drmerror" in low or "locked by drm" in low or "has drm" in low


def is_library_locked(out: str) -> bool:
    return "another calibre program" in out.lower()


def parse_list_record(out: str) -> dict:
    """First record from `calibredb list --for-machine`."""
    start = out.find("[")
    if start < 0:
        return {}
    try:
        data = json.loads(out[start:])
    except ValueError:
        return {}
    return data[0] if data else {}


def parse_ebook_meta(out: str) -> dict:
    """Read the `Key : value` lines `ebook-meta FILE` prints."""
    meta: dict = {}
    for line in out.splitlines():
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        key, val = key.strip().lower(), val.strip()
        if key == "title":
            meta["title"] = val
        elif key.startswith("author"):
            meta["authors"] = re.sub(r"\s*\[[^\]]*\]$", "", val)
        elif key == "tags":
            meta["tags"] = [t.strip() for t in val.split(",") if t.strip()]
        elif key == "series":
            m = re.match(r"(.*?)\s*#([\d.]+)$", val)
            if m:
                meta["series"], meta["series_index"] = m.group(1), float(m.group(2))
            else:
                meta["series"] = val
    return meta


def first_author(authors) -> str:
    if isinstance(authors, list):
        return authors[0] if authors else ""
    return (authors or "").split(" & ")[0].strip()


# ---- output file names -------------------------------------------------------

_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_component(text: str, limit: int = 120) -> str:
    text = _BAD.sub("_", str(text)).strip().rstrip(". ")
    return text[:limit].rstrip(". ") or "_"


def _fmt_index(v) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return ""
    return str(int(f)) if f == int(f) else f"{f:g}"


def render_template(template: str, *, title: str, author: str, ext: str,
                    series: str = "", series_index=None) -> Path:
    """Render a name template such as `{author}/{series} {series_index} - {title}.{ext}`.

    Empty fields drop out cleanly, so a book with no series becomes `Author/Title.epub`.
    """
    values = {
        "title": safe_component(title or "Untitled"),
        "author": safe_component(author or "Unknown"),
        "series": safe_component(series) if series else "",
        "series_index": _fmt_index(series_index) if series else "",
        "ext": ext.lower(),
    }
    parts = []
    for comp in template.replace("\\", "/").split("/"):
        try:
            s = comp.format_map(_Blank(values))
        except (ValueError, IndexError):
            s = comp
        s = re.sub(r"\s{2,}", " ", s)
        s = re.sub(r"^[\s\-–_]+", "", s)
        s = re.sub(r"[\s\-–_]+(\.[A-Za-z0-9]+)$", r"\1", s)
        s = s.strip()
        if s and s not in (".", ".."):
            parts.append(s)
    if not parts:
        parts = [f"{values['title']}.{values['ext']}"]
    return Path(*parts)


class _Blank(dict):
    def __missing__(self, key):
        return ""


# ---- looking a book up online ----------------------------------------------------------------
# fetch-ebook-metadata is Calibre's "Download metadata" on the command line. With an amazon:
# identifier its Amazon.com source searches amazon.com for the ASIN (amazon_uk:, amazon_de: and
# so on would search other stores).
AMAZON_SOURCE = "Amazon.com"
LOOKUP_TIMEOUT = 30


def lookup_args(asin: str, timeout: int = LOOKUP_TIMEOUT) -> list[str]:
    return ["-I", f"amazon:{asin}", "-p", AMAZON_SOURCE, "-o", "-d", str(timeout)]


_DC = "{http://purl.org/dc/elements/1.1/}"


def parse_opf(out: str) -> dict:
    """Title and authors from the OPF `fetch-ebook-metadata -o` prints; {} if there is none."""
    import xml.etree.ElementTree as ET
    start = min((i for i in (out.find("<?xml"), out.find("<package")) if i >= 0), default=-1)
    end = out.rfind("</package>")
    if start < 0 or end < 0:
        return {}
    try:
        root = ET.fromstring(out[start:end + len("</package>")].encode("utf-8"))
    except ET.ParseError:
        return {}
    title = (root.findtext(f".//{_DC}title") or "").strip()
    authors = [a.text.strip() for a in root.iter(f"{_DC}creator")
               if a.text and a.text.strip() and a.get("{http://www.idpf.org/2007/opf}role", "aut") == "aut"]
    if not title or title.lower() == "unknown":
        return {}
    return {"title": title, "authors": authors}
