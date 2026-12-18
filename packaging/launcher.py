"""What the packaged program runs (PyInstaller needs a script, not a package's __main__)."""
import sys

from bookhopper.__main__ import main

sys.exit(main())
