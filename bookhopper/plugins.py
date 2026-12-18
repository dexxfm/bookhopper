"""Finding the Calibre plugins Bookhopper needs, and reading `calibre-customize -l`.

Calibre keeps each installed plugin as `<config folder>/plugins/<Plugin Name>.zip`.
The programs themselves live elsewhere (e.g. C:\\Program Files\\Calibre2), so we look
in both, plus the places a downloaded plugin usually ends up.
"""
from __future__ import annotations

import os
import re
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import calibre

# key -> (plugin name, file names a download of it often has)
KNOWN = {
    "DeDRM": ("DeDRM", ("DeDRM_plugin.zip", "DeDRM.zip")),
    "KFX Input": ("KFX Input", ("KFX Input.zip", "KFXInput.zip")),
    "cbz": ("CBZ Output", ("CBZ Output.zip", "CBZ_Output.zip")),
}
REPO_CBZ = Path(__file__).resolve().parents[1] / "calibre-plugin" / "cbz_output"


@dataclass
class Installed:
    name: str
    version: str
    disabled: bool


_ROW = re.compile(r"^(?P<type>\S.*?)\s{2,}(?P<name>\S.*?)\s{2,}\((?P<ver>[\d,\s]+)\)\s+(?P<disabled>True|False)\b")


def parse_customize_list(out: str) -> dict[str, Installed]:
    """Rows of `calibre-customize -l`, keyed by lower-case plugin name.

    Real output is a table: `Conversion output     CBZ Output     (1, 1, 0)   False`,
    then an indented description line. Columns are Type, Name, Version, Disabled.
    """
    found: dict[str, Installed] = {}
    for line in out.splitlines():
        m = _ROW.match(line)
        if m:
            ver = ".".join(x.strip() for x in m.group("ver").split(","))
            found[m.group("name").strip().lower()] = Installed(
                m.group("name").strip(), ver, m.group("disabled") == "True")
    return found


def version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v or ""))


def config_dirs(calibre_bin: str = "") -> list[Path]:
    """Calibre settings folders that may hold a `plugins` folder, most likely first."""
    dirs: list[Path] = []
    env = os.environ.get("CALIBRE_CONFIG_DIRECTORY")
    if env:
        dirs.append(Path(env))
    # Calibre Portable keeps settings next to the program folder:
    #   Calibre Portable\Calibre\          <- programs (the "Calibre folder" setting)
    #   Calibre Portable\Calibre Settings\  <- settings and plugins
    tool_dirs = [Path(calibre_bin)] if calibre_bin else []
    tool_dirs += [Path(d) for d in calibre.install_dirs()]
    for d in tool_dirs:
        dirs += [d / "Calibre Settings", d.parent / "Calibre Settings", d]
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata:
            dirs.append(Path(appdata) / "calibre")
    elif sys.platform == "darwin":
        dirs.append(Path.home() / "Library/Preferences/calibre")
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        dirs.append(Path(xdg) / "calibre")
    out, seen = [], set()
    for d in dirs:
        key = str(d).lower() if sys.platform == "win32" else str(d)
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def search_dirs(calibre_bin: str = "") -> list[Path]:
    """Folders to look in for plugin zips, most likely first."""
    dirs = [d / "plugins" for d in config_dirs(calibre_bin)]
    if calibre_bin:
        dirs.append(Path(calibre_bin))
    downloads = Path.home() / "Downloads"
    dirs.append(downloads)
    if downloads.is_dir():
        # A DeDRM release unzips to e.g. Downloads/DeDRM_tools_10.0.9/DeDRM_plugin.zip
        dirs += sorted((p for p in downloads.glob("*DeDRM*") if p.is_dir()), reverse=True)
    return dirs


