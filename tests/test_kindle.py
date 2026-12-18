import os
from pathlib import Path

import pytest

from bookhopper import kindle
from bookhopper.config import Settings, default_kindle_dir

STORE_PACKAGE = "AppData/Local/Packages/AMZNKindle.AmazonKindleReadingApp_m1sc522ngdk36"


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("USERPROFILE", str(h))
    monkeypatch.setenv("LOCALAPPDATA", str(h / "AppData" / "Local"))
    return h


def make(path: Path) -> Path:
    path.mkdir(parents=True)
    return path


def test_no_kindle_folders(home):
    assert kindle.folders() == []
    assert default_kindle_dir() == str(home / "Documents" / "My Kindle Content")
    assert Settings().kindle_dir == str(home / "Documents" / "My Kindle Content")


def test_found_folders_most_likely_first(home):
    mac = make(home / kindle.MAC_CONTENT)
    onedrive = make(home / "OneDrive/Documents/My Kindle Content")
    pc = make(home / "Documents/My Kindle Content")
    store = make(home / STORE_PACKAGE / "LocalState/Classic/Content")
    (home / "AppData/Local/Packages/AMZNKindle.AmazonKindleReadingApp_other").mkdir()  # no Content
    assert [(f.label, f.path) for f in kindle.folders()] == [
        ("Kindle (Microsoft Store)", store),
        ("Kindle for PC (OneDrive)", onedrive),
        ("Kindle for PC", pc),
        ("Kindle for Mac", mac),
    ]
    assert default_kindle_dir() == str(store)


def test_only_existing_folders(home):
    onedrive = make(home / "OneDrive/Documents/My Kindle Content")
    (home / "Documents").mkdir()
    (home / "Documents/My Kindle Content").write_text("")   # a file, not a folder
    assert [f.label for f in kindle.folders()] == ["Kindle for PC (OneDrive)"]
    assert default_kindle_dir() == str(onedrive)


def test_without_localappdata(home, monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA")
    pc = make(home / "Documents/My Kindle Content")
    assert [f.path for f in kindle.folders()] == [pc]


def test_label_for(home):
    store = make(home / STORE_PACKAGE / "LocalState/Classic/Content")
    assert kindle.label_for(store) == "Kindle (Microsoft Store)"
    assert kindle.label_for(str(store) + os.sep) == "Kindle (Microsoft Store)"
    assert kindle.label_for("~/Documents/My Kindle Content") == "Kindle for PC"   # needn't exist
    assert kindle.label_for(home / "Books") == ""
    assert kindle.label_for("") == ""


def test_label_for_ignores_case_on_windows(home, monkeypatch):
    pc = str(home / "Documents/My Kindle Content")
    monkeypatch.setattr(os.path, "normcase", lambda p: p.lower())   # what ntpath.normcase does
    assert kindle.label_for(pc.upper()) == "Kindle for PC"
