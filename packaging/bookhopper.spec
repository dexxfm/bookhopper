# PyInstaller spec for the Windows program. From the repository folder:
#
#     pip install pyinstaller
#     pyinstaller --noconfirm packaging/bookhopper.spec
#
# makes dist/Bookhopper/ with Bookhopper.exe and its _internal folder (a one-folder build:
# it starts quickly, and the installer installs the folder as it is).
import re
import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent                                  # noqa: F821 (from PyInstaller)
VERSION = re.search(r'__version__\s*=\s*"([^"]+)"',
                    (ROOT / "bookhopper" / "__init__.py").read_text(encoding="utf-8")).group(1)
ICON = ROOT / "bookhopper" / "assets" / "bookhopper.ico"


def files(src: Path, dest: str):
    """Every file under src, at dest/<its path under src>, skipping Python caches."""
    out = []
    for p in sorted(src.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
            out.append((str(p), str(Path(dest) / p.parent.relative_to(src))))
    return out


datas = (
    files(ROOT / "bookhopper" / "assets", "bookhopper/assets")
    # Calibre runs this as a script (calibre-debug), so it has to be a plain file
    + [(str(ROOT / "bookhopper" / "calibre_lookup.py"), "bookhopper")]
    # The CBZ Output plugin, so Settings → Calibre plugins → Install works from the program
    + files(ROOT / "calibre-plugin" / "cbz_output", "calibre-plugin/cbz_output")
)


def version_info():
    """The exe's Properties → Details, from bookhopper.__version__."""
    from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct,
                                                     StringTable, VarFileInfo, VarStruct,
                                                     VSVersionInfo)
    nums = tuple((list(map(int, re.findall(r"\d+", VERSION)[:4])) + [0, 0, 0, 0])[:4])
    strings = [("CompanyName", "Bookhopper"), ("FileDescription", "Bookhopper"),
               ("FileVersion", VERSION), ("InternalName", "Bookhopper"),
               ("OriginalFilename", "Bookhopper.exe"), ("ProductName", "Bookhopper"),
               ("ProductVersion", VERSION), ("LegalCopyright", "Bookhopper contributors")]
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=nums, prodvers=nums),
        kids=[StringFileInfo([StringTable("040904B0", [StringStruct(k, v) for k, v in strings])]),
              VarFileInfo([VarStruct("Translation", [1033, 1200])])])


a = Analysis(                                                             # noqa: F821
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=["PySide6.QtSvg"],
    excludes=["tkinter"],
)
# Qt pieces this Widgets app never uses, pulled in by plugins (the virtual keyboard brings QML and
# Quick, the PDF image plugin Qt PDF), Qt's own translations, and the software OpenGL fallback.
_UNUSED = re.compile(r"Qt6?(Qml|Quick|VirtualKeyboard|Pdf)|qtvirtualkeyboard|qpdf|opengl32sw"
                     r"|[\\/]translations[\\/]", re.I)
a.binaries = [b for b in a.binaries if not _UNUSED.search(b[0]) and not _UNUSED.search(b[1])]
a.datas = [d for d in a.datas if not ("PySide6" in d[1] and _UNUSED.search(d[1] + "/"))]

pyz = PYZ(a.pure)                                                         # noqa: F821
exe = EXE(                                                                # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Bookhopper",
    console=False,
    icon=str(ICON),
    version=version_info() if sys.platform == "win32" else None,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Bookhopper", upx=False)   # noqa: F821
