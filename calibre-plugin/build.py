"""Pack the CBZ Output plugin into the zip Calibre installs.

    python calibre-plugin/build.py            # writes dist/CBZ Output.zip
    calibre-customize -a "dist/CBZ Output.zip"

Calibre wants the plugin files at the root of the zip, not inside a folder.
For quick edits you can skip the zip: `calibre-customize -b calibre-plugin/cbz_output`
builds and installs straight from the folder.
"""
from __future__ import annotations

import argparse
import re
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "cbz_output"
SKIP_DIRS = {"__pycache__"}


def plugin_version(source: Path = SOURCE) -> str:
    text = (source / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r"^\s*version\s*=\s*\((\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", text, re.M)
    return ".".join(m.groups()) if m else "unknown"


def build(out_dir: Path, source: Path = SOURCE) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "CBZ Output.zip"
    files = sorted(p for p in source.rglob("*")
                   if p.is_file() and not SKIP_DIRS & set(p.relative_to(source).parts)
                   and p.suffix != ".pyc")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(source).as_posix())
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(HERE.parent / "dist"), help="output folder (default: dist/)")
    out = build(Path(ap.parse_args().out))
    print(f"Built {out} (CBZ Output {plugin_version()})")
    print(f'Install with: calibre-customize -a "{out}"')


if __name__ == "__main__":
    main()
