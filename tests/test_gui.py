"""Runs the real window and QProcess pipeline against the fake Calibre tools in tests/fakebin."""
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest  # noqa: E402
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
    w.run_checked()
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
    w.run_checked()
    wait_until(lambda: not w.manager.running)
    assert {b.status for b in w.model.books} == {"attention"}
    assert "Close Calibre" in w.model.books[0].message
    w.close()


def test_stop(app, tmp_path):
    kindle_folder(tmp_path)
    w = make_window(tmp_path, workers=1)
    w.scan()
    w.run_checked()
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
    w.run_checked()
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
    monkeypatch.setenv("USERPROFILE", str(home))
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


def test_cbz_controls_in_settings(app, tmp_path):
    from bookhopper import plugins
    from bookhopper.settings_dialog import SettingsDialog
    w = make_window(tmp_path, cbz_image_format="jpeg", cbz_max_height=2400)
    dlg = SettingsDialog(w.settings, w.tools, w.plugin_status, w.check_tools, w.install_plugin, w)
    assert dlg.cbz_format.currentData() == "jpeg" and dlg.cbz_max_h.value() == 2400
    assert dlg.cbz_flags.text() == "--cbz-image-format jpeg --cbz-max-height 2400"

    dlg.cbz_format.setCurrentIndex(dlg.cbz_format.findData("png"))
    assert not dlg.cbz_quality.isEnabled()          # PNG has no quality setting
    dlg.cbz_info.setChecked(True)
    dlg.cbz_opts.setText("--verbose")
    assert dlg.cbz_flags.text() == "--cbz-image-format png --cbz-max-height 2400 --cbz-comicinfo --verbose"
    s = dlg.result_settings()
    assert (s.cbz_image_format, s.cbz_max_height, s.cbz_comicinfo, s.cbz_options) == \
        ("png", 2400, True, "--verbose")

    # "Keep" with nothing to change copies pages untouched, so quality doesn't apply.
    dlg.cbz_format.setCurrentIndex(dlg.cbz_format.findData("keep"))
    dlg.cbz_max_h.setValue(0)
    assert not dlg.cbz_quality.isEnabled()
    dlg.cbz_gray.setChecked(True)
    assert dlg.cbz_quality.isEnabled()

    # An installed 1.0 plugin has no options: say so.
    old = plugins.Status("cbz", "CBZ Output", None, plugins.Installed("CBZ Output", "1.0.0", False), True)
    dlg._show_cbz_version(old)
    assert not dlg.cbz_version_note.isHidden() and "1.0.0" in dlg.cbz_version_note.text()
    new = plugins.Status("cbz", "CBZ Output", None, plugins.Installed("CBZ Output", "1.1.0", False), True)
    dlg._show_cbz_version(new)
    assert dlg.cbz_version_note.isHidden()

    from PySide6.QtWidgets import QPushButton
    dlg.cbz_opts.clear()
    reset = next(b for b in dlg.findChildren(QPushButton) if b.text() == "Plugin defaults")
    reset.click()
    assert dlg.cbz_flags.text() == "nothing (plugin defaults)"
    shot = os.environ.get("BOOKHOPPER_CBZ_SHOT")
    if shot:
        dlg.cbz_format.setCurrentIndex(dlg.cbz_format.findData("jpeg"))
        dlg.cbz_max_h.setValue(2400)
        dlg.cbz_info.setChecked(True)
        dlg.resize(820, 1000)
        dlg.show()
        from PySide6.QtWidgets import QScrollArea
        dlg.findChild(QScrollArea).ensureWidgetVisible(dlg.cbz_flags)
        app.processEvents()
        dlg.grab().save(shot)
    dlg.close()
    w.close()


