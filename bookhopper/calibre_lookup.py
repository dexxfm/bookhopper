"""Runs inside Calibre: calibre-debug --run-without-debug calibre_lookup.py ASIN [ASIN ...]

Looks each ASIN up with Calibre's Amazon.com metadata source, all in this one process. Since
Calibre 9.17 that source fetches pages with a hidden browser that belongs to the process that
started it, so one process for every book starts the browser once instead of once per book.

Prints one line per book as soon as it is done:
    BOOKHOPPER {"asin": "...", "title": "...", "authors": [...]}
    BOOKHOPPER {"asin": "...", "error": "..."}
The time limit per book, in seconds, comes from BOOKHOPPER_LOOKUP_TIMEOUT (default 60).

This file must not import Bookhopper: it runs in Calibre's own Python.
"""
import json
import os
import re
import sys
from io import BytesIO
from threading import Event

PREFIX = "BOOKHOPPER "
SOURCE = "Amazon.com"
_ERRORS = re.compile(r"blocked|sign in|failed|error|timed out|captcha", re.I)


def emit(data):
    sys.stdout.write(PREFIX + json.dumps(data) + "\n")
    sys.stdout.flush()


def why_not(log_text):
    """The most telling line of Calibre's log for a book it didn't find."""
    lines = [x.strip() for x in log_text.splitlines() if x.strip()]
    errors = [x for x in lines if _ERRORS.search(x) and not x.startswith("Traceback")]
    return (errors[-1] if errors else "No results found")[:200]


def main(asins):
    from calibre.ebooks.metadata.sources.base import create_log
    from calibre.ebooks.metadata.sources.identify import identify
    try:
        # What fetch-ebook-metadata does first: get the newest version of the sources
        from calibre.ebooks.metadata.sources.update import patch_plugins
        patch_plugins()
    except Exception:
        pass
    try:
        timeout = int(os.environ.get("BOOKHOPPER_LOOKUP_TIMEOUT", "60"))
    except ValueError:
        timeout = 60
    abort = Event()
    for asin in asins:
        buf = BytesIO()
        log = create_log(buf)
        try:
            results = identify(log, abort, identifiers={"amazon": asin}, timeout=timeout,
                               allowed_plugins=frozenset([SOURCE]))
        except Exception as e:
            emit({"asin": asin, "error": "%s: %s" % (type(e).__name__, e)})
            continue
        found = results[0] if results else None
        if found is not None and found.title and not found.is_null("title"):
            emit({"asin": asin, "title": found.title, "authors": list(found.authors or [])})
        else:
            emit({"asin": asin, "error": why_not(buf.getvalue().decode("utf-8", "replace"))})


if __name__ == "__main__":
    main([a for a in sys.argv[1:] if a.strip()])
