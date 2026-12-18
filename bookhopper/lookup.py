"""Looks titles up on Amazon by ASIN, many books per Calibre process (see calibre_lookup.py)."""
from __future__ import annotations

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

from . import calibre
from .models import Book

# Seconds to wait for a book's result. The first one also waits for Calibre to start its
# browser, which the first time ever includes downloading it.
FIRST_WAIT = 300
NEXT_WAIT = calibre.LOOKUP_TIMEOUT + 60


class TitleLookup(QObject):
    found = Signal(object, str, list)    # book, title, authors
    missed = Signal(object, str)         # book, why
    changed = Signal()                   # how many are left changed
    idle = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.queue: list[Book] = []
        self.batch: dict[str, list[Book]] = {}    # ASIN → books, for the running process
        self.exe = ""
        self._proc: QProcess | None = None
        self._buf = b""
        self._why = ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._timed_out)

    @property
    def busy(self) -> bool:
        return self._proc is not None or bool(self.queue)

    @property
    def pending(self) -> int:
        return sum(len(v) for v in self.batch.values()) + len(self.queue)

    def add(self, books: list[Book], exe: str) -> int:
        """Queue books with an ASIN that aren't waiting already. Returns how many were added."""
        self.exe = exe
        waiting = {id(b) for b in self.queue} | {id(b) for v in self.batch.values() for b in v}
        new = []
        for b in books:
            if b.asin and id(b) not in waiting:
                waiting.add(id(b))
                new.append(b)
        self.queue.extend(new)
        if new:
            self.changed.emit()
        if self._proc is None:
            self._next()
        return len(new)

    def stop(self):
        self.queue.clear()
        if self._proc is not None:
            self._why = "stopped"
            self._proc.kill()
            self._proc.waitForFinished(3000)

    # -- one Calibre process per batch ------------------------------------------------------
    def _next(self):
        if not self.queue:
            self.idle.emit()
            return
        self.batch = {}
        while self.queue and len(self.batch) < calibre.LOOKUP_BATCH:
            b = self.queue.pop(0)
            self.batch.setdefault(b.asin, []).append(b)
        self._buf, self._why = b"", ""
        proc = self._proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("BOOKHOPPER_LOOKUP_TIMEOUT", str(calibre.LOOKUP_TIMEOUT))
        env.insert("PYTHONIOENCODING", "utf-8")
        proc.setProcessEnvironment(env)
        proc.readyReadStandardOutput.connect(self._read)
        proc.finished.connect(self._finished)
        proc.errorOccurred.connect(self._error)
        proc.start(self.exe, calibre.lookup_args(list(self.batch)))
        self._timer.start(FIRST_WAIT * 1000)

    def _read(self):
        if self._proc is None:
            return
        self._buf += bytes(self._proc.readAllStandardOutput())
        *lines, self._buf = self._buf.split(b"\n")
        for raw in lines:
            res = calibre.parse_lookup_line(raw.decode("utf-8", "replace"))
            if res is None or res["asin"] not in self.batch:
                continue
            self._timer.start(NEXT_WAIT * 1000)
            for book in self.batch.pop(res["asin"]):
                if "title" in res:
                    self.found.emit(book, res["title"], res["authors"])
                else:
                    self.missed.emit(book, res["error"])
            self.changed.emit()

    def _timed_out(self):
        if self._proc is not None:
            self._why = "Calibre took too long, try again later"
            self._proc.kill()

    def _error(self, err):
        if err == QProcess.FailedToStart and self._proc is not None:
            self._why = f"couldn't start {self.exe}"
            self._end()

    def _finished(self, code, _status):
        if self._proc is None:
            return
        self._read()
        if not self._why:
            err = bytes(self._proc.readAllStandardError()).decode("utf-8", "replace")
            lines = [x.strip() for x in err.splitlines() if x.strip()]
            self._why = lines[-1][:200] if lines else f"Calibre stopped (exit code {code})"
        self._end()

    def _end(self):
        """The process is gone: books it didn't answer for are missed, then the next batch."""
        self._timer.stop()
        proc, self._proc = self._proc, None
        if proc is not None:
            proc.deleteLater()
        left, self.batch = self.batch, {}
        if self._why != "stopped":
            for books in left.values():
                for b in books:
                    self.missed.emit(b, self._why)
        self.changed.emit()
        self._next()
