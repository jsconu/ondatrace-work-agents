"""A status draft as text the person can check, edit and send themselves."""

from __future__ import annotations


def render_status_draft(draft: dict) -> str:
    headings = draft["headings"]
    promises = draft["promises"]
    risky = sum(entry["promise"] for entry in headings.get("At risk", []))
    decisions = len(headings.get("Decisions needed", []))
    if not promises:
        lead = "No open promises are recorded."
    elif not risky:
        lead = "Nothing recorded here puts an open promise at risk."
    elif promises == 1:
        lead = "The one open promise is at risk or late."
    else:
        lead = f"{risky} of {promises} open promises {'are' if risky > 1 else 'is'} at risk or late."
    if decisions:
        lead += f" {decisions} decision{'s are' if decisions > 1 else ' is'} needed."
    if not headings:
        lead += " Nothing was finished in this period, and nothing is due in the next two weeks."
    lines = [f"# Status draft, {draft['today']}", "", lead, ""]
    for heading, entries in headings.items():
        lines += [f"## {heading}", ""] + [f"- {e['summary'].rstrip('.')}. {e['words']}" for e in entries] + [""]
    if draft["group"]:
        lines.append(f"This is a draft from only what everyone in {draft['group']} can already read. Your private items are left out.")
    else:
        lines.append("This is a draft from everything in your workspace, including things only you know. Read it before you send it.")
    return "\n".join(lines) + "\n"