def test_per_book_cbz_options(app, tmp_path):
    from PySide6.QtCore import Qt
    from bookhopper.main_window import CUSTOM
    from bookhopper.queue_model import OUTPUT
    kindle_folder(tmp_path)
    w = make_window(tmp_path, cbz_image_format="jpeg", cbz_max_height=2400)
    w.scan()
    by = {b.asin: b for b in w.model.books}
    nemo, moby = by["B00NEMO001"], by["B00MOBY001"]
    w.current = nemo
    w._show_book(nemo)
    assert w.i_cbz_box.isHidden()

    # Choosing "CBZ, custom options" starts from Settings and shows the controls.
    w.i_fmt.setCurrentIndex(w.i_fmt.findData(CUSTOM))
    w.i_fmt.activated.emit(w.i_fmt.currentIndex())
    assert not w.i_cbz_box.isHidden()
    assert nemo.output_override == "cbz"
    assert nemo.cbz_options["cbz_image_format"] == "jpeg" and nemo.cbz_options["cbz_max_height"] == 2400
    assert w.i_cbz.format.currentData() == "jpeg"

    w.i_cbz.gray.setChecked(True)
    assert nemo.cbz_options["cbz_grayscale"] is True
    assert w.i_cbz_flags.text() == "--cbz-image-format jpeg --cbz-max-height 2400 --cbz-grayscale"
    assert w.settings.cbz_grayscale is False                 # Settings untouched
    row = w.model.books.index(nemo)
    out = w.model.index(row, OUTPUT)
    assert w.model.data(out) == "CBZ*"
    assert "--cbz-grayscale" in w.model.data(out, Qt.ToolTipRole)

    # Another book shows its own state, and coming back restores this one's.
    w.current = moby
    w._show_book(moby)
    assert w.i_cbz_box.isHidden() and w.i_fmt.currentData() == ""
    w.current = nemo
    w._show_book(nemo)
    assert w.i_cbz.gray.isChecked() and w.i_fmt.currentData() == CUSTOM

    # Context menu path: copy nemo's options to both books.
    w._set_override([nemo, moby], CUSTOM, dict(nemo.cbz_options))
    assert moby.cbz_options == nemo.cbz_options and moby.cbz_options is not nemo.cbz_options

    # Plain CBZ drops the book's own options.
    w.i_fmt.setCurrentIndex(w.i_fmt.findData("cbz"))
    w.i_fmt.activated.emit(w.i_fmt.currentIndex())
    assert nemo.cbz_options is None and nemo.output_override == "cbz"
    assert w.i_cbz_box.isHidden() and w.model.data(out) == "CBZ"

    shot = os.environ.get("BOOKHOPPER_BOOK_SHOT")
    if shot:
        w._set_override([nemo], CUSTOM)
        w.i_cbz.max_h.setValue(1600)
        w.resize(1280, 820)
        w.show()
        w.table.selectRow(row)
        app.processEvents()
        w.grab().save(shot)
    w.close()


