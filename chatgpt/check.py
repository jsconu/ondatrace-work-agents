"""Run with python chatgpt/check.py from the repository root."""
from pathlib import Path
import tempfile
from zipfile import ZipFile

from build import HERE, NAME, build


def check():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        package = build(out / "test.zip")
        with ZipFile(HERE / f"{NAME}.zip") as shipped, ZipFile(package) as rebuilt:
            assert shipped.namelist() == rebuilt.namelist()
            for name in shipped.namelist():
                assert shipped.read(name) == rebuilt.read(name), name
        with ZipFile(package) as archive:
            assert archive.testzip() is None
            paths = archive.namelist()
            assert len(paths) == len(set(paths))
            assert all(p.startswith(NAME + "/") and ".." not in Path(p).parts for p in paths)
            assert [p for p in paths if p.endswith("/SKILL.md")] == [f"{NAME}/SKILL.md"]
            assert f"{NAME}/LICENSE" in paths
            archive.extractall(out)
        root = out / NAME
        instructions = (root / "SKILL.md").read_text(encoding="utf-8")
        assert instructions.startswith(f"---\nname: {NAME}\ndescription: ")
        assert "Claude" not in instructions
        import json
        import subprocess
        import sys

        sample = HERE.parent / "examples/solo"
        tool = root / "scripts/hub.py"

        def run(*args, data=None, success=True):
            result = subprocess.run(
                [sys.executable, "-I", str(tool), "--dir", str(out / "personal"), *args],
                input=data, cwd=out, capture_output=True, text=True,
            )
            assert (result.returncode == 0) == success, result.stderr
            return result.stdout

        run("init", "--title", "customer success manager")
        run("team-init", "--team", str(out / "shared"), "--group", "sample",
            "--members", "me", "--publisher", "me", success=False)
        assert not (out / "shared").exists()
        assert "What outcomes" in run("gaps")
        profile = json.loads((sample / "profile.json").read_text())
        run("profile", "--file", "-", data=json.dumps(profile))
        assert "Escalations" in run("preview")
        run("confirm", success=False)
        profile["responsibilities"][2]["confirmed"] = True
        run("profile", "--file", "-", data=json.dumps(profile))
        run("confirm")
        run("add", "--file", str(sample / "records-day1.json"), "--today", "2027-01-04")
        assert "Contoso" in run("refresh", "--today", "2027-01-04")
        run("done", "contoso-billing", "--today", "2027-01-05")
        assert "Next step" in run("refresh", "--today", "2027-01-05", "--brief")


if __name__ == "__main__":
    check()
    print(NAME, "passed")
