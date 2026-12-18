"""Markdown preview of a profile and its hub, for the person to review.

The board in Markdown is a snapshot. Inferred items are marked and show why.
"""

from __future__ import annotations

from core.profile import compose, usable_decision_rights

LABELS = {
    "agile_board": "Agile board", "review_inbox": "Review inbox", "idea_intake": "Idea intake",
    "roadmap": "Roadmap", "ondatrace_today": "Today", "dependency_map": "Dependency map",
    "decision_log": "Decision log", "status_draft": "Status draft", "kpi_exceptions": "KPI exceptions",
    "decisions_due": "Decisions due", "intake_queue": "Intake queue", "recurring_checklist": "Recurring checklist",
    "what_changed": "What changed?", "my_next_actions": "My next actions", "waiting_on_others": "Waiting on others",
}


def render_preview(profile: dict, registry: dict) -> str:
    lines = [f"# Work profile: {profile['title']}", "", "## What you're responsible for", ""]
    if not profile["responsibilities"]:
        lines.append("Nothing yet. Your hub starts with incoming work, commitments and follow-ups.")
    for r in profile["responsibilities"]:
        mark = ""
        if r["source"] == "inferred":
            state = {True: "you confirmed", False: "you said no"}.get(r.get("confirmed"), "needs your yes or no")
            mark = f" *(suggested, {state}: {r['why']})*"
        scope = " (covers " + ", ".join(r["scope"]) + ")" if r.get("scope") else ""
        lines.append(f"- {r['summary']}{scope}{mark}")
    claimed = [d for d in profile.get("decision_limits", []) if d not in usable_decision_rights(profile)]
    if usable_decision_rights(profile) or claimed:
        lines += ["", "## Decisions you can make", ""]
        for d in usable_decision_rights(profile):
            lines.append(f"- {d['summary']}")
        for d in claimed:
            lines.append(f"- {d['summary']} *(not used until someone authorizes it)*")
    lines += ["", f"## Your hub ({profile['layout']['mode']})", ""]
    for i, entry in enumerate(compose(profile, registry), 1):
        label = entry.get("title") or LABELS.get(entry["type"], entry["type"])
        lines.append(f"{i}. {label}")
    lines += ["", "For each module: keep, move, remove, or tell me about missing work."]
    if profile["sharing"].get("private_topics"):
        lines += ["", "Stays private: " + ", ".join(profile["sharing"]["private_topics"]) + "."]
    return "\n".join(lines) + "\n"
