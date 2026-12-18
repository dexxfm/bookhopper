"""Runs pipeline plans with QProcess, several books at once."""
from __future__ import annotations

import tempfile
from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QRunnable, QThreadPool, Signal

from . import calibre
from .config import Settings
from .frozen import process_env
from .models import (ATTENTION, CONVERT, DONE, FAILED, QUEUED, RUNNING, STOPPED, Book, Call,
                     Cmd, JobError, Log, Result, Stage, Update)
from .pipeline import plan


class _CallSignal(QObject):
    done = Signal(object, object)   # (value, exception)


class _CallTask(QRunnable):
    def __init__(self, call: Call, sig: _CallSignal):
        super().__init__()
        self.call, self.sig = call, sig

    def run(self):
        try:
            self.sig.done.emit(self.call.fn(*self.call.args), None)
        except Exception as e:  # noqa: BLE001 - reported to the book's row
            self.sig.done.emit(None, e)


class Job(QObject):
    changed = Signal(object)                 # Book
    log = Signal(str, str)                   # text, level
    finished = Signal(object)                # Book

    def __init__(self, book: Book, settings: Settings, tools: dict, scratch: str, locks: "Locks"):
        super().__init__()
        self.book, self.tools, self.locks = book, tools, locks
        self.gen = plan(book, settings, scratch)
        self.proc: QProcess | None = None
        self.out: list[str] = []
        self.partial = ""
        self.held_lock: str | None = None
        self.stopped = False
        self._sig = _CallSignal()
        self._sig.done.connect(self._call_done)

    # -- driving the generator --------------------------------------------------
    def start(self):
        self.book.status = RUNNING
        self.changed.emit(self.book)
        self._advance(None)

    def _advance(self, value):
        while not self.stopped:
            try:
                item = self.gen.send(value)
            except StopIteration as e:
                return self._finish(e.value or DONE, "")
            except JobError as e:
                return self._finish(e.status, e.message)
            except Exception as e:  # noqa: BLE001
                return self._finish(FAILED, f"{type(e).__name__}: {e}")
            value = None
            if isinstance(item, Cmd):
                return self._run_cmd(item)
            if isinstance(item, Call):
                QThreadPool.globalInstance().start(_CallTask(item, self._sig))
                return
            self._apply(item)

    def _apply(self, item):
        b = self.book
        if isinstance(item, Stage):
            b.stages[item.index] = item.state
            if item.note:
                b.stage_notes[item.index] = item.note
            if item.state == "running":
                b.message = item.note or f"{['Importing', 'Removing DRM', 'Converting', 'Adding to Calibre'][item.index]}"
                b.progress = 0
        elif isinstance(item, Update):
            for k, v in item.values.items():
                setattr(b, k, v)
        elif isinstance(item, Log):
            self.log.emit(f"{b.asin or b.title[:24]}  {item.text}", item.level)
        self.changed.emit(b)

    def _call_done(self, value, exc):
        if self.stopped:
            return
        if exc is not None:
            try:
                self.gen.throw(exc)
            except Exception:  # noqa: BLE001
                pass
            return self._finish(FAILED, f"{type(exc).__name__}: {exc}")
        self._advance(value)

    # -- processes --------------------------------------------------------------
    def _run_cmd(self, cmd: Cmd):
        exe = self.tools.get(cmd.tool)
        if not exe:
            self.gen.close()
            return self._finish(FAILED, f"{cmd.tool} not found. Set the Calibre folder in Settings.")
        if cmd.lock:
            self.locks.acquire(cmd.lock, lambda: self._spawn(cmd, exe))
        else:
            self._spawn(cmd, exe)

    def _spawn(self, cmd: Cmd, exe: str):
        if self.stopped:
            self._release(cmd.lock)
            return
        self.held_lock = cmd.lock
        self.out, self.partial = [], ""
        self.cmd = cmd
        self.log.emit(f"$ {cmd.tool} {' '.join(_quote(a) for a in cmd.args)}", "cmd")
        p = QProcess(self)
        p.setProcessEnvironment(process_env())
        p.setProcessChannelMode(QProcess.MergedChannels)
        p.readyReadStandardOutput.connect(self._read)
        p.finished.connect(self._proc_done)
        p.errorOccurred.connect(self._proc_error)
        self.proc = p
        p.start(exe, cmd.args)

    def _read(self):
        text = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace")
        self.out.append(text)
        lines = (self.partial + text).replace("\r", "\n").split("\n")
        self.partial = lines.pop()
        for line in lines:
            if not line.strip():
                continue
            pct = calibre.parse_progress(line) if self.cmd.progress else None
            if pct is not None:
                self.book.progress = pct
                self.book.message = f"Converting · {pct}%"
                self.changed.emit(self.book)
            else:
                self.log.emit("    " + line, "out")

    def _proc_error(self, err):
        if err == QProcess.FailedToStart and not self.stopped:
            self._release(self.held_lock)
            self.proc = None
            self.gen.close()
            self._finish(FAILED, f"Could not start {self.cmd.tool}")

    def _proc_done(self, code, _status):
        if self.proc is None:
            return
        self._read()
        self.proc = None
        self._release(self.held_lock)
        if self.stopped:
            return
        self._advance(Result(code, "".join(self.out)))

    def _release(self, lock):
        if lock:
            self.held_lock = None
            self.locks.release(lock)

    # -- ending -----------------------------------------------------------------
    def stop(self):
        if self.stopped:
            return
        self.stopped = True
        if self.proc is not None:
            self.proc.kill()
            self.proc.waitForFinished(3000)
            self.proc = None
        self._release(self.held_lock)
        self.gen.close()
        self._finish(STOPPED, "Stopped", force=True)

    def _finish(self, status: str, message: str, force: bool = False):
        if self.stopped and not force:
            return
        b = self.book
        b.status, b.message = status, message
        if status in (FAILED, ATTENTION):
            for i, st in enumerate(b.stages):
                if st == "running":
                    b.stages[i] = "failed"
            level = "warn" if status == ATTENTION else "error"
            self.log.emit(f"{b.asin or b.title[:24]}  {message}", level)
        elif status == DONE:
            b.progress = 100
            b.message = "Done" if b.stages[CONVERT] != "done" else f"Done · {b.output_fmt.upper()}"
        elif status == STOPPED:
            for i, st in enumerate(b.stages):
                if st == "running":
                    b.stages[i] = "pending"
        self.stopped = True
        self.changed.emit(b)
        self.finished.emit(b)


