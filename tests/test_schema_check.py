"""The standard-library checker agrees with the full jsonschema library.

The skill ships without third-party packages. This test runs only where
jsonschema is installed (CI installs it) and checks both give the same
verdict on every fixture and on deliberately broken variants.
"""

import copy
import json
import unittest
from pathlib import Path

from core import schema_check

ROOT = Path(__file__).resolve().parent.parent

try:
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
except ImportError:  # the skill's own environment
    Draft202012Validator = None


def full_validator(name):
    registry = Registry()
    for path in (ROOT / "schemas").glob("*.json"):
        doc = json.loads(path.read_text())
        registry = registry.with_resource(doc["$id"], Resource.from_contents(doc))
    return Draft202012Validator(json.loads((ROOT / "schemas" / name).read_text()), registry=registry)


def samples():
    acme = ROOT / "examples" / "acme"
    yield "identities.schema.json", json.loads((acme / "identities.json").read_text())
    yield "events.schema.json", json.loads((acme / "events.json").read_text())
    for record in json.loads((acme / "records.json").read_text())["records"]:
        yield "record.schema.json", record
    for path in sorted((ROOT / "profiles").glob("*.json")):
        yield "profile.schema.json", json.loads(path.read_text())


def broken(name, doc):
    """Variants that should fail."""
    if name == "record.schema.json":
        yield {**doc, "basis": "hunch"}
        yield {**doc, "version": 0}
        yield {**doc, "salary": 1}
        yield {k: v for k, v in doc.items() if k != "audience"}
        yield {**doc, "id": "Bad Id"}
        yield {**doc, "depends_on": ["x", "x"]}
        yield {**doc, "version": True}
    if name == "profile.schema.json":
        bad = copy.deepcopy(doc)
        if bad["responsibilities"]:
            bad["responsibilities"][0] = {**bad["responsibilities"][0], "source": "inferred"}
            bad["responsibilities"][0].pop("why", None)
            yield bad
        yield {**doc, "layout": {"mode": "huge"}}
    if name == "events.schema.json":
        bad = copy.deepcopy(doc)
        bad["events"][0]["external_writes"] = [{"to": "jira"}]
        yield bad


@unittest.skipIf(Draft202012Validator is None, "jsonschema not installed")
class Agreement(unittest.TestCase):
    def test_same_verdict_on_fixtures_and_broken_variants(self):
        checked = 0
        for name, doc in samples():
            full = full_validator(name)
            for variant in [doc, *broken(name, doc)]:
                ours = not list(schema_check.issues(variant, schema_check.load(name)))
                theirs = full.is_valid(variant)
                self.assertEqual(ours, theirs, f"{name}: {json.dumps(variant)[:200]}")
                checked += 1
        self.assertGreater(checked, 40)


class NoThirdPartyImports(unittest.TestCase):
    def test_core_and_the_skill_need_only_the_standard_library(self):
        for path in list((ROOT / "core").rglob("*.py")) + [ROOT / "skills" / "work-hub" / "scripts" / "hub.py"]:
            text = path.read_text()
            self.assertNotIn("import jsonschema", text, path)
            self.assertNotIn("from jsonschema", text, path)
            self.assertNotIn("from referencing", text, path)


if __name__ == "__main__":
    unittest.main()
