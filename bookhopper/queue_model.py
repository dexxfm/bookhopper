"""The queue table: one row per book."""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QPointF, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHeaderView, QStyledItemDelegate

from . import theme
from .config import cbz_args
from .models import RUNNING, Book

COLUMNS = ("", "Title", "Author", "Source", "Type", "DRM", "Output", "Status")
CHECK, TITLE, AUTHOR, SOURCE, TYPE, DRM, OUTPUT, STATUS = range(len(COLUMNS))

DRM_TEXT = {"present": "Present", "none": "None", "removed": "Removed",
            "unknown": "Unknown", "failed": "No key"}
STATUS_TEXT = {"queued": "Queued", "running": "Running", "done": "Done",
               "attention": "Needs attention", "failed": "Failed", "stopped": "Stopped"}


class QueueModel(QAbstractTableModel):
    checks_changed = Signal()     # a book was checked or unchecked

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

    def flags(self, index):
        f = super().flags(index)
        if index.isValid() and index.column() == CHECK:
            f |= Qt.ItemIsUserCheckable
            if self.books[index.row()].status == RUNNING:
                f &= ~Qt.ItemIsEnabled
        return f

    def setData(self, index, value, role=Qt.EditRole):
        if not index.isValid() or index.column() != CHECK or role != Qt.CheckStateRole:
            return False
        self.set_checked([self.books[index.row()]], Qt.CheckState(value) == Qt.Checked)
        return True

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        b = self.books[index.row()]
        col = index.column()
        if col == CHECK:
            if role == Qt.CheckStateRole:
                return Qt.Checked if b.checked else Qt.Unchecked
            if role == Qt.ToolTipRole:
                return "Run this book with Run pipeline" if b.checked else "Skip this book"
            if role == Qt.UserRole:
                return b
            return None
        if role == Qt.DisplayRole:
            return self._text(b, col)
        if role == Qt.ToolTipRole:
            if col == STATUS:
                return b.message or None
            if col == TYPE:
                return b.kind_reason or None
            if col == TITLE:
                if b.title_unknown:
                    return (f"{b.title} is the book's Amazon ID: no title was found in its files "
                            f"yet. It changes to the real title when Calibre imports it.\n{b.path}")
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
            if col == TITLE and b.title_unknown:
                return QColor(theme.MUTED)
        if role == Qt.FontRole and col == TITLE and b.title_unknown:
            f = QFont()
            f.setItalic(True)
            return f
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

    # -- checkboxes ----------------------------------------------------------------
    def set_checked(self, books: list[Book], on: bool):
        """Check or uncheck books. Running books keep their state."""
        changed = False
        for r, b in enumerate(self.books):
            if b in books and b.status != RUNNING and b.checked != on:
                b.checked = on
                changed = True
                self.dataChanged.emit(self.index(r, CHECK), self.index(r, CHECK))
        if changed:
            self.checks_changed.emit()

    def set_all_checked(self, on: bool):
        self.set_checked(list(self.books), on)

    def checked(self) -> list[Book]:
        return [b for b in self.books if b.checked]

    def check_state(self) -> Qt.CheckState:
        n = sum(b.checked for b in self.books)
        if n == 0:
            return Qt.Unchecked
        return Qt.Checked if n == len(self.books) else Qt.PartiallyChecked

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


# ---- checkboxes -------------------------------------------------------------------

def paint_check(painter: QPainter, rect: QRect, state: Qt.CheckState, enabled: bool = True,
                hover: bool = False):
    """A 16 px checkbox centred in rect, drawn like the theme's QCheckBox."""
    box = QRect(0, 0, 16, 16)
    box.moveCenter(rect.center())
    on = state != Qt.Unchecked
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    if not enabled:
        painter.setOpacity(0.4)
    painter.setPen(QPen(QColor(theme.ACCENT if on or hover else "#3A3F4A"), 1))
    painter.setBrush(QColor(theme.ACCENT if on else theme.FIELD))
    painter.drawRoundedRect(box.adjusted(0, 0, -1, -1), 4, 4)
    pen = QPen(QColor("#0B1220"), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    x, y = box.left(), box.top()
    if state == Qt.Checked:
        path = QPainterPath(QPointF(x + 3.5, y + 8.5))
        path.lineTo(x + 6.5, y + 11.5)
        path.lineTo(x + 12.5, y + 4.5)
        painter.drawPath(path)
    elif state == Qt.PartiallyChecked:
        painter.drawLine(QPointF(x + 4.5, y + 8), QPointF(x + 11.5, y + 8))
    painter.restore()


class CheckDelegate(QStyledItemDelegate):
    """The checkbox column: click anywhere in the cell to toggle."""

    def paint(self, painter: QPainter, option, index):
        opt = option
        self.initStyleOption(opt, index)
        opt.text = ""
        super().paint(painter, opt, index)        # background, selection, bottom border
        state = Qt.CheckState(index.data(Qt.CheckStateRole))
        enabled = bool(index.flags() & Qt.ItemIsEnabled)
        paint_check(painter, option.rect, state, enabled)

    def editorEvent(self, event, model, option, index):
        if not (index.flags() & Qt.ItemIsEnabled):
            return False
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton \
                and option.rect.contains(event.position().toPoint()):
            on = Qt.CheckState(index.data(Qt.CheckStateRole)) != Qt.Checked
            return model.setData(index, Qt.Checked if on else Qt.Unchecked, Qt.CheckStateRole)
        if event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            return True    # don't start a selection drag from the checkbox
        return False


class CheckHeader(QHeaderView):
    """Horizontal header with a Select all checkbox over the checkbox column."""

    def __init__(self, model: QueueModel, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.queue = model
        self.setSectionsClickable(True)
        self.sectionClicked.connect(self._clicked)
        for sig in (model.checks_changed, model.rowsInserted, model.rowsRemoved, model.modelReset):
            sig.connect(lambda *_: self.viewport().update())

    def paintSection(self, painter: QPainter, rect: QRect, logical: int):
        super().paintSection(painter, rect, logical)
        if logical == CHECK and self.queue.books:
            paint_check(painter, rect, self.queue.check_state())

    def _clicked(self, logical: int):
        if logical == CHECK and self.queue.books:
            self.queue.set_all_checked(self.queue.check_state() != Qt.Checked)
