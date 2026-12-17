import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="session")
def app():
    from PySide6.QtWidgets import QApplication

    from bookhopper import theme
    a = QApplication.instance() or QApplication([])
    theme.apply(a)
    return a
