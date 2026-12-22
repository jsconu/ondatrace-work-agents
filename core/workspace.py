"""One person's workspace: their records, the teams they've joined, and their hub.

This module owns the pipeline every caller needs: build the access model from
joined teams, merge personal and approved team records, run detection, build
the hub view, and point out what needs attention. Storage sits behind two
seams:

- Personal storage: PersonalFolder (records.json in the person's folder) or
  MemoryPersonal (tests and other callers).
- Team storage: TeamFolderSource (a shared group folder) or MemoryTeam.

The skill's command line only parses arguments and calls this module, so the
whole team flow can be tested in-process with the memory adapters.
"""

from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path

from . import status
from .access import build_model, covers, visible_records
from .changes import compare, snapshot
from .contracts import ContractError, validate_record, write_record
from .entity_resolution import suggest_matches
from .files import save_json, save_text
from .organization import Organization
from .pipeline import apply
from .sections import SECTIONS
from .sharing import TeamFolder, approve, is_published, preview, propose
from .sync_copies import conflict_copies, copies_of, is_original
from .viewpoint import Viewpoint
from .views import build_view


# Personal storage --------------------------------------------------------------

class PersonalFolder:
    """profile.json, records.json, history.json and state.json in one private folder.

    history.json holds every earlier version of the person's records. It's never
    shared, and everything still works if the person deletes it.
    """

    def __init__(self, path):
        self.path = Path(path)

    def _read(self, name, default=None):
        target = self.path / name
        return json.loads(target.read_text(encoding="utf-8")) if target.exists() else default

    def _write(self, name, data):
        save_json(self.path / name, data)

    def profile(self):
        profile = self._read("profile.json")
        if profile is None:
            raise ContractError(f"no profile in {self.path}. Run init first.")
        return profile

    def save_profile(self, profile):
        self._write("profile.json", profile)

    def records(self):
        return {r["id"]: r for r in self._read("records.json", [])}

    def save_records(self, records):
        self._write("records.json", sorted(records.values(), key=lambda r: r["id"]))

    def history(self):
        return self._read("history.json", {})

    def save_history(self, history):
        self._write("history.json", history)

    def state(self):
        return self._read("state.json", {"last_refresh": None})

    def save_state(self, state):
        self._write("state.json", state)

    def save_hub(self, text):
        save_text(self.path / "hub.md", text)


class MemoryPersonal:
    def __init__(self, profile, records=(), state=None):
        self._profile = copy.deepcopy(profile)
        self._records = {r["id"]: copy.deepcopy(r) for r in records}
        self._state = state or {"last_refresh": None}
        self._history = {}
        self.hub = None

    def profile(self):
        return copy.deepcopy(self._profile)

    def save_profile(self, profile):
        self._profile = copy.deepcopy(profile)

    def records(self):
        return copy.deepcopy(self._records)

    def save_records(self, records):
        self._records = copy.deepcopy(records)

    def history(self):
        return copy.deepcopy(self._history)

    def save_history(self, history):
        self._history = copy.deepcopy(history)

    def state(self):
        return dict(self._state)

    def save_state(self, state):
        self._state = dict(state)

    def save_hub(self, text):
        self.hub = text


# Team storage ------------------------------------------------------------------

