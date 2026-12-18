import os
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from . import frozen, theme
from .icon import app_icon
from .main_window import MainWindow


def main() -> int:
    if sys.platform == "win32":
        # Its own taskbar entry and icon, rather than python.exe's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Bookhopper.Bookhopper")
        except (AttributeError, OSError):
            pass
    if frozen.is_frozen():
        frozen.install_crash_log()
    app = QApplication(sys.argv)
    app.setApplicationName("Bookhopper")
    app.setOrganizationName("Bookhopper")
    app.setWindowIcon(app_icon())
    theme.apply(app)
    smoke = os.environ.get("BOOKHOPPER_SMOKE")
    if smoke:
        return frozen.smoke(Path(smoke))
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
