"""The main window: sources and stages on the left, the queue in the middle, details on the right."""
from __future__ import annotations

import copy
import html
import json
from pathlib import Path

from PySide6.QtCore import QProcess, QSettings, QSize, Qt, QTime, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QMainWindow, QMenu, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QTableView,
                               QToolBar, QToolButton,
                               QVBoxLayout, QWidget)

from . import __version__, calibre, dedrm, detect, kfxmeta, kindle, plugins, theme
from .cbz_widget import CbzOptions
from .config import CBZ_OPTIONS_SINCE, Settings, cbz_args, cbz_values, expand
from .frozen import process_env
from .icon import app_icon
from .lookup import TitleLookup
from .models import ATTENTION, DONE, FAILED, QUEUED, RUNNING, STAGES, Book
from .queue_model import CHECK, STATUS, TITLE, CheckDelegate, CheckHeader, QueueModel, StatusDelegate
from .runner import Manager, _quote
from .settings_dialog import SettingsDialog

CUSTOM = "cbz-custom"
REPO_URL = "https://github.com/dexxfm/bookhopper"
OUTPUT_CHOICES = [("Follow setting", ""), ("EPUB", "epub"), ("CBZ", "cbz"),
                  ("CBZ, custom options", CUSTOM)]


def output_choice(b: Book) -> str:
    """The Output dropdown's value for a book."""
    return CUSTOM if b.cbz_options is not None else b.output_override
ADD_LIBRARY = "Add library…"


def section(text: str) -> QLabel:
    lab = QLabel(text.upper())
    lab.setObjectName("section")
    return lab


def muted(text: str = "") -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("muted")
    lab.setWordWrap(True)
    return lab


def home_short(path: str) -> str:
    """A path with the home folder shown as ~."""
    return path.replace(str(Path.home()), "~")


def book_from(found: detect.Found) -> Book:
    return Book(path=found.path, title=found.title, source_fmt=found.fmt,
                asin=found.asin, drm=found.drm, author=found.author)


