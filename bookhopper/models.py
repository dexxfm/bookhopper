"""The book record each queue row shows, and the events a pipeline job sends."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

STAGES = ("Import", "Remove DRM", "Convert", "Add to Calibre")
IMPORT, DEDRM, CONVERT, ADD = range(4)

# Row status
QUEUED, RUNNING, DONE, ATTENTION, FAILED, STOPPED = (
    "queued", "running", "done", "attention", "failed", "stopped")


@dataclass
class Book:
    path: Path
    title: str
    source_fmt: str
    author: str = ""
    asin: str = ""
    drm: str = "unknown"            # present | none | removed | unknown | failed
    kind: str = ""                  # comic | book | "" (not decided yet)
    kind_reason: str = ""
    output_override: str = ""       # "" = follow the global setting, else epub | cbz
    cbz_options: dict | None = None  # this book's own CBZ options (None = use Settings')
    output_fmt: str = ""            # what this run produced / will produce
    status: str = QUEUED
    checked: bool = True            # ticked in the queue: Run pipeline runs the checked books
    message: str = ""
    progress: int = 0
    stages: list[str] = field(default_factory=lambda: ["pending"] * len(STAGES))
    stage_notes: list[str] = field(default_factory=lambda: [""] * len(STAGES))
    book_id: int | None = None
    tags: list[str] = field(default_factory=list)
    series: str = ""
    series_index: float | None = None
    output_path: Path | None = None

    @property
    def title_unknown(self) -> bool:
        """The title is only the Amazon ID (or file name): the real one hasn't been found."""
        from .detect import looks_like_id
        return looks_like_id(self.title, self.asin)

    @property
    def key(self) -> str:
        return str(self.path)

    def meta(self) -> dict:
        return {"title": self.title, "series": self.series, "tags": self.tags}

    def reset_for_run(self) -> None:
        self.status = QUEUED
        self.message = ""
        self.progress = 0
        self.stages = ["pending"] * len(STAGES)
        self.stage_notes = [""] * len(STAGES)
        self.book_id = None
        self.output_path = None


# ---- what a job's plan yields --------------------------------------------------

@dataclass
class Cmd:
    """Run a Calibre tool. The plan gets a Result back."""
    tool: str
    args: list[str]
    lock: str | None = None      # calibredb calls on one library run one at a time
    progress: bool = False       # parse ebook-convert's `NN%` lines


@dataclass
class Result:
    code: int
    out: str


@dataclass
class Call:
    """Run slow Python work (file scan, copy) off the UI thread. The plan gets its return value."""
    fn: Callable[..., Any]
    args: tuple = ()


@dataclass
class Stage:
    index: int
    state: str                   # running | done | skipped | failed
    note: str = ""


@dataclass
class Update:
    values: dict


@dataclass
class Log:
    text: str
    level: str = "info"          # info | warn | error


class JobError(Exception):
    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status
        self.message = message
