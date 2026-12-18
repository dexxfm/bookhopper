"""Finding plugin zips where Calibre (and people) put them."""
import zipfile
from pathlib import Path

import pytest

from bookhopper import plugins
from bookhopper.config import Settings


def make_zip(path: Path, init: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("__init__.py", init)
    return path


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("USERPROFILE", str(h))                 # Path.home() on Windows
    monkeypatch.setenv("XDG_CONFIG_HOME", str(h / ".config"))
    monkeypatch.setenv("APPDATA", str(h / ".config"))        # Calibre's settings on Windows
    monkeypatch.delenv("CALIBRE_CONFIG_DIRECTORY", raising=False)
    monkeypatch.setattr(plugins.calibre, "install_dirs", lambda: [])
    monkeypatch.setattr(plugins, "REPO_CBZ", tmp_path / "no-repo")
    return h


DEDRM_INIT = 'PLUGIN_NAME = "DeDRM"\n__version__ = "10.0.9"\nclass DeDRM:\n    name = PLUGIN_NAME\n'
KFX_INIT = 'class KFXInput:\n    name = "KFX Input"\n    version = (2, 17, 1)\n'


def test_identify_reads_name_and_version(tmp_path):
    assert plugins.identify(make_zip(tmp_path / "a.zip", DEDRM_INIT)) == ("DeDRM", "10.0.9")
    assert plugins.identify(make_zip(tmp_path / "b.zip", KFX_INIT)) == ("KFX Input", "2.17.1")
    assert plugins.identify(tmp_path / "missing.zip") == ("", "")


def test_finds_installed_plugin_in_calibre_config(home):
    z = make_zip(home / ".config/calibre/plugins/KFX Input.zip", KFX_INIT)
    assert plugins.find("KFX Input") == z


def test_finds_plugins_next_to_calibre2_install(home, tmp_path):
    calibre2 = tmp_path / "Program Files" / "Calibre2"
    z = make_zip(calibre2 / "plugins" / "DeDRM.zip", DEDRM_INIT)
    assert plugins.find("DeDRM", str(calibre2)) == z
    # A plugin zip dropped straight into the Calibre2 folder is found too.
    z2 = make_zip(calibre2 / "KFX Input.zip", KFX_INIT)
    assert plugins.find("KFX Input", str(calibre2)) == z2


def test_finds_calibre_portable_settings(home, tmp_path):
    portable = tmp_path / "Calibre Portable"
    z = make_zip(portable / "Calibre Settings" / "plugins" / "DeDRM.zip", DEDRM_INIT)
    assert plugins.find("DeDRM", str(portable / "Calibre")) == z


def test_finds_dedrm_release_in_downloads(home):
    z = make_zip(home / "Downloads" / "DeDRM_tools_10.0.9" / "DeDRM_plugin.zip", DEDRM_INIT)
    assert plugins.find("DeDRM") == z


def test_config_env_wins(home, tmp_path, monkeypatch):
    cfg = tmp_path / "cfg"
    monkeypatch.setenv("CALIBRE_CONFIG_DIRECTORY", str(cfg))
    make_zip(home / ".config/calibre/plugins/DeDRM.zip", DEDRM_INIT)
    z = make_zip(cfg / "plugins" / "DeDRM.zip", DEDRM_INIT)
    assert plugins.find("DeDRM") == z


def test_wrong_zip_is_ignored(home):
    make_zip(home / "Downloads" / "DeDRM.zip", KFX_INIT)
    assert plugins.find("DeDRM") is None


def test_statuses(home, tmp_path):
    make_zip(home / "Downloads" / "DeDRM_plugin.zip", DEDRM_INIT)
    s = Settings(calibre_bin="")
    st = plugins.statuses(s, None)
    assert st["DeDRM"].ok is None and st["DeDRM"].summary().startswith("checking")
    out = ("Type                  Name                                                  Version        Disabled\n\n"
           "Conversion input      KFX Input                                             (2, 17, 1)     True           \n")
    st = plugins.statuses(s, out)
    assert (st["DeDRM"].ok, st["DeDRM"].summary()) == (False, "found, not installed")
    assert (st["KFX Input"].ok, st["KFX Input"].summary()) == (False, "installed 2.17.1, but disabled in Calibre")
    assert st["cbz"].summary() == "not found"
    s.plugin_paths = {"cbz": str(tmp_path / "elsewhere" / "CBZ Output.zip")}
    assert plugins.statuses(s, out)["cbz"].path == tmp_path / "elsewhere" / "CBZ Output.zip"


def test_install_args(tmp_path):
    assert plugins.install_args(tmp_path) == ["-b", str(tmp_path)]
    assert plugins.install_args(tmp_path / "x.zip") == ["-a", str(tmp_path / "x.zip")]
