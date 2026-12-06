"""PyInstaller entry point. `podcast_engine/__main__.py` uses package-relative imports, so it cannot be the script PyInstaller
freezes; this tiny absolute-import launcher can."""
import sys

from podcast_engine.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
