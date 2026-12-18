"""Markdown snapshot of one person's hub. Reads the view model from core.views."""

from __future__ import annotations

from renderers.markdown import LABELS

EMPTY = {
    "review_inbox": "nothing waiting",
    "decisions_due": "no decisions due",
    "kpi_exceptions": "no exceptions",
    "waiting_on_others": "nothing outstanding",
    "what_changed": "no changes that affect you",
    "my_next_actions": "see the next step above",
}


def render_hub(view: dict, name: str, role: str) -> str:
    lines = [f"# {name}'s hub ({role})", ""]
    if view["action"]:
        lines.append(f"**Next step:** {view['action']['label']}.")
    else:
        lines.append("**Next step:** Nothing needs you right now.")
    lines.append("")
    for module in view["modules"]:
        label = module["title"] or LABELS.get(module["type"], module["type"])
        if module["empty"]:
            lines.append(f"- {label}: {EMPTY.get(module['type'], 'nothing here')}")
            continue
        lines += ["", f"## {label}", ""]
        for item in module["items"]:
            flag = "**Flagged:** " if item["flagged"] else ""
            reason = f" {item['reason']}" if item["reason"] else ""
            lines.append(f"- {flag}{item['summary']} ({item['basis']}).{reason}")
            for ref in item["evidence"]:
                lines.append(f"  - Linked: {view['records'][ref]['summary']}")
    return "\n".join(lines) + "\n"
