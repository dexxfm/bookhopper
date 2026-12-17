"""Checks on the CBZ Output Calibre plugin that don't need Calibre installed."""
import ast
import importlib.util
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "calibre-plugin" / "cbz_output"

spec = importlib.util.spec_from_file_location("plugin_build", ROOT / "calibre-plugin" / "build.py")
build_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_mod)


def _plugin_class() -> dict:
    tree = ast.parse((PLUGIN / "__init__.py").read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef))
    attrs = {}
    for node in cls.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            try:
                attrs[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass
    attrs["bases"] = [b.id if isinstance(b, ast.Name) else ast.unparse(b) for b in cls.bases]
    return attrs


def test_plugin_is_a_cbz_output_format():
    attrs = _plugin_class()
    assert attrs["bases"] == ["OutputFormatPlugin"]
    assert attrs["file_type"] == "cbz"
    # Bookhopper checks `calibre-customize -l` for this name (Settings -> CBZ plugin name).
    assert attrs["name"] == "CBZ Output"


def test_build_puts_files_at_zip_root(tmp_path):
    out = build_mod.build(tmp_path)
    with zipfile.ZipFile(out) as z:
        names = sorted(z.namelist())
    assert names == ["__init__.py", "plugin-import-name-cbz_output.txt"]
    assert build_mod.plugin_version() == ".".join(map(str, _plugin_class()["version"]))
