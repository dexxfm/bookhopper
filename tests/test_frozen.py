"""Running as the packaged program: the environment Calibre's tools get, and the smoke check."""
import os
import sys

from bookhopper import frozen


def test_clean_env_only_when_frozen(tmp_path):
    bundle = tmp_path / "Bookhopper" / "_internal"
    env = {"PATH": os.pathsep.join([str(bundle), str(bundle / "PySide6"), "/usr/bin"]),
           "QT_PLUGIN_PATH": str(bundle / "PySide6" / "plugins"), "HOME": "/home/me",
           "CALIBRE_CONFIG_DIRECTORY": "/cfg"}
    assert frozen.clean_env(env, None) == env           # from source: unchanged
    out = frozen.clean_env(env, bundle)
    assert out["PATH"] == "/usr/bin"
    assert "QT_PLUGIN_PATH" not in out
    assert out["HOME"] == "/home/me" and out["CALIBRE_CONFIG_DIRECTORY"] == "/cfg"


def test_process_env_is_used_for_calibres_tools(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setenv("QT_PLUGIN_PATH", str(tmp_path / "plugins"))
    monkeypatch.setenv("PATH", os.pathsep.join([str(tmp_path), "/usr/bin"]))
    env = frozen.process_env()
    assert not env.contains("QT_PLUGIN_PATH")
    assert env.value("PATH") == "/usr/bin"
    assert frozen.bundle_dir() == tmp_path


def test_smoke_check_from_source(app, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    report = tmp_path / "smoke.txt"
    assert frozen.smoke(report) == 0
    lines = dict(x.split("=", 1) for x in report.read_text().splitlines())
    assert lines["ok"] == "True" and lines["frozen"] == "False" and lines["lookup_script"] == "True"


def test_crash_log(app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    shown = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: shown.append(a[2]))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(sys, "__excepthook__", lambda *a: None)
    frozen.install_crash_log()
    try:
        raise ValueError("boom")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    text = (tmp_path / "Bookhopper" / "crash.log").read_text()
    assert "ValueError: boom" in text
    assert shown and "boom" in shown[0] and "crash.log" in shown[0]
