"""Build one person's workspace from their profile and the records they may read.

Access is applied first: every rule works on visible records only, so a
highlight, a count or an action can never point at something the viewer can't
see.

What each section shows is in core/sections.py. This module puts the sections
in order, picks the one next step and gathers what needs the person's action.
"""

from __future__ import annotations

from .access import visible_records
from .profile import compose
from .sections import ACTION_LABELS, AT_RISK, DATED, DECIDE, FOLLOW_THROUGH, OVERDUE, SECTIONS, UNDATED
from .status import is_live
from .viewpoint import Viewpoint

# Findings that say a promise is in danger. Schedule conflicts carry no pattern.
RISK_PATTERNS = {None, "dependency-notice", "scope-discrepancy", "financial-exposure"}


def _visible_refs(record, index):
    refs = []
    for field in ("evidence", "depends_on", "about", "supports"):
        refs += [ref for ref in record.get(field, []) if ref in index.by_id]
    refs += [r["id"] for r in index.records if record["id"] in r.get("depends_on", [])]
    return sorted({ref for ref in refs if ref != record["id"]})


def _due(record):
    return record.get("due_date") or record.get("data", {}).get("sprint_end_date")


def _own_steps(identity, index, today):
    """The person's own open work as candidate next steps: overdue, then due soonest, then undated."""
    order = {"decision": 0, "commitment": 1, "followup": 1, "work_item": 2}
    out = []
    for record in index.records:
        if record["owner"] != identity or record["kind"] not in order or not is_live(record) \
                or record.get("data", {}).get("waiting_on") or record["status"] in ("on_hold", "waiting") \
                or index.shadows_my_record(record):
            continue
        due = _due(record)
        if record["kind"] == "decision":
            rank, action, label = DECIDE, "make_decision", f"Decide: {record['summary']}"
        else:
            action, label = "work_on_item", record["summary"]
            if due and today and due <= today:
                rank = OVERDUE
                label += " (due today)" if due == today else f" (overdue since {due})"
            else:
                rank = DATED if due or record.get("due_day") is not None else UNDATED
        key = (due or "9999-99-99", record.get("due_day", 10**6), record["status"] in ("backlog", "planned"),
               order[record["kind"]], record["id"])
        out.append((rank, 2, key, {"id": action, "label": label, "target": record["id"]}))
    return out


def _needs_you(identity, index, alerts):
    """What this person must act on, most urgent first: [(rank, entry)]."""
    out = []
    for record_id in sorted({a["record"] for a in alerts if a["to"] == identity and a["role"] == "act"}):
        record = index.by_id.get(record_id)
        if record is None:
            continue
        data = record.get("data", {})
        pattern = data.get("pattern")
        rank = FOLLOW_THROUGH
        summary = record["summary"]
        if record["kind"] in ("conflict", "risk") and pattern in RISK_PATTERNS:
            rank = AT_RISK
            promise = index.by_id.get((record.get("about") or [None])[0])
            if pattern is None and promise is not None:
                summary = f"{promise['summary']}: {summary}"
        elif pattern == "decision-contradiction":
            rank = DECIDE
        out.append((rank, {"record": record_id, "summary": summary, "question": data.get("question")}))
    return sorted(out, key=lambda e: (e[0], index.by_id[e[1]["record"]].get("data", {}).get("deadline") is None,
                                      str(index.by_id[e[1]["record"]].get("data", {}).get("deadline")), e[1]["record"]))


def build_view(identity: str, profile: dict, store, model: dict, registry: dict,
               changes=None, alerts=(), today=None) -> dict:
    """The workspace view model for one identity at one moment.

    changes: {record id: what changed} since the person last looked.
    alerts: what detection sent. "act" goes to needs_you, "inform" to what_changed.
    today: an ISO date, so overdue work can be told apart. Leave it out for day numbers.
    """
    changes = changes or {}
    visible = visible_records(identity, store, model)
    layout = compose(profile, registry)
    acting = {a["record"] for a in alerts if a["to"] == identity and a["role"] == "act"} & {r["id"] for r in visible}
    told = {a["record"] for a in alerts if a["to"] == identity and a["role"] == "inform" and a["record"] in changes} - acting
    index = Viewpoint(visible, identity, profile, registry, [e["type"] for e in layout], changes, told, today)
    needs_you = _needs_you(identity, index, alerts)
    modules = []
    highlights = []
    # Candidate next steps: (rank, flagged items before alerts before own work, order, action).
    steps = [(rank, 1, (n,), {"id": "act_on_alert", "label": f"Look into this: {entry['summary']}", "target": entry["record"]})
             for n, (rank, entry) in enumerate(needs_you)]
    steps += _own_steps(identity, index, today)
    for entry in layout:
        name, section, spec = entry["type"], SECTIONS[entry["type"]], registry["modules"][entry["type"]]

        def item(record, reason, flagged):
            return {"module": name, "record": record["id"], "reason": reason, "summary": record["summary"],
                    "basis": record["basis"], "evidence": _visible_refs(record, index) if record["id"] and (flagged or section.links) else [],
                    "flagged": flagged}

        found = section.flags(index)
        items = [item(record, reason, True) for record, reason in found]
        for (record, _), shown in zip(found, items):
            highlights.append(shown)
            step = section.step(record, index)
            if step:
                rank, action_id, target = step
                steps.append((rank, 0, (len(highlights),),
                              {"id": action_id, "label": ACTION_LABELS[action_id], "target": target}))
        seen = {record["id"] for record, _ in found}
        for record in section.lists(index):
            if record["id"] is not None:
                if record["id"] in seen or index.shadows_my_record(record):
                    continue
                if record["id"] in acting and (name == "what_changed" or record.get("data", {}).get("pattern")):
                    continue  # already at the top
                seen.add(record["id"])
            items.append(item(record, section.reason(record, index), False))
        modules.append({"type": name, "title": entry.get("title") or spec["label"], "items": items,
                        "empty": not items, "when_empty": spec["when_empty"]})
    action = min(steps, key=lambda s: s[:3])[3] if steps else None
    if action:
        subject = index.by_id[action["target"]]
        if subject["kind"] == "conflict":  # name the promise, not the finding about it
            subject = index.by_id.get((subject.get("about") or [None])[0], subject)
        action["about"] = subject["summary"]
    decisions_due = [h["record"] for h in highlights
                     if h["module"] == "decisions_due" and index.by_id[h["record"]]["status"] == "requested"]
    return {
        "identity": identity,
        "modules": modules,
        "highlights": [{k: h[k] for k in ("module", "record", "reason")} for h in highlights],
        "needs_you": [entry for _, entry in needs_you],
        "decisions_due": decisions_due,
        "action": action,
        "records_visible": len(visible),
        "records": {r["id"]: {"summary": r["summary"], "basis": r["basis"], "kind": r["kind"], "status": r["status"]}
                    for r in visible},
    }
