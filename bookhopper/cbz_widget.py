"""The CBZ Output plugin's options as Qt controls, shared by Settings and the per-book panel."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QSpinBox, QWidget

from .config import CBZ_OPTION_DEFAULTS

FORMATS = (("Keep the original pages", "keep"), ("JPEG", "jpeg"), ("PNG (lossless)", "png"))


class CbzOptions(QWidget):
    """Page format, JPEG quality, max width/height, grayscale, cover first, ComicInfo.xml.

    `values()` and `set_values()` use the plugin's option names (cbz_image_format, ...).
    `compact` uses shorter labels, for the narrow per-book panel.
    """
    changed = Signal()

    def __init__(self, values: dict | None = None, compact: bool = False, parent=None):
        super().__init__(parent)
        f = QFormLayout(self)
        f.setContentsMargins(0, 0, 0, 0)

        self.format = QComboBox()
        for text, val in FORMATS:
            self.format.addItem("Keep pages" if compact and val == "keep" else text, val)
        self.format.setToolTip("\u201cKeep\u201d copies each page as it is, unless it has to be "
                               "resized or grayscaled. JPEG is smallest and works in every reader.")
        f.addRow("Pages" if compact else "Page format", self.format)

        self.quality = QSpinBox()
        self.quality.setRange(1, 100)
        self.quality.setToolTip("Used whenever pages are saved as JPEG.")
        f.addRow("Quality" if compact else "JPEG quality", self.quality)

        self.max_w, self.max_h = QSpinBox(), QSpinBox()
        for box, what in ((self.max_w, "wider"), (self.max_h, "taller")):
            box.setRange(0, 20000)
            box.setSingleStep(100)
            box.setSuffix(" px")
            box.setSpecialValueText("No limit")
            box.setToolTip(f"Shrink pages {what} than this, keeping the aspect ratio. "
                           "Pages are never enlarged.")
        f.addRow("Max width" if compact else "Max page width", self.max_w)
        f.addRow("Max height" if compact else "Max page height", self.max_h)
        if not compact:
            for box in (self.quality, self.max_w, self.max_h):
                box.setMaximumWidth(180)
            self.format.setMaximumWidth(260)

        self.gray = QCheckBox("Grayscale (e-ink)" if compact
                              else "Convert pages to grayscale (for e-ink readers)")
        self.cover = QCheckBox("Cover first" if compact
                               else "Put the cover first if it isn't already a page")
        self.info = QCheckBox("ComicInfo.xml" if compact
                              else "Add ComicInfo.xml (title, series, number, writer, publisher\u2026)")
        self.info.setToolTip("Read by comic readers and servers such as Komga and Kavita.")
        for box in (self.gray, self.cover, self.info):
            f.addRow("", box)

        self.set_values(values or CBZ_OPTION_DEFAULTS)
        self.format.currentIndexChanged.connect(self._changed)
        for box in (self.quality, self.max_w, self.max_h):
            box.valueChanged.connect(self._changed)
        for box in (self.gray, self.cover, self.info):
            box.toggled.connect(self._changed)
        self._update_quality()

    def set_values(self, values: dict):
        v = {**CBZ_OPTION_DEFAULTS, **(values or {})}
        widgets = (self.format, self.quality, self.max_w, self.max_h, self.gray, self.cover, self.info)
        for w in widgets:
            w.blockSignals(True)
        self.format.setCurrentIndex(max(0, self.format.findData(v["cbz_image_format"])))
        self.quality.setValue(int(v["cbz_jpeg_quality"]))
        self.max_w.setValue(int(v["cbz_max_width"]))
        self.max_h.setValue(int(v["cbz_max_height"]))
        self.gray.setChecked(bool(v["cbz_grayscale"]))
        self.cover.setChecked(bool(v["cbz_include_cover"]))
        self.info.setChecked(bool(v["cbz_comicinfo"]))
        for w in widgets:
            w.blockSignals(False)
        self._changed()

    def values(self) -> dict:
        return {
            "cbz_image_format": self.format.currentData(),
            "cbz_jpeg_quality": self.quality.value(),
            "cbz_max_width": self.max_w.value(),
            "cbz_max_height": self.max_h.value(),
            "cbz_grayscale": self.gray.isChecked(),
            "cbz_include_cover": self.cover.isChecked(),
            "cbz_comicinfo": self.info.isChecked(),
        }

    def _update_quality(self):
        v = self.values()
        # Quality matters unless every page ends up PNG or copied untouched.
        untouched = (v["cbz_image_format"] == "keep" and not v["cbz_max_width"]
                     and not v["cbz_max_height"] and not v["cbz_grayscale"])
        self.quality.setEnabled(v["cbz_image_format"] != "png" and not untouched)

    def _changed(self, *_):
        self._update_quality()
        self.changed.emit()
