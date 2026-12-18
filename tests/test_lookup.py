"""Looking titles up on Amazon by ASIN with (a fake) fetch-ebook-metadata."""
import json

from bookhopper import calibre
from bookhopper.models import DONE
from tests.test_gui import make_window, wait_until

OPF = """Searching...
<?xml version='1.0' encoding='utf-8'?>
<package xmlns="http://www.idpf.org/2007/opf" unique-identifier="uuid_id" version="2.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
    <dc:identifier opf:scheme="calibre" id="calibre_id">1</dc:identifier>
    <dc:title>Dune</dc:title>
    <dc:creator opf:file-as="Herbert, Frank" opf:role="aut">Frank Herbert</dc:creator>
    <dc:creator opf:role="trl">Not An Author</dc:creator>
    <dc:identifier opf:scheme="AMAZON">B00B7NPRY8</dc:identifier>
  </metadata>
</package>
"""


def test_lookup_args_and_opf():
    assert calibre.lookup_args("B00B7NPRY8") == [
        "-I", "amazon:B00B7NPRY8", "-p", "Amazon.com", "-o", "-d", "30"]
    assert calibre.parse_opf(OPF) == {"title": "Dune", "authors": ["Frank Herbert"]}
    assert calibre.parse_opf("No results found") == {}
    assert calibre.parse_opf("<package><broken") == {}
    assert calibre.parse_opf(OPF.replace(">Dune<", ">Unknown<")) == {}


def kindle(tmp_path, *asins):
    for a in asins:
        d = tmp_path / "kindle" / f"{a}_EBOK"
        d.mkdir(parents=True)
        (d / f"{a}_EBOK.azw").write_bytes(b"LOCKED" + b"words " * 300)
        (d / f"{a}_EBOK.voucher").write_bytes(b"v")


def logged(w) -> str:
    return w.log_view.toPlainText()


def test_scan_looks_up_books_that_only_have_their_id(app, tmp_path):
    kindle(tmp_path, "B00LOOK001", "B00NONE001")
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
    assert "looking up 2 titles on Amazon" in log
    assert "B00LOOK001 → The Looked-Up Book by Ada Lookup & Bo Second" in log
    assert "B00NONE001: no title found on Amazon (No results found)" in log
    # Running it imports under the looked-up title.
    w.model.set_checked([none], False)
    w.run_checked()
    wait_until(lambda: not w.manager.running)
    assert look.status == DONE, look.message
    db = json.loads((tmp_path / "lib" / "db.json").read_text())
    rec = db["books"][str(look.book_id)]
    assert (rec["title"], rec["authors"]) == ("The Looked-Up Book", "Ada Lookup & Bo Second")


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
    w.tools["fetch-ebook-metadata"] = None
    w.look_up([book])
    assert "fetch-ebook-metadata wasn't found" in logged(w)
    w.close()
