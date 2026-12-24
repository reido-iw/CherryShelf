"""Where the app keeps its files.

Cherry Shelf is portable: its data lives next to the program (or next to run.py
during development), so the whole folder can be moved as one unit.
"""

import sys
from pathlib import Path


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    path = app_dir() / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_catalog_dir() -> Path:
    return app_dir() / "Catalog"


def ui_dir() -> Path:
    return Path(__file__).resolve().parent / "ui"
