"""The queue table: one row per book."""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRect, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QStyledItemDelegate

from . import theme
from .config import cbz_args
from .models import RUNNING, Book

COLUMNS = ("Title", "Author", "Source", "Type", "DRM", "Output", "Status")
TITLE, AUTHOR, SOURCE, TYPE, DRM, OUTPUT, STATUS = range(len(COLUMNS))

DRM_TEXT = {"present": "Present", "none": "None", "removed": "Removed",
            "unknown": "Unknown", "failed": "No key"}
STATUS_TEXT = {"queued": "Queued", "running": "Running", "done": "Done",
               "attention": "Needs attention", "failed": "Failed", "stopped": "Stopped"}


class QueueModel(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.books: list[Book] = []
        self.output_mode = "auto"

    # -- Qt model API ----------------------------------------------------------
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.books)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLUMNS[section].upper()
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        b = self.books[index.row()]
        col = index.column()
        if role == Qt.DisplayRole:
            return self._text(b, col)
        if role == Qt.ToolTipRole:
            if col == STATUS:
                return b.message or None
            if col == TYPE:
                return b.kind_reason or None
            if col == TITLE:
                return str(b.path)
            if col == OUTPUT and b.cbz_options is not None:
                flags = " ".join(cbz_args(None, b.cbz_options)) or "plugin defaults"
                return f"CBZ with this book's own options: {flags}"
        if role == Qt.ForegroundRole:
            if col == STATUS:
                return QColor(theme.STATUS_COLORS.get(b.status, theme.MUTED))
            if col == DRM:
                return QColor(theme.WARN if b.drm == "failed" else theme.MUTED)
            if col == TYPE and not b.kind:
                return QColor(theme.MUTED)
        if role == Qt.FontRole and col == OUTPUT:
            f = QFont()
            f.setBold(True)
            return f
        if role == Qt.UserRole:
            return b
        return None

    def _text(self, b: Book, col: int) -> str:
        if col == TITLE:
            return b.title
        if col == AUTHOR:
            return b.author or "—"
        if col == SOURCE:
            return b.source_fmt
        if col == TYPE:
            return {"comic": "Comic", "book": "Book"}.get(b.kind, "Auto")
        if col == DRM:
            return DRM_TEXT.get(b.drm, b.drm)
        if col == OUTPUT:
            fmt = b.output_fmt or b.output_override or ("" if self.output_mode == "auto" else self.output_mode)
            if not fmt:
                fmt = {"comic": "cbz", "book": "epub"}.get(b.kind, "auto")
            text = fmt.upper() if fmt != "auto" else "Auto"
            return text + "*" if b.cbz_options is not None and text == "CBZ" else text
        if col == STATUS:
            if b.status == RUNNING:
                return b.message or "Running"
            if b.message and b.status != "queued":
                return b.message.split(". ")[0].rstrip(".")
            return STATUS_TEXT.get(b.status, b.status)
        return ""

    # -- queue operations --------------------------------------------------------
    def add(self, books: list[Book]) -> int:
        known = {b.key for b in self.books}
        new = [b for b in books if b.key not in known]
        if new:
            start = len(self.books)
            self.beginInsertRows(QModelIndex(), start, start + len(new) - 1)
            self.books.extend(new)
            self.endInsertRows()
        return len(new)

    def remove_rows(self, rows: list[int]):
        for r in sorted(set(rows), reverse=True):
            self.beginRemoveRows(QModelIndex(), r, r)
            del self.books[r]
            self.endRemoveRows()

    def refresh(self, book: Book):
        for r, b in enumerate(self.books):
            if b is book:
                self.dataChanged.emit(self.index(r, 0), self.index(r, len(COLUMNS) - 1))
                return

    def refresh_all(self):
        if self.books:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.books) - 1, len(COLUMNS) - 1))

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for b in self.books:
            out[b.status] = out.get(b.status, 0) + 1
        return out


class StatusDelegate(QStyledItemDelegate):
    """Draws a thin progress bar under the status text while converting."""

    def paint(self, painter: QPainter, option, index):
        super().paint(painter, option, index)
        b: Book = index.data(Qt.UserRole)
        if b is None or b.status != RUNNING or b.stages[2] != "running":
            return
        r: QRect = option.rect.adjusted(10, 0, -10, 0)
        bar = QRect(r.left(), r.bottom() - 9, r.width(), 4)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#2A2E37"))
        painter.drawRoundedRect(bar, 2, 2)
        bar.setWidth(int(bar.width() * b.progress / 100))
        painter.setBrush(QColor(theme.ACCENT))
        painter.drawRoundedRect(bar, 2, 2)
        painter.restore()
