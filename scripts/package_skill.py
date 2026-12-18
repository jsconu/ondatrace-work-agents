"""Build the downloadable skill: python scripts/package_skill.py

Writes dist/work-hub.skill, a zip with SKILL.md at work-hub/SKILL.md, the
command line at work-hub/scripts/hub.py, and a copy of the library it needs
under work-hub/lib. The repository stays the single source; the package is a
build output and is not committed.
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB_PARTS = {
    "core": sorted(p.name for p in (ROOT / "core").glob("*.py") if p.name not in ("service.py", "validate.py", "replay.py")),
    "renderers": ["__init__.py", "markdown.py", "hub_markdown.py"],
    "schemas": None,
    "modules": None,
}


def build(out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    skill = ROOT / "skills" / "work-hub"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(skill / "SKILL.md", "work-hub/SKILL.md")
        zf.write(skill / "FEEDBACK.md", "work-hub/FEEDBACK.md")
        for path in sorted((skill / "resources").glob("*.md")):
            zf.write(path, f"work-hub/resources/{path.name}")
        zf.write(skill / "scripts" / "hub.py", "work-hub/scripts/hub.py")
        zf.write(ROOT / "LICENSE", "work-hub/LICENSE")
        for path in sorted((ROOT / "core" / "detectors").glob("*.py")):
            zf.write(path, f"work-hub/lib/core/detectors/{path.name}")
        for folder, names in LIB_PARTS.items():
            files = [ROOT / folder / n for n in names] if names else sorted((ROOT / folder).glob("*.json"))
            for path in files:
                zf.write(path, f"work-hub/lib/{folder}/{path.name}")
    return out


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(f"wrote {build(Path(sys.argv[1]))}")
    else:
        # The same package under two names: a .skill file, and a ZIP for Claude's "Upload plugin".
        for name in ("work-hub.skill", "ondatrace-work-hub.zip"):
            print(f"wrote {build(ROOT / 'dist' / name)}")
