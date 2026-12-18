"""A small synthetic organization for cross-functional scenarios.

Everyone except the outsider can see the launch-org group, on purpose: these
scenarios test that seeing something is not the same as being responsible
for it.
"""

import copy
import json
from pathlib import Path

from core.access import build_model

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = json.loads((ROOT / "modules" / "registry.json").read_text())

PEOPLE = {
    "eng-1": "software engineer, portal",
    "eng-2": "software engineer, infrastructure",
    "lead-1": "engineering lead",
    "prod-1": "product manager, portal",
    "prod-2": "product manager, payroll migration",
    "proj-1": "project manager",
    "sponsor-1": "executive sponsor",
    "account-owner-2": "account owner, portal customer",
    "account-owner-3": "account owner, second customer",
    "outsider-1": "finance analyst",
}
ORG = [p for p in PEOPLE if p != "outsider-1"]


def model(extra_groups=None):
    doc = {
        "identities": [{"id": p, "display_name": p, "role": r, "demo_viewer": False} for p, r in PEOPLE.items()],
        "groups": [{"id": "launch-org", "members": ORG}, {"id": "all", "members": list(PEOPLE)}] + (extra_groups or []),
    }
    return build_model(doc)


def rec(id, kind, owner, summary=None, basis="observed", status="active", **fields):
    record = {"id": id, "version": 1, "kind": kind, "summary": summary or id, "basis": basis,
              "owner": owner, "audience": fields.pop("audience", "launch-org"), "status": status}
    record.update(fields)
    return record


def base_records():
    return [
        rec("objective-portal", "objective", "sponsor-1", "Launch the customer portal", basis="decision"),
        rec("objective-payroll", "objective", "sponsor-1", "Migrate payroll", basis="decision"),
        rec("commitment-a", "commitment", "account-owner-2", "Portal sign-in for customer A by day 14",
            basis="promise", due_day=14, depends_on=["work-portal"], supports=["objective-portal"]),
        rec("work-portal", "work_item", "eng-1", "Portal sign-in change", status="in_sprint",
            supports=["objective-portal"], data={"sprint_end_day": 22}),
        rec("forecast-portal", "forecast", "eng-1", "No confirmed date", basis="forecast", status="unconfirmed",
            about=["work-portal"], updated_day=9, data={"sprint_end_day": 22}),
        rec("metric-portal", "metric", "proj-1", "Portal plan: green", status="green", supports=["objective-portal"]),
        rec("metric-payroll", "metric", "prod-2", "Payroll plan: green", status="green", supports=["objective-payroll"]),
        rec("work-payroll", "work_item", "prod-2", "Payroll cutover", status="in_sprint",
            supports=["objective-payroll"], data={"sprint_end_day": 12}),
    ]


def store(records=None, extra=(), drop=()):
    items = copy.deepcopy(records if records is not None else base_records()) + copy.deepcopy(list(extra))
    return {r["id"]: r for r in items if r["id"] not in drop}


def profile(identity, *responsibilities, title="role", layout=None):
    """responsibilities: (signal, scope list) pairs."""
    return {
        "id": f"profile-{identity}", "identity": identity, "title": title, "confirmed": True,
        "responsibilities": [
            {"id": f"r{i}", "summary": signal, "signal": signal, "source": "stated", "scope": scope}
            for i, (signal, scope) in enumerate(responsibilities)
        ],
        "sharing": {"private_topics": []},
        "layout": layout or {"mode": "full"},
    }
