"""Work profiles and hub composition (issue 03).

A profile records what someone is responsible for. The composer turns it into a
hub layout using only the fixed module registry. Job titles are never read by
the composer, so two people with the same title get different hubs when their
responsibilities differ, and a new or hybrid role needs a profile, not code.
"""

from __future__ import annotations

import copy

from .contracts import ContractError, check_schema, validate_layout

INTERVIEW_QUESTIONS = {
    "outcomes": "What outcomes do you own this quarter?",
    "incoming": "What comes to you for action, review or a decision? Show one recent example.",
    "dependencies": "Which promises do others depend on? Who do you wait on?",
    "routines": "What do you check daily, and what do you prepare each week?",
    "sources": "Which sources should I use, and what should stay private?",
}


def current_layout(layout: dict, registry: dict) -> dict:
    """Layout preferences without modules that were retired, so older saved profiles keep working."""
    retired = set(registry.get("retired_modules", []))
    return {k: [m for m in v if m not in retired] if isinstance(v, list) else v for k, v in layout.items()}


def validate_profile(profile: dict, registry: dict) -> None:
    check_schema("profile.schema.json", profile, f"profile {profile.get('id', '?')}")
    known_modules = registry["modules"]
    for resp in profile["responsibilities"]:
        if resp["signal"] not in registry["signals"]:
            raise ContractError(f"responsibility {resp['id']} has unknown signal: {resp['signal']}")
        for module in set(resp.get("module_titles", {})) - set(registry.get("retired_modules", [])):
            if module not in registry["signals"][resp["signal"]]["modules"]:
                raise ContractError(f"responsibility {resp['id']} titles a module it does not add: {module}")
    layout = current_layout(profile["layout"], registry)
    for key in ("pinned", "removed", "added", "order"):
        for module in layout.get(key, []):
            if module not in known_modules:
                raise ContractError(f"layout {key} names unknown module type: {module}")
    for module in layout.get("removed", []):
        if module in registry["required_in_every_hub"]:
            raise ContractError(f"{module} is in every workspace and cannot be removed")


def interview_gaps(draft: dict) -> list:
    """Questions still worth asking. Ask only about gaps."""
    gaps = []
    if not draft.get("outcomes"):
        gaps.append("outcomes")
    if not draft.get("responsibilities"):
        gaps.append("incoming")
    if not draft.get("collaborators"):
        gaps.append("dependencies")
    if not draft.get("routines"):
        gaps.append("routines")
    if "sharing" not in draft or "sources" not in draft.get("sharing", {}):
        gaps.append("sources")
    return gaps


def active_responsibilities(profile: dict) -> list:
    """Stated responsibilities, plus inferred ones the person confirmed."""
    return [
        r for r in profile["responsibilities"]
        if r["source"] == "stated" or r.get("confirmed") is True
    ]


def usable_decision_rights(profile: dict) -> list:
    """A claimed decision right is usable only once someone authorized it."""
    return [d for d in profile.get("decision_limits", []) if d["authorized_by"]]


def compose(profile: dict, registry: dict) -> list:
    """Return the hub layout: a list of {"type", "title"?, "from"} entries.

    Order: pinned first, then modules from responsibilities in priority order,
    then modules the person added, then the three every hub has. Removed modules
    drop out. A manual order, if set, wins over all of that.
    """
    validate_profile(profile, registry)
    layout_prefs = current_layout(profile["layout"], registry)
    removed = set(layout_prefs.get("removed", []))
    entries = {}
    composed = []

    def add(module, source, title=None):
        if module in removed or module in entries:
            return
        entry = {"type": module, "from": source}
        if title:
            entry["title"] = title
        entries[module] = entry
        composed.append(module)

    responsibilities = active_responsibilities(profile)
    for module in layout_prefs.get("pinned", []):
        add(module, "pinned")
    for resp in responsibilities:
        titles = resp.get("module_titles", {})
        for module in registry["signals"][resp["signal"]]["modules"]:
            add(module, resp["id"], titles.get(module))
    if not responsibilities:
        for module in registry["fallback_modules"]:
            add(module, "fallback")
    for module in layout_prefs.get("added", []):
        add(module, "added")

    body = [m for m in composed]
    if layout_prefs["mode"] == "brief":
        keep = set(layout_prefs.get("pinned", [])) | set(layout_prefs.get("added", []))
        top = [m for m in body if m not in keep][: registry["brief_mode_limit"]]
        body = [m for m in body if m in keep or m in top]

    for module in registry["required_in_every_hub"]:
        if module not in entries:
            entries[module] = {"type": module, "from": "required"}
        body.append(module)

    order = layout_prefs.get("order", [])
    if order:
        ranked = [m for m in order if m in body]
        body = ranked + [m for m in body if m not in ranked]

    result = [entries[m] for m in body]
    validate_layout([e["type"] for e in result], registry)
    return result


def module_types(layout: list) -> list:
    return [entry["type"] for entry in layout]


# Edits the person makes on the preview. They change only layout preferences,
# so regenerating the hub from a changed profile keeps them.

def apply_edit(profile: dict, action: str, module: str, registry: dict, position=None) -> dict:
    """keep, move, remove or missing_work. Returns a new profile."""
    if module not in registry["modules"]:
        raise ContractError(f"unknown module type: {module}")
    updated = copy.deepcopy(profile)
    prefs = updated["layout"]
    if action == "keep":
        prefs["pinned"] = _with(prefs.get("pinned", []), module)
        prefs["removed"] = _without(prefs.get("removed", []), module)
    elif action == "remove":
        if module in registry["required_in_every_hub"]:
            raise ContractError(f"{module} is in every workspace and cannot be removed")
        prefs["removed"] = _with(prefs.get("removed", []), module)
        for key in ("pinned", "added", "order"):
            prefs[key] = _without(prefs.get(key, []), module)
    elif action == "missing_work":
        prefs["added"] = _with(prefs.get("added", []), module)
        prefs["removed"] = _without(prefs.get("removed", []), module)
    elif action == "move":
        if position is None:
            raise ContractError("move needs a position")
        current = module_types(compose(profile, registry))
        if module not in current:
            raise ContractError(f"{module} is not in the workspace, so it cannot be moved")
        current.remove(module)
        current.insert(max(0, min(position, len(current))), module)
        prefs["order"] = current
    else:
        raise ContractError(f"unknown edit: {action}")
    validate_profile(updated, registry)
    return updated


def save_profile(profile: dict, registry: dict) -> dict:
    """Confirm before saving. Returns the profile ready to store in personal scope."""
    validate_profile(profile, registry)
    if not profile["confirmed"]:
        raise ContractError("the person has not confirmed this profile yet")
    unconfirmed = [r["id"] for r in profile["responsibilities"] if r["source"] == "inferred" and r.get("confirmed") is None]
    if unconfirmed:
        raise ContractError(f"inferred responsibilities still need a yes or no: {', '.join(unconfirmed)}")
    return profile


def _with(items, item):
    return list(items) + ([item] if item not in items else [])


def _without(items, item):
    return [i for i in items if i != item]