def test_checkboxes_choose_what_runs(app, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton
    from bookhopper.queue_model import CHECK
    kindle_folder(tmp_path)
    w = make_window(tmp_path)
    wait_until(lambda: w.plugins["cbz"] is True)
    w.scan()
    by = {b.asin: b for b in w.model.books}
    nemo, moby, drac = by["B00NEMO001"], by["B00MOBY001"], by["B00DRAC001"]
    m, header = w.model, w.table.horizontalHeader()

    # New books come in checked; the per-book Run button is gone.
    assert m.check_state() == Qt.Checked and w.a_run.text().endswith("(3)")
    assert not [b for b in w.findChildren(QPushButton) if b.text() in ("Run this book", "Run again")]

    # Select all in the header: all off, then all on.
    header.sectionClicked.emit(CHECK)
    assert m.check_state() == Qt.Unchecked and not w.a_run.isEnabled()
    assert "0 of 3 checked" in w.summary.text()
    header.sectionClicked.emit(CHECK)
    assert m.check_state() == Qt.Checked

    # Unticking a row (as a click would) leaves the header partly checked.
    row = m.books.index(drac)
    assert m.setData(m.index(row, CHECK), Qt.Unchecked, Qt.CheckStateRole)
    assert m.check_state() == Qt.PartiallyChecked and w.a_run.text().endswith("(2)")
    # A partly checked header checks everything.
    header.sectionClicked.emit(CHECK)
    assert drac.checked
    m.set_checked([drac], False)

    # Space toggles the selected rows.
    w.table.selectRow(m.books.index(moby))
    w.toggle_selected()
    assert not moby.checked and w.a_run.text().endswith("(1)")
    w.toggle_selected()
    assert moby.checked

    shot = os.environ.get("BOOKHOPPER_CHECK_SHOT")
    if shot:
        w.resize(1280, 760)
        w.show()
        app.processEvents()
        w.grab().save(shot)

    # Run pipeline runs only the checked books; finished ones are unticked.
    w.run_checked()
    wait_until(lambda: not w.manager.running)
    assert nemo.status == "done" and moby.status == "done"
    assert drac.status == "queued" and drac.message == ""
    assert not nemo.checked and not moby.checked and not w.a_run.isEnabled()

    # Ticking a finished book runs it again.
    m.set_checked([moby], True)
    assert w.to_run() == [moby]
FAKE_ARCHIVER = r'''#!/usr/bin/env python3
"""Stand-in for MSIXKFXArchiver: one .kfx-zip per Kindle book folder, plus a key file."""
import os, sys
from pathlib import Path
content, out, keyfile = (Path(a) for a in sys.argv[1:4])
out.mkdir(parents=True, exist_ok=True)
Path("cwd.txt").write_text(os.getcwd())
keys = []
for d in sorted(content.iterdir()):
    if d.is_dir():
        (out / f"{d.name}.kfx-zip").write_bytes(b"LOCKED" + b"x" * 4000)
        keys.append(f"{d.name}$secret_key:{'ab' * 16}")
        print(f"Archived {d.name}", flush=True)
keyfile.write_text("\n".join(keys) + "\n")
'''


@pytest.mark.skipif(sys.platform == "win32", reason="the fake archiver is a Python script named .exe")
def test_dedrm_tools_folder_archives_then_imports(app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QPushButton
    from bookhopper import dedrm
    from bookhopper.settings_dialog import SettingsDialog
    from tests.test_dedrm import tools_folder
    cfg = tmp_path / "calibre"
    (cfg / "plugins").mkdir(parents=True)
    (cfg / "global.py.json").write_text("{}")
    monkeypatch.setenv("CALIBRE_CONFIG_DIRECTORY", str(cfg))
    monkeypatch.setattr(dedrm, "can_run_archiver", lambda: True)
    tools = tools_folder(tmp_path, exes=(), keys=False)
    exe = tools / "MSIXKFXArchiverFake.exe"
    exe.write_text(FAKE_ARCHIVER)
    exe.chmod(0o755)
    k = tmp_path / "kindle"
    for name in ("B00NEMO001_EBOK", "B00MOBY001_EBOK"):
        (k / name).mkdir(parents=True)

    w = make_window(tmp_path, dedrm_method="folder", dedrm_folder=str(tools))
    assert w.a_scan.text() == "Archive && scan"
    assert "DeDRM_toolsv2" in w.stage_notes["remove_drm"].text()
    w.scan()
    wait_until(lambda: w._archiver_proc is None and len(w.model.books) == 2)
    assert (tools / "cwd.txt").read_text() == str(tools)     # run from its own folder
    assert {b.path.name for b in w.model.books} == {"B00NEMO001_EBOK.kfx-zip", "B00MOBY001_EBOK.kfx-zip"}
    assert all(b.source_fmt == "KFX-ZIP" for b in w.model.books)
    log = w.log_view.toPlainText()
    assert "MSIXKFXArchiverFake.exe" in log and "Archived B00NEMO001_EBOK" in log
    assert "2 archived books" in w.src_count.text()
    assert "isn't using oldbooks.k4i" in log

    # Settings: the folder's plugin, archiver and key file; one click points DeDRM at the keys.
    wait_until(lambda: "DeDRM" in w.plugin_status and w.plugin_status["DeDRM"].checked)
    dlg = SettingsDialog(w.settings, w.tools, w.plugin_status, w.check_tools, w.install_plugin, w)
    w._dialog = dlg
    assert dlg.dedrm_method.currentData() == "folder" and not dlg.dedrm_box.isHidden()
    assert dlg.dedrm_summary.text() == ("DeDRM_plugin.zip 10.0.36 · MSIXKFXArchiverFake.exe · "
                                        "oldbooks.k4i (2 book keys)")
    assert dlg.archiver.currentText() == "MSIXKFXArchiverFake.exe"
    assert "no extra key file" in dlg.keyfile_status.text() and dlg.keyfile_btn.isEnabled()
    edit, status, _install = dlg.plugin_rows["DeDRM"]
    assert edit.text() == str(tools / "DeDRM_plugin.zip")
    dlg.keyfile_btn.click()
    assert dedrm.same_file(dedrm.extra_keyfile(), tools / "oldbooks.k4i")
    assert "uses oldbooks.k4i" in dlg.keyfile_status.text() and not dlg.keyfile_btn.isEnabled()
    shot = os.environ.get("BOOKHOPPER_DEDRM_SHOT")
    if shot:
        dlg.resize(820, 1000)
        dlg.show()
        from PySide6.QtWidgets import QScrollArea
        dlg.findChild(QScrollArea).ensureWidgetVisible(dlg.keyfile_btn)
        app.processEvents()
        dlg.grab().save(shot)

    # Back to Calibre's own plugin: the folder's settings hide, nothing else changes.
    dlg.dedrm_method.setCurrentIndex(dlg.dedrm_method.findData("calibre"))
    assert dlg.dedrm_box.isHidden() and not dlg.dedrm_calibre_note.isHidden()
    dlg.dedrm_method.setCurrentIndex(dlg.dedrm_method.findData("folder"))
    s = dlg.result_settings()
    assert (s.dedrm_method, s.dedrm_folder, s.archiver_name) == ("folder", str(tools), "MSIXKFXArchiverFake.exe")
    dlg.close()
    w._dialog = None
    assert not [b for b in dlg.findChildren(QPushButton) if b.text() == "Run this book"]

    # The archived books go through Calibre (where DeDRM decrypts them) and convert.
    w.log_view.clear()
    w.run_books(list(w.model.books))
    wait_until(lambda: not w.manager.running)
    assert [b.status for b in w.model.books] == ["done", "done"], [b.message for b in w.model.books]
    assert "isn't using oldbooks.k4i" not in w.log_view.toPlainText()
    w.close()


def test_pick_kindle_folder_from_menu(app, tmp_path, monkeypatch):
    """Change folder lists the Kindle folders on this computer; picking one scans it."""
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    store = (home / "AppData/Local/Packages/AMZNKindle.AmazonKindleReadingApp_m1sc522ngdk36"
             / "LocalState/Classic/Content")
    pc = home / "Documents" / "My Kindle Content"
    for folder, name in [(store, "B00STOR001_EBOK"), (pc, "B00DESK001_EBOK")]:
        (folder / name).mkdir(parents=True)
        (folder / name / f"{name}.azw").write_bytes(b"LOCKED" + b"a book " * 500)

    w = make_window(tmp_path)
    assert w.src_app.isHidden()                      # tmp_path/kindle isn't a Kindle app's folder
    w._fill_source_menu()
    acts = [a for a in w.src_menu.actions() if not a.isSeparator()]
    assert [a.text() for a in acts] == [
        "Kindle (Microsoft Store) · ~/AppData/Local/Packages/AMZNKindle.AmazonKindleReadingApp_m1sc522ngdk36"
        "/LocalState/Classic/Content".replace("/", os.sep),
        "Kindle for PC · ~" + os.sep + os.path.join("Documents", "My Kindle Content"),
        "Choose another folder…"]
    assert not any(a.isChecked() for a in acts)

    acts[0].trigger()
    assert w.settings.kindle_dir == str(store)
    assert w.src_app.text() == "Kindle (Microsoft Store)" and not w.src_app.isHidden()
    assert [b.asin for b in w.model.books] == ["B00STOR001"]
    assert "1 book found" in w.src_count.text()
    saved = Settings.from_json(QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat).value("settings"))
    assert saved.kindle_dir == str(store)

    # Rebuilt on the next open: the folder in use is checked.
    w._fill_source_menu()
    assert [a.isChecked() for a in w.src_menu.actions() if a.isCheckable()] == [True, False]
    shot = os.environ.get("BOOKHOPPER_KINDLE_SHOT")
    if shot:
        w.resize(1280, 800)
        w.show()
        app.processEvents()
        w.grab().save(shot)

    w.src_menu.actions()[1].trigger()
    assert w.settings.kindle_dir == str(pc) and w.src_app.text() == "Kindle for PC"
    assert {b.asin for b in w.model.books} == {"B00STOR001", "B00DESK001"}
    w.close()
