"""Settings: tools and plugins, DRM keys, output rules, naming."""
from __future__ import annotations

import copy
import shlex
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from . import calibre, plugins, theme
from .config import CBZ_OPTION_DEFAULTS, CBZ_OPTIONS_SINCE, Settings, cbz_args


def _row(*widgets) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    for x in widgets:
        lay.addWidget(x)
    return w


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, tools: dict, plugin_status: dict, recheck, install,
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(820, 860)
        self.s = copy.deepcopy(settings)
        self._recheck = recheck
        self._install = install
        self._status: dict = {}

        body = QWidget()
        col = QVBoxLayout(body)
        col.setSpacing(16)

        # Tools & plugins
        g = QGroupBox("Tools && plugins")
        f = QFormLayout(g)
        self.bin = QLineEdit(self.s.calibre_bin)
        self.bin.setPlaceholderText(r"Auto-detect (PATH, C:\Program Files\Calibre2, ...)")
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
        btn = QPushButton("Re-check tools and plugins")
        btn.clicked.connect(self._do_recheck)
        f.addRow("", btn)
        col.addWidget(g)

        # Plugins: where each zip is, whether Calibre has it, and an Install button
        g = QGroupBox("Calibre plugins")
        f = QFormLayout(g)
        intro = QLabel("Found automatically in Calibre's plugin folder, next to the Calibre "
                       "program folder (and Calibre Portable's \u201cCalibre Settings\u201d), "
                       "and in Downloads. Browse to a plugin's .zip if it is somewhere else.")
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        f.addRow(intro)
        self.cbz_name = QLineEdit(self.s.cbz_plugin_name)
        f.addRow("CBZ plugin name", self.cbz_name)
        self.plugin_rows: dict[str, tuple[QLineEdit, QLabel, QPushButton]] = {}
        self._auto_paths: dict[str, str] = {}
        for key, (name, _files) in plugins.KNOWN.items():
            edit = QLineEdit(self.s.plugin_paths.get(key, ""))
            edit.setObjectName("mono")
            edit.setPlaceholderText("Not found: browse to the plugin's .zip")
            edit.editingFinished.connect(self._do_recheck)
            browse_btn = QPushButton("Browse")
            browse_btn.clicked.connect(lambda _=False, k=key: self._browse_plugin(k))
            status = QLabel()
            status.setObjectName("muted")
            install = QPushButton("Install")
            install.clicked.connect(lambda _=False, k=key: self._do_install(k))
            self.plugin_rows[key] = (edit, status, install)
            label = "CBZ Output" if key == "cbz" else name
            f.addRow(label, _row(edit, browse_btn))
            install.setMinimumWidth(110)
            line = QWidget()
            lay = QHBoxLayout(line)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(status, 1)
            lay.addWidget(install)
            f.addRow("", line)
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
        self.workers = QSpinBox()
        self.workers.setRange(1, 8)
        self.workers.setValue(int(self.s.workers))
        self.workers.setMaximumWidth(180)
        f.addRow("Books at once", self.workers)
        col.addWidget(g)

        col.addWidget(self._build_cbz_group())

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

        self.show_tools(tools, plugin_status)
        self._preview()

    # -- CBZ output ------------------------------------------------------------------
    def _build_cbz_group(self) -> QGroupBox:
        """Controls for the CBZ Output plugin's options (the same ones as its page in Calibre)."""
        g = QGroupBox("CBZ output")
        f = QFormLayout(g)
        self.cbz_version_note = QLabel()
        self.cbz_version_note.setWordWrap(True)
        self.cbz_version_note.setStyleSheet(f"color: {theme.WARN}")
        self.cbz_version_note.hide()
        f.addRow(self.cbz_version_note)

        self.cbz_format = QComboBox()
        for text, val in (("Keep the original pages", "keep"), ("JPEG", "jpeg"), ("PNG (lossless)", "png")):
            self.cbz_format.addItem(text, val)
        self.cbz_format.setToolTip("\u201cKeep\u201d copies each page as it is, unless it has to be "
                                   "resized or grayscaled. JPEG is smallest and works in every reader.")
        f.addRow("Page format", self.cbz_format)

        self.cbz_quality = QSpinBox()
        self.cbz_quality.setRange(1, 100)
        self.cbz_quality.setToolTip("Used whenever pages are saved as JPEG.")
        f.addRow("JPEG quality", self.cbz_quality)

        self.cbz_max_w, self.cbz_max_h = QSpinBox(), QSpinBox()
        for box, what in ((self.cbz_max_w, "wider"), (self.cbz_max_h, "taller")):
            box.setRange(0, 20000)
            box.setSingleStep(100)
            box.setSuffix(" px")
            box.setSpecialValueText("No limit")
            box.setToolTip(f"Shrink pages {what} than this, keeping the aspect ratio. "
                           "Pages are never enlarged.")
        for box in (self.cbz_quality, self.cbz_max_w, self.cbz_max_h):
            box.setMaximumWidth(180)
        self.cbz_format.setMaximumWidth(260)
        f.addRow("Max page width", self.cbz_max_w)
        f.addRow("Max page height", self.cbz_max_h)

        self.cbz_gray = QCheckBox("Convert pages to grayscale (for e-ink readers)")
        self.cbz_cover = QCheckBox("Put the cover first if it isn't already a page")
        self.cbz_info = QCheckBox("Add ComicInfo.xml (title, series, number, writer, publisher\u2026)")
        self.cbz_info.setToolTip("Read by comic readers and servers such as Komga and Kavita.")
        for box in (self.cbz_gray, self.cbz_cover, self.cbz_info):
            f.addRow("", box)

        self.cbz_opts = QLineEdit(self.s.cbz_options)
        self.cbz_opts.setObjectName("mono")
        self.cbz_opts.setPlaceholderText("Any other ebook-convert flags for CBZ")
        f.addRow("Extra flags", self.cbz_opts)

        self.cbz_flags = QLabel()
        self.cbz_flags.setObjectName("mono")
        self.cbz_flags.setWordWrap(True)
        self.cbz_flags.setStyleSheet(f"color: {theme.MUTED}")
        self.cbz_flags.setTextInteractionFlags(Qt.TextSelectableByMouse)
        reset = QPushButton("Plugin defaults")
        reset.clicked.connect(lambda: self._set_cbz_controls(CBZ_OPTION_DEFAULTS))
        line = QWidget()
        lay = QHBoxLayout(line)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.cbz_flags, 1)
        lay.addWidget(reset)
        f.addRow("Passes", line)

        self._set_cbz_controls({k: getattr(self.s, k) for k in CBZ_OPTION_DEFAULTS})
        self.cbz_format.currentIndexChanged.connect(self._cbz_changed)
        for box in (self.cbz_quality, self.cbz_max_w, self.cbz_max_h):
            box.valueChanged.connect(self._cbz_changed)
        for box in (self.cbz_gray, self.cbz_cover, self.cbz_info):
            box.toggled.connect(self._cbz_changed)
        self.cbz_opts.textChanged.connect(self._cbz_changed)
        self._cbz_changed()
        return g

    def _set_cbz_controls(self, values: dict):
        self.cbz_format.setCurrentIndex(max(0, self.cbz_format.findData(values["cbz_image_format"])))
        self.cbz_quality.setValue(int(values["cbz_jpeg_quality"]))
        self.cbz_max_w.setValue(int(values["cbz_max_width"]))
        self.cbz_max_h.setValue(int(values["cbz_max_height"]))
        self.cbz_gray.setChecked(bool(values["cbz_grayscale"]))
        self.cbz_cover.setChecked(bool(values["cbz_include_cover"]))
        self.cbz_info.setChecked(bool(values["cbz_comicinfo"]))

    def _cbz_values(self) -> dict:
        return {
            "cbz_image_format": self.cbz_format.currentData(),
            "cbz_jpeg_quality": self.cbz_quality.value(),
            "cbz_max_width": self.cbz_max_w.value(),
            "cbz_max_height": self.cbz_max_h.value(),
            "cbz_grayscale": self.cbz_gray.isChecked(),
            "cbz_include_cover": self.cbz_cover.isChecked(),
            "cbz_comicinfo": self.cbz_info.isChecked(),
        }

    def _cbz_changed(self, *_):
        values = self._cbz_values()
        # JPEG quality matters unless every page ends up PNG or copied untouched.
        untouched = (values["cbz_image_format"] == "keep" and not values["cbz_max_width"]
                     and not values["cbz_max_height"] and not values["cbz_grayscale"])
        self.cbz_quality.setEnabled(values["cbz_image_format"] != "png" and not untouched)
        probe = copy.copy(self.s)
        for k, v in values.items():
            setattr(probe, k, v)
        try:
            extra = shlex.split(self.cbz_opts.text())
        except ValueError:
            extra = [self.cbz_opts.text().strip() + "  (unbalanced quote)"]
        flags = cbz_args(probe) + extra
        self.cbz_flags.setText(" ".join(flags) or "nothing (plugin defaults)")

    def _show_cbz_version(self, st):
        old = (st is not None and st.installed is not None
               and plugins.version_tuple(st.installed.version) < CBZ_OPTIONS_SINCE)
        if old:
            self.cbz_version_note.setText(
                f"The installed CBZ Output is {st.installed.version}, which has no options: "
                "conversions will fail if any are changed here. Reinstall it from Calibre "
                "plugins above to get 1.1.")
        self.cbz_version_note.setVisible(old)

    # -- helpers -----------------------------------------------------------------
    def show_tools(self, tools: dict, plugin_status: dict):
        for name, lab in self.tool_labels.items():
            path = tools.get(name)
            lab.setText(path or "not found")
            lab.setStyleSheet(f"color: {theme.MUTED if path else theme.ERR}")
        self._status = plugin_status
        self._show_cbz_version(plugin_status.get("cbz"))
        have_customize = bool(tools.get("calibre-customize"))
        for key, (edit, lab, install) in self.plugin_rows.items():
            st = plugin_status.get(key)
            if st is None:
                lab.setText("Checking\u2026")
                install.setEnabled(False)
                continue
            found = st.path is not None and st.path.exists()
            auto = "" if key in self.s.plugin_paths else (str(st.path) if found else "")
            # Show the found location unless the person typed their own.
            if edit.text() in ("", self._auto_paths.get(key, "")):
                edit.setText(auto)
                self._auto_paths[key] = auto
            color = {True: theme.OK, False: theme.WARN, None: theme.MUTED}[st.ok]
            where = ""
            if st.path is not None and not found:
                where = " (that file doesn't exist)"
            lab.setText(f'<span style="color:{color}">{st.summary()}</span>{where}')
            install.setText("Reinstall" if st.installed else "Install")
            install.setEnabled(have_customize and found and st.checked)

    def current_plugin_paths(self) -> dict[str, str]:
        """Paths the person chose by hand (auto-detected ones are left out)."""
        out = {}
        for key, (edit, _lab, _btn) in self.plugin_rows.items():
            text = edit.text().strip()
            if text and text != self._auto_paths.get(key, ""):
                out[key] = text
        return out

    def _browse_plugin(self, key: str):
        edit = self.plugin_rows[key][0]
        start = str(Path(edit.text()).parent) if edit.text() else str(Path.home() / "Downloads")
        f, _ = QFileDialog.getOpenFileName(self, "Plugin zip", start, "Calibre plugin (*.zip)")
        if f:
            edit.setText(f)
            self._do_recheck()

    def _do_install(self, key: str):
        st = self._status.get(key)
        if st is None or st.path is None:
            return
        for _edit, _lab, btn in self.plugin_rows.values():
            btn.setEnabled(False)
        self.plugin_rows[key][1].setText("Installing\u2026")
        self._install(key, st.path, self)

    def install_finished(self, key: str, ok: bool, output: str):
        if not ok:
            last = output.strip().splitlines()[-1:] or ["no output"]
            self.plugin_rows[key][1].setText(
                f'<span style="color:{theme.ERR}">Install failed: {last[0][:120]}</span>')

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
        s.plugin_paths = self.current_plugin_paths()
        s.comic_keywords = [k.strip() for k in self.keywords.text().split(",") if k.strip()]
        s.comic_image_ratio = self.ratio.value()
        s.epub_options = self.epub_opts.text().strip()
        s.cbz_options = self.cbz_opts.text().strip()
        for k, v in self._cbz_values().items():
            setattr(s, k, v)
        s.workers = self.workers.value()
        s.output_dir = self.out_dir.text().strip() or s.output_dir
        s.save_copy = self.save_copy.isChecked()
        s.name_template = self.template.text().strip() or "{author}/{title}.{ext}"
        return s