class TeamFolderSource:
    """A shared group folder: members.json, proposals/, contributions/, index.json."""

    def __init__(self, root, group):
        self.root, self.group = Path(root), group
        self.folder = self.root / group
        doc_path = self.root / group / "members.json"
        if not doc_path.exists():
            raise ContractError(f"{self.root / group} has no members.json. The publisher runs team-init first.")
        doc = json.loads(doc_path.read_text(encoding="utf-8"))
        self.members, self.publisher = list(doc["members"]), doc["publisher"]
        org_path = self.root / group / "organization.json"
        self.organization = json.loads(org_path.read_text(encoding="utf-8")) if org_path.exists() else None

    @classmethod
    def from_proposal_path(cls, path):
        path = Path(path).resolve()  # <root>/<group>/proposals/<person>/<record>.json
        if len(path.parents) < 4 or path.parents[1].name != "proposals":
            raise ContractError(f"{path.name} isn't in a team's proposals folder. Use a path that pending lists.")
        return cls(path.parents[3], path.parents[2].name)

    def _folder(self, model):
        return TeamFolder(self.root, self.group, model, self.publisher)

    def read(self, who, model):
        return self._folder(model).read(who)

    def conflicts(self, who, model):
        return self._folder(model).conflicts(who)

    def missing(self, who, model):
        return self._folder(model).missing(who)

    def submit(self, proposal):
        target = self.root / self.group / "proposals" / proposal["proposed_by"] / f"{proposal['source']}.json"
        save_json(target, proposal)
        return target

    def pending(self, who=None):
        if who is not None and who != self.publisher:
            raise ContractError(f"only {self.publisher} reviews proposals for {self.group}")
        base = self.root / self.group / "proposals"
        found = sorted(base.glob("*/*.json")) if base.exists() else []
        return [p for p in found if is_original(p) and self._waiting(json.loads(p.read_text(encoding="utf-8")))]

    def _waiting(self, proposal):
        return not proposal.get("approved_by") or self.unfinished(proposal)

    def unfinished(self, proposal):
        """Marked approved, but publishing stopped before the summary got through."""
        return bool(proposal.get("approved_by")) and not is_published(self.folder, proposal)

    def copies(self, handle):
        """Duplicate files that make this proposal unsafe to approve."""
        path = Path(handle)
        return copies_of(path) if is_original(path) else [path]

    def load(self, handle):
        path = Path(handle)
        if not path.exists():
            raise ContractError(f"no proposal at {path}")
        return json.loads(path.read_text(encoding="utf-8"))

    def accept(self, handle, approved, model):
        """Contribution, index, then the mark. Stopping anywhere is fine: approving again finishes the rest."""
        report = self._folder(model).publish_approved(approved)
        save_json(handle, approved)
        return report


class MemoryTeam:
    """A team in memory, with the same rules: approval first, versions checked."""

    def __init__(self, group, members, publisher, organization=None):
        self.group, self.members, self.publisher = group, list(members), publisher
        self.organization = organization
        self.records, self.proposals, self._conflicts = {}, [], []

    def read(self, who, model):
        return [copy.deepcopy(r) for r in sorted(self.records.values(), key=lambda r: r["id"])] if who in self.members else []

    def conflicts(self, who, model):
        return list(self._conflicts) if who in self.members else []

    def missing(self, who, model):
        return []

    def unfinished(self, proposal):
        return False

    def submit(self, proposal):
        self.proposals.append(copy.deepcopy(proposal))
        return len(self.proposals) - 1

    def pending(self, who=None):
        if who is not None and who != self.publisher:
            raise ContractError(f"only {self.publisher} reviews proposals for {self.group}")
        return [i for i, p in enumerate(self.proposals) if not p.get("approved_by")]

    def copies(self, handle):
        return []

    def load(self, handle):
        return copy.deepcopy(self.proposals[handle])

    def accept(self, handle, approved, model):
        self.records, _ = write_record(self.records, approved["record"], model)
        self.proposals[handle] = copy.deepcopy(approved)
        return {"applied": [approved["record"]["id"]], "conflicts": []}


# The workspace -----------------------------------------------------------------

