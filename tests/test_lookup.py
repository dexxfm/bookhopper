"""Looking titles up on Amazon by ASIN with (a fake) fetch-ebook-metadata."""
import json

from bookhopper import calibre
from bookhopper.models import DONE
from tests.test_gui import make_window, wait_until

def test_lookup_args_and_lines():
    args = calibre.lookup_args(["B00LOOK001", "B00NONE001"])
    assert args[0] == "--run-without-debug" and args[1].endswith("calibre_lookup.py")
    assert args[2:] == ["B00LOOK001", "B00NONE001"]
    line = 'BOOKHOPPER {"asin": "B1", "title": " Dune ", "authors": ["Frank Herbert", " "]}'
    assert calibre.parse_lookup_line(line) == {"asin": "B1", "title": "Dune", "authors": ["Frank Herbert"]}
    assert calibre.parse_lookup_line('BOOKHOPPER {"asin": "B1", "error": "blocked"}') == {
        "asin": "B1", "error": "blocked"}
    assert calibre.parse_lookup_line('BOOKHOPPER {"asin": "B1"}')["error"] == "No results found"
    for junk in ("", "Server: auto", "BOOKHOPPER {broken", 'BOOKHOPPER {"title": "x"}', "BOOKHOPPER []"):
        assert calibre.parse_lookup_line(junk) is None


def test_why_not():
    from bookhopper.calibre_lookup import why_not
    assert why_not("Server: auto\nSearching Amazon for: B1\n") == "No results found"
    assert why_not("Server: auto\nFailed to use a browser: gone\nDone\n") == "Failed to use a browser: gone"


def kindle(tmp_path, *asins):
    for a in asins:
        d = tmp_path / "kindle" / f"{a}_EBOK"
        d.mkdir(parents=True)
        (d / f"{a}_EBOK.azw").write_bytes(b"LOCKED" + b"words " * 300)
        (d / f"{a}_EBOK.voucher").write_bytes(b"v")


def logged(w) -> str:
    return w.log_view.toPlainText()


def test_scan_looks_up_books_that_only_have_their_id(app, tmp_path, monkeypatch):
    runs = tmp_path / "runs.txt"
    monkeypatch.setenv("BOOKHOPPER_FAKE_RUNS", str(runs))
    kindle(tmp_path, "B00LOOK001", "B00NONE001", "B00BLOCK01")
    w = make_window(tmp_path)
    w.scan()
    by = {b.asin: b for b in w.model.books}
    wait_until(lambda: not w.lookup.busy)
    look, none = by["B00LOOK001"], by["B00NONE001"]
    assert (look.title, look.author) == ("The Looked-Up Book", "Ada Lookup & Bo Second")
    assert not look.title_unknown
    assert none.title == "B00NONE001" and none.title_unknown
    log = logged(w)
    assert "Kindle library list:" in log
    assert "looking up 3 titles on Amazon" in log
    assert "B00BLOCK01: no title found on Amazon (Amazon is asking for a sign in" in log
    # All three in one Calibre process, so its browser starts once.
    assert len(runs.read_text().splitlines()) == 1
    assert "B00LOOK001 → The Looked-Up Book by Ada Lookup & Bo Second" in log
    assert "B00NONE001: no title found on Amazon (No results found)" in log
    # Running it imports under the looked-up title.
    w.model.set_checked([none, by["B00BLOCK01"]], False)
    w.run_checked()
    wait_until(lambda: not w.manager.running)
    assert look.status == DONE, look.message
    db = json.loads((tmp_path / "lib" / "db.json").read_text())
    rec = db["books"][str(look.book_id)]
    assert (rec["title"], rec["authors"]) == ("The Looked-Up Book", "Ada Lookup & Bo Second")
    w.close()

    # A new window remembers the title: no second lookup for it.
    w2 = make_window(tmp_path)
    w2.add_paths([tmp_path / "kindle" / "B00LOOK001_EBOK"])
    assert w2.model.books[0].title == "The Looked-Up Book"
    assert "1 title from earlier Amazon lookups" in logged(w2)
    assert not w2.lookup.busy
    w2.close()


def test_lookup_can_be_turned_off_and_run_from_the_menu(app, tmp_path):
    kindle(tmp_path, "B00LOOK001")
    w = make_window(tmp_path, lookup_titles=False)
    w.scan()
    assert not w.lookup.busy
    book = w.model.books[0]
    assert book.title_unknown and "Look up title on Amazon" in logged(w)
    w.look_up([book])
    wait_until(lambda: not w.lookup.busy)
    assert book.title == "The Looked-Up Book"
    # Without Calibre's tool it says so instead.
    w.tools["calibre-debug"] = None
    w.look_up([book])
    assert "calibre-debug wasn't found" in logged(w)
    w.close()


def test_books_without_an_answer_are_missed_when_calibre_stops(app, tmp_path):
    from bookhopper.lookup import TitleLookup
    from bookhopper.models import Book
    lk = TitleLookup()
    missed = []
    lk.missed.connect(lambda b, why: missed.append((b.asin, why)))
    books = [Book(path=tmp_path / f"{a}.azw", title=a, source_fmt="AZW", asin=a)
             for a in ("B00LOOK001", "B00NONE001")]
    lk.add(books, str(tmp_path / "no-such-calibre-debug"))
    wait_until(lambda: not lk.busy)
    assert [a for a, _ in missed] == ["B00LOOK001", "B00NONE001"]
    assert "couldn't start" in missed[0][1]
    # The same book twice is queued once.
    lk2 = TitleLookup()
    assert lk2.add([books[0], books[0]], str(tmp_path / "nothing")) == 1
    wait_until(lambda: not lk2.busy)
