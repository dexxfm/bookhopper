"""Where Kindle apps keep downloaded books on this computer."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

STORE = "Kindle (Microsoft Store)"
PC = "Kindle for PC"
ONEDRIVE = "Kindle for PC (OneDrive)"
MAC = "Kindle for Mac"
MAC_CONTENT = ("Library/Containers/com.amazon.Kindle/Data/Library/"
               "Application Support/Kindle/My Kindle Content")


@dataclass(frozen=True)
class KindleFolder:
    label: str
    path: Path


def candidates() -> list[KindleFolder]:
    """Every place a Kindle app may keep books, most likely first (whether it exists or not)."""
    from .dedrm import msix_content_dirs   # dedrm pulls in plugins and calibre; keep config light
    home = Path.home()
    out = [KindleFolder(STORE, d) for d in msix_content_dirs()]
    # When OneDrive backs up Documents, Kindle writes to the OneDrive copy, and a plain
    # Documents\My Kindle Content left from before is the stale one.
    out += [KindleFolder(ONEDRIVE, home / "OneDrive" / "Documents" / "My Kindle Content"),
            KindleFolder(PC, home / "Documents" / "My Kindle Content"),
            KindleFolder(MAC, home / MAC_CONTENT)]
    return out


def folders() -> list[KindleFolder]:
    """The Kindle book folders that exist on this computer, most likely first."""
    seen: set[str] = set()
    out = []
    for f in candidates():
        key = _norm(f.path)
        if key not in seen and f.path.is_dir():
            seen.add(key)
            out.append(f)
    return out


def label_for(path: str | Path) -> str:
    """The Kindle app a folder belongs to, e.g. "Kindle for PC", or "" if it isn't a known one."""
    if not str(path):
        return ""
    key = _norm(path)
    for f in candidates():
        if _norm(f.path) == key:
            return f.label
    return ""


def _norm(p: str | Path) -> str:
    # normcase folds case (and slashes) on Windows only, where paths are case-insensitive.
    return os.path.normcase(os.path.abspath(os.path.expandvars(os.path.expanduser(str(p)))))