class DropFrame(QFrame):
    dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setObjectName("drop")
        self.setAcceptDrops(True)
        lay = QHBoxLayout(self)
        lab = QLabel("↑  Drop .kfx, .kfx-zip, .azw, .azw3 or a whole book folder here")
        lab.setObjectName("muted")
        lab.setAlignment(Qt.AlignCenter)
        lay.addWidget(lab)

    def _hover(self, on: bool):
        self.setProperty("hover", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._hover(True)

    def dragLeaveEvent(self, e):
        self._hover(False)

    def dropEvent(self, e):
        self._hover(False)
        paths = [Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.dropped.emit(paths)


class MainWindow(QMainWindow):
    def __init__(self, store: QSettings | None = None):
        super().__init__()
        self.store = store or QSettings("Bookhopper", "Bookhopper")
        self.settings = Settings.from_json(self.store.value("settings", "", str))
        self.done_keys: set[str] = set(self.store.value("done", [], list) or [])
        self.tools: dict = {}
        self.plugins: dict = {"DeDRM": None, "KFX Input": None, "cbz": None}
        self.plugin_status: dict[str, plugins.Status] = {}
        self._install_proc: QProcess | None = None
        self._dialog: SettingsDialog | None = None
        self._check_proc: QProcess | None = None
        self._archiver_proc: QProcess | None = None

        self.model = QueueModel()
        self.model.output_mode = self.settings.output_mode
        self.manager = Manager()
        self.manager.changed.connect(self._book_changed)
        self.manager.log.connect(self.log)
        self.manager.idle.connect(self._update_counts)
        self.lookup = TitleLookup(self)
        self.lookup.found.connect(self._title_found)
        self.lookup.missed.connect(self._title_missed)
        self.lookup.changed.connect(self._update_counts)
        # Titles found on Amazon before, by ASIN, so they're never looked up twice
        self.found_titles: dict[str, dict] = self._load_titles()

        self.setWindowTitle("Bookhopper — Kindle → Calibre")
        self.setWindowIcon(app_icon())
        self.resize(1440, 860)
        self.setAcceptDrops(True)
        self._build_toolbar()
        root = QWidget()
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._build_side())
        lay.addWidget(self._build_center(), 1)
        lay.addWidget(self._build_inspector())
        self.setCentralWidget(root)
        self.summary = QLabel()
        self.statusBar().addWidget(self.summary, 1)
        self.workers_label = QLabel()
        self.statusBar().addPermanentWidget(self.workers_label)

        self.check_tools(self.settings.calibre_bin, self.settings.cbz_plugin_name)
        self._show_book(None)
        self._update_counts()
        self.log("Ready. Scan your Kindle folder or drop books here.", "info")

    # ---- layout -------------------------------------------------------------
    def _build_toolbar(self):
        tb = QToolBar("Main")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(tb)
        self.brand = QToolButton()
        self.brand.setObjectName("brand")
        self.brand.setIcon(app_icon())
        self.brand.setIconSize(QSize(28, 28))
        self.brand.setText("Bookhopper")
        self.brand.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.brand.setToolTip("About Bookhopper")
        self.brand.setAutoRaise(True)
        self.brand.clicked.connect(self.about)
        tb.addWidget(self.brand)
        tb.addSeparator()
        a_add = QAction("+  Add files…", self, shortcut=QKeySequence.Open, triggered=self.add_files)
        self.a_scan = a_scan = QAction("Scan Kindle folder", self, shortcut="Ctrl+R", triggered=self.scan)
        self.a_run = QAction("▶  Run pipeline", self, shortcut="Ctrl+Return", triggered=self.run_checked)
        self.a_run.setToolTip("Run the checked books")
        self.a_stop = QAction("■  Stop", self, triggered=self.stop, enabled=False)
        for a in (a_add, a_scan, self.a_run, self.a_stop):
            tb.addAction(a)
        tb.widgetForAction(self.a_run).setObjectName("primary")
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        tb.addWidget(muted("Calibre library  "))
        self.lib_combo = QComboBox()
        self.lib_combo.setMinimumWidth(240)
        self.lib_combo.activated.connect(self._library_picked)
        tb.addWidget(self.lib_combo)
        self._fill_libraries()
        tb.addAction(QAction("Settings", self, shortcut=QKeySequence.Preferences,
                             triggered=self.open_settings))

    def about(self):
        box = QMessageBox(self)
        box.setWindowTitle("About Bookhopper")
        box.setIconPixmap(app_icon().pixmap(96, 96))
        box.setTextFormat(Qt.RichText)
        box.setText(f"<h3>Bookhopper {__version__}</h3>"
                    "<p>Imports Kindle books into Calibre, removes their DRM with DeDRM, and "
                    "converts them to EPUB or CBZ.</p>"
                    f'<p><a href="{REPO_URL}">{REPO_URL}</a></p>')
        box.exec()

    def _build_side(self) -> QWidget:
        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(300)
        v = QVBoxLayout(side)
        v.setContentsMargins(16, 20, 16, 16)
        v.setSpacing(8)
        v.addWidget(section("Source"))
        self.src_label = QLabel()
        self.src_label.setObjectName("mono")
        self.src_label.setWordWrap(True)
        self.src_label.setStyleSheet(f"background: {theme.PANEL}; border: 1px solid {theme.LINE};"
                                     "border-radius: 6px; padding: 8px;")
        v.addWidget(self.src_label)
        self.src_app = muted()
        v.addWidget(self.src_app)
        change = QPushButton("Change folder…")
        self.src_menu = QMenu(change)
        self.src_menu.setToolTipsVisible(True)
        self.src_menu.aboutToShow.connect(self._fill_source_menu)
        change.setMenu(self.src_menu)
        v.addWidget(change)
        self.src_count = muted("Not scanned yet")
        v.addWidget(self.src_count)
        v.addSpacing(14)

        v.addWidget(section("Pipeline stages"))
        self.stage_boxes: dict[str, QCheckBox] = {}
        self.stage_notes: dict[str, QLabel] = {}
        for key, title, sub in [
            ("remove_drm", "Remove DRM", "DeDRM plugin, or skip if already done by hand"),
            ("convert", "Convert", "ebook-convert + KFX Input, CBZ Output"),
            ("add_to_library", "Add to Calibre library", "calibredb add, merge metadata"),
            ("keep_originals", "Keep originals", "Store the KFX as an extra format"),
        ]:
            box = QCheckBox(title)
            box.setChecked(bool(getattr(self.settings, key)))
            box.toggled.connect(lambda on, k=key: self._set(k, on))
            self.stage_boxes[key] = box
            v.addWidget(box)
            sl = muted(sub)
            sl.setContentsMargins(26, 0, 0, 4)
            sl.setWordWrap(True)
            self.stage_notes[key] = sl
            v.addWidget(sl)
        v.addSpacing(14)

        v.addWidget(section("Output format"))
        self.fmt_combo = QComboBox()
        for text, val in [("Auto (comics → CBZ, books → EPUB)", "auto"),
                          ("Always EPUB", "epub"), ("Always CBZ", "cbz")]:
            self.fmt_combo.addItem(text, val)
        self.fmt_combo.setCurrentIndex(max(0, self.fmt_combo.findData(self.settings.output_mode)))
        self.fmt_combo.currentIndexChanged.connect(
            lambda _i: self._set("output_mode", self.fmt_combo.currentData()))
        v.addWidget(self.fmt_combo)
        v.addStretch(1)

        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {theme.LINE}")
        v.addWidget(line)
        self.tool_status: dict[str, QLabel] = {}
        for key in ("calibre", "DeDRM", "KFX Input", "cbz"):
            lab = muted()
            self.tool_status[key] = lab
            v.addWidget(lab)
        link = QPushButton("Open settings →")
        link.setFlat(True)
        link.setStyleSheet("QPushButton { border: none; background: none; color: #7FB0FF;"
                           "text-align: left; padding: 2px 0; }")
        link.clicked.connect(self.open_settings)
        v.addWidget(link)
        self._show_source()
        return side

    def _build_center(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(16, 16, 16, 16)
        v.setSpacing(12)
        self.drop = DropFrame()
        self.drop.dropped.connect(self.add_paths)
        v.addWidget(self.drop)

        self.table = QTableView()
        self.table.setHorizontalHeader(CheckHeader(self.model, self.table))
        self.table.setModel(self.model)
        self.table.setItemDelegateForColumn(STATUS, StatusDelegate(self.table))
        self.table.setItemDelegateForColumn(CHECK, CheckDelegate(self.table))
        self.model.checks_changed.connect(self._update_counts)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        h = self.table.horizontalHeader()
        h.setHighlightSections(False)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        h.setSectionResizeMode(QHeaderView.Interactive)
        h.setSectionResizeMode(TITLE, QHeaderView.Stretch)
        h.setSectionResizeMode(CHECK, QHeaderView.Fixed)
        self.table.setColumnWidth(CHECK, 40)
        h.setToolTip("Tick the books to run. The box at the top checks or unchecks them all.")
        for col, width in zip(range(TITLE + 1, STATUS + 1), (110, 60, 60, 76, 64, 120)):
            self.table.setColumnWidth(col, width)
        self.table.selectionModel().currentRowChanged.connect(
            lambda cur, _prev: self._show_book(self._book_at(cur.row())))
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        del_act = QAction(self.table, shortcut=QKeySequence.Delete, triggered=self.remove_selected)
        self.table.addAction(del_act)
        space = QAction(self.table, shortcut=QKeySequence(Qt.Key_Space), triggered=self.toggle_selected)
        space.setShortcutContext(Qt.WidgetShortcut)
        self.table.addAction(space)
        v.addWidget(self.table, 3)

        head = QHBoxLayout()
        title = QLabel("Log")
        title.setStyleSheet("font-weight: 600")
        head.addWidget(title)
        head.addStretch(1)
        for text, fn in (("Copy", self._copy_log), ("Clear", lambda: self.log_view.clear())):
            b = QPushButton(text)
            b.setFlat(True)
            b.setStyleSheet(f"QPushButton {{ border: none; background: none; color: {theme.MUTED}; padding: 2px 6px; }}")
            b.clicked.connect(fn)
            head.addWidget(b)
        v.addLayout(head)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        v.addWidget(self.log_view, 2)
        return w

    def _build_inspector(self) -> QWidget:
        ins = QFrame()
        ins.setObjectName("inspector")
        ins.setFixedWidth(310)
        outer = QVBoxLayout(ins)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        v = QVBoxLayout(body)
        v.setContentsMargins(20, 20, 20, 20)
        v.setSpacing(6)
        self.i_title = QLabel()
        self.i_title.setWordWrap(True)
        self.i_title.setStyleSheet("font-size: 15px; font-weight: 600")
        self.i_author = muted()
        self.i_meta = muted()
        for x in (self.i_title, self.i_author, self.i_meta):
            v.addWidget(x)
        v.addSpacing(16)
        v.addWidget(section("Pipeline"))
        self.i_stages: list[tuple[QLabel, QLabel, QLabel]] = []
        for name in STAGES:
            row = QHBoxLayout()
            icon = QLabel()
            icon.setFixedWidth(22)
            icon.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
            col = QVBoxLayout()
            col.setSpacing(0)
            t = QLabel(name)
            n = muted()
            col.addWidget(t)
            col.addWidget(n)
            row.addWidget(icon)
            row.addLayout(col, 1)
            v.addLayout(row)
            self.i_stages.append((icon, t, n))
        self.i_reason = muted()
        v.addWidget(self.i_reason)
        v.addSpacing(16)
        v.addWidget(section("Output for this item"))
        self.i_fmt = QComboBox()
        for text, val in OUTPUT_CHOICES:
            self.i_fmt.addItem(text, val)
        self.i_fmt.setToolTip("\u201cCBZ, custom options\u201d gives this book its own CBZ "
                              "settings instead of the ones in Settings.")
        self.i_fmt.activated.connect(self._override_changed)
        v.addWidget(self.i_fmt)

        # This book's own CBZ options, shown for "CBZ, custom options"
        self.i_cbz_box = QFrame()
        self.i_cbz_box.setStyleSheet(f"QFrame#cbzbox {{ border: 1px solid {theme.LINE}; border-radius: 8px; }}")
        self.i_cbz_box.setObjectName("cbzbox")
        cb = QVBoxLayout(self.i_cbz_box)
        cb.setContentsMargins(10, 10, 10, 10)
        self.i_cbz = CbzOptions(compact=True)
        self.i_cbz.changed.connect(self._book_cbz_changed)
        cb.addWidget(self.i_cbz)
        self.i_cbz_flags = muted()
        self.i_cbz_flags.setObjectName("mono")
        self.i_cbz_flags.setStyleSheet(f"color: {theme.MUTED}")
        cb.addWidget(self.i_cbz_flags)
        reset = QPushButton("Copy from Settings")
        reset.setToolTip("Start again from the CBZ options in Settings")
        reset.clicked.connect(lambda: self.i_cbz.set_values(cbz_values(self.settings)))
        cb.addWidget(reset)
        self.i_cbz_box.hide()
        v.addWidget(self.i_cbz_box)
        self._showing = False
        self.i_out = QLabel()
        self.i_out.setObjectName("mono")
        self.i_out.setWordWrap(True)
        self.i_out.setStyleSheet(f"color: {theme.MUTED}")
        self.i_out.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.i_out)
        self.i_message = muted()
        v.addWidget(self.i_message)
        btns = QHBoxLayout()
        self.i_show = QPushButton("Show in folder")
        self.i_show.clicked.connect(self._show_in_folder)
        btns.addWidget(self.i_show)
        btns.addStretch(1)
        v.addLayout(btns)
        v.addStretch(1)
        self.current: Book | None = None
        return ins

    # ---- settings -----------------------------------------------------------
    def _set(self, key: str, value):
        setattr(self.settings, key, value)
        if key == "output_mode":
            self.model.output_mode = value
            self.model.refresh_all()
        if key == "remove_drm":
            self._show_source()
        self.save_settings()

    def save_settings(self):
        self.store.setValue("settings", self.settings.to_json())

    def _fill_libraries(self):
        self.lib_combo.blockSignals(True)
        self.lib_combo.clear()
        for lib in self.settings.all_libraries():
            self.lib_combo.addItem(lib.replace(str(Path.home()), "~"), lib)
        self.lib_combo.addItem(ADD_LIBRARY, None)
        self.lib_combo.setCurrentIndex(0)
        self.lib_combo.blockSignals(False)

    def _library_picked(self, idx: int):
        lib = self.lib_combo.itemData(idx)
        if lib is None:
            d = QFileDialog.getExistingDirectory(self, "Calibre library folder", str(Path.home()))
            if not d:
                self._fill_libraries()
                return
            lib = d
        if lib not in self.settings.libraries:
            self.settings.libraries.append(lib)
        self.settings.library = lib
        self.save_settings()
        self._fill_libraries()
        self._update_counts()

    def open_settings(self):
        dlg = SettingsDialog(self.settings, self.tools, self.plugin_status, self.check_tools,
                             self.install_plugin, self)
        self._dialog = dlg
        if dlg.exec():
            self.settings = dlg.result_settings()
            self.save_settings()
            self._show_source()
            self.check_tools(self.settings.calibre_bin, self.settings.cbz_plugin_name)
            self._update_counts()
        self._dialog = None

    def check_tools(self, bin_dir: str, cbz_name: str, dialog=None):
        """Find the Calibre tools and plugin zips, then ask calibre-customize what's installed."""
        probe = copy.deepcopy(self.settings)
        probe.calibre_bin, probe.cbz_plugin_name = bin_dir, cbz_name or "CBZ Output"
        if dialog is not None:
            probe.plugin_paths = dialog.current_plugin_paths()
            probe.dedrm_method, probe.dedrm_folder = dialog.current_dedrm()
        self.tools = calibre.find_tools(bin_dir)
        self._set_plugin_status(plugins.statuses(probe, None))
        exe = self.tools.get("calibre-customize")
        if not exe:
            self._set_plugin_status(plugins.statuses(probe, ""))
            return
        self._stop_check()
        proc = QProcess(self)
        proc.setProcessEnvironment(process_env())
        proc.setProcessChannelMode(QProcess.MergedChannels)
        self._check_proc = proc

        def done(_code, _status):
            if self._check_proc is not proc:
                return
            self._check_proc = None
            out = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")
            self._set_plugin_status(plugins.statuses(probe, out))
            proc.deleteLater()

        proc.finished.connect(done)
        proc.start(exe, ["-l"])

    def _set_plugin_status(self, status: dict):
        self.plugin_status = status
        self.plugins = {k: st.ok for k, st in status.items()}
        self._refresh_tool_status()

    def install_plugin(self, key: str, path: Path, dialog=None):
        """Install a plugin zip (or source folder) with calibre-customize, then check again."""
        exe = self.tools.get("calibre-customize")
        if not exe or self._install_proc is not None:
            return
        args = plugins.install_args(path)
        self.log(f"$ calibre-customize {' '.join(args)}", "cmd")
        proc = QProcess(self)
        proc.setProcessEnvironment(process_env())
        proc.setProcessChannelMode(QProcess.MergedChannels)
        self._install_proc = proc

        def done(code, _status):
            self._install_proc = None
            out = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace").strip()
            for line in out.splitlines()[-3:]:
                self.log("    " + line, "out")
            if code == 0:
                self.log("Plugin installed. Restart Calibre if it is open.", "info")
            else:
                self.log(f"Installing the plugin failed (exit {code})", "error")
            proc.deleteLater()
            if dialog is not None:
                dialog.install_finished(key, code == 0, out)
                self.check_tools(dialog.bin.text().strip(), dialog.cbz_name.text().strip(), dialog)
            else:
                self.check_tools(self.settings.calibre_bin, self.settings.cbz_plugin_name)

        proc.finished.connect(done)
        proc.start(exe, args)

    def _stop_check(self):
        proc, self._check_proc = self._check_proc, None
        if proc is not None:
            proc.kill()
            proc.waitForFinished(1000)
            proc.deleteLater()

    def _refresh_tool_status(self):
        def put(key, ok, text):
            mark = {True: ("●", theme.OK), False: ("●", theme.WARN), None: ("○", theme.MUTED)}[ok]
            self.tool_status[key].setText(f'<span style="color:{mark[1]}">{mark[0]}</span>&nbsp; {html.escape(text)}')
        missing = [k for k in ("calibredb", "ebook-convert") if not self.tools.get(k)]
        put("calibre", not missing, "Calibre found" if not missing else f"Missing: {', '.join(missing)}")
        for key in ("DeDRM", "KFX Input", "cbz"):
            st = self.plugin_status.get(key)
            if st is None:
                put(key, None, "Checking plugins\u2026")
                continue
            put(key, st.ok, f"{st.name} plugin {st.summary()}")
            self.tool_status[key].setToolTip(str(st.path) if st.path else "")
        if self._dialog is not None:
            self._dialog.show_tools(self.tools, self.plugin_status)

    # ---- adding books ---------------------------------------------------------
    def _show_source(self):
        # Let long paths (the Store app's has no spaces) wrap after \ / and _
        shown = home_short(self.settings.kindle_dir)
        for ch in ("\\", "/", "_"):
            shown = shown.replace(ch, ch + "\u200b")
        self.src_label.setText(shown)
        self.src_label.setToolTip(self.settings.kindle_dir)
        app = kindle.label_for(self.settings.kindle_dir)
        self.src_app.setText(app)
        self.src_app.setVisible(bool(app))
        folder = self._dedrm_folder()
        self.a_scan.setText("Archive && scan" if folder and self.settings.run_archiver
                            else "Scan Kindle folder")
        note = ("DeDRM on import, with the keys and archiver from "
                f"{Path(self.settings.dedrm_folder).name}" if folder
                else "DeDRM plugin, or skip if already done by hand")
        self.stage_notes["remove_drm"].setText(note)

    def _dedrm_folder(self) -> dedrm.Folder | None:
        """The DeDRM tools folder, when Settings → DRM removal uses one and DRM removal is on."""
        s = self.settings
        if s.dedrm_method != "folder" or not s.dedrm_folder or not s.remove_drm:
            return None
        return dedrm.inspect(s.dedrm_folder, s.archiver_name)

    def _fill_source_menu(self):
        """The Change folder menu: the Kindle folders on this computer, then a folder picker.

        Rebuilt each time it opens, since a Kindle app may have made its folder since."""
        menu = self.src_menu
        menu.clear()
        for f in kindle.folders():
            act = menu.addAction(f"{f.label} \u00b7 {home_short(str(f.path))}")
            act.setCheckable(True)
            act.setChecked(dedrm.same_file(self.settings.kindle_dir, f.path))
            act.setToolTip(str(f.path))
            act.triggered.connect(lambda _on=False, p=str(f.path): self.set_source(p))
        if menu.actions():
            menu.addSeparator()
        menu.addAction("Choose another folder\u2026", self.pick_source)

    def pick_source(self):
        d = QFileDialog.getExistingDirectory(self, "Kindle content folder", self.settings.kindle_dir)
        if d:
            self.set_source(d)

    def set_source(self, path: str):
        """Use another Kindle folder and scan it."""
        self.settings.kindle_dir = path
        self.save_settings()
        self._show_source()
        self.scan()

    def scan(self):
        folder = self._dedrm_folder()
        if folder is not None:
            if self.settings.run_archiver:
                self.run_archiver(folder)
            else:
                self._scan_archived(folder)
            return
        src = expand(self.settings.kindle_dir)
        if not src.is_dir():
            self.src_count.setText("Folder not found")
            self.log(f"Kindle folder not found: {src}", "warn")
            return
        found = detect.scan(src)
        new = self._add_found(found)
        fresh = sum(1 for f in found if str(f.path) not in self.done_keys)
        self.src_count.setText(f"{len(found)} book{'' if len(found) == 1 else 's'} found, {fresh} not converted yet")
        self.log(f"scan  {src} → {len(found)} books, {new} added to the queue", "info")

    # ---- DeDRM tools folder: archiver ------------------------------------------------
    def run_archiver(self, folder: dedrm.Folder):
        """Run the folder's archiver over the Kindle folder, then scan what it wrote."""
        if self._archiver_proc is not None:
            return
        if folder.archiver is None:
            self.log(f"No archiver .exe in {folder.path}: scanning {folder.output.name} as it is", "warn")
            return self._scan_archived(folder)
        if not dedrm.can_run_archiver():
            self.log("The archiver only runs on Windows: scanning "
                     f"{folder.output.name} as it is", "warn")
            return self._scan_archived(folder)
        content = expand(self.settings.kindle_dir)
        args = dedrm.archiver_command(folder, self.settings.archiver_args,
                                      str(content) if content.is_dir() else "")
        self.log(f"$ {folder.archiver.name} {' '.join(_quote(a) for a in args)}", "cmd")
        self.src_count.setText("Archiving your Kindle books\u2026")
        proc = QProcess(self)
        proc.setProcessEnvironment(process_env())
        proc.setProcessChannelMode(QProcess.MergedChannels)
        proc.setWorkingDirectory(str(folder.path))   # where its own defaults point
        self._archiver_proc = proc
        self.a_scan.setEnabled(False)
        self._update_counts()

        def read():
            text = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")
            for line in text.splitlines():
                if line.strip():
                    self.log("    " + line.rstrip(), "out")

        def done(code, status):
            read()
            self._archiver_proc = None
            self.a_scan.setEnabled(True)
            proc.deleteLater()
            if status == QProcess.CrashExit:
                self.log("Archiver stopped", "warn")
            elif code != 0:
                self.log(f"Archiver exited with code {code}; scanning what it wrote", "warn")
            self._scan_archived(dedrm.inspect(folder.path, folder.archiver.name))

        def failed(err):
            if err == QProcess.FailedToStart:
                self.log(f"Could not start {folder.archiver}", "error")
                self._archiver_proc = None
                self.a_scan.setEnabled(True)
                self._update_counts()

        proc.readyReadStandardOutput.connect(read)
        proc.finished.connect(done)
        proc.errorOccurred.connect(failed)
        proc.start(str(folder.archiver), args)

    def _scan_archived(self, folder: dedrm.Folder):
        if not folder.output.is_dir():
            self.src_count.setText(f"No {folder.output.name} folder yet")
            self.log(f"Nothing archived yet: {folder.output} doesn't exist", "warn")
            self._update_counts()
            return
        found = detect.scan(folder.output)
        self._add_found(found)
        fresh = sum(1 for f in found if str(f.path) not in self.done_keys)
        self.src_count.setText(f"{len(found)} archived book{'' if len(found) == 1 else 's'}, {fresh} not converted yet")
        self.log(f"scan  {folder.output} → {len(found)} books", "info")
        if folder.keys and not dedrm.same_file(dedrm.extra_keyfile(self.settings.calibre_bin), folder.keyfile):
            self.log(f"Calibre's DeDRM isn't using {folder.keyfile.name}, so archived books may "
                     "keep their DRM. Settings → DRM removal → Use it in Calibre's DeDRM.", "warn")

    def stop(self):
        if self._archiver_proc is not None:
            self._archiver_proc.kill()
        self.manager.stop()

    def add_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "Add books", self.settings.kindle_dir,
            "Books (*.kfx *.kfx-zip *.azw *.azw3 *.azw4 *.mobi *.prc *.epub);;All files (*)")
        if files:
            self.add_paths([Path(f) for f in files])

    def add_paths(self, paths: list[Path]):
        found = detect.collect(paths)
        if not found:
            self.log("Nothing to add: no book files there", "warn")
            return
        n = self._add_found(found)
        self.log(f"added {n} book{'s' if n != 1 else ''}", "info")

    def _add_found(self, found: list[detect.Found]) -> int:
        books = []
        for f in found:
            b = book_from(f)
            if b.key in self.done_keys:
                b.status, b.message, b.checked = DONE, "Converted before", False
            books.append(b)
        known = {id(b) for b in self.model.books}
        n = self.model.add(books)
        if n and not self.table.currentIndex().isValid():
            self.table.selectRow(0)
        self._update_counts()
        added = [b for b in self.model.books if id(b) not in known]
        unknown = [b for b in added if b.title_unknown]
        known_before = [b for b in unknown if b.asin in self.found_titles]
        for b in known_before:
            self._apply_title(b, **self.found_titles[b.asin])
        if known_before:
            self.log(f"{len(known_before)} title{'s' if len(known_before) != 1 else ''} from "
                     "earlier Amazon lookups", "info")
        unknown = [b for b in unknown if b.title_unknown]
        if unknown:
            files = kfxmeta.library_files()
            self.log(f"Kindle library list: {files[0]}" if files else
                     "Kindle library list: not found (Kindle for PC's Cache folder, the Store "
                     "app's LocalState)", "info")
            if self.settings.lookup_titles:
                self.look_up(unknown)
            else:
                self.log(f"{len(unknown)} book{'s show' if len(unknown) != 1 else ' shows'} only "
                         "its Amazon ID. Right-click → Look up title on Amazon.", "info")
        return n

    # ---- titles from Amazon ---------------------------------------------------------
    def look_up(self, books: list[Book]):
        """Look books up on Amazon by ASIN, all in one Calibre process (see lookup.py)."""
        books = [b for b in books if b.asin]
        if not books:
            return
        exe = self.tools.get("calibre-debug")
        if not exe:
            self.log("Can't look titles up: Calibre's calibre-debug wasn't found. "
                     "Set the Calibre folder in Settings.", "warn")
            return
        n = self.lookup.add(books, exe)
        if n:
            self.log(f"looking up {n} title{'s' if n != 1 else ''} on Amazon by ASIN (Calibre's "
                     "metadata download; the first one waits for Calibre to start)", "info")

    def _load_titles(self) -> dict[str, dict]:
        try:
            data = json.loads(self.store.value("found_titles", "{}") or "{}")
        except (TypeError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        return {k: v for k, v in data.items()
                if isinstance(v, dict) and isinstance(v.get("title"), str) and v["title"]}

    def _apply_title(self, book: Book, title: str, authors: list | None = None):
        book.title = title
        if authors:
            book.author = " & ".join(authors)
        self.model.refresh(book)
        if book is self.current:
            self._show_book(book)

    def _title_found(self, book: Book, title: str, authors: list):
        old = book.title
        self._apply_title(book, title, authors)
        self.found_titles[book.asin] = {"title": title, "authors": list(authors)}
        self.store.setValue("found_titles", json.dumps(self.found_titles))
        by = f" by {book.author}" if authors else ""
        self.log(f"{book.asin} → {title}{by}", "info")
        if book.status == DONE and detect.looks_like_id(old, book.asin):
            self.log(f"  already in Calibre as {old}: run it again to rename the record, or use "
                     "Calibre's Edit metadata → Download metadata", "warn")

    def _title_missed(self, book: Book, why: str):
        self.log(f"{book.asin}: no title found on Amazon ({why})", "warn")

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.drop.dropEvent(e)

    # ---- running --------------------------------------------------------------
    def to_run(self) -> list[Book]:
        """Checked books that aren't already running or waiting to."""
        return [b for b in self.model.checked() if b.status != RUNNING and not self.manager.is_busy(b)]

    def run_checked(self):
        self.run_books(self.to_run())

    def toggle_selected(self):
        """Space: check the selected books, or uncheck them if they're all checked."""
        books = [self.model.books[r] for r in self._selected_rows()]
        if books:
            self.model.set_checked(books, not all(b.checked for b in books))

    def run_books(self, books: list[Book]):
        books = [b for b in books if b.status != RUNNING and not self.manager.is_busy(b)]
        if not books:
            self.log("Nothing to run: check the books to run in the queue", "info")
            return
        s = self.settings
        if not (s.remove_drm or s.convert or s.add_to_library):
            self.log("All stages are turned off", "warn")
            return
        if not self.tools.get("calibredb") or not self.tools.get("ebook-convert"):
            self.log("Calibre tools not found. Set the Calibre folder in Settings.", "error")
            return
        def warn(key, effect):
            st = self.plugin_status.get(key)
            if st is not None and st.ok is False:
                hint = " (found it: install it from Settings)" if st.path and st.path.exists() else ""
                self.log(f"{st.name} plugin {st.summary()}{hint}: {effect}", "warn")
        if s.remove_drm:
            warn("DeDRM", "books with DRM will stop at Convert")
            st = self.plugin_status.get("DeDRM")
            if st is not None and st.from_folder and st.differs:
                self.log(f"Calibre has DeDRM {st.installed.version}, not the {st.found_version} in "
                         "your DeDRM tools folder. Install it from Settings → Calibre plugins.", "warn")
            folder = self._dedrm_folder()
            if (folder is not None and folder.keys and any(b.source_fmt == "KFX-ZIP" for b in books)
                    and not dedrm.same_file(dedrm.extra_keyfile(s.calibre_bin), folder.keyfile)):
                self.log(f"Calibre's DeDRM isn't using {folder.keyfile.name}: archived books will keep "
                         "their DRM. Settings → DRM removal → Use it in Calibre's DeDRM.", "warn")
        if any(b.source_fmt.startswith("KFX") for b in books):
            warn("KFX Input", "KFX books can't be converted")
        if s.output_mode != "epub":
            warn("cbz", "CBZ output will fail")
            st = self.plugin_status.get("cbz")
            if (any(cbz_args(s, b.cbz_options) for b in books) and st is not None and st.installed is not None
                    and plugins.version_tuple(st.installed.version) < CBZ_OPTIONS_SINCE):
                self.log(f"CBZ Output {st.installed.version} has no options, so CBZ conversions with "
                         "the options set in Settings will fail. Reinstall it from Settings.", "warn")
        self.manager.run(books, s, self.tools)
        self._update_counts()

    def _book_changed(self, book: Book):
        if book.status == DONE:
            self.done_keys.add(book.key)
            self.store.setValue("done", sorted(self.done_keys))
            self.model.set_checked([book], False)     # so the next run picks up only what's left
        self.model.refresh(book)
        if book is self.current:
            self._show_book(book)
        self._update_counts()

    def _update_counts(self):
        c = self.model.counts()
        runnable = len(self.to_run())
        self.a_run.setText(f"▶  Run pipeline ({runnable})" if runnable else "▶  Run pipeline")
        self.a_run.setEnabled(runnable > 0)
        self.a_stop.setEnabled(self.manager.running or self._archiver_proc is not None)
        parts = [f"{c.get(k, 0)} {label}" for k, label in
                 [(DONE, "done"), (RUNNING, "running"), (QUEUED, "queued"),
                  (ATTENTION, "need attention"), (FAILED, "failed")] if c.get(k)]
        if self.model.books:
            parts.append(f"{len(self.model.checked())} of {len(self.model.books)} checked")
        if self.lookup.pending:
            n = self.lookup.pending
            parts.append(f"looking up {n} title{'s' if n != 1 else ''}")
        self.summary.setText(" · ".join(parts) or "Queue is empty")
        self.workers_label.setText(f"Workers: {self.settings.workers}    "
                                   f"Library: {self.settings.library.replace(str(Path.home()), '~')}")

    # ---- inspector ------------------------------------------------------------
    def _book_at(self, row: int) -> Book | None:
        return self.model.books[row] if 0 <= row < len(self.model.books) else None

    def _show_book(self, b: Book | None):
        self.current = b
        enabled = b is not None
        for w in (self.i_fmt, self.i_show):
            w.setEnabled(enabled)
        if b is None:
            self.i_cbz_box.hide()
            self.i_title.setText("No book selected")
            self.i_author.setText("")
            self.i_meta.setText("Add books, then pick one to see its details.")
            for icon, t, n in self.i_stages:
                icon.setText("")
                n.setText("")
            self.i_reason.setText("")
            self.i_out.setText("")
            self.i_message.setText("")
            return
        self.i_title.setText(b.title)
        self.i_author.setText(b.author or "Author unknown until import")
        bits = [b.source_fmt]
        if b.asin:
            bits.append(f"ASIN {b.asin}")
        bits.append({"present": "DRM present", "none": "No DRM", "removed": "DRM removed",
                     "failed": "DRM: no key"}.get(b.drm, "DRM unknown"))
        if b.series:
            idx = calibre._fmt_index(b.series_index)
            bits.append(f"{b.series} #{idx}" if idx else b.series)
        self.i_meta.setText(" · ".join(bits))
        icons = {"pending": ("○", "#5C6370"), "running": ("◉", theme.ACCENT),
                 "done": ("✓", theme.OK), "skipped": ("–", theme.MUTED),
                 "failed": ("✕", theme.ERR)}
        for i, (icon, t, n) in enumerate(self.i_stages):
            ch, color = icons.get(b.stages[i], icons["pending"])
            icon.setText(f'<span style="color:{color}; font-size:15px">{ch}</span>')
            t.setText(f"{i + 1} · {STAGES[i]}")
            t.setStyleSheet("" if b.stages[i] != "pending" else f"color: {theme.MUTED}")
            note = b.stage_notes[i]
            if i == 2 and b.stages[i] == "running":
                note = f"{note}  {b.progress}%".strip()
            n.setText(note)
        self.i_reason.setText(f"Type: {b.kind} — {b.kind_reason}" if b.kind_reason else "")
        self.i_fmt.setCurrentIndex(max(0, self.i_fmt.findData(output_choice(b))))
        self.i_fmt.setEnabled(b.status != RUNNING)
        custom = b.cbz_options is not None
        self.i_cbz_box.setVisible(custom)
        self.i_cbz_box.setEnabled(b.status != RUNNING)
        if custom:
            self._showing = True
            self.i_cbz.set_values(b.cbz_options)
            self._showing = False
            self._show_cbz_flags(b)
        self.i_out.setText(f"→ {b.output_path}" if b.output_path else "")
        self.i_show.setEnabled(bool(b.output_path) or b.path.exists())
        color = theme.STATUS_COLORS.get(b.status, theme.MUTED)
        self.i_message.setText(f'<span style="color:{color}">{html.escape(b.message)}</span>' if b.message else "")

    def _override_changed(self, _idx: int):
        if self.current is not None:
            self._set_override([self.current], self.i_fmt.currentData())

    def _book_cbz_changed(self):
        b = self.current
        if self._showing or b is None or b.cbz_options is None:
            return
        b.cbz_options = self.i_cbz.values()
        self._show_cbz_flags(b)
        self.model.refresh(b)

    def _show_cbz_flags(self, b: Book):
        flags = cbz_args(self.settings, b.cbz_options)
        self.i_cbz_flags.setText(" ".join(flags) if flags else "plugin defaults")

    def _show_in_folder(self):
        b = self.current
        if b is None:
            return
        target = b.output_path or b.path
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(target).parent)))

    def _selected_rows(self) -> list[int]:
        return sorted({i.row() for i in self.table.selectionModel().selectedRows()})

    def remove_selected(self):
        rows = [r for r in self._selected_rows() if self.model.books[r].status != RUNNING]
        self.model.remove_rows(rows)
        self._show_book(self._book_at(self.table.currentIndex().row()))
        self._update_counts()

    def _table_menu(self, pos):
        rows = self._selected_rows()
        if not rows:
            return
        books = [self.model.books[r] for r in rows]
        m = QMenu(self)
        n = f"{len(books)} selected" if len(books) > 1 else "this book"
        m.addAction(f"Check {n}", lambda: self.model.set_checked(books, True))
        m.addAction(f"Uncheck {n}", lambda: self.model.set_checked(books, False))
        m.addSeparator()
        ids = [b for b in books if b.asin]
        a = m.addAction("Look up title on Amazon", lambda: self.look_up(ids))
        a.setEnabled(bool(ids) and bool(self.tools.get("calibre-debug")))
        m.addSeparator()
        fmt = m.addMenu("Output as")
        for text, val in OUTPUT_CHOICES[:3]:
            fmt.addAction(text, lambda v=val: self._set_override(books, v))
        src = self.current if self.current is not None and self.current.cbz_options is not None else None
        if src is not None and len(books) > 1:
            fmt.addAction(f"CBZ, custom options from \u201c{src.title[:30]}\u201d",
                          lambda: self._set_override(books, CUSTOM, dict(src.cbz_options)))
        else:
            fmt.addAction("CBZ, custom options", lambda: self._set_override(books, CUSTOM))
        m.addSeparator()
        m.addAction("Remove from queue", self.remove_selected)
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _set_override(self, books: list[Book], val: str, cbz: dict | None = None):
        """Set books' output: "" (follow Settings), epub, cbz, or CUSTOM (CBZ with own options)."""
        for b in books:
            if b.status == RUNNING:
                continue
            if val == CUSTOM:
                b.output_override = "cbz"
                if cbz is not None:
                    b.cbz_options = dict(cbz)
                elif b.cbz_options is None:
                    b.cbz_options = cbz_values(self.settings)   # start from Settings
            else:
                b.output_override, b.cbz_options = val, None
            b.output_fmt = ""
            self.model.refresh(b)
        if self.current in books:
            self._show_book(self.current)

    # ---- log ------------------------------------------------------------------
    def log(self, text: str, level: str = "info"):
        color = {"warn": theme.WARN, "error": theme.ERR, "cmd": "#7FB0FF",
                 "out": "#6B7280"}.get(level, "#AEB5C2")
        stamp = QTime.currentTime().toString("HH:mm:ss")
        self.log_view.appendHtml(
            f'<span style="color:#5C6370">[{stamp}]</span> '
            f'<span style="color:{color}; white-space:pre">{html.escape(text)}</span>')

    def _copy_log(self):
        QGuiApplication.clipboard().setText(self.log_view.toPlainText())

    def closeEvent(self, e):
        self._stop_check()
        self.lookup.stop()
        if self._archiver_proc is not None:
            self._archiver_proc.kill()
            self._archiver_proc.waitForFinished(3000)
        if self._install_proc is not None:
            self._install_proc.waitForFinished(10000)
        self.manager.stop()
        self.manager.cleanup()
        self.save_settings()
        super().closeEvent(e)
