"""Runs the real window and QProcess pipeline against the fake Calibre tools in tests/fakebin."""
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QEventLoop, QSettings, QTimer  # noqa: E402

from bookhopper.config import Settings  # noqa: E402
from bookhopper.main_window import MainWindow  # noqa: E402

FAKEBIN = str(Path(__file__).parent / "fakebin")


def wait_until(cond, timeout=15000):
    loop = QEventLoop()
    timer = QTimer()
    timer.timeout.connect(lambda: cond() and loop.quit())
    timer.start(20)
    QTimer.singleShot(timeout, loop.quit)
    loop.exec()
    timer.stop()
    assert cond(), "timed out"


def make_window(tmp_path, **overrides):
    store = QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat)
    s = Settings(calibre_bin=FAKEBIN, library=str(tmp_path / "lib"),
                 kindle_dir=str(tmp_path / "kindle"), output_dir=str(tmp_path / "out"), **overrides)
    store.setValue("settings", s.to_json())
    return MainWindow(store)


def kindle_folder(tmp_path):
    k = tmp_path / "kindle"
    for name, data in [("B00NEMO001_comic", b"LOCKED" + b"\xff\xd8\xff" + b"p" * 9000 + b"\xff\xd9"),
                       ("B00MOBY001_novel", b"LOCKED" + b"call me ishmael " * 500),
                       ("B00DRAC001_nokey", b"LOCKED" + b"dracula " * 500)]:
        d = k / name
        d.mkdir(parents=True)
        (d / f"{name}.azw").write_bytes(data)
        (d / f"{name}.voucher").write_bytes(b"v")
    return k


def test_full_run(app, tmp_path):
    kindle_folder(tmp_path)
    w = make_window(tmp_path)
    wait_until(lambda: w.plugins["cbz"] is True)
    w.scan()
    assert len(w.model.books) == 3
    assert w.a_run.text().endswith("(3)")
    w.run_all()
    wait_until(lambda: not w.manager.running)

    by = {b.asin: b for b in w.model.books}
    nemo, moby, drac = by["B00NEMO001"], by["B00MOBY001"], by["B00DRAC001"]
    assert nemo.status == "done", nemo.message
    assert (nemo.kind, nemo.output_fmt, nemo.drm) == ("comic", "cbz", "removed")
    assert moby.status == "done" and moby.output_fmt == "epub"
    assert nemo.output_path.exists() and nemo.output_path.suffix == ".cbz"
    assert drac.status == "attention" and drac.drm == "failed"

    db = json.loads((tmp_path / "lib" / "db.json").read_text())
    formats = {b["title"]: [Path(p).suffix for p in b["formats"]] for b in db["books"].values()}
    assert formats["B00NEMO001 comic"] == [".cbz"]          # original KFX removed (keep originals off)
    assert formats["B00MOBY001 novel"] == [".epub"]
    assert "B00DRAC001 nokey" not in formats                 # locked copy taken back out
    log = w.log_view.toPlainText()
    assert "ebook-convert" in log and "DRM still present" in log
    assert "1 need attention" in w.summary.text()
    w.close()


def test_library_open_in_calibre(app, tmp_path):
    kindle_folder(tmp_path)
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "LOCK").write_text("")
    w = make_window(tmp_path)
    w.scan()
    w.run_all()
    wait_until(lambda: not w.manager.running)
    assert {b.status for b in w.model.books} == {"attention"}
    assert "Close Calibre" in w.model.books[0].message
    w.close()


def test_stop(app, tmp_path):
    kindle_folder(tmp_path)
    w = make_window(tmp_path, workers=1)
    w.scan()
    w.run_all()
    wait_until(lambda: any(b.status == "running" for b in w.model.books))
    w.manager.stop()
    wait_until(lambda: not w.manager.running)
    assert all(b.status in ("stopped", "done", "attention") for b in w.model.books)
    assert any(b.status == "stopped" for b in w.model.books)
    w.close()


def test_screenshot(app, tmp_path):
    """Leaves a PNG of a finished run for a visual check."""
    kindle_folder(tmp_path)
    w = make_window(tmp_path)
    w.resize(1440, 860)
    w.show()
    wait_until(lambda: w.plugins["cbz"] is True)
    w.scan()
    w.run_all()
    wait_until(lambda: not w.manager.running)
    w.table.selectRow(0)
    app.processEvents()
    out = os.environ.get("BOOKHOPPER_SHOT")
    if out:
        w.grab().save(out)
    w.close()


def test_install_plugin_from_settings(app, tmp_path, monkeypatch):
    """A DeDRM zip in Downloads shows as found-not-installed; Install makes it installed."""
    import zipfile as zf
    from bookhopper.settings_dialog import SettingsDialog
    home = tmp_path / "home"
    dl = home / "Downloads" / "DeDRM_tools_10.0.9"
    dl.mkdir(parents=True)
    with zf.ZipFile(dl / "DeDRM_plugin.zip", "w") as z:
        z.writestr("__init__.py", 'PLUGIN_NAME = "DeDRM"\n__version__ = "10.0.9"\n')
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CALIBRE_CONFIG_DIRECTORY", str(tmp_path / "cfg"))  # fake starts with nothing installed

    w = make_window(tmp_path)
    wait_until(lambda: w.plugin_status.get("DeDRM") and w.plugin_status["DeDRM"].checked)
    assert w.plugin_status["DeDRM"].summary() == "found, not installed"
    assert "found, not installed" in w.tool_status["DeDRM"].text()

    dlg = SettingsDialog(w.settings, w.tools, w.plugin_status, w.check_tools, w.install_plugin, w)
    w._dialog = dlg
    dlg.show()
    edit, status, install = dlg.plugin_rows["DeDRM"]
    assert edit.text().endswith("DeDRM_plugin.zip") and install.isEnabled()
    install.click()
    wait_until(lambda: w.plugin_status["DeDRM"].installed is not None)
    assert "installed" in status.text()
    assert dlg.current_plugin_paths() == {}          # found automatically, nothing to save
    shot = os.environ.get("BOOKHOPPER_SETTINGS_SHOT")
    if shot:
        dlg.resize(820, 1000)
        app.processEvents()
        dlg.grab().save(shot)
    dlg.close()
    w._dialog = None
    w.close()
