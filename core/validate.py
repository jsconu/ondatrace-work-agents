"""Validate an example scenario: python -m core.validate examples/acme"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from .access import build_model
from .contracts import ContractError, check_schema, validate_layout, validate_record_set
from .replay import replay

ROOT = Path(__file__).resolve().parent.parent


def load(folder: Path, name: str) -> dict:
    return json.loads((folder / name).read_text(encoding="utf-8"))


def validate_scenario(folder: Path) -> list:
    """Return a list of problems. Empty means the scenario holds together."""
    problems = []
    try:
        identities = load(folder, "identities.json")
        check_schema("identities.schema.json", identities, "identities.json")
        model = build_model(identities)
        for group in identities["groups"]:
            for member in group["members"]:
                if member not in model["identities"]:
                    raise ContractError(f"group {group['id']} lists unknown member {member}")
        baseline = load(folder, "records.json")["records"]
        events_doc = load(folder, "events.json")
        check_schema("events.schema.json", events_doc, "events.json")
        expected = load(folder, "expected.json")
        registry = json.loads((ROOT / "modules" / "registry.json").read_text(encoding="utf-8"))

        validate_record_set(baseline, model)
        for phase, spec in expected["phases"].items():
            store, _ = replay(baseline, events_doc["events"], model, spec["after_event"]) if spec["after_event"] else (
                {r["id"]: r for r in baseline}, [])
            validate_record_set(store, model)
        for phase, views in expected["views"].items():
            for who, view in views.items():
                if who not in model["identities"]:
                    raise ContractError(f"view {phase}/{who} names an unknown identity")
                if "modules" in view:
                    validate_layout(view["modules"], registry)
    except ContractError as error:
        problems.append(str(error))
    return problems


def validate_profiles(folder: Path) -> list:
    from .profile import compose
    registry = json.loads((ROOT / "modules" / "registry.json").read_text(encoding="utf-8"))
    problems = []
    for path in sorted(folder.glob("*.json")):
        try:
            compose(json.loads(path.read_text(encoding="utf-8")), registry)
        except ContractError as error:
            problems.append(f"{path.name}: {error}")
    return problems


def main(argv: list) -> int:
    folder = Path(argv[1]) if len(argv) > 1 else ROOT / "examples" / "acme"
    problems = validate_scenario(folder) + validate_profiles(ROOT / "profiles")
    if problems:
        for problem in problems:
            print(f"FAIL {problem}")
        return 1
    print(f"OK {folder.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