class Workspace:
    def __init__(self, personal, teams=(), registry=None):
        self.personal, self.teams, self.registry = personal, list(teams), registry

    @classmethod
    def from_folder(cls, path, registry):
        personal = PersonalFolder(path)
        teams = [TeamFolderSource(t["path"], t["group"]) for t in personal.state().get("teams", [])]
        return cls(personal, teams, registry)

    # Model and records -----------------------------------------------------

    def model(self, extra_teams=()):
        """Me, plus the members of every team I've joined."""
        profile = self.personal.profile()
        me = profile["identity"]
        teams = self.teams + [t for t in extra_teams if t not in self.teams]
        people = {me} | {m for t in teams for m in t.members}
        return build_model({
            "identities": [{"id": p, "display_name": p, "role": profile["title"] if p == me else "teammate",
                            "demo_viewer": False} for p in sorted(people)],
            "groups": [{"id": t.group, "members": t.members} for t in teams],
        })

    def add(self, items, today):
        """Save new personal records. An existing one is refused, so nothing is overwritten by accident.

        Saving exactly the same thing again changes nothing.
        """
        profile = self.personal.profile()
        me = profile["identity"]
        model = self.model()
        store = self.personal.records()
        for item in items:
            if item.get("owner", me) != me:
                raise ContractError(f"{item.get('id')}: in a personal workspace every record is yours. "
                                    f"Put the other person in data.waiting_on.")
            record = dict(item)
            record.setdefault("owner", me)
            record.setdefault("basis", "observed")
            record["status"] = self._status(record.get("id"), record.get("kind"), record.get("status"))
            record["audience"] = f"personal:{me}"
            validate_record(dict(record, version=1), model)
            exists = record["id"] in store
            updated, written = write_record(store, record, model, stamp={"updated_date": today})
            if exists and written is not None:
                raise ContractError(f"{record['id']} already exists, so nothing was saved. Use change to edit it, "
                                    f"or give the new item another id.")
            store = updated
        self.personal.save_records(store)
        return len(items)

    @staticmethod
    def _status(record_id, kind, value):
        if value is None:
            return status.default(kind)
        wrong = status.problem(kind, value)
        if wrong:
            raise ContractError(f"{record_id}: {wrong}")
        return status.clean(value) if kind in status.ALLOWED else value

    def change(self, edits, today, agreed=None):
        """Edit only the details named in each edit. Returns a line per record saying what changed.

        Each edit has an id plus the fields to change. Fields inside data are
        merged one by one, and null removes a field. Earlier versions go to history.

        Moving the date of a promise needs agreed: True when the person it was
        made to accepted the new date. With False the promise keeps its date and
        the new one is saved as a forecast, so the workspace still warns about it.
        """
        model = self.model()
        store = before = self.personal.records()
        lines = []
        for edit in edits:
            record_id = edit.get("id")
            if record_id not in store:
                raise ContractError(f"no record named {record_id}. Use add for something new.")
            old = store[record_id]
            fixed = sorted({"version", "supersedes", "owner", "audience", "kind"} & {k for k in edit if edit[k] != old.get(k)})
            if fixed:
                raise ContractError(f"{record_id}: {', '.join(fixed)} can't be changed")
            new = copy.deepcopy(old)
            for key, value in edit.items():
                if key == "data" and isinstance(value, dict):
                    merged = {**new.get("data", {}), **value}
                    new["data"] = {k: v for k, v in merged.items() if v is not None}
                elif value is None:
                    new.pop(key, None)
                else:
                    new[key] = value
            if new.get("status") != old["status"]:
                new["status"] = self._status(record_id, old["kind"], new.get("status"))
            forecast_id = f"{record_id}-forecast"
            note = ""
            asked, promised = new.get("due_date"), old.get("due_date")
            if status.is_promise(old) and promised and asked != promised and status.is_live(new):
                if agreed is None:
                    raise ContractError(f"{record_id} is a promise. Ask whether the person it was made to agreed to the new "
                                        f"date, then run this again with --agreed yes or --agreed no. Nothing was saved.")
                if not agreed:
                    if asked is None:
                        raise ContractError(f"{record_id}: a promise keeps its date until the other person agrees to drop it")
                    new["due_date"] = promised
                    self._real_date(record_id, asked)
                    forecast = {"id": forecast_id, "kind": "forecast", "basis": "forecast", "status": "unconfirmed",
                                "summary": f"{old['summary'][:240]}: now expected {asked}", "about": [record_id],
                                "owner": old["owner"], "audience": old["audience"], "data": {"full_delivery_date": asked}}
                    store, _ = write_record(store, forecast, model, stamp={"updated_date": today})
                    note = f"The promise stays at {promised}. {asked} is saved as your forecast."
            validate_record(new, model)
            store, written = write_record(store, new, model, stamp={"updated_date": today})
            if agreed and forecast_id in store and status.is_live(store[forecast_id]):
                store, _ = write_record(store, dict(store[forecast_id], status="superseded"), model,
                                        stamp={"updated_date": today})
            what = compare(snapshot([old]), snapshot([store[record_id]])).get(record_id)
            lines.append(f"{record_id}: " + " ".join(p for p in (what, note) if p) if what or note else f"{record_id}: Nothing changed.")
        self._remember(before, store, today)
        self.personal.save_records(store)
        return lines

    @staticmethod
    def _real_date(record_id, value):
        try:
            date.fromisoformat(value)
        except (TypeError, ValueError):
            raise ContractError(f"{record_id}: {value!r} isn't a date like 2027-01-31") from None

    def _remember(self, before, after, today):
        """Keep the version each change replaced."""
        history = self.personal.history()
        for record_id, old in before.items():
            kept = history.get(record_id, [])
            # The last check is for a change that stopped after saving history, then ran again.
            if after[record_id]["version"] != old["version"] and not (kept and kept[-1]["record"]["version"] == old["version"]):
                history[record_id] = kept + [{"replaced_on": today, "record": old}]
        if history:
            self.personal.save_history(history)

    def history(self, record_id):
        """Every version of one record, oldest first: [(date it was replaced or None, record)]."""
        store = self.personal.records()
        if record_id not in store:
            raise ContractError(f"no record named {record_id}")
        return [(e["replaced_on"], e["record"]) for e in self.personal.history().get(record_id, [])] + [(None, store[record_id])]

    def done(self, record_id, today):
        store = self.personal.records()
        if record_id not in store:
            raise ContractError(f"no record named {record_id}")
        kind = store[record_id]["kind"]
        finished = status.finished(kind)
        if finished is None:
            raise ContractError(f"{record_id} is a {kind}, which has no finished state")
        if store[record_id]["status"] == finished:
            return
        self.change([{"id": record_id, "status": finished}], today)

    def identify(self, identity):
        """Change the name this workspace goes by. Only before joining a team, whose files use the name."""
        if self.teams:
            raise ContractError("this workspace has joined a team, so its name can't change")
        profile = self.personal.profile()
        records = {rid: dict(r, owner=identity, audience=f"personal:{identity}") for rid, r in self.personal.records().items()}
        self.personal.save_profile(dict(profile, identity=identity))
        self.personal.save_records(records)

    def combined(self):
        """Personal records plus approved records from every joined team. Returns (store, model, notes)."""
        me = self.personal.profile()["identity"]
        model = self.model()
        store = self.personal.records()
        origin = {rid: "yours" for rid in store}
        notes = []
        for team in self.teams:
            for record in team.read(me, model):
                if record["id"] in store:
                    clash = "one of yours" if origin[record["id"]] == "yours" else f"a record from {origin[record['id']]}"
                    notes.append(f"A record from {team.group} is hidden because {clash} is also named "
                                 f"{record['id']}.")
                    continue
                store[record["id"]] = record
                origin[record["id"]] = team.group
            if team.publisher == me:
                notes += [c["question"] for c in team.conflicts(me, model)]
            notes += [f"{rid} was approved, but its file is missing from {team.group}. {team.publisher} can finish it: "
                      f"run pending, then approve what it lists." for rid in team.missing(me, model)]
        return store, model, notes

    def organization(self, model):
        """The organization the publishers of my teams provided, if any.

        Relationships from every joined team are combined. Each team's file is
        written only by its publisher; relationships still pass the same checks
        (known people, valid audience, verified before granting anything).
        """
        docs = [t.organization for t in self.teams if getattr(t, "organization", None)]
        if not docs:
            return None
        relationships = [r for d in docs for r in d.get("relationships", [])
                         if r["from"] in model["identities"] and r.get("audience") in model["groups"]]
        thresholds = [d["escalation_threshold"] for d in docs if d.get("escalation_threshold") is not None]
        status = {k: v for d in docs for k, v in d.get("people_status", {}).items()}
        return Organization(relationships, model, people_status=status,
                            escalation_threshold=min(thresholds) if thresholds else None)

    # The hub ---------------------------------------------------------------

    def refresh(self, today, render):
        """Rebuild the workspace. render(view, title) turns the view into text. Returns (text, view, alerts for me).

        Changes are compared with how things stood at the end of an earlier day,
        so asking twice in one day doesn't lose any. The first refresh is the
        starting point.
        """
        profile = self.personal.profile()
        if not profile["confirmed"]:
            raise ContractError("confirm the profile before building the workspace")
        me = profile["identity"]
        state = self.personal.state()
        store, model, notes = self.combined()
        store, _, alerts = apply(store, [], 0, model, today=today, org=self.organization(model))
        alerts = [a for a in alerts if a["to"] == me]
        now = snapshot(visible_records(me, store, model))
        latest, baseline, since = state.get("latest"), state.get("baseline"), state.get("baseline_date")
        if latest is None:
            changes = {a["record"]: "New." for a in alerts if a["role"] == "inform"}
            baseline, since = now, today
            shown_since = None
        else:
            if state["last_refresh"] != today:
                baseline, since = latest, state["last_refresh"]
            changes = compare(baseline, now)
            shown_since = since
        view = build_view(me, profile, store, model, self.registry, changes=changes, alerts=alerts, today=today)
        notes += self._unknown_statuses()
        notes += self._unshared_promises(store, me)
        notes += self._possible_duplicates(view, store, me)
        for folder in self._folders():
            for path in conflict_copies(folder):
                notes.append(f"{path.name} in {path.parent} looks like a sync conflict copy. Compare it with the "
                             f"original, keep the right one under the original name and delete the other. The copy is ignored until "
                             f"then, and a shared item with a copy can't be approved.")
        view.update(notes=notes, refreshed=today, since=shown_since)
        text = render(view, profile["title"])
        self.personal.save_hub(text)
        self.personal.save_state(dict(state, last_refresh=today, baseline=baseline, baseline_date=since, latest=now))
        return text, view, alerts

    def status_draft(self, today, since=None, group=None):
        """A status update to check and send. Writes nothing. Returns {"headings", "promises", "since", "group", "title"}.

        With a group, it's drafted only from records that whole group can already
        read. Private records are gone before anything is worked out, so they
        can't show through as a risk or a count.
        """
        self._real_date("since", since or today)
        profile = self.personal.profile()
        if not profile["confirmed"]:
            raise ContractError("confirm the profile before drafting a status")
        me = profile["identity"]
        store, model, _ = self.combined()
        shared = lambda records: {rid: r for rid, r in records.items() if covers(group, r["audience"], model)}
        if group is not None:
            if group not in [t.group for t in self.teams]:
                raise ContractError(f"this workspace hasn't joined {group}")
            store = shared(store)
        store, _, _ = apply(store, [], 0, model, today=today, org=self.organization(model))
        if group is not None:
            store = shared(store)
        index = Viewpoint(visible_records(me, store, model), me, profile, self.registry, today=today, for_team=group is not None)
        section = SECTIONS["status_draft"]
        headings = {}
        for heading, record, words in section.entries(index, since):
            headings.setdefault(heading, []).append({"record": record["id"], "summary": record["summary"], "words": words,
                                                     "promise": status.is_promise(record)})
        return {"title": profile["title"], "today": today, "since": since, "group": group, "headings": headings,
                "promises": len(section.promises(index))}

    def _unknown_statuses(self):
        return [f"\"{r['summary']}\" has the status \"{r['status']}\", which means nothing here, so it counts as open. "
                f"Change it to one of: {', '.join(status.ALLOWED[r['kind']])}."
                for r in sorted(self.personal.records().values(), key=lambda r: r["id"]) if status.needs_fixing(r)]

    def _folders(self):
        folders = [self.personal.path] if hasattr(self.personal, "path") else []
        return folders + [t.root / t.group for t in self.teams if hasattr(t, "root")]

    @staticmethod
    def _possible_duplicates(view, store, me, limit=3):
        """Records I can see that may be the same as one of mine. Suggestions only."""
        visible = [store[rid] for rid in view["records"] if rid in store]
        notes = []
        for match in suggest_matches(visible, kinds=("work_item", "initiative", "commitment")):
            a, b = store[match["a"]], store[match["b"]]
            if me not in (a["owner"], b["owner"]):
                continue
            if any(x.get("source", {}).get("id") == f"record:{y['id']}" and x["owner"] == y["owner"] for x, y in ((a, b), (b, a))):
                continue  # my own record and the copy of it I shared
            notes.append(f"{a['id']} and {b['id']} may be the same thing (both mention {', '.join(match['shared'])}). "
                         f"Link them if so, or mark them as different.")
            if len(notes) == limit:
                break
        return notes

    @staticmethod
    def _unshared_promises(store, me):
        """My private promises that depend on someone else's work, so they can't be told."""
        notes = []
        for conflict in sorted((r for r in store.values() if r["kind"] == "conflict" and r["status"] == "open"
                                and r["audience"] == f"personal:{me}"), key=lambda r: r["id"]):
            others = sorted({store[w]["owner"] for w in conflict["data"]["blocking"] if store[w]["owner"] != me})
            if others:
                promise = store[conflict["about"][0]]["summary"]
                notes.append(f"\"{promise}\" depends on work by {', '.join(others)}, who can't see your promise. "
                             f"Share it with your team so they're told.")
        return notes

    # Sharing ---------------------------------------------------------------

    def share(self, record_id, team, summary, fields=(), submit=True):
        """Propose a summary of one of my records to a team. Returns (handle, preview text).

        With submit=False nothing is written and the handle is None, so the person can
        read the preview before anything reaches the team folder.
        """
        profile = self.personal.profile()
        me = profile["identity"]
        store = self.personal.records()
        if record_id not in store:
            raise ContractError(f"no record named {record_id} in your workspace")
        model = self.model([team])
        team_store = {r["id"]: r for r in team.read(me, model)}
        proposal = propose(store[record_id], me, team.group, summary, {**team_store, **store}, model,
                           shared_id=f"{me}-{record_id}", include_fields=fields)
        source = store[record_id]
        proposal["record"]["source"] = {"id": f"record:{source['id']}", "revision": str(source["version"])}
        handle = team.submit(proposal) if submit else None
        return handle, preview(proposal, model)

    def approve(self, team, handle):
        """The team's publisher approves one proposal and publishes it."""
        me = self.personal.profile()["identity"]
        proposal = team.load(handle)
        finishing = team.unfinished(proposal)
        if proposal.get("approved_by") and not finishing:
            return f"Already approved by {proposal['approved_by']}."
        copies = team.copies(handle)
        if copies:
            raise ContractError(f"{proposal['record']['summary']!r} can't be approved yet, because a sync service left a "
                                f"duplicate file: {', '.join(p.name for p in copies)}. Compare the two, keep the right one "
                                f"under the original name, delete the other, then approve.")
        approved = approve(proposal, me, {team.group: [team.publisher]})
        report = team.accept(handle, approved, self.model([team]))
        flagged = f" {len(report['conflicts'])} edit(s) need reconciling." if report["conflicts"] else ""
        if finishing:
            return f"Finished publishing {proposal['record']['id']} to {team.group}. An earlier approval stopped halfway.{flagged}"
        return f"Approved and published {proposal['record']['id']} to {team.group}.{flagged}"
