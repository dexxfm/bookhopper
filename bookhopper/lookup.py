"""Looks titles up on Amazon by ASIN, one book at a time, with Calibre's fetch-ebook-metadata."""
from __future__ import annotations

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from . import calibre
from .models import Book


class TitleLookup(QObject):
    found = Signal(object, str, list)    # book, title, authors
    missed = Signal(object, str)         # book, why
    idle = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.queue: list[Book] = []
        self.current: Book | None = None
        self.exe = ""
        self._proc: QProcess | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._timed_out)
        self._why = ""

    @property
    def busy(self) -> bool:
        return self.current is not None or bool(self.queue)

    def add(self, books: list[Book], exe: str) -> int:
        """Queue books with an ASIN that aren't queued already. Returns how many were added."""
        self.exe = exe
        new = [b for b in books if b.asin and b is not self.current
               and all(b is not q for q in self.queue)]
        self.queue.extend(new)
        if self._proc is None:
            self._next()
        return len(new)

    def stop(self):
        self.queue.clear()
        if self._proc is not None:
            self._why = "stopped"
            self._proc.kill()
            self._proc.waitForFinished(2000)

    def _next(self):
        self.current = self.queue.pop(0) if self.queue else None
        if self.current is None:
            self.idle.emit()
            return
        self._why = ""
        proc = self._proc = QProcess(self)
        proc.finished.connect(self._finished)
        proc.errorOccurred.connect(self._error)
        proc.start(self.exe, calibre.lookup_args(self.current.asin))
        self._timer.start((calibre.LOOKUP_TIMEOUT + 15) * 1000)

    def _timed_out(self):
        if self._proc is not None:
            self._why = "timed out"
            self._proc.kill()

    def _error(self, err):
        if err == QProcess.FailedToStart and self._proc is not None:
            self._done(None, f"couldn't start {self.exe}")

    def _finished(self, code, _status):
        if self._proc is None:
            return
        out = bytes(self._proc.readAllStandardOutput()).decode("utf-8", "replace")
        err = bytes(self._proc.readAllStandardError()).decode("utf-8", "replace")
        meta = calibre.parse_opf(out) if code == 0 else {}
        why = self._why or _last_line(err) or ("no match" if code == 0 else f"exit code {code}")
        self._done(meta, why)

    def _done(self, meta: dict | None, why: str):
        self._timer.stop()
        book, proc = self.current, self._proc
        self._proc = None
        if proc is not None:
            proc.deleteLater()
        if book is not None:
            if meta:
                self.found.emit(book, meta["title"], meta.get("authors") or [])
            elif why != "stopped":
                self.missed.emit(book, why)
        self._next()


def _last_line(text: str) -> str:
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    return lines[-1][:200] if lines else ""
