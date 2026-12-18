"""User settings. Plain dataclass so the pipeline can be tested without Qt."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


def default_kindle_dir() -> str:
    home = Path.home()
    if sys.platform == "win32":
        # Kindle from the Microsoft Store keeps books inside its app package.
        from .dedrm import msix_content_dirs
        for d in msix_content_dirs():
            if d.is_dir():
                return str(d)
        onedrive = home / "OneDrive" / "Documents" / "My Kindle Content"
        if onedrive.is_dir():
            return str(onedrive)
    if sys.platform == "darwin":
        mac = (home / "Library/Containers/com.amazon.Kindle/Data/Library/"
               "Application Support/Kindle/My Kindle Content")
        if mac.exists():
            return str(mac)
    return str(home / "Documents" / "My Kindle Content")


def default_library() -> str:
    return str(Path.home() / "Calibre Library")


@dataclass
class Settings:
    # Where to find calibredb / ebook-convert. Empty = PATH + the usual install folders.
    calibre_bin: str = ""
    library: str = field(default_factory=default_library)
    libraries: list[str] = field(default_factory=list)
    kindle_dir: str = field(default_factory=default_kindle_dir)
    output_dir: str = field(default_factory=lambda: str(Path.home() / "Converted"))
    name_template: str = "{author}/{title}.{ext}"

    # Pipeline stages
    remove_drm: bool = True        # import through calibredb so the DeDRM plugin runs
    # How DRM comes off: "calibre" = the DeDRM plugin Calibre has installed; "folder" = a DeDRM
    # tools folder (its DeDRM_plugin.zip, archiver .exe and oldbooks.k4i), see dedrm.py
    dedrm_method: str = "calibre"
    dedrm_folder: str = ""
    archiver_name: str = ""         # which archiver .exe in the folder ("" = pick automatically)
    archiver_args: str = "{content} {output} {keyfile}"
    run_archiver: bool = True       # Scan runs the archiver first, then scans what it wrote
    convert: bool = True
    add_to_library: bool = True
    keep_originals: bool = False   # keep the decrypted KFX/AZW in the library record
    save_copy: bool = True         # also write the converted file to output_dir

    output_mode: str = "auto"      # auto | epub | cbz
    cbz_plugin_name: str = "CBZ Output"
    # Where each plugin's zip is, when it isn't found on its own: {"DeDRM": "C:/.../DeDRM_plugin.zip"}
    plugin_paths: dict[str, str] = field(default_factory=dict)
    epub_options: str = ""
    cbz_options: str = ""           # extra ebook-convert flags for CBZ, beyond the controls below
    # CBZ Output plugin options (1.1+). Defaults match the plugin's, so unchanged ones aren't passed.
    cbz_image_format: str = "keep"  # keep | jpeg | png
    cbz_jpeg_quality: int = 90
    cbz_max_width: int = 0          # 0 = no limit
    cbz_max_height: int = 0
    cbz_grayscale: bool = False
    cbz_include_cover: bool = False
    cbz_comicinfo: bool = False
    comic_keywords: list[str] = field(
        default_factory=lambda: ["comic", "comics", "manga", "graphic novel", "manhwa"])
    comic_image_ratio: float = 0.85
    workers: int = 2
    # Books that still show only their Amazon ID are looked up by ASIN with Calibre's
    # fetch-ebook-metadata (its Amazon.com metadata source)
    lookup_titles: bool = True

    def all_libraries(self) -> list[str]:
        libs = [self.library] + [x for x in self.libraries if x != self.library]
        return [x for x in libs if x]

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, text: str | None) -> "Settings":
        s = cls()
        if not text:
            return s
        try:
            data = json.loads(text)
        except ValueError:
            return s
        known = {f.name for f in fields(cls)}
        for k, v in data.items():
            if k in known:
                setattr(s, k, v)
        return s


def expand(p: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(p)))


CBZ_OPTION_DEFAULTS = {
    "cbz_image_format": "keep", "cbz_jpeg_quality": 90, "cbz_max_width": 0, "cbz_max_height": 0,
    "cbz_grayscale": False, "cbz_include_cover": False, "cbz_comicinfo": False,
}
CBZ_OPTIONS_SINCE = (1, 1, 0)   # first CBZ Output version with these options


def cbz_values(s: "Settings", overrides: dict | None = None) -> dict:
    """The CBZ options to use: a book's own (overrides) if it has them, else the settings'."""
    if overrides is not None:
        return {k: overrides.get(k, d) for k, d in CBZ_OPTION_DEFAULTS.items()}
    return {k: getattr(s, k, d) for k, d in CBZ_OPTION_DEFAULTS.items()}


def cbz_args(s: "Settings", overrides: dict | None = None) -> list[str]:
    """ebook-convert flags for the CBZ options that differ from the plugin's defaults.

    `overrides` is a book's own CBZ options, which replace the settings' when given.
    Leaving defaults out keeps commands short and keeps them working with CBZ Output 1.0,
    which has no options.
    """
    args: list[str] = []
    values = cbz_values(s, overrides)
    for name, default in CBZ_OPTION_DEFAULTS.items():
        value = values[name]
        if value == default:
            continue
        flag = "--" + name.replace("_", "-")
        if isinstance(default, bool):
            if value:
                args.append(flag)
        else:
            args += [flag, str(value)]
    return args
