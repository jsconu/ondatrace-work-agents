"""Approved team sharing over a shared folder (issue 07).

The team pilot keeps work in plain folders protected by the organization's own
storage permissions:

  <root>/<group>/contributions/<owner>/<record>@<version>.json
  <root>/<group>/index.json

Anyone in the group may drop a contribution in their own subfolder, but only
after an authorized publisher approved it. Only the designated publisher writes
index.json. A contribution says which version it was based on, so two people
editing the same record from the same base are flagged, never overwritten.

Limits, stated plainly: a shared folder is only right when everyone with access
may read all of it. This module refuses to publish into a folder whose readers
differ from the group, but it cannot stop someone copying a file out, and it
cannot guarantee that a downloaded copy is ever deleted.
"""

from __future__ import annotations

import json
from pathlib import Path

from .access import audience_members, can_read, covers
from .contracts import ContractError, next_version, validate_record
from .files import save_json
from .sync_copies import is_original

REF_FIELDS = ("evidence", "depends_on", "about", "supports")


def propose(source: dict, author: str, group: str, summary: str, store: dict, model: dict,
            shared_id=None, include_fields=()) -> dict:
    """Draft a summary of one record for a group. Nothing is written.

    Structured fields (dates, forecasts and the like in `data`) stay behind
    unless named in `include_fields`, so nothing travels by default. Name the
    ones detection needs, such as full_delivery_day or sprint_end_date; the
    preview lists them. Links the whole group can't see are left out and
    listed in `dropped`, so the author sees exactly what will and won't travel.
    """
    if not can_read(author, source, model):
        raise ContractError("you can only share a record you can read")
    if source.get("data", {}).get("no_redistribute"):
        raise ContractError(f"{source['id']}: the source policy prohibits redistribution")
    readers = audience_members(group, model)
    if readers is None:
        raise ContractError(f"unknown group: {group}")
    if author not in readers:
        raise ContractError(f"{author} is not in {group}")
    if not summary.strip():
        raise ContractError("a shared summary can't be empty")

    record = {
        "id": shared_id or f"{source['id']}-shared",
        "version": 1,
        "kind": source["kind"],
        "summary": summary.strip(),
        "basis": source["basis"],
        "owner": author,
        "audience": group,
        "status": source["status"],
    }
    for field in ("due_day", "due_date", "updated_day", "updated_date"):
        if field in source:
            record[field] = source[field]
    unknown = set(include_fields) - set(source.get("data", {}))
    if unknown:
        raise ContractError(f"{source['id']} has no field named {', '.join(sorted(unknown))}")
    data = {k: v for k, v in source.get("data", {}).items() if k in set(include_fields)}
    if data:
        record["data"] = json.loads(json.dumps(data))
    dropped = []
    for field in REF_FIELDS:
        kept = []
        for ref in source.get(field, []):
            target = store.get(ref)
            if target is not None and covers(group, target["audience"], model):
                kept.append(ref)
            else:
                dropped.append(ref)
        if kept:
            record[field] = kept
    validate_record(record, model)
    return {
        "source": source["id"],
        "proposed_by": author,
        "group": group,
        "record": record,
        "dropped": sorted(set(dropped)),
        "approved_by": None,
    }


def preview(proposal: dict, model: dict) -> str:
    readers = sorted(audience_members(proposal["group"], model))
    lines = [
        f"Share with {proposal['group']} ({len(readers)} people: {', '.join(readers)}):",
        f"  \"{proposal['record']['summary']}\"",
    ]
    data = proposal["record"].get("data")
    if data:
        lines.append("  Structured fields shared with it: " + ", ".join(f"{k}={v}" for k, v in sorted(data.items())))
    if proposal["dropped"]:
        lines.append(f"  Left out because not everyone in the group can see them: {', '.join(proposal['dropped'])}")
    lines.append("It reaches teammates' workspaces only after a publisher for this group approves it. Until then the proposal "
                 "sits in the group folder, where members can open it.")
    return "\n".join(lines)


def approve(proposal: dict, approver: str, publishers: dict) -> dict:
    """An authorized publisher for the group approves the exact proposal."""
    if approver not in publishers.get(proposal["group"], []):
        raise ContractError(f"{approver} can't approve sharing with {proposal['group']}")
    approved = dict(proposal)
    approved["approved_by"] = approver
    return approved


def read_index(folder: Path):
    """The group's index, {} if there isn't one yet, or None if it's damaged."""
    path = Path(folder) / "index.json"
    if not path.exists():
        return {}
    try:
        # Indexes written on Windows before 0.1.2 used backslashes.
        return json.loads(path.read_text(encoding="utf-8").replace("\\\\", "/"))
    except ValueError:
        return None


def is_published(folder: Path, approved: dict) -> bool:
    """Did this exact approval get all the way into the index, with its file in place?"""
    folder, record = Path(folder), approved["record"]
    content = lambda r: {k: v for k, v in r.items() if k not in ("version", "supersedes")}
    files = [p for p in (folder / "contributions" / approved["proposed_by"]).glob(f"{record['id']}@*.json") if is_original(p)]
    if not files:
        return False
    latest = max((json.loads(p.read_text(encoding="utf-8"))["record"] for p in files), key=lambda r: r["version"])
    index = read_index(folder) or {}
    known = set(index.get("applied", [])) | {p for c in index.get("conflicts", []) for p in c["contributions"]}
    return content(latest) == content(record) \
        and f"contributions/{approved['proposed_by']}/{record['id']}@{latest['version']}.json" in known


