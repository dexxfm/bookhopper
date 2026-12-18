"""The icon: SVG sources, the built PNGs and .ico, and where the app uses it."""
import importlib.util
import struct
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtSvg import QSvgRenderer

from bookhopper import icon

_spec = importlib.util.spec_from_file_location(
    "build_icons", Path(__file__).parents[1] / "scripts" / "build_icons.py")
build_icons = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_icons)
build = build_icons.build


def test_svgs_draw(app):
    for svg in (icon.SVG, icon.SVG_SMALL):
        assert QSvgRenderer(str(svg)).isValid(), svg
    assert icon.svg_for(16) == icon.svg_for(24) == icon.SVG_SMALL
    assert icon.svg_for(32) == icon.svg_for(512) == icon.SVG


def _close(a: QImage, b: QImage, tolerance=24) -> bool:
    """Same picture, allowing for small differences in how Qt versions anti-alias."""
    if a.size() != b.size():
        return False
    a = a.scaled(32, 32, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    b = b.scaled(32, 32, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    for y in range(32):
        for x in range(32):
            p, q = a.pixelColor(x, y), b.pixelColor(x, y)
            if max(abs(p.red() - q.red()), abs(p.green() - q.green()),
                   abs(p.blue() - q.blue()), abs(p.alpha() - q.alpha())) > tolerance:
                return False
    return True


def test_built_files_are_current(app, tmp_path):
    """The committed PNGs are what scripts/build_icons.py draws from the SVGs."""
    for path in build(tmp_path):
        if path.suffix == ".png":
            committed = icon.ASSETS / path.relative_to(tmp_path)
            assert _close(QImage(str(committed)), QImage(str(path))), \
                f"{committed.name} is out of date: run python scripts/build_icons.py"


def test_ico_holds_every_size(app):
    data = icon.ICO.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind, count) == (0, 1, len(icon.ICO_SIZES))
    sizes = []
    for i in range(count):
        w, h, _, _, planes, bpp, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
        assert data[offset:offset + 8] == b"\x89PNG\r\n\x1a\n" and (planes, bpp) == (1, 32)
        img = QImage.fromData(data[offset:offset + size])
        assert img.width() == img.height() == (w or 256) == (h or 256)
        assert _close(img, QImage(str(icon.png(img.width()))))
        sizes.append(img.width())
    assert sizes == list(icon.ICO_SIZES)


def test_window_and_about_use_it(app, tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    from tests.test_gui import make_window
    w = make_window(tmp_path)
    assert not w.windowIcon().isNull()
    assert {16, 32, 256} <= {s.width() for s in w.windowIcon().availableSizes()}
    assert w.brand.text() == "Bookhopper"
    seen = []

    def close_about():
        for top in QApplication.topLevelWidgets():
            if isinstance(top, QMessageBox) and top.isVisible():
                seen.append(top.text())
                top.accept()
    QTimer.singleShot(100, close_about)
    w.brand.click()
    assert seen and "Bookhopper 0" in seen[0] and "github.com/dexxfm/bookhopper" in seen[0]
    w.close()
