"""Dark Fusion theme matching the mockup."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

BG = "#15171C"
PANEL = "#101216"
FIELD = "#1E2128"
LINE = "#22262E"
BORDER = "#2F343E"
TEXT = "#E7E9EE"
MUTED = "#9AA3B2"
ACCENT = "#5B9BFF"
OK = "#6FD39A"
WARN = "#F2B45A"
ERR = "#FF8A80"
SELECT = "#1B2230"

STATUS_COLORS = {
    "queued": MUTED, "running": "#7FB0FF", "done": OK,
    "attention": WARN, "failed": ERR, "stopped": MUTED,
}

QSS = f"""
QWidget {{ color: {TEXT}; font-size: 13px; }}
QMainWindow, QDialog {{ background: {BG}; }}
QToolBar {{ background: {BG}; border: none; border-bottom: 1px solid {LINE}; padding: 8px; spacing: 8px; }}
QToolBar QToolButton, QPushButton {{
    background: {FIELD}; border: 1px solid {BORDER}; border-radius: 7px;
    padding: 7px 14px; min-height: 20px;
}}
QToolBar QToolButton:hover, QPushButton:hover {{ background: #262A33; }}
QToolBar QToolButton:disabled, QPushButton:disabled {{ color: #5C6370; }}
QToolBar QToolButton#brand {{ background: transparent; border: none; color: {TEXT}; font-size: 15px; font-weight: 700; padding: 2px 10px 2px 2px; }}
QToolBar QToolButton#brand:hover {{ background: #262A33; }}
QPushButton#primary, QToolButton#primary {{ background: {ACCENT}; border-color: {ACCENT}; color: #0B1220; font-weight: 600; }}
QPushButton#primary:hover, QToolButton#primary:hover {{ background: #79AEFF; }}
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{
    background: {FIELD}; border: 1px solid {BORDER}; border-radius: 7px; padding: 6px 10px; min-height: 20px;
}}
QComboBox QAbstractItemView {{ background: {FIELD}; selection-background-color: {SELECT}; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QLabel#section {{ color: {MUTED}; font-size: 11px; font-weight: 600; letter-spacing: 1px; }}
QLabel#muted {{ color: {MUTED}; font-size: 12px; }}
QLabel#mono, QLineEdit#mono {{ font-family: "JetBrains Mono", "Cascadia Mono", Menlo, Consolas, monospace; font-size: 12px; }}
QFrame#side {{ background: {BG}; border-right: 1px solid {LINE}; }}
QFrame#inspector {{ background: {BG}; border-left: 1px solid {LINE}; }}
QFrame#drop {{ border: 1.5px dashed #343A46; border-radius: 10px; }}
QFrame#drop[hover="true"] {{ border-color: {ACCENT}; background: #182033; }}
QTableView {{
    background: {BG}; alternate-background-color: {BG}; border: 1px solid #2A2E37; border-radius: 10px;
    gridline-color: {LINE}; selection-background-color: {SELECT}; selection-color: {TEXT};
}}
QTableView::item {{ padding: 6px 8px; border-bottom: 1px solid {LINE}; }}
QHeaderView::section {{
    background: #181B21; color: {MUTED}; border: none; border-bottom: 1px solid #2A2E37;
    padding: 8px; font-size: 11px; font-weight: 600;
}}
QPlainTextEdit#log {{
    background: #0F1115; border: 1px solid #2A2E37; border-radius: 10px;
    font-family: "JetBrains Mono", "Cascadia Mono", Menlo, Consolas, monospace; font-size: 12px; color: #AEB5C2;
}}
QStatusBar {{ background: {PANEL}; color: {MUTED}; border-top: 1px solid {LINE}; }}
QCheckBox, QRadioButton {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #3A3F4A; border-radius: 4px; background: {FIELD}; }}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("CHECK_SVG"); }}
QGroupBox {{ border: 1px solid #2A2E37; border-radius: 10px; margin-top: 14px; padding: 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; color: {MUTED}; }}
QScrollArea {{ border: none; }}
QSplitter::handle {{ background: {LINE}; }}
"""


def apply(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    for role, color in [
        (QPalette.Window, BG), (QPalette.WindowText, TEXT), (QPalette.Base, FIELD),
        (QPalette.AlternateBase, BG), (QPalette.Text, TEXT), (QPalette.Button, FIELD),
        (QPalette.ButtonText, TEXT), (QPalette.Highlight, ACCENT),
        (QPalette.HighlightedText, "#0B1220"), (QPalette.ToolTipBase, FIELD),
        (QPalette.ToolTipText, TEXT), (QPalette.PlaceholderText, "#6B7280"),
        (QPalette.Link, "#7FB0FF"),
    ]:
        pal.setColor(role, QColor(color))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#5C6370"))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#5C6370"))
    app.setPalette(pal)
    check = (Path(__file__).parent / "assets" / "check.svg").as_posix()
    app.setStyleSheet(QSS.replace("CHECK_SVG", check))