class TeamFolder:
    """One group's shared folder."""

    def __init__(self, root: Path, group: str, model: dict, publisher: str, folder_readers=None):
        self.path = Path(root) / group
        self.group = group
        self.model = model
        self.publisher = publisher
        members = audience_members(group, model)
        if members is None:
            raise ContractError(f"unknown group: {group}")
        readers = set(folder_readers) if folder_readers is not None else members
        if readers != members:
            raise ContractError(
                f"the {group} folder is readable by a different set of people than the group, "
                f"so it can't hold this group's records"
            )
        self.members = members

    # Writing ----------------------------------------------------------------

    def contribute(self, approved: dict, base_version=None) -> Path:
        """Write an approved contribution into the author's own subfolder."""
        if not approved.get("approved_by"):
            raise ContractError("only approved proposals can be contributed")
        if approved["group"] != self.group:
            raise ContractError(f"this proposal is for {approved['group']}, not {self.group}")
        record = dict(approved["record"])
        record["version"], supersedes = next_version(record["id"], base_version)
        if supersedes:
            record["supersedes"] = supersedes
        validate_record(record, self.model)
        owner = approved["proposed_by"]
        target = self.path / "contributions" / owner / f"{record['id']}@{record['version']}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise ContractError(f"{owner} already contributed version {record['version']} of {record['id']}")
        save_json(target, {
            "record": record,
            "base_version": base_version,
            "proposed_by": owner,
            "approved_by": approved["approved_by"],
            "dropped_links": approved["dropped"],
        })
        return target

    def publish_approved(self, approved: dict) -> dict:
        """Publish one approval exactly once, picking up wherever an earlier attempt stopped."""
        who = approved["approved_by"]
        report = self.publish(who)  # anything approved earlier that never reached the index
        if is_published(self.path, approved):
            return report
        entry = self._index()["records"].get(approved["record"]["id"])
        if entry is None:
            base = None
        elif (self.path / entry["path"]).exists():
            base = entry["version"]
        else:  # the index counted a file that never arrived, so write that version again
            base = entry["version"] - 1 or None
        self.contribute(approved, base)
        again = self.publish(who)
        return {k: report[k] + again[k] for k in report}

    def _index(self) -> dict:
        index = read_index(self.path)
        if index is None:
            raise ContractError(f"{self.group}'s index.json can't be read, probably because a save or upload stopped halfway. "
                                f"{self.publisher} can fix it: run pending, then approve what it lists.")
        return index or {"group": self.group, "publisher": self.publisher, "records": {}, "applied": [], "conflicts": []}

    def publish(self, who: str) -> dict:
        """The designated publisher folds new contributions into the index.

        A contribution whose base version is no longer current is flagged as a
        conflict and left out, so nobody's edit silently replaces another's.
        Running publish again applies nothing new. A missing or damaged index
        is rebuilt, because the contributions hold everything it says.
        """
        if who != self.publisher:
            raise ContractError(f"only {self.publisher} publishes the {self.group} index")
        damaged = read_index(self.path) is None
        index = {"group": self.group, "publisher": self.publisher, "records": {}, "applied": [], "conflicts": []} \
            if damaged else self._index()
        known = set(index["applied"]) | {p for c in index["conflicts"] for p in c["contributions"]}
        pending = []
        root = self.path / "contributions"
        for path in sorted(root.glob("*/*.json")) if root.exists() else []:
            rel = path.relative_to(self.path).as_posix()  # the same on Windows and Mac
            if rel not in known and is_original(path):
                pending.append((rel, json.loads(path.read_text(encoding="utf-8"))))
        pending.sort(key=lambda item: (item[1]["record"]["id"], item[1]["record"]["version"], item[0]))
        report = {"applied": [], "conflicts": []}
        for rel, contribution in pending:
            record = contribution["record"]
            current = index["records"].get(record["id"])
            current_version = current["version"] if current else None
            if contribution["base_version"] == current_version:
                index["records"][record["id"]] = {"version": record["version"], "path": rel, "owner": contribution["proposed_by"]}
                index["applied"].append(rel)
                report["applied"].append(rel)
            else:
                rivals = [current["path"]] if current else []
                conflict = {
                    "record": record["id"],
                    "contributions": [rel],
                    "based_on": contribution["base_version"],
                    "current": current_version,
                    "current_path": rivals[0] if rivals else None,
                    "question": f"{contribution['proposed_by']} edited version {contribution['base_version']}, "
                                f"but version {current_version} is now current. Which should stand?",
                }
                index["conflicts"].append(conflict)
                report["conflicts"].append(conflict)
        if pending or damaged or not (self.path / "index.json").exists():
            save_json(self.path / "index.json", index)
        return report

    # Reading ----------------------------------------------------------------

    def read(self, who: str) -> list:
        """Published records for a member. Anyone else gets nothing, not even a count."""
        if who not in self.members:
            return []
        paths = [self.path / entry["path"] for entry in self._index()["records"].values()]
        records = [json.loads(p.read_text(encoding="utf-8"))["record"] for p in paths if p.exists()]
        return sorted(records, key=lambda r: r["id"])

    def missing(self, who: str) -> list:
        """Ids the index lists whose file never arrived."""
        if who not in self.members:
            return []
        return sorted(rid for rid, entry in self._index()["records"].items() if not (self.path / entry["path"]).exists())

    def conflicts(self, who: str) -> list:
        if who not in self.members:
            return []
        return self._index()["conflicts"]
