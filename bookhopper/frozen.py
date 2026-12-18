"""Running as the packaged program (PyInstaller) rather than from source."""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path | None:
    """Where the packaged program keeps its files (the `_internal` folder), when frozen."""
    d = getattr(sys, "_MEIPASS", None)
    return Path(d) if is_frozen() and d else None


# Set for Bookhopper's own Qt; Calibre's tools bring their own Qt and must not pick these up.
_QT_VARS = ("QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QML2_IMPORT_PATH", "QML_IMPORT_PATH",
            "QTWEBENGINEPROCESS_PATH", "QTWEBENGINE_RESOURCES_PATH", "QTWEBENGINE_LOCALES_PATH")


def clean_env(env: dict[str, str], bundle: Path | None) -> dict[str, str]:
    """The environment for programs Bookhopper starts: without the packaged program's Qt
    settings or its folder on PATH, so Calibre and the DeDRM tools load their own DLLs."""
    if bundle is None:
        return dict(env)
    out = {k: v for k, v in env.items() if k.upper() not in _QT_VARS}
    root = os.path.normcase(os.path.abspath(bundle))
    for key in [k for k in out if k.upper() == "PATH"]:
        keep = [p for p in out[key].split(os.pathsep)
                if p and not os.path.normcase(os.path.abspath(p)).startswith(root)]
        out[key] = os.pathsep.join(keep)
    return out


def process_env():
    """A QProcessEnvironment for Calibre's tools and the archiver (see clean_env)."""
    from PySide6.QtCore import QProcessEnvironment
    env = QProcessEnvironment()
    for k, v in clean_env(dict(os.environ), bundle_dir()).items():
        env.insert(k, v)
    return env


def log_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "state")
    return Path(base) / "Bookhopper"


def install_crash_log() -> None:
    """A packaged program has no console: write unhandled errors to a file and say where."""
    def hook(kind, value, tb):
        text = "".join(traceback.format_exception(kind, value, tb))
        path = log_dir() / "crash.log"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError:
            path = None
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox
            if QApplication.instance() is not None:
                where = f"\n\nDetails were saved to {path}" if path else ""
                QMessageBox.critical(None, "Bookhopper", f"Something went wrong: {value}{where}")
        except Exception:
            pass
        sys.__excepthook__(kind, value, tb)
    sys.excepthook = hook


def smoke(report: Path) -> int:
    """BOOKHOPPER_SMOKE=<file>: start up, check the packaged files are there, write what was
    found to the file, and quit. The build runs this on the exe it made."""
    from . import __version__, calibre, icon, plugins
    from .main_window import MainWindow
    checks = {
        "frozen": is_frozen(),
        "version": __version__,
        "svg": icon.SVG.is_file() and icon.SVG_SMALL.is_file(),
        "ico": icon.ICO.is_file(),
        "pngs": all(icon.png(s).is_file() for s in icon.SIZES),
        "check_svg": (icon.ASSETS / "check.svg").is_file(),
        "lookup_script": calibre.LOOKUP_SCRIPT.is_file(),
        "cbz_plugin": (plugins.REPO_CBZ / "__init__.py").is_file(),
    }
    w = MainWindow()
    checks["window_icon"] = not w.windowIcon().isNull()
    checks["tools_checked"] = isinstance(w.tools, dict)
    w.close()
    ok = all(v for k, v in checks.items() if k not in ("frozen", "version"))
    report.write_text("\n".join(f"{k}={v}" for k, v in checks.items()) + f"\nok={ok}\n",
                      encoding="utf-8")
    return 0 if ok else 1
