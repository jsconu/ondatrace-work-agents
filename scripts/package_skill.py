"""Build the downloadable skill and the plugin folder: python scripts/package_skill.py

Writes dist/work-hub.skill, a zip with SKILL.md at work-hub/SKILL.md, the
command line at work-hub/scripts/hub.py, and a copy of the library it needs
under work-hub/lib. The repository stays the single source; the package is a
build output and is not committed.

It also rebuilds plugin/skills/work-hub and plugin/LICENSE from the same files.
That copy is committed, because the Claude plugin directory reads the plugin
from GitHub and installs only the plugin folder. A test fails when it is out
of date. plugin.json, README.md and PRIVACY.md in plugin/ are written by hand.
"""

from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB_PARTS = {
    "core": sorted(p.name for p in (ROOT / "core").glob("*.py") if p.name not in ("service.py", "validate.py", "replay.py")),
    "renderers": ["__init__.py", "markdown.py", "hub_markdown.py", "status_draft.py"],
    "schemas": None,
    "modules": None,
}


def _files() -> list:
    """(source, path inside work-hub/) for everything the skill needs."""
    skill = ROOT / "skills" / "work-hub"
    files = [(skill / "SKILL.md", "SKILL.md"), (skill / "FEEDBACK.md", "FEEDBACK.md")]
    files += [(p, f"resources/{p.name}") for p in sorted((skill / "resources").glob("*.md"))]
    files += [(skill / "scripts" / "hub.py", "scripts/hub.py"), (ROOT / "LICENSE", "LICENSE")]
    files += [(p, f"lib/core/detectors/{p.name}") for p in sorted((ROOT / "core" / "detectors").glob("*.py"))]
    for folder, names in LIB_PARTS.items():
        found = [ROOT / folder / n for n in names] if names else sorted((ROOT / folder).glob("*.json"))
        files += [(p, f"lib/{folder}/{p.name}") for p in found]
    return files


def _content(path: Path) -> bytes:
    """The file with plain line endings, so a Windows checkout builds the same package."""
    return path.read_bytes().replace(b"\r\n", b"\n")


def build(out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, name in _files():
            zf.writestr(f"work-hub/{name}", _content(path))
    return out


def plugin_files() -> dict:
    """Generated part of plugin/: path inside plugin/ to content."""
    files = {f"skills/work-hub/{name}": _content(path) for path, name in _files()}
    files["LICENSE"] = _content(ROOT / "LICENSE")
    return files


def build_plugin(out: Path = ROOT / "plugin") -> Path:
    shutil.rmtree(out / "skills" / "work-hub", ignore_errors=True)
    for name, content in plugin_files().items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_bytes(content)
    return out


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(f"wrote {build(Path(sys.argv[1]))}")
    else:
        # The same package under two names: a .skill file, and a ZIP for Claude's "Upload plugin".
        for name in ("work-hub.skill", "ondatrace-work-hub.zip"):
            print(f"wrote {build(ROOT / 'dist' / name)}")
        print(f"updated {build_plugin()}")
