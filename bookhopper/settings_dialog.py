"""Settings: tools and plugins, DRM keys, output rules, naming."""
from __future__ import annotations

import copy

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from . import calibre, theme
from .config import Settings


def _row(*widgets) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    for x in widgets:
        lay.addWidget(x)
    return w


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, tools: dict, plugins: dict, recheck, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(760, 780)
        self.s = copy.deepcopy(settings)
        self._recheck = recheck

        body = QWidget()
        col = QVBoxLayout(body)
        col.setSpacing(16)

        # Tools & plugins
        g = QGroupBox("Tools && plugins")
        f = QFormLayout(g)
        self.bin = QLineEdit(self.s.calibre_bin)
        self.bin.setPlaceholderText("Auto-detect (PATH and the usual install folders)")
        browse = QPushButton("Browse")
        browse.clicked.connect(self._browse_bin)
        f.addRow("Calibre folder", _row(self.bin, browse))
        self.tool_labels: dict[str, QLabel] = {}
        for name in calibre.TOOLS:
            lab = QLabel()
            lab.setObjectName("mono")
            lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.tool_labels[name] = lab
            f.addRow(name, lab)
        self.cbz_name = QLineEdit(self.s.cbz_plugin_name)
        f.addRow("CBZ plugin name", self.cbz_name)
        self.plugin_labels: dict[str, QLabel] = {}
        for key in ("DeDRM", "KFX Input", "cbz"):
            lab = QLabel()
            self.plugin_labels[key] = lab
            f.addRow({"cbz": "CBZ output plugin"}.get(key, key), lab)
        btn = QPushButton("Re-check tools")
        btn.clicked.connect(self._do_recheck)
        f.addRow("", btn)
        col.addWidget(g)

        # DRM keys
        g = QGroupBox("DRM keys")
        v = QVBoxLayout(g)
        note = QLabel("Keys live in the DeDRM plugin, which runs inside Calibre on import. "
                      "To add a Kindle key (.k4i) or an e-ink device serial, open Calibre → "
                      "Preferences → Plugins → DeDRM → Customize plugin.")
        note.setWordWrap(True)
        note.setObjectName("muted")
        v.addWidget(note)
        col.addWidget(g)

        # Output rules
        g = QGroupBox("Output rules")
        f = QFormLayout(g)
        self.keywords = QLineEdit(", ".join(self.s.comic_keywords))
        f.addRow("Comic keywords", self.keywords)
        self.ratio = QDoubleSpinBox()
        self.ratio.setRange(0.5, 1.0)
        self.ratio.setSingleStep(0.05)
        self.ratio.setValue(self.s.comic_image_ratio)
        f.addRow("Comic when images are ≥", _row(self.ratio, QLabel("of the file (and 10+ images)")))
        self.epub_opts = QLineEdit(self.s.epub_options)
        self.epub_opts.setObjectName("mono")
        self.epub_opts.setPlaceholderText("e.g. --epub-version 3")
        f.addRow("EPUB options", self.epub_opts)
        self.cbz_opts = QLineEdit(self.s.cbz_options)
        self.cbz_opts.setObjectName("mono")
        self.cbz_opts.setPlaceholderText("Extra ebook-convert options for your CBZ plugin")
        f.addRow("CBZ options", self.cbz_opts)
        self.workers = QSpinBox()
        self.workers.setRange(1, 8)
        self.workers.setValue(int(self.s.workers))
        f.addRow("Books at once", self.workers)
        col.addWidget(g)

        # Naming & folders
        g = QGroupBox("Naming && folders")
        f = QFormLayout(g)
        self.out_dir = QLineEdit(self.s.output_dir)
        ob = QPushButton("Browse")
        ob.clicked.connect(self._browse_out)
        f.addRow("Output folder", _row(self.out_dir, ob))
        self.save_copy = QCheckBox("Save converted files here (always on when not adding to Calibre)")
        self.save_copy.setChecked(self.s.save_copy)
        f.addRow("", self.save_copy)
        self.template = QLineEdit(self.s.name_template)
        self.template.setObjectName("mono")
        self.template.textChanged.connect(self._preview)
        f.addRow("File name", self.template)
        hint = QLabel("Fields: {author} {title} {series} {series_index} {ext}")
        hint.setObjectName("muted")
        f.addRow("", hint)
        self.preview = QLabel()
        self.preview.setObjectName("mono")
        self.preview.setStyleSheet(f"color: {theme.MUTED}")
        f.addRow("Preview", self.preview)
        col.addWidget(g)
        col.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setObjectName("primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer = QVBoxLayout(self)
        outer.addWidget(scroll)
        outer.addWidget(buttons)

        self.show_tools(tools, plugins)
        self._preview()

    # -- helpers -----------------------------------------------------------------
    def show_tools(self, tools: dict, plugins: dict):
        for name, lab in self.tool_labels.items():
            path = tools.get(name)
            lab.setText(path or "not found")
            lab.setStyleSheet(f"color: {theme.MUTED if path else theme.ERR}")
        for key, lab in self.plugin_labels.items():
            state = plugins.get(key)
            text, color = {True: ("✓ Installed", theme.OK), False: ("Not installed", theme.WARN),
                           None: ("Checking…", theme.MUTED)}[state]
            lab.setText(text)
            lab.setStyleSheet(f"color: {color}")

    def _do_recheck(self):
        self._recheck(self.bin.text().strip(), self.cbz_name.text().strip(), self)

    def _browse_bin(self):
        d = QFileDialog.getExistingDirectory(self, "Calibre folder", self.bin.text())
        if d:
            self.bin.setText(d)

    def _browse_out(self):
        d = QFileDialog.getExistingDirectory(self, "Output folder", self.out_dir.text())
        if d:
            self.out_dir.setText(d)

    def _preview(self):
        p = calibre.render_template(self.template.text() or "{title}.{ext}",
                                    title="Little Nemo in Slumberland", author="Winsor McCay",
                                    series="Little Nemo", series_index=1, ext="cbz")
        self.preview.setText(str(p))

    def result_settings(self) -> Settings:
        s = self.s
        s.calibre_bin = self.bin.text().strip()
        s.cbz_plugin_name = self.cbz_name.text().strip() or "CBZ Output"
        s.comic_keywords = [k.strip() for k in self.keywords.text().split(",") if k.strip()]
        s.comic_image_ratio = self.ratio.value()
        s.epub_options = self.epub_opts.text().strip()
        s.cbz_options = self.cbz_opts.text().strip()
        s.workers = self.workers.value()
        s.output_dir = self.out_dir.text().strip() or s.output_dir
        s.save_copy = self.save_copy.isChecked()
        s.name_template = self.template.text().strip() or "{author}/{title}.{ext}"
        return s
