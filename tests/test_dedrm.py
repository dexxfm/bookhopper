import json
import os
import zipfile

from bookhopper import dedrm, plugins
from bookhopper.config import Settings

# What a real DeDRM release zip looks like: the name and version live in __version.py.
DEDRM_INIT = 'PLUGIN_NAME = __version.PLUGIN_NAME\nclass DeDRM:\n    name = PLUGIN_NAME\n    version = PLUGIN_VERSION_TUPLE\n'
DEDRM_VERSION = 'PLUGIN_NAME = "DeDRM"\n__version__ = \'10.0.36\'\n'
KEYS = ("B00NEMO001_EBOK$secret_key:" + "ab" * 16 + "\n"
        "B00MOBY001_EBOK$secret_key:" + "cd" * 16 + "$shared_key:" + "ef" * 32 + "\n"
        "\n")


def tools_folder(tmp_path, exes=("KFXArchiver291.exe", "MSIXKFXArchiverMobi1_23620v2.exe"), keys=True):
    d = tmp_path / "Downloads" / "DeDRM_toolsv2"
    d.mkdir(parents=True)
    with zipfile.ZipFile(d / "DeDRM_plugin.zip", "w") as z:
        z.writestr("__init__.py", DEDRM_INIT)
        z.writestr("__version.py", DEDRM_VERSION)
    for name in exes:
        (d / name).write_bytes(b"MZ")
    (d / "KFXKeyExtractor28.exe").write_bytes(b"MZ")      # not an archiver
    if keys:
        (d / "oldbooks.k4i").write_text(KEYS)
    return d


def test_identify_reads_dedrm_version_file(tmp_path):
    d = tools_folder(tmp_path)
    assert plugins.identify(d / "DeDRM_plugin.zip") == ("DeDRM", "10.0.36")


def test_inspect_tools_folder(tmp_path, monkeypatch):
    d = tools_folder(tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
    info = dedrm.inspect(d)
    assert info.plugin == d / "DeDRM_plugin.zip" and info.plugin_version == "10.0.36"
    assert [p.name for p in info.choices] == ["MSIXKFXArchiverMobi1_23620v2.exe", "KFXArchiver291.exe"]
    # No Store (MSIX) Kindle here, so the desktop archiver is picked.
    assert info.archiver.name == "KFXArchiver291.exe"
    assert info.output == d / "archived_kfx" and info.keyfile == d / "oldbooks.k4i" and info.keys == 2
    assert info.summary() == ("DeDRM_plugin.zip 10.0.36 · KFXArchiver291.exe · oldbooks.k4i (2 book keys)")

    # With the Store app installed, its archiver is picked and its folder found.
    content = (tmp_path / "AppData/Local/Packages/AMZNKindle.AmazonKindleReadingApp_m1sc522ngdk36"
               / "LocalState/Classic/Content")
    content.mkdir(parents=True)
    assert dedrm.msix_content_dirs() == [content]
    assert dedrm.inspect(d).archiver.name == "MSIXKFXArchiverMobi1_23620v2.exe"
    # A choice in Settings wins.
    assert dedrm.inspect(d, "KFXArchiver291.exe").archiver.name == "KFXArchiver291.exe"

    empty = dedrm.inspect(tmp_path / "nowhere")
    assert empty.plugin is None and empty.archiver is None and empty.keys == 0
    assert "no DeDRM_plugin.zip" in empty.summary() and "no oldbooks.k4i yet" in empty.summary()


def test_tool_folders_in_downloads(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    d = tools_folder(tmp_path)
    (tmp_path / "Downloads" / "DeDRM_empty").mkdir()
    assert dedrm.tool_folders() == [d]


def test_archiver_command(tmp_path):
    d = tools_folder(tmp_path)
    info = dedrm.inspect(d)
    cmd = dedrm.archiver_command(info, dedrm.DEFAULT_ARGS, r"C:\Users\me\My Kindle Content")
    assert cmd == [r"C:\Users\me\My Kindle Content", str(d / "archived_kfx"), str(d / "oldbooks.k4i")]
    # No Kindle folder: let the archiver use its own default (the Store app's folder).
    assert dedrm.archiver_command(info, dedrm.DEFAULT_ARGS, "")[0] == "default"
    custom = dedrm.archiver_command(info, '{content} {output} default default --data-dir "D:\\KKF TEMP"', "K")
    assert custom == ["K", str(d / "archived_kfx"), "default", "default", "--data-dir", "D:\\KKF TEMP"]


def test_extra_keyfile_in_calibre_dedrm_settings(tmp_path, monkeypatch):
    cfg = tmp_path / "calibre"
    (cfg / "plugins").mkdir(parents=True)
    (cfg / "global.py.json").write_text("{}")
    monkeypatch.setenv("CALIBRE_CONFIG_DIRECTORY", str(cfg))
    assert dedrm.calibre_config_dir() == cfg
    assert dedrm.extra_keyfile() == ""

    prefs = cfg / "plugins" / "dedrm.json"
    prefs.write_text(json.dumps({"kindlekeys": {"pc": {"DSN": "x"}}, "configured": True}))
    key = tmp_path / "DeDRM_toolsv2" / "oldbooks.k4i"
    assert dedrm.set_extra_keyfile(key) == prefs
    data = json.loads(prefs.read_text())
    assert data == {"kindlekeys": {"pc": {"DSN": "x"}}, "configured": True, "kindleextrakeyfile": str(key)}
    assert dedrm.extra_keyfile() == str(key)
    assert dedrm.same_file(dedrm.extra_keyfile(), key)
    assert not dedrm.same_file("", key)


def test_plugin_status_uses_the_tools_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("CALIBRE_CONFIG_DIRECTORY", str(tmp_path / "calibre"))
    d = tools_folder(tmp_path)
    listing = ("Type                  Name        Version        Disabled\n\n"
               "File type             DeDRM       (10, 0, 9)      False\n")
    s = Settings(dedrm_method="calibre")
    st = plugins.statuses(s, listing)["DeDRM"]
    assert not st.from_folder and st.summary() == "installed 10.0.9"

    s = Settings(dedrm_method="folder", dedrm_folder=str(d))
    st = plugins.statuses(s, listing)["DeDRM"]
    assert st.from_folder and st.path == d / "DeDRM_plugin.zip"
    assert st.differs and st.summary() == "installed 10.0.9; the DeDRM tools folder has 10.0.36"
    assert st.ok    # installed and enabled, just another version
    assert os.path.basename(st.path) == "DeDRM_plugin.zip"
