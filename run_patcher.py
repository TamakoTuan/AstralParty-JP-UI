"""PyInstaller / source-tree entry point."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "src"))
sys.path.insert(0, os.path.join(HERE, "vendor"))

from jp_ui_patch.cli import main

if __name__ == "__main__":
    sys.exit(main())
