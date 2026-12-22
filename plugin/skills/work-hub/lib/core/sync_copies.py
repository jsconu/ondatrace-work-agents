"""Duplicate files a sync service makes when two devices edit at once.

A copy is never read as if it were the original. Shared files are checked by
content: each one is named after the record inside it, so a name that doesn't
match is a copy, whatever the sync service called it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

# OneDrive adds "-COMPUTERNAME", Google Drive " (1)", Dropbox " (name's conflicted copy date)".
SUFFIX = re.compile(r"(-[A-Z][A-Z0-9]{2,}(-[A-Z0-9]+)*| \(\d+\)| \([^)]*conflict[^)]*\))$")
VERSIONED = re.compile(r"[a-z0-9-]+@\d+")


def _shared_name(path: Path):
    """The name a proposal or contribution should have, from what's in it, or None if it can't be told."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        record = doc["record"]
        return doc["source"] if "source" in doc else f"{record['id']}@{record['version']}"
    except (ValueError, KeyError, TypeError, OSError):
        return None


def is_original(path) -> bool:
    """For files in proposals/ and contributions/."""
    path = Path(path)
    return _shared_name(path) == path.stem


def copies_of(path) -> list:
    """Other files beside this one that claim to hold the same record."""
    path = Path(path)
    name = _shared_name(path)
    if name is None:
        return []
    return sorted(p for p in path.parent.glob("*.json") if p.name != f"{name}.json" and _shared_name(p) == name)


def conflict_copies(folder) -> list:
    """Every copy under a folder, so the person can be told about it."""
    folder = Path(folder)
    if not folder.exists():
        return []
    found = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix in (".json", ".md")):
        if path.suffix == ".json" and path.parent.parent.name in ("proposals", "contributions"):
            name = _shared_name(path)
            if name is not None and name != path.stem or name is None and SUFFIX.search(path.stem):
                found.append(path)
        elif SUFFIX.search(path.stem) and not VERSIONED.fullmatch(path.stem):
            found.append(path)
    return found