def identify(path: Path) -> tuple[str, str]:
    """(plugin name, version) read from a plugin zip or folder's __init__.py; "" if unknown."""
    # DeDRM keeps its name and version in __version.py and imports them into __init__.py.
    try:
        if path.is_dir():
            text = (path / "__init__.py").read_text(encoding="utf-8", errors="replace")
            ver_file = path / "__version.py"
            if ver_file.is_file():
                text += "\n" + ver_file.read_text(encoding="utf-8", errors="replace")
        else:
            with zipfile.ZipFile(path) as z:
                text = z.read("__init__.py").decode("utf-8", "replace")
                if "__version.py" in z.namelist():
                    text += "\n" + z.read("__version.py").decode("utf-8", "replace")
    except (OSError, KeyError, zipfile.BadZipFile):
        return "", ""
    name = ""
    for pat in (r"^\s*name\s*=\s*['\"]([^'\"]+)['\"]", r"^\s*PLUGIN_NAME\s*=\s*['\"]([^'\"]+)['\"]"):
        m = re.search(pat, text, re.M)
        if m:
            name = m.group(1)
            break
    m = re.search(r"^\s*(?:PLUGIN_)?VERSION(?:_TUPLE)?\s*=\s*\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)",
                  text, re.M | re.I)
    m = m or re.search(r"^\s*__version__\s*=\s*['\"]([\d.]+)['\"]", text, re.M)
    version = ".".join(m.groups()) if m else ""
    return name, version


def find(key: str, calibre_bin: str = "", name: str = "") -> Path | None:
    """Best guess at where the plugin's zip (or source folder) is."""
    plugin_name, file_names = KNOWN.get(key, (name or key, ()))
    plugin_name = name or plugin_name
    candidates = [f"{plugin_name}.zip", *file_names]
    for d in search_dirs(calibre_bin):
        if not d.is_dir():
            continue
        for fn in candidates:
            p = d / fn
            if p.is_file() and identify(p)[0].lower() in ("", plugin_name.lower()):
                return p
    if key == "cbz" and (REPO_CBZ / "__init__.py").is_file():
        return REPO_CBZ
    return None


def install_args(path: Path) -> list[str]:
    """calibre-customize arguments that install a plugin zip or source folder."""
    return ["-b", str(path)] if path.is_dir() else ["-a", str(path)]


@dataclass
class Status:
    key: str
    name: str
    path: Path | None = None          # where the plugin's zip/folder is (may be None)
    installed: Installed | None = None
    checked: bool = False             # calibre-customize has answered
    from_folder: bool = False         # path is the DeDRM tools folder's zip (Settings → DRM removal)

    @property
    def found_version(self) -> str:
        return identify(self.path)[1] if self.path is not None and self.path.exists() else ""

    @property
    def differs(self) -> bool:
        """Calibre has a different version from the one at `path`."""
        found = self.found_version
        return bool(self.installed and found and version_tuple(found) != version_tuple(self.installed.version))

    @property
    def ok(self) -> bool | None:
        """True installed and enabled, False not usable, None still checking."""
        if not self.checked:
            return None
        return bool(self.installed and not self.installed.disabled)

    def summary(self) -> str:
        if not self.checked:
            return "checking\u2026"
        if self.installed and self.installed.disabled:
            return f"installed {self.installed.version}, but disabled in Calibre"
        if self.installed and self.differs:
            where = "the DeDRM tools folder has" if self.from_folder else "this zip is"
            return f"installed {self.installed.version}; {where} {self.found_version}"
        if self.installed:
            return f"installed {self.installed.version}"
        if self.path is not None and self.path.exists():
            return "found, not installed"
        return "not found"


def statuses(settings, customize_out: str | None) -> dict[str, Status]:
    """Where each plugin is and whether Calibre has it. customize_out None = not checked yet."""
    installed = parse_customize_list(customize_out) if customize_out is not None else {}
    out = {}
    for key, (default_name, _files) in KNOWN.items():
        name = settings.cbz_plugin_name if key == "cbz" else default_name
        override = (settings.plugin_paths or {}).get(key, "")
        folder_zip = None
        if key == "DeDRM" and getattr(settings, "dedrm_method", "") == "folder" and settings.dedrm_folder:
            z = Path(os.path.expanduser(settings.dedrm_folder)) / "DeDRM_plugin.zip"
            folder_zip = z if z.is_file() else None
        if folder_zip is not None:
            path = folder_zip
        else:
            path = Path(os.path.expanduser(override)) if override else find(key, settings.calibre_bin, name)
        out[key] = Status(key, name, path, installed.get(name.lower()), customize_out is not None,
                          from_folder=folder_zip is not None)
    return out
