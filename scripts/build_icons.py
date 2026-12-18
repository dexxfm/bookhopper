"""Builds the icon's PNGs and the Windows .ico from bookhopper/assets/*.svg.

    python scripts/build_icons.py [output-folder]

Run it after changing an SVG; the PNGs and the .ico are committed, so building the app
doesn't need this. With no folder it writes into bookhopper/assets.
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from bookhopper import icon  # noqa: E402


def png_bytes(img) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def ico(images: dict[int, bytes]) -> bytes:
    """A .ico holding PNG images (Windows Vista and later read PNG entries at every size)."""
    count = len(images)
    out = [struct.pack("<HHH", 0, 1, count)]
    offset = 6 + 16 * count
    for size, data in images.items():
        dim = 0 if size >= 256 else size           # 0 means 256
        out.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    out.extend(images.values())
    return b"".join(out)


def build(out: Path) -> list[Path]:
    if QGuiApplication.instance() is None:
        build.app = QGuiApplication([])          # drawing needs one, kept alive here
    (out / "icons").mkdir(parents=True, exist_ok=True)
    written, data = [], {}
    for size in icon.SIZES:
        data[size] = png_bytes(icon.render(size))
        path = out / "icons" / icon.png(size).name
        path.write_bytes(data[size])
        written.append(path)
    path = out / icon.ICO.name
    path.write_bytes(ico({s: data[s] for s in icon.ICO_SIZES}))
    written.append(path)
    return written


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else icon.ASSETS
    for p in build(target):
        print(p)
