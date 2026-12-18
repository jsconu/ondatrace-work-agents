"""Work hub command line, run by the assistant on the person's behalf.

Everything lives in one folder the person chooses (default: ./work-hub):
  profile.json   the person's work profile (personal, never shared)
  records.json   their own work items, follow-ups and commitments
  state.json     when the hub was last refreshed
  hub.md         the latest hub snapshot

Commands:
  init      --identity ID --title TITLE      start a folder with an empty draft profile
  gaps                                       interview questions still worth asking
  profile   --file PATH | -                  replace the draft profile (validated)
  preview                                    show the profile and hub layout for review
  edit      ACTION MODULE [--position N]     keep, move, remove or missing_work
  confirm                                    mark the profile confirmed and save it
  add       --file PATH | -                  add or update records (a JSON list)
  done      RECORD_ID                        mark a record done
  refresh   [--today YYYY-MM-DD]             rebuild hub.md from the profile, records and joined teams

Team commands (shared folders, see docs/TEAM_PILOT.md in the repository):
  team-init --team PATH --group G --members a,b,c --publisher ID   publisher sets up a group folder
  join      --team PATH --group G             add a group folder you belong to
  share     RECORD_ID --team PATH --group G --summary TEXT [--omit KEY]   propose a summary
  pending   --team PATH --group G             proposals waiting for the publisher
  approve   PROPOSAL_FILE                     publisher approves and publishes one proposal

Nothing here reaches the network, edits a ticket or sends a message. A shared
folder is only right when everyone who can open it may read all of it.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for candidate in (HERE.parent / "lib", HERE.parents[2]):
    if (candidate / "core" / "__init__.py").exists():
        sys.path.insert(0, str(candidate))
        break

from core.access import build_model  # noqa: E402
from core.contracts import ContractError, validate_record, write_record  # noqa: E402
from core.detect import detect  # noqa: E402
from core.sharing import TeamFolder, approve, preview, propose  # noqa: E402
from core.profile import INTERVIEW_QUESTIONS, apply_edit, interview_gaps, save_profile, validate_profile  # noqa: E402
from core.views import build_view  # noqa: E402
from renderers.hub_markdown import render_hub  # noqa: E402
from renderers.markdown import render_preview  # noqa: E402

LIB = Path(sys.modules["core"].__file__).resolve().parent.parent
REGISTRY = json.loads((LIB / "modules" / "registry.json").read_text())


def _read(path: Path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def _write(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n")


def _input(arg: str):
    text = sys.stdin.read() if arg == "-" else Path(arg).read_text()
    return json.loads(text)


def _members(team: Path, group: str) -> dict:
    doc = _read(Path(team) / group / "members.json")
    if doc is None:
        raise ContractError(f"{Path(team) / group} has no members.json. The publisher runs team-init first.")
    return doc


def _model(profile: dict, teams=()) -> dict:
    """Me, plus the members of every group folder I've joined."""
    me = profile["identity"]
    people, groups = {me}, []
    for team in teams:
        doc = _members(team["path"], team["group"])
        people |= set(doc["members"])
        groups.append({"id": team["group"], "members": doc["members"]})
    return build_model({
        "identities": [{"id": p, "display_name": p, "role": profile["title"] if p == me else "teammate",
                        "demo_viewer": False} for p in sorted(people)],
        "groups": groups,
    })


def _teams(folder: Path) -> list:
    return _read(folder / "state.json", {}).get("teams", [])


def _folder(team, group, model, members_doc):
    return TeamFolder(Path(team), group, model, members_doc["publisher"])


def _load(folder: Path):
    profile = _read(folder / "profile.json")
    if profile is None:
        raise ContractError(f"no profile in {folder}. Run init first.")
    records = {r["id"]: r for r in _read(folder / "records.json", [])}
    return profile, records


def cmd_init(args, folder: Path) -> str:
    if (folder / "profile.json").exists():
        raise ContractError(f"{folder} already has a profile. Use profile or edit to change it.")
    folder.mkdir(parents=True, exist_ok=True)
    draft = {
        "id": "my-profile", "identity": args.identity, "title": args.title, "confirmed": False,
        "responsibilities": [], "sharing": {"private_topics": []}, "layout": {"mode": "full"},
    }
    _write(folder / "profile.json", draft)
    _write(folder / "records.json", [])
    _write(folder / "state.json", {"last_refresh": None})
    return f"Started {folder}. Next: read what the person gave you, then ask only what gaps lists."


def cmd_gaps(args, folder: Path) -> str:
    profile, _ = _load(folder)
    gaps = interview_gaps(profile)
    return "\n".join(f"- {INTERVIEW_QUESTIONS[g]}" for g in gaps) or "No gaps. Show the preview."


def cmd_profile(args, folder: Path) -> str:
    current, _ = _load(folder)
    new = _input(args.file)
    new["identity"] = current["identity"]
    new["confirmed"] = False
    new.setdefault("layout", current["layout"])
    for key in ("pinned", "removed", "added", "order"):
        if key in current["layout"] and key not in new["layout"]:
            new["layout"][key] = current["layout"][key]
    validate_profile(new, REGISTRY)
    _write(folder / "profile.json", new)
    return "Draft profile saved, not yet confirmed. Show the preview next."


