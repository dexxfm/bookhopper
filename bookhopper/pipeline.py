"""What happens to one book, written as a generator.

The plan yields `Cmd` (run a Calibre tool), `Call` (run Python work off the UI thread)
and events (`Stage`, `Update`, `Log`). The runner sends back a `Result` for each `Cmd`
and the return value of each `Call`. Keeping the plan free of Qt makes every path
testable by feeding it fake results.

Paths through the pipeline:

  Remove DRM on   calibredb add (DeDRM decrypts on import) -> ebook-convert the stored
                  file -> calibredb add_format. With "Add to Calibre" off, the import
                  goes to a scratch library that is thrown away.
  Remove DRM off  ebook-convert the file as it is (you removed DRM yourself) ->
                  calibredb add the result.
"""
from __future__ import annotations

import shlex
import shutil
import tempfile
from pathlib import Path

from . import calibre, detect
from .config import Settings, cbz_args, expand
from .models import (ADD, ATTENTION, CONVERT, DEDRM, DONE, FAILED, IMPORT, Book, Call, Cmd,
                     JobError, Log, Stage, Update)


def place_file(src: Path, dest: Path) -> Path:
    """Move src to dest without overwriting: `Title.epub` becomes `Title (2).epub`."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    final, n = dest, 2
    while final.exists():
        stem = dest.name[: -len(dest.suffix)] if dest.suffix else dest.name
        final = dest.with_name(f"{stem} ({n}){dest.suffix}")
        n += 1
    shutil.move(str(src), str(final))
    return final


def _db(lib: str, *args: str) -> Cmd:
    return Cmd("calibredb", [*args, "--with-library", lib], lock=lib)


def _check_db(r, what: str) -> None:
    if calibre.is_library_locked(r.out):
        raise JobError(ATTENTION, "Calibre has this library open. Close Calibre (or pick "
                                  "another library) and run again.")
    if r.code != 0:
        raise JobError(FAILED, f"{what} failed (exit {r.code})")


def plan(book: Book, s: Settings, scratch_library: str):
    lib = s.library if s.add_to_library else scratch_library
    source = book.path
    convert_input = source
    stored_fmt = ""
    imported = False

    # 1-2. Import, and let DeDRM remove the DRM on the way in -------------------
    yield Stage(IMPORT, "running")
    if s.remove_drm:
        yield Stage(DEDRM, "running")
        r = yield _db(lib, "add", str(source))
        _check_db(r, "calibredb add")
        ids = calibre.parse_added_ids(r.out)
        if not ids:
            if calibre.already_exists(r.out):
                raise JobError(ATTENTION, "Already in this Calibre library. Remove it there, "
                                          "or turn off “Add to Calibre library”.")
            raise JobError(FAILED, "calibredb add did not report a new book id")
        book_id = ids[0]
        imported = True
        yield Update({"book_id": book_id})
        r = yield _db(lib, "list", "--for-machine", "--fields",
                      "title,authors,tags,series,series_index,formats",
                      "--search", f"id:{book_id}")
        _check_db(r, "calibredb list")
        rec = calibre.parse_list_record(r.out)
        formats = [Path(p) for p in rec.get("formats") or []]
        if not formats:
            raise JobError(FAILED, "Calibre stored the book without a file")
        convert_input = formats[0]
        stored_fmt = detect.suffix(convert_input).lstrip(".").upper()
        title, author = rec.get("title") or book.title, calibre.first_author(rec.get("authors"))
        if detect.looks_like_id(title, book.asin) and not detect.looks_like_id(book.title, book.asin):
            # Calibre couldn't read the title (it used the file name); we found it while scanning.
            title, author = book.title, book.author or author
            fields = ["--field", f"title:{title}"]
            if book.author:
                fields += ["--field", f"authors:{book.author}"]
            r = yield _db(lib, "set_metadata", str(book_id), *fields)
            _check_db(r, "calibredb set_metadata")
            yield Log(f"Calibre stored #{book_id} as {rec.get('title')!r}; set the title to {title!r}")
        yield Update({
            "title": title,
            "author": author,
            "tags": rec.get("tags") or [],
            "series": rec.get("series") or "",
            "series_index": rec.get("series_index"),
        })
        yield Stage(IMPORT, "done", f"Calibre book #{book_id}, stored as {stored_fmt}")
        yield Stage(DEDRM, "done", "DeDRM ran on import")
    else:
        r = yield Cmd("ebook-meta", [str(source)])
        if r.code == 0:
            meta = calibre.parse_ebook_meta(r.out)
            if detect.looks_like_id(meta.get("title") or "", book.asin):
                meta["title"] = None        # keep the title found while scanning
            yield Update({k: v for k, v in {
                "title": meta.get("title"),
                "author": calibre.first_author(meta.get("authors")),
                "tags": meta.get("tags"),
                "series": meta.get("series"),
                "series_index": meta.get("series_index"),
            }.items() if v})
        yield Stage(IMPORT, "done", "Read metadata")
        yield Stage(DEDRM, "skipped", "Turned off: using the file as it is")

    if not s.convert:
        yield Stage(CONVERT, "skipped", "Turned off")
        if not imported and s.add_to_library:
            yield Stage(ADD, "running")
            r = yield _db(lib, "add", str(source))
            _check_db(r, "calibredb add")
            yield Stage(ADD, "done")
        else:
            yield Stage(ADD, "done" if imported and s.add_to_library else "skipped")
        return DONE

    # 3. Convert ---------------------------------------------------------------
    fmt = book.output_override or s.output_mode
    if fmt == "auto":
        kind, reason = yield Call(detect.classify, (convert_input, book.meta(),
                                                    s.comic_keywords, s.comic_image_ratio))
        yield Update({"kind": kind, "kind_reason": reason})
        yield Log(f"{kind}: {reason}")
        fmt = "cbz" if kind == "comic" else "epub"
    yield Update({"output_fmt": fmt})

    yield Stage(CONVERT, "running", f"{stored_fmt or book.source_fmt} → {fmt.upper()}")
    staging = Path(tempfile.mkdtemp(prefix="bookhopper-"))
    try:
        out = staging / f"{calibre.safe_component(book.title, 80)}.{fmt}"
        if fmt == "cbz":
            extra = cbz_args(s, book.cbz_options) + shlex.split(s.cbz_options)
        else:
            extra = shlex.split(s.epub_options)
        r = yield Cmd("ebook-convert", [str(convert_input), str(out), *extra], progress=True)
        if r.code != 0 or not out.exists():
            if calibre.is_drm_error(r.out):
                yield Stage(DEDRM, "failed", "DRM is still there")
                yield Update({"drm": "failed"})
                if imported:
                    # Take the still-locked copy back out so a retry imports it fresh.
                    yield Log(f"removing locked copy #{book.book_id} from the library", "warn")
                    yield _db(lib, "remove", str(book.book_id))
                raise JobError(ATTENTION, "DRM still present. Add the right key to the DeDRM "
                                          "plugin in Calibre, then run again.")
            if fmt == "cbz" and r.code != 0:
                raise JobError(FAILED, f"CBZ conversion failed (exit {r.code}). Is the "
                                       f"“{s.cbz_plugin_name}” plugin installed?")
            raise JobError(FAILED, f"ebook-convert failed (exit {r.code})")
        if book.drm == "present" and s.remove_drm:
            yield Update({"drm": "removed"})
        yield Stage(CONVERT, "done", f"{fmt.upper()} written")

        # 4. Add to Calibre / save a copy --------------------------------------
        result = out
        if s.save_copy or not s.add_to_library:
            rel = calibre.render_template(s.name_template, title=book.title, author=book.author,
                                          ext=fmt, series=book.series,
                                          series_index=book.series_index)
            result = yield Call(place_file, (out, expand(s.output_dir) / rel))
            yield Update({"output_path": result})
            yield Log(f"saved {result}")

        if not s.add_to_library:
            yield Stage(ADD, "skipped", "Turned off")
            return DONE
        yield Stage(ADD, "running")
        if imported:
            r = yield _db(lib, "add_format", str(book.book_id), str(result))
            _check_db(r, "calibredb add_format")
            if not s.keep_originals and stored_fmt and stored_fmt.lower() != fmt:
                r = yield _db(lib, "remove_format", str(book.book_id), stored_fmt)
                _check_db(r, "calibredb remove_format")
            yield Stage(ADD, "done", f"Added {fmt.upper()} to book #{book.book_id}")
        else:
            r = yield _db(lib, "add", str(result))
            _check_db(r, "calibredb add")
            ids = calibre.parse_added_ids(r.out)
            if ids:
                yield Update({"book_id": ids[0]})
                if s.keep_originals:
                    r = yield _db(lib, "add_format", str(ids[0]), str(source))
                    _check_db(r, "calibredb add_format")
            elif calibre.already_exists(r.out):
                raise JobError(ATTENTION, "Converted, but a book with this title is already "
                                          "in the library. The file is in your output folder.")
            yield Stage(ADD, "done", f"Added to {Path(lib).name}")
        return DONE
    finally:
        shutil.rmtree(staging, ignore_errors=True)
