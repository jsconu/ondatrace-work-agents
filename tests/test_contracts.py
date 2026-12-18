"""Issue 02: shared contracts reject bad input."""

import copy
import json
import unittest
from pathlib import Path

from core.access import build_model
from core.contracts import (
    ContractError,
    StaleWriteError,
    commit_record,
    validate_layout,
    validate_record,
    validate_record_set,
)

ROOT = Path(__file__).resolve().parent.parent
ACME = ROOT / "examples" / "acme"
MODEL = build_model(json.loads((ACME / "identities.json").read_text()))
REGISTRY = json.loads((ROOT / "modules" / "registry.json").read_text())
BASELINE = json.loads((ACME / "records.json").read_text())["records"]


def record(**overrides):
    base = {
        "id": "work-1",
        "version": 1,
        "kind": "work_item",
        "summary": "A thing to do",
        "basis": "observed",
        "owner": "eng-1",
        "audience": "portal-launch-group",
        "status": "open",
    }
    base.update(overrides)
    return base


class ModuleTypes(unittest.TestCase):
    def test_unknown_module_type_is_rejected(self):
        layout = ["agile_board", "crystal_ball", "what_changed", "my_next_actions", "waiting_on_others"]
        with self.assertRaisesRegex(ContractError, "unknown module type: crystal_ball"):
            validate_layout(layout, REGISTRY)

    def test_required_modules_must_be_present(self):
        with self.assertRaisesRegex(ContractError, "missing required module"):
            validate_layout(["agile_board"], REGISTRY)

    def test_known_layout_passes(self):
        validate_layout(["agile_board", "what_changed", "my_next_actions", "waiting_on_others"], REGISTRY)


class Audiences(unittest.TestCase):
    def test_missing_audience_is_rejected(self):
        bad = record()
        del bad["audience"]
        with self.assertRaisesRegex(ContractError, "no audience"):
            validate_record(bad, MODEL)

    def test_empty_audience_is_rejected(self):
        with self.assertRaisesRegex(ContractError, "no audience"):
            validate_record(record(audience=""), MODEL)

    def test_unknown_audience_is_rejected(self):
        with self.assertRaisesRegex(ContractError, "unknown audience"):
            validate_record(record(audience="board-of-directors"), MODEL)

    def test_personal_audience_must_name_a_real_identity(self):
        with self.assertRaisesRegex(ContractError, "unknown audience"):
            validate_record(record(audience="personal:nobody"), MODEL)

    def test_unknown_owner_is_rejected(self):
        with self.assertRaisesRegex(ContractError, "unknown owner"):
            validate_record(record(owner="ghost"), MODEL)

    def test_unknown_field_is_rejected(self):
        with self.assertRaisesRegex(ContractError, "breaks record.schema.json"):
            validate_record(record(salary_band="high"), MODEL)

    def test_bad_basis_is_rejected(self):
        with self.assertRaisesRegex(ContractError, "breaks record.schema.json"):
            validate_record(record(basis="hunch"), MODEL)


class References(unittest.TestCase):
    def test_baseline_set_is_valid(self):
        validate_record_set(BASELINE, MODEL)

    def test_missing_reference_is_rejected(self):
        records = BASELINE + [record(id="work-2", depends_on=["work-999"])]
        with self.assertRaisesRegex(ContractError, "missing record work-999"):
            validate_record_set(records, MODEL)

    def test_duplicate_id_is_rejected(self):
        with self.assertRaisesRegex(ContractError, "duplicate record id"):
            validate_record_set(BASELINE + [copy.deepcopy(BASELINE[0])], MODEL)

    def test_group_record_cannot_point_at_a_private_note(self):
        leaky = record(id="work-2", evidence=["note-eng-1"])
        with self.assertRaisesRegex(ContractError, "cannot see"):
            validate_record_set(BASELINE + [leaky], MODEL)

    def test_private_record_may_point_at_shared_record(self):
        mine = record(id="note-2", kind="note", audience="personal:eng-1", about=["work-412"])
        validate_record_set(BASELINE + [mine], MODEL)

    def test_wider_record_cannot_point_at_narrower_audience(self):
        team_only = record(id="work-3", audience="engineering-team")
        wide = record(id="work-4", audience="portal-launch-group", depends_on=["work-3"])
        with self.assertRaisesRegex(ContractError, "cannot see"):
            validate_record_set(BASELINE + [team_only, wide], MODEL)


class StaleWrites(unittest.TestCase):
    def setUp(self):
        self.store = {r["id"]: r for r in BASELINE}

    def test_matching_version_commits(self):
        updated = commit_record(self.store, record(id="work-412", version=2, status="in_sprint"), 1, MODEL)
        self.assertEqual(updated["work-412"]["version"], 2)
        self.assertEqual(self.store["work-412"]["version"], 1, "the original store is not changed")

    def test_stale_expected_version_is_rejected(self):
        with self.assertRaises(StaleWriteError):
            commit_record(self.store, record(id="work-412", version=2), 0, MODEL)

    def test_second_writer_on_same_base_is_rejected(self):
        first = commit_record(self.store, record(id="work-412", version=2, status="in_sprint"), 1, MODEL)
        with self.assertRaises(StaleWriteError):
            commit_record(first, record(id="work-412", version=2, status="done"), 1, MODEL)

    def test_new_record_must_start_at_version_one(self):
        with self.assertRaises(StaleWriteError):
            commit_record(self.store, record(id="work-9", version=2), None, MODEL)

    def test_skipping_a_version_is_rejected(self):
        with self.assertRaisesRegex(ContractError, "must move to version 2"):
            commit_record(self.store, record(id="work-412", version=5), 1, MODEL)


if __name__ == "__main__":
    unittest.main()
