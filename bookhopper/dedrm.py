"""DRM removal set-ups: Calibre's own DeDRM plugin, or a DeDRM tools folder.

A DeDRM tools folder is an unzipped DeDRM release, e.g. Downloads\\DeDRM_toolsv2, holding:

  DeDRM_plugin.zip                   the plugin (installed into Calibre, replacing its copy)
  MSIXKFXArchiver*.exe / KFXArchiver*.exe
                                     reads Kindle's downloads and writes one .kfx-zip per book
  archived_kfx\\                      ...here, by default
  oldbooks.k4i                       the book keys it found (one `voucher$secret_key:..` line each)

`oldbooks.k4i` is not a classic Kindle key file: DeDRM reads it through its "extra key file"
setting (`kindleextrakeyfile` in Calibre's plugins/dedrm.json), not its list of Kindle keys.
"""
from __future__ import annotations

import json
import os
import shlex
import sys
from dataclasses import dataclass
from pathlib import Path

from . import plugins

PLUGIN_ZIP = "DeDRM_plugin.zip"
ARCHIVER_GLOBS = ("MSIXKFXArchiver*.exe", "KFXArchiver*.exe")
OUTPUT_DIR = "archived_kfx"
KEYFILE = "oldbooks.k4i"
# The archiver's positional arguments: Kindle folder, output folder, key file to write.
DEFAULT_ARGS = "{content} {output} {keyfile}"
MSIX_PACKAGE_GLOB = "AMZNKindle.AmazonKindleReadingApp_*"


def msix_content_dirs() -> list[Path]:
    """Where Kindle from the Microsoft Store keeps its books (it's inside the app's package)."""
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return []
    return sorted(p / "LocalState" / "Classic" / "Content"
                  for p in (Path(local) / "Packages").glob(MSIX_PACKAGE_GLOB))


def archivers(folder: Path) -> list[Path]:
    """Archiver programs in a DeDRM tools folder, Store-app (MSIX) ones first."""
    if not folder.is_dir():
        return []
    found: list[Path] = []
    for pattern in ARCHIVER_GLOBS:
        found += sorted((p for p in folder.glob(pattern) if p.is_file()), key=lambda p: p.name.lower())
    return found


def tool_folders() -> list[Path]:
    """Likely DeDRM tools folders: Downloads/*DeDRM* that hold a plugin zip or an archiver."""
    downloads = Path.home() / "Downloads"
    if not downloads.is_dir():
        return []
    out = []
    for d in sorted((p for p in downloads.glob("*DeDRM*") if p.is_dir()), reverse=True):
        if (d / PLUGIN_ZIP).is_file() or archivers(d):
            out.append(d)
    return out


@dataclass
class Folder:
    """What a DeDRM tools folder holds."""
    path: Path
    plugin: Path | None
    plugin_version: str
    archiver: Path | None
    choices: list[Path]
    output: Path
    keyfile: Path
    keys: int                     # book keys in the key file (0 if it isn't there yet)

    def summary(self) -> str:
        parts = []
        parts.append(f"{PLUGIN_ZIP} {self.plugin_version}".strip() if self.plugin else f"no {PLUGIN_ZIP}")
        parts.append(self.archiver.name if self.archiver else "no archiver .exe")
        if self.keyfile.is_file():
            parts.append(f"{self.keyfile.name} ({self.keys} book key{'s' if self.keys != 1 else ''})")
        else:
            parts.append(f"no {self.keyfile.name} yet (the archiver writes it)")
        return " · ".join(parts)


def inspect(folder: str | Path, archiver_name: str = "") -> Folder:
    path = Path(os.path.expanduser(str(folder)))
    plugin = path / PLUGIN_ZIP
    plugin = plugin if plugin.is_file() else None
    choices = archivers(path)
    chosen = next((p for p in choices if p.name == archiver_name), None) if archiver_name else None
    if chosen is None and archiver_name and (path / archiver_name).is_file():
        chosen = path / archiver_name
    if chosen is None and choices:
        # The Store app needs an MSIX archiver; the desktop app a plain one.
        msix = bool(msix_content_dirs())
        chosen = next((p for p in choices if p.name.upper().startswith("MSIX") == msix), choices[0])
    keyfile = path / KEYFILE
    return Folder(path, plugin, plugins.identify(plugin)[1] if plugin else "", chosen, choices,
                  path / OUTPUT_DIR, keyfile, count_keys(keyfile))


def count_keys(keyfile: Path) -> int:
    """Book keys in an archiver key file: lines like `voucher$secret_key:hex`."""
    try:
        with keyfile.open(encoding="utf-8", errors="replace") as f:
            return sum(1 for line in f if "$" in line and len(line.strip()) >= 32)
    except OSError:
        return 0


def archiver_command(folder: Folder, args_template: str, content: str) -> list[str]:
    """The archiver's argument list. Placeholders are filled in after splitting, so paths with
    spaces or backslashes need no quoting. `default` keeps the archiver's own default."""
    values = {"content": content or "default", "output": str(folder.output),
              "keyfile": str(folder.keyfile), "folder": str(folder.path)}
    tokens = shlex.split(args_template or DEFAULT_ARGS, posix=True)
    return [t.format(**values) for t in tokens]


# ---- Calibre's DeDRM settings (plugins/dedrm.json) ------------------------------

def calibre_config_dir(calibre_bin: str = "") -> Path | None:
    """The settings folder Calibre actually uses: it holds global.py.json."""
    for d in plugins.config_dirs(calibre_bin):
        if (d / "global.py.json").is_file():
            return d
    for d in plugins.config_dirs(calibre_bin):
        if (d / "plugins").is_dir():
            return d
    return None


def prefs_path(calibre_bin: str = "") -> Path | None:
    d = calibre_config_dir(calibre_bin)
    return d / "plugins" / "dedrm.json" if d else None


def extra_keyfile(calibre_bin: str = "") -> str:
    """The key file DeDRM in Calibre uses for archived books ("" if none)."""
    p = prefs_path(calibre_bin)
    if p is None or not p.is_file():
        return ""
    try:
        return str(json.loads(p.read_text(encoding="utf-8") or "{}").get("kindleextrakeyfile") or "")
    except (OSError, ValueError):
        return ""


def same_file(a: str, b: str | Path) -> bool:
    if not a or not b:
        return False
    norm = (lambda x: os.path.normcase(os.path.abspath(os.path.expanduser(str(x)))))
    return norm(a) == norm(b)


def set_extra_keyfile(keyfile: Path, calibre_bin: str = "") -> Path:
    """Point Calibre's DeDRM at an archiver key file. Keeps every other DeDRM setting.
    Calibre should be closed: it may write its own copy back when it exits."""
    p = prefs_path(calibre_bin)
    if p is None:
        raise FileNotFoundError("Calibre's settings folder wasn't found. Run Calibre once first.")
    data = {}
    if p.is_file():
        text = p.read_text(encoding="utf-8")
        data = json.loads(text) if text.strip() else {}
    data["kindleextrakeyfile"] = str(keyfile)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)
    return p


def can_run_archiver() -> bool:
    return sys.platform == "win32"
