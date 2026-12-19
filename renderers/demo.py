"""Build the browser demo: python -m renderers.demo

Precomputes every viewer's hub at each phase of the Acme story and writes one
static page, demo/index.html. The access rules run here, in core. The page only
shows the views they produced, so it is a demo of the result, not a security
boundary: anyone reading the page source sees all five views.
"""

from __future__ import annotations

import json
from pathlib import Path

from core.access import build_model
from core.replay import replay
from core.views import build_view
from renderers.markdown import LABELS

ROOT = Path(__file__).resolve().parent.parent
ACME = ROOT / "examples" / "acme"

PHASES = [
    ("opening", "PLAT-412 moves to a sprint ending on day 22. The customer was promised single sign-on by day 14, and the plan still shows green."),
    ("escalated", "Engineering confirms day 18. Product proposes a day 14 pilot. The project manager escalates the decision to the sponsor."),
    ("resolved", "The sponsor approves the pilot internally. The customer hasn't answered yet, so the original promise stays exactly as it was."),
    ("customer_confirmed", "The account owner records that the customer accepted. Only now does the promise change."),
]
PROFILE_FOR = {
    "eng-1": "acme-engineer", "prod-1": "acme-product-manager", "proj-1": "acme-project-manager",
    "sponsor-1": "acme-sponsor", "outsider-1": "acme-finance-analyst",
}


def build_data() -> dict:
    identities = json.loads((ACME / "identities.json").read_text(encoding="utf-8"))
    model = build_model(identities)
    registry = json.loads((ROOT / "modules" / "registry.json").read_text(encoding="utf-8"))
    baseline = json.loads((ACME / "records.json").read_text(encoding="utf-8"))["records"]
    events = json.loads((ACME / "events.json").read_text(encoding="utf-8"))["events"]
    expected = json.loads((ACME / "expected.json").read_text(encoding="utf-8"))
    profiles = {i: json.loads((ROOT / "profiles" / f"{p}.json").read_text(encoding="utf-8")) for i, p in PROFILE_FOR.items()}
    people = [
        {"id": row["id"], "name": row["display_name"], "role": row["role"]}
        for row in identities["identities"] if row["demo_viewer"]
    ]
    phases = []
    for phase, story in PHASES:
        spec = expected["phases"][phase]
        store, _ = replay(baseline, events, model, spec["after_event"])
        views = {}
        for person in people:
            view = build_view(person["id"], profiles[person["id"]], store, model, registry)
            view["promises"] = [
                {"summary": r["summary"], "status": r["status"]}
                for rid, r in view["records"].items() if r["kind"] == "commitment"
            ]
            views[person["id"]] = view
        phases.append({"id": phase, "day": spec["as_of_day"], "story": story, "views": views})
    return {"people": people, "phases": phases, "labels": LABELS}


def main() -> None:
    template = (ROOT / "renderers" / "demo_template.html").read_text(encoding="utf-8")
    data = json.dumps(build_data(), indent=1).replace("</", "<\\/")
    out = ROOT / "demo" / "index.html"
    out.write_text(template.replace("__DATA__", data), encoding="utf-8")
    print(f"wrote {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
