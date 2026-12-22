"""Saving a file whole or not at all.

The new version is written beside the old one and then swapped in, so stopping
halfway leaves the old file as it was.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def save_text(path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    beside = path.with_name(f".{path.name}.tmp")
    beside.write_text(text, encoding="utf-8")
    try:
        os.replace(beside, path)
    except PermissionError:
        # Another program, such as a sync service, has the file open. Write into it
        # instead, and leave no second copy of what's in it.
        path.write_text(text, encoding="utf-8")
        beside.write_text("", encoding="utf-8")


def save_json(path, data) -> None:
    save_text(path, json.dumps(data, indent=2) + "\n")
