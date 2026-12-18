"""Settings: tools and plugins, DRM keys, output rules, naming."""
from __future__ import annotations

import copy
import shlex
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from . import calibre, dedrm, plugins, theme
from .cbz_widget import CbzOptions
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

        col.addWidget(self._build_dedrm_group())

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
        self.lookup_titles = QCheckBox("Look up titles that are only an Amazon ID on Amazon "
                                       "(Calibre's metadata download)")
        self.lookup_titles.setChecked(self.s.lookup_titles)
        self.lookup_titles.setToolTip("Uses Calibre's Amazon.com metadata source, which searches "
                                      "amazon.com. All books are looked up in one Calibre process, "
                                      "and found titles are remembered.")
        f.addRow("", self.lookup_titles)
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
    # -- DRM removal ------------------------------------------------------------------
    def _build_dedrm_group(self) -> QGroupBox:
        g = QGroupBox("DRM removal")
        f = QFormLayout(g)
        self.dedrm_method = QComboBox()
        self.dedrm_method.addItem("Calibre's DeDRM plugin", "calibre")
        self.dedrm_method.addItem("A DeDRM tools folder", "folder")
        self.dedrm_method.setCurrentIndex(max(0, self.dedrm_method.findData(self.s.dedrm_method)))
        self.dedrm_method.currentIndexChanged.connect(self._dedrm_method_changed)
        f.addRow("Use", self.dedrm_method)

        self.dedrm_calibre_note = QLabel(
            "DeDRM runs inside Calibre when a book is imported, with the keys set in Calibre → "
            "Preferences → Plugins → DeDRM → Customize plugin.")
        self.dedrm_calibre_note.setWordWrap(True)
        self.dedrm_calibre_note.setObjectName("muted")
        f.addRow(self.dedrm_calibre_note)

        # A DeDRM tools folder: its plugin, archiver and key file
        self.dedrm_box = QWidget()
        bf = QFormLayout(self.dedrm_box)
        bf.setContentsMargins(0, 0, 0, 0)
        intro = QLabel("An unzipped DeDRM release, such as Downloads\\DeDRM_toolsv2. Bookhopper uses "
                       "its DeDRM_plugin.zip (install it under Calibre plugins above to replace Calibre's copy), runs its "
                       "archiver to collect your Kindle books into archived_kfx, and points "
                       "Calibre's DeDRM at the oldbooks.k4i key file the archiver writes.")
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        bf.addRow(intro)
        self.dedrm_folder = QLineEdit(self.s.dedrm_folder)
        self.dedrm_folder.setObjectName("mono")
        found = dedrm.tool_folders()
        if not self.s.dedrm_folder and found:
            self.dedrm_folder.setText(str(found[0]))
        self.dedrm_folder.setPlaceholderText(r"e.g. C:\Users\you\Downloads\DeDRM_toolsv2")
        self.dedrm_folder.editingFinished.connect(self._dedrm_folder_changed)
        browse = QPushButton("Browse")
        browse.clicked.connect(self._browse_dedrm)
        bf.addRow("Tools folder", _row(self.dedrm_folder, browse))
        self.dedrm_summary = QLabel()
        self.dedrm_summary.setObjectName("muted")
        self.dedrm_summary.setWordWrap(True)
        bf.addRow("", self.dedrm_summary)

        self.archiver = QComboBox()
        bf.addRow("Archiver", self.archiver)
        self.archiver_args = QLineEdit(self.s.archiver_args)
        self.archiver_args.setObjectName("mono")
        self.archiver_args.setPlaceholderText(dedrm.DEFAULT_ARGS)
        bf.addRow("Arguments", self.archiver_args)
        hint = QLabel("{content} your Kindle folder (the archiver's own default if it doesn't "
                      "exist) · {output} the folder's archived_kfx · {keyfile} its oldbooks.k4i · "
                      "{folder} the tools folder. Write default to keep an argument's default.")
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        bf.addRow("", hint)
        self.run_archiver = QCheckBox("Run the archiver when scanning, then scan archived_kfx")
        self.run_archiver.setChecked(self.s.run_archiver)
        bf.addRow("", self.run_archiver)

        self.keyfile_status = QLabel()
        self.keyfile_status.setWordWrap(True)
        self.keyfile_btn = QPushButton("Use it in Calibre's DeDRM")
        self.keyfile_btn.setToolTip("Sets DeDRM's extra key file (Calibre → Preferences → Plugins → "
                                    "DeDRM → Customize) to this oldbooks.k4i. Close Calibre first.")
        self.keyfile_btn.clicked.connect(self._use_keyfile)
        line = QWidget()
        lay = QHBoxLayout(line)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.keyfile_status, 1)
        lay.addWidget(self.keyfile_btn)
        bf.addRow("Key file", line)
        f.addRow(self.dedrm_box)
        self._dedrm_folder_changed(recheck=False)
        self._dedrm_method_changed()
        return g

    def current_dedrm(self) -> tuple[str, str]:
        """(method, folder) as chosen in the dialog, for checking plugins before Save."""
        return self.dedrm_method.currentData(), self.dedrm_folder.text().strip()

    def _dedrm_method_changed(self, *_):
        folder = self.dedrm_method.currentData() == "folder"
        self.dedrm_box.setVisible(folder)
        self.dedrm_calibre_note.setVisible(not folder)
        if self._status:
            self._do_recheck()

    def _browse_dedrm(self):
        start = self.dedrm_folder.text() or str(Path.home() / "Downloads")
        d = QFileDialog.getExistingDirectory(self, "DeDRM tools folder", start)
        if d:
            self.dedrm_folder.setText(d)
            self._dedrm_folder_changed()

    def _dedrm_folder_changed(self, recheck: bool = True):
        text = self.dedrm_folder.text().strip()
        keep = self.archiver.currentData() or self.s.archiver_name
        self.archiver.clear()
        if not text:
            self.folder_info = None
            self.dedrm_summary.setText("Choose the folder you unzipped DeDRM into.")
        elif not Path(text).expanduser().is_dir():
            self.folder_info = None
            self.dedrm_summary.setText(f'<span style="color:{theme.WARN}">That folder doesn\'t exist.</span>')
        else:
            info = self.folder_info = dedrm.inspect(text, keep)
            self.dedrm_summary.setText(info.summary())
            for exe in info.choices:
                self.archiver.addItem(exe.name, exe.name)
            if info.archiver is not None:
                self.archiver.setCurrentIndex(max(0, self.archiver.findData(info.archiver.name)))
        self.archiver.setEnabled(self.archiver.count() > 0)
        self._show_keyfile()
        if recheck and self._status:
            self._do_recheck()

    def _show_keyfile(self):
        info = self.folder_info
        if info is None:
            self.keyfile_status.setText("")
            self.keyfile_btn.setEnabled(False)
            return
        current = dedrm.extra_keyfile(self.bin.text().strip())
        if dedrm.same_file(current, info.keyfile):
            text = f'<span style="color:{theme.OK}">Calibre\'s DeDRM uses {info.keyfile.name}</span>'
        elif current:
            text = (f'<span style="color:{theme.WARN}">Calibre\'s DeDRM uses another key file: '
                    f'{current}</span>')
        else:
            text = f'<span style="color:{theme.WARN}">Calibre\'s DeDRM has no extra key file set</span>'
        self.keyfile_status.setText(text)
        self.keyfile_btn.setEnabled(info.keyfile.is_file() and not dedrm.same_file(current, info.keyfile))

    def _use_keyfile(self):
        info = self.folder_info
        if info is None:
            return
        try:
            path = dedrm.set_extra_keyfile(info.keyfile, self.bin.text().strip())
        except (OSError, ValueError) as e:
            self.keyfile_status.setText(f'<span style="color:{theme.ERR}">Couldn\'t set it: {e}</span>')
            return
        self._show_keyfile()
        self.keyfile_status.setToolTip(f"Saved in {path}. Restart Calibre if it was open.")

    def _build_cbz_group(self) -> QGroupBox:
        """Controls for the CBZ Output plugin's options (the same ones as its page in Calibre)."""
        g = QGroupBox("CBZ output")
        f = QFormLayout(g)
        self.cbz_version_note = QLabel()
        self.cbz_version_note.setWordWrap(True)
        self.cbz_version_note.setStyleSheet(f"color: {theme.WARN}")
        self.cbz_version_note.hide()
        f.addRow(self.cbz_version_note)

        self.cbz_form = CbzOptions({k: getattr(self.s, k) for k in CBZ_OPTION_DEFAULTS})
        f.addRow(self.cbz_form)
        form = self.cbz_form
        self.cbz_format, self.cbz_quality = form.format, form.quality
        self.cbz_max_w, self.cbz_max_h = form.max_w, form.max_h
        self.cbz_gray, self.cbz_cover, self.cbz_info = form.gray, form.cover, form.info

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
        reset.clicked.connect(lambda: self.cbz_form.set_values(CBZ_OPTION_DEFAULTS))
        line = QWidget()
        lay = QHBoxLayout(line)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.cbz_flags, 1)
        lay.addWidget(reset)
        f.addRow("Passes", line)

        self.cbz_form.changed.connect(self._cbz_changed)
        self.cbz_opts.textChanged.connect(self._cbz_changed)
        self._cbz_changed()
        return g

    def _cbz_changed(self, *_):
        try:
            extra = shlex.split(self.cbz_opts.text())
        except ValueError:
            extra = [self.cbz_opts.text().strip() + "  (unbalanced quote)"]
        flags = cbz_args(self.s, self.cbz_form.values()) + extra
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
        self._show_keyfile()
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
        for k, v in self.cbz_form.values().items():
            setattr(s, k, v)
        s.workers = self.workers.value()
        s.output_dir = self.out_dir.text().strip() or s.output_dir
        s.save_copy = self.save_copy.isChecked()
        s.name_template = self.template.text().strip() or "{author}/{title}.{ext}"
        s.dedrm_method, s.dedrm_folder = self.current_dedrm()
        s.archiver_name = self.archiver.currentData() or ""
        s.archiver_args = self.archiver_args.text().strip() or dedrm.DEFAULT_ARGS
        s.run_archiver = self.run_archiver.isChecked()
        s.lookup_titles = self.lookup_titles.isChecked()
        return s