def _quote(a: str) -> str:
    return f'"{a}"' if (" " in a or not a) else a


class Locks:
    """One calibredb call per library at a time: calibredb is not safe to run in parallel."""

    def __init__(self):
        self.busy: set[str] = set()
        self.waiting: dict[str, deque] = {}

    def acquire(self, key: str, then):
        if key in self.busy:
            self.waiting.setdefault(key, deque()).append(then)
        else:
            self.busy.add(key)
            then()

    def release(self, key: str):
        q = self.waiting.get(key)
        if q:
            q.popleft()()
        else:
            self.busy.discard(key)


class Manager(QObject):
    """Feeds queued books to up to `workers` jobs."""
    changed = Signal(object)
    log = Signal(str, str)
    idle = Signal()

    def __init__(self):
        super().__init__()
        self.pending: deque[Book] = deque()
        self.jobs: dict[str, Job] = {}
        self.locks = Locks()
        self.settings = Settings()
        self.tools: dict = {}
        self._scratch: tempfile.TemporaryDirectory | None = None

    @property
    def running(self) -> bool:
        return bool(self.jobs or self.pending)

    def scratch_library(self) -> str:
        if self._scratch is None:
            self._scratch = tempfile.TemporaryDirectory(prefix="bookhopper-scratch-")
        return str(Path(self._scratch.name) / "library")

    def is_busy(self, book: Book) -> bool:
        """Running now, or waiting for a free worker."""
        return book.key in self.jobs or any(p.key == book.key for p in self.pending)

    def run(self, books: list[Book], settings: Settings, tools: dict):
        self.settings, self.tools = settings, tools
        for b in books:
            if b.key in self.jobs or any(p.key == b.key for p in self.pending):
                continue
            b.reset_for_run()
            self.pending.append(b)
            self.changed.emit(b)
        self._fill()

    def _fill(self):
        while self.pending and len(self.jobs) < max(1, int(self.settings.workers)):
            b = self.pending.popleft()
            job = Job(b, self.settings, self.tools, self.scratch_library(), self.locks)
            job.changed.connect(self.changed)
            job.log.connect(self.log)
            job.finished.connect(self._done)
            self.jobs[b.key] = job
            job.start()
        if not self.jobs and not self.pending:
            self.idle.emit()

    def _done(self, book: Book):
        job = self.jobs.pop(book.key, None)
        if job is not None:
            job.deleteLater()
        self._fill()

    def stop(self):
        while self.pending:
            b = self.pending.popleft()
            b.status, b.message = STOPPED, "Stopped"
            self.changed.emit(b)
        for job in list(self.jobs.values()):
            job.stop()

    def cleanup(self):
        if self._scratch is not None:
            self._scratch.cleanup()
            self._scratch = None


__all__ = ["Manager", "QUEUED"]
