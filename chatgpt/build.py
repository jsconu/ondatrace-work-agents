"""Build a reproducible ChatGPT preview with Python 3.10+."""
from pathlib import Path
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
NAME = "ondatrace-org-agents"
DESCRIPTION = "Set up or revise a personal Ondatrace workspace from job responsibilities, review open commitments, or generate a morning brief from supplied work notes."


def build(out):
    body = (HERE / "instructions.md").read_text(encoding="utf-8")
    files = {"LICENSE": (ROOT / "LICENSE").read_bytes()}
    sys.path.insert(0, str(ROOT / "scripts"))
    from package_skill import build as original

    with tempfile.TemporaryDirectory() as tmp:
        with ZipFile(original(Path(tmp) / "source.zip")) as archive:
            for entry in archive.namelist():
                path = entry.split("/", 1)[1]
                if path.startswith(("lib/", "scripts/")):
                    files[path] = archive.read(entry)
            guide = archive.read("work-hub/SKILL.md").decode()
    interview = guide[guide.index("## 1. Learn"):guide.index("## 4. Add")]
    interview += guide[guide.index("## 4. Add"):guide.index("## 5. Confirm")]
    interview = interview.replace("work hub", "workspace").replace("hub", "workspace")
    interview = interview.replace("`modules/registry.json`", "`lib/modules/registry.json`")
    files["references/interview.md"] = interview.encode()
    if "lib/core/__init__.py" not in files or "scripts/hub.py" not in files:
        raise ValueError("Workspace engine missing")

    # Restrict this distribution before the CLI inspects any team directory.
    cli = files["scripts/hub.py"].decode()
    marker = "    args = parser.parse_args(argv)"
    if cli.count(marker) != 1:
        raise ValueError("Review the personal CLI guard")
    guard = """
    if args.command not in {"init", "gaps", "profile", "preview", "edit", "confirm", "add", "done", "refresh"}:
        parser.error("Personal workspaces only")
    if _read(Path(args.dir) / "state.json", {}).get("teams"):
        parser.error("Use a fresh personal workspace without linked folders")
"""
    files["scripts/hub.py"] = cli.replace(marker, marker + guard).encode()
    files["scripts/continuity.py"] = (HERE / "continuity.py").read_bytes()
    files["references/continuity.md"] = (HERE / "continuity.md").read_bytes()
    files["SKILL.md"] = f"---\nname: {NAME}\ndescription: {DESCRIPTION}\n---\n\n{body}".encode()
    out.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(out, "w") as archive:
        for path, data in sorted(files.items()):
            entry = ZipInfo(f"{NAME}/{path}")
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
    return out


if __name__ == "__main__":
    print(build(HERE / f"{NAME}.zip"))

