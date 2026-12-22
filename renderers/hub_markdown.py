"""Markdown for one person's workspace: the full page and the morning brief.

Both read the view model from core.views, so neither depends on how the other
is worded.
"""

from __future__ import annotations

from renderers.markdown import LABELS

BRIEF_LIMIT = 5
EMPTY = {
    "ondatrace_today": "no plan looks better than its evidence",
    "review_inbox": "nothing waiting",
    "decisions_due": "no decisions due",
    "kpi_exceptions": "no exceptions",
    "waiting_on_others": "nothing outstanding",
    "what_changed": "no changes that affect you",
    "my_next_actions": "see the next step above",
}


def _top(view: dict, name, role: str) -> list:
    whose = f"{name}'s" if name else "Your"
    step = view["action"]["label"] if view["action"] else "Nothing needs you right now"
    line = f"**Next step:** {step}" + ("" if step[-1] in ".?!" else ".")
    about = view["action"]["about"] if view["action"] else None
    if about and about not in step:
        line += f" This is about \"{about}\"."
    return [f"# {whose} workspace ({role})", "", line, ""]


def _act_line(entry: dict) -> str:
    return f"- {entry['summary']}." + (f" {entry['question']}" if entry["question"] else "")


def render_hub(view: dict, name, role: str) -> str:
    """The full page. name is None when it's written to the person themselves."""
    lines = _top(view, name, role)
    if view.get("needs_you"):
        lines += ["## Needs your action", ""] + [_act_line(e) for e in view["needs_you"]] + [""]
    quiet = []
    for module in view["modules"]:
        label = module["title"] or LABELS.get(module["type"], module["type"])
        if module["empty"]:
            quiet.append(f"- {label}: {EMPTY.get(module['type'], 'nothing here')}")
            continue
        lines += [f"## {label}", ""]
        for item in module["items"]:
            flag = "**Flagged:** " if item["flagged"] else ""
            reason = f" {item['reason']}" if item["reason"] else ""
            basis = f" ({item['basis']})" if item["basis"] else ""
            lines.append(f"- {flag}{item['summary']}{basis}.{reason}")
            for ref in item["evidence"]:
                lines.append(f"  - Linked: {view['records'][ref]['summary']}")
        lines.append("")
    if quiet:
        lines += ["## Nothing new", ""] + quiet + [""]
    if view.get("notes"):
        lines += ["## Worth checking", ""] + [f"- {n}" for n in view["notes"]] + [""]
    if view.get("refreshed"):
        lines.append(f"Refreshed {view['refreshed']}." + (f" Changes shown since {view['since']}." if view.get("since") else ""))
    return "\n".join(lines).rstrip() + "\n"


def render_brief(view: dict, role: str) -> str:
    """The morning version: next step, what needs action, what's flagged, what changed and what to check."""
    lines = _top(view, None, role)
    acting = {e["record"] for e in view["needs_you"]}
    act = [_act_line(e) for e in view["needs_you"]]
    flagged, seen = [], set(acting)
    for module in view["modules"]:
        for item in module["items"]:
            if item["flagged"] and item["record"] not in seen:
                seen.add(item["record"])
                flagged.append(f"- {item['summary']}. {item['reason']}")
    changed = [f"- {i['summary']}. {i['reason'] or ''}".rstrip() for m in view["modules"] if m["type"] == "what_changed"
               for i in m["items"] if not i["flagged"]]
    for title, found in (("Needs your action", act), ("Flagged", flagged), ("What changed", changed),
                         ("Worth checking", [f"- {n}" for n in view["notes"]])):
        if found:
            more = len(found) - BRIEF_LIMIT
            lines += [f"{title}:"] + found[:BRIEF_LIMIT] + ([f"- And {more} more in your workspace."] if more > 0 else []) + [""]
    lines.append("Your full workspace is in hub.md.")
    return "\n".join(lines) + "\n"