def cmd_preview(args, folder: Path) -> str:
    profile, _ = _load(folder)
    return render_preview(profile, REGISTRY)


def cmd_edit(args, folder: Path) -> str:
    profile, _ = _load(folder)
    updated = apply_edit(profile, args.action, args.module, REGISTRY, args.position)
    _write(folder / "profile.json", updated)
    return render_preview(updated, REGISTRY)


def cmd_confirm(args, folder: Path) -> str:
    profile, _ = _load(folder)
    profile["confirmed"] = True
    save_profile(profile, REGISTRY)
    _write(folder / "profile.json", profile)
    return "Profile confirmed and saved."


def _today(args) -> str:
    return getattr(args, "today", None) or dt.date.today().isoformat()


def _upsert(store: dict, draft: dict, profile: dict, model: dict, today: str) -> dict:
    """Add or change one personal record. Saving the same thing twice changes nothing."""
    record = dict(draft)
    record.setdefault("owner", profile["identity"])
    record.setdefault("basis", "observed")
    record.setdefault("status", "open")
    record["audience"] = f"personal:{profile['identity']}"
    validate_record(dict(record, version=1), model)
    store, _ = write_record(store, record, model, stamp={"updated_date": today})
    return store


def cmd_add(args, folder: Path) -> str:
    profile, store = _load(folder)
    model = _model(profile)
    items = _input(args.file)
    if not isinstance(items, list):
        raise ContractError("add expects a JSON list of records")
    today = _today(args)
    for item in items:
        if item.get("owner", profile["identity"]) != profile["identity"]:
            raise ContractError(f"{item.get('id')}: in a personal hub every record is yours. Put the other person in data.waiting_on.")
        store = _upsert(store, item, profile, model, today)
    _write(folder / "records.json", sorted(store.values(), key=lambda r: r["id"]))
    return f"Saved {len(items)} record(s). Run refresh to rebuild the hub."


def cmd_done(args, folder: Path) -> str:
    profile, store = _load(folder)
    if args.record not in store:
        raise ContractError(f"no record named {args.record}")
    draft = dict(store[args.record], status="done")
    store = _upsert(store, draft, profile, _model(profile), _today(args))
    _write(folder / "records.json", sorted(store.values(), key=lambda r: r["id"]))
    return f"Marked {args.record} done."


def cmd_team_init(args, folder: Path) -> str:
    profile, _ = _load(folder)
    members = sorted({m.strip() for m in args.members.split(",") if m.strip()} | {profile["identity"]})
    if args.publisher != profile["identity"]:
        raise ContractError("only the publisher sets up the group folder")
    target = Path(args.team) / args.group
    if (target / "members.json").exists():
        raise ContractError(f"{target} is already set up")
    target.mkdir(parents=True, exist_ok=True)
    _write(target / "members.json", {"group": args.group, "publisher": args.publisher, "members": members})
    return (f"Set up {target} for {len(members)} people. Make sure your storage permissions let exactly "
            f"these people open it: {', '.join(members)}.")


def cmd_join(args, folder: Path) -> str:
    profile, _ = _load(folder)
    doc = _members(args.team, args.group)
    if profile["identity"] not in doc["members"]:
        raise ContractError(f"{profile['identity']} isn't a member of {args.group}. Ask {doc['publisher']} to add you.")
    state = _read(folder / "state.json", {"last_refresh": None})
    entry = {"path": str(Path(args.team).resolve()), "group": args.group}
    state["teams"] = [t for t in state.get("teams", []) if t != entry] + [entry]
    _write(folder / "state.json", state)
    return f"Joined {args.group}. Approved summaries from it will show up when you refresh."


def cmd_share(args, folder: Path) -> str:
    profile, store = _load(folder)
    if args.record not in store:
        raise ContractError(f"no record named {args.record} in your hub")
    team = {"path": str(Path(args.team).resolve()), "group": args.group}
    model = _model(profile, [team])
    team_store = {r["id"]: r for r in _folder(args.team, args.group, model, _members(args.team, args.group)).read(profile["identity"])}
    proposal = propose(store[args.record], profile["identity"], args.group, args.summary,
                       {**team_store, **store}, model, shared_id=f"{profile['identity']}-{args.record}",
                       include_fields=args.field or ())
    source = store[args.record]
    proposal["record"]["source"] = {"id": f"record:{source['id']}", "revision": str(source["version"])}
    target = Path(args.team) / args.group / "proposals" / profile["identity"] / f"{args.record}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    _write(target, proposal)
    return preview(proposal, model) + f"\nProposal saved for the publisher: {target}"


def cmd_pending(args, folder: Path) -> str:
    root = Path(args.team) / args.group / "proposals"
    waiting = [p for p in sorted(root.glob("*/*.json")) if not _read(p).get("approved_by")] if root.exists() else []
    return "\n".join(str(p) for p in waiting) or "Nothing waiting."


