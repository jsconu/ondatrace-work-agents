"""Markdown preview of a profile and its workspace, for the person to review.

The board in Markdown is a snapshot. Inferred items are marked and show why.
"""

from __future__ import annotations

from core.profile import compose, usable_decision_rights


def render_preview(profile: dict, registry: dict) -> str:
    lines = [f"# Work profile: {profile['title']}", "", "## What you're responsible for", ""]
    if not profile["responsibilities"]:
        lines.append("Nothing yet. Your workspace starts with incoming work, commitments and follow-ups.")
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
    lines += ["", f"## Your workspace ({profile['layout']['mode']})", ""]
    for i, entry in enumerate(compose(profile, registry), 1):
        label = entry.get("title") or registry["modules"][entry["type"]]["label"]
        lines.append(f"{i}. {label}")
    lines += ["", "For each module: keep, move, remove, or tell me about missing work."]
    if profile["sharing"].get("private_topics"):
        lines += ["", "Stays private: " + ", ".join(profile["sharing"]["private_topics"]) + "."]
    return "\n".join(lines) + "\n"
