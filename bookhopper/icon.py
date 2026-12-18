"""The Bookhopper icon: SVG sources in assets/, PNGs and the Windows .ico built from them
by scripts/build_icons.py."""
from __future__ import annotations

from pathlib import Path

ASSETS = Path(__file__).with_name("assets")
SVG = ASSETS / "bookhopper.svg"
SVG_SMALL = ASSETS / "bookhopper-small.svg"     # 16-24 px: no trail, bigger book and box
ICO = ASSETS / "bookhopper.ico"
PNG_DIR = ASSETS / "icons"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256, 512)
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
SMALL_UP_TO = 24


def svg_for(size: int) -> Path:
    return SVG_SMALL if size <= SMALL_UP_TO else SVG


def png(size: int) -> Path:
    return PNG_DIR / f"bookhopper-{size}.png"


def render(size: int):
    """The icon as a QImage of size × size, drawn from its SVG."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    QSvgRenderer(str(svg_for(size))).render(p)
    p.end()
    return img


def app_icon():
    """A QIcon with every size, so each place Windows or Qt shows it picks a sharp one."""
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QIcon

    icon = QIcon()
    for size in SIZES:
        if png(size).exists():
            icon.addFile(str(png(size)), QSize(size, size))
    if icon.isNull():
        icon.addFile(str(SVG))
    return icon