def cmd_approve(args, folder: Path) -> str:
    profile, _ = _load(folder)
    path = Path(args.proposal)
    proposal = _read(path)
    if proposal is None:
        raise ContractError(f"no proposal at {path}")
    if proposal.get("approved_by"):
        return f"Already approved by {proposal['approved_by']}."
    team = path.parents[3]  # <team>/<group>/proposals/<person>/<record>.json
    doc = _members(team, proposal["group"])
    model = _model(profile, [{"path": str(team), "group": proposal["group"]}])
    approved = approve(proposal, profile["identity"], {proposal["group"]: [doc["publisher"]]})
    tf = _folder(team, proposal["group"], model, doc)
    current = next((r for r in tf.read(profile["identity"]) if r["id"] == proposal["record"]["id"]), None)
    tf.contribute(approved, None if current is None else current["version"])
    report = tf.publish(profile["identity"])
    _write(path, approved)
    flagged = f" {len(report['conflicts'])} edit(s) need reconciling." if report["conflicts"] else ""
    return f"Approved and published {proposal['record']['id']} to {proposal['group']}.{flagged}"


def _combined(profile: dict, store: dict, folder: Path):
    """Personal records plus approved records from every joined group folder."""
    teams = _teams(folder)
    model = _model(profile, teams)
    me = profile["identity"]
    combined = dict(store)
    notes = []
    for team in teams:
        tf = _folder(team["path"], team["group"], model, _members(team["path"], team["group"]))
        for record in tf.read(me):
            if record["id"] in combined:
                notes.append(f"A record from {team['group']} is hidden because one of yours is also named "
                             f"{record['id']}. Rename yours to see both.")
                continue
            combined[record["id"]] = record
        if tf.publisher == me:
            notes += [c["question"] for c in tf.conflicts(me)]
    return combined, model, notes


def cmd_refresh(args, folder: Path) -> str:
    profile, store = _load(folder)
    if not profile["confirmed"]:
        raise ContractError("confirm the profile before building the hub")
    state = _read(folder / "state.json", {"last_refresh": None})
    since = state.get("last_refresh")
    combined, model, notes = _combined(profile, store, folder)
    combined, _ = detect(combined, 0, model, today=_today(args))
    view = build_view(profile["identity"], profile, combined, model, REGISTRY, since=since)
    text = render_hub(view, "Your", profile["title"]).replace("# Your's hub", "# Your hub", 1)
    me = profile["identity"]
    for conflict in (r for r in combined.values() if r["kind"] == "conflict" and r["status"] == "open"
                     and r["audience"] == f"personal:{me}"):
        others = sorted({combined[w]["owner"] for w in conflict["data"]["blocking"] if combined[w]["owner"] != me})
        if others:
            promise = conflict["about"][0]
            notes.append(f"{promise} depends on work by {', '.join(others)}, who can't see your promise. "
                         f"Share it with your team so they're told: share {promise} --summary \"...\"")
    if notes:
        text += "\n## Needs your attention\n\n" + "\n".join(f"- {n}" for n in notes) + "\n"
    text += f"\nRefreshed {_today(args)}." + (f" Changes shown since {since}." if since else "") + "\n"
    (folder / "hub.md").write_text(text)
    state["last_refresh"] = _today(args)
    _write(folder / "state.json", state)
    return text


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="hub", description="Personal work hub")
    parser.add_argument("--dir", default="work-hub", help="hub folder (default: ./work-hub)")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("init"); p.add_argument("--identity", default="me"); p.add_argument("--title", required=True)
    sub.add_parser("gaps")
    p = sub.add_parser("profile"); p.add_argument("--file", required=True)
    sub.add_parser("preview")
    p = sub.add_parser("edit"); p.add_argument("action"); p.add_argument("module"); p.add_argument("--position", type=int)
    sub.add_parser("confirm")
    p = sub.add_parser("add"); p.add_argument("--file", required=True); p.add_argument("--today")
    p = sub.add_parser("done"); p.add_argument("record"); p.add_argument("--today")
    p = sub.add_parser("refresh"); p.add_argument("--today")
    p = sub.add_parser("team-init"); p.add_argument("--team", required=True); p.add_argument("--group", required=True)
    p.add_argument("--members", required=True); p.add_argument("--publisher", required=True)
    p = sub.add_parser("join"); p.add_argument("--team", required=True); p.add_argument("--group", required=True)
    p = sub.add_parser("share"); p.add_argument("record"); p.add_argument("--team", required=True)
    p.add_argument("--group", required=True); p.add_argument("--summary", required=True); p.add_argument("--field", action="append")
    p = sub.add_parser("pending"); p.add_argument("--team", required=True); p.add_argument("--group", required=True)
    p = sub.add_parser("approve"); p.add_argument("proposal")
    args = parser.parse_args(argv)
    handler = globals()[f"cmd_{args.command.replace('-', '_')}"]
    try:
        print(handler(args, Path(args.dir)))
    except (ContractError, json.JSONDecodeError, FileNotFoundError) as error:
        print(f"Problem: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
