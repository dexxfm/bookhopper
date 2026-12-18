"""The whole pipeline against a real Calibre install. Skipped when Calibre isn't installed.

Uses its own Calibre settings folder (CALIBRE_CONFIG_DIRECTORY), so your real Calibre's
plugins and libraries are never touched. DeDRM isn't needed: the test books have no DRM.
"""
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QBuffer, QSettings  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402

from bookhopper.calibre import find_tools  # noqa: E402
from bookhopper.config import Settings  # noqa: E402
from bookhopper.main_window import MainWindow  # noqa: E402

from .test_gui import wait_until  # noqa: E402

TOOLS = find_tools()
pytestmark = pytest.mark.skipif(not all(TOOLS.values()), reason="Calibre is not installed")
PLUGIN = Path(__file__).resolve().parents[1] / "calibre-plugin" / "cbz_output"


def jpeg(color: str) -> bytes:
    img = QImage(400, 600, QImage.Format_RGB32)
    img.fill(QColor(color))
    buf = QBuffer()
    buf.open(QBuffer.WriteOnly)
    img.save(buf, "JPEG", 90)
    return bytes(buf.data())


def make_epub(path: Path, title: str, pages: int, tags: list[str]):
    man, spine = [], []
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile '
                   'full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        for i in range(pages):
            body = f'<img src="p{i}.jpg" alt=""/>' if tags else f"<p>Chapter {i}. " + "Words. " * 200 + "</p>"
            z.writestr(f"p{i}.xhtml", '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
                       f"<head><title>{i}</title></head><body>{body}</body></html>")
            man.append(f'<item id="h{i}" href="p{i}.xhtml" media-type="application/xhtml+xml"/>')
            spine.append(f'<itemref idref="h{i}"/>')
            if tags:
                z.writestr(f"p{i}.jpg", jpeg(["#c33", "#3c3", "#33c", "#cc3"][i % 4]))
                man.append(f'<item id="i{i}" href="p{i}.jpg" media-type="image/jpeg"/>')
        subjects = "".join(f"<dc:subject>{t}</dc:subject>" for t in tags)
        z.writestr("content.opf", f'''<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
<dc:title>{title}</dc:title><dc:creator opf:role="aut">Test Author</dc:creator><dc:language>en</dc:language>
<dc:identifier id="id">{title}</dc:identifier>{subjects}</metadata>
<manifest>{"".join(man)}</manifest><spine>{"".join(spine)}</spine></package>''')


def test_pipeline_with_real_calibre(app, tmp_path, monkeypatch):
    cfg = tmp_path / "calibre-config"
    monkeypatch.setenv("CALIBRE_CONFIG_DIRECTORY", str(cfg))
    r = subprocess.run([TOOLS["calibre-customize"], "-b", str(PLUGIN)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    src = tmp_path / "books"
    src.mkdir()
    make_epub(src / "nemo.epub", "Little Nemo", 12, ["Comics"])
    make_epub(src / "moby.epub", "Moby Dick", 3, [])

    store = QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat)
    s = Settings(library=str(tmp_path / "lib"), kindle_dir=str(src), output_dir=str(tmp_path / "out"),
                 cbz_comicinfo=True, cbz_max_height=300)
    store.setValue("settings", s.to_json())
    w = MainWindow(store)
    wait_until(lambda: w.plugin_status.get("cbz") and w.plugin_status["cbz"].checked, 60000)
    assert w.plugin_status["cbz"].installed is not None, w.plugin_status["cbz"]

    w.scan()
    w.run_checked()
    wait_until(lambda: not w.manager.running, 240000)
    by = {b.path.name: b for b in w.model.books}
    nemo, moby = by["nemo.epub"], by["moby.epub"]
    assert nemo.status == "done", (nemo.message, w.log_view.toPlainText()[-3000:])
    assert moby.status == "done", (moby.message, w.log_view.toPlainText()[-3000:])
    assert (nemo.kind, nemo.output_fmt, moby.output_fmt) == ("comic", "cbz", "epub")

    with zipfile.ZipFile(nemo.output_path) as z:
        names = z.namelist()
        page = QImage.fromData(z.read("00.jpg"))
    assert names[:2] == ["00.jpg", "01.jpg"] and len(names) == 13 and names[-1] == "ComicInfo.xml"
    assert (page.width(), page.height()) == (200, 300)    # shrunk to the 300 px max height

    out = subprocess.run([TOOLS["calibredb"], "list", "--for-machine", "--fields", "title,formats",
                          "--with-library", str(tmp_path / "lib")], capture_output=True, text=True).stdout
    formats = {b["title"]: sorted(Path(p).suffix for p in b["formats"]) for b in json.loads(out)}
    assert formats == {"Little Nemo": [".cbz"], "Moby Dick": [".epub"]}
    w.close()
    shutil.rmtree(cfg, ignore_errors=True)
