"""Workspace command line, run by the assistant on the person's behalf.

Everything lives in one folder the person chooses (default: ./work-hub):
  profile.json   the person's work profile (personal, never shared)
  records.json   their own work items, follow-ups and commitments
  history.json   earlier versions of those records (personal, never shared)
  state.json     when the workspace was last refreshed, and how things stood
  hub.md         the latest workspace page

Commands:
  init      --identity ID --title TITLE      start a folder with an empty draft profile
  gaps                                       interview questions still worth asking
  profile   --file PATH | -                  replace the draft profile (validated)
  preview                                    show the profile and layout for review
  edit      ACTION MODULE [--position N]     keep, move, remove or missing_work
  confirm                                    mark the profile confirmed and save it
  identify  --identity ID                    set the name teammates know you by, before joining a team
  add       --file PATH | -                  add new records (a JSON list). Existing ones are refused
  change    --file PATH | - [--agreed yes|no]  edit only the details named, by id
  done      RECORD_ID                        mark a record done
  history   RECORD_ID                        earlier versions of one record
  status-draft  [--since YYYY-MM-DD] [--team PATH --group NAME]
                                             print a status update to check and send. Writes nothing
  refresh   [--today YYYY-MM-DD] [--brief]   rebuild hub.md from the profile, records and joined teams

Team commands (shared folders, see docs/TEAM_PILOT.md in the repository):
  team-init --team PATH --group G --members a,b,c --publisher ID   publisher sets up a group folder
  join      --team PATH --group G             add a group folder you belong to
  share     RECORD_ID --team PATH --group G --summary TEXT [--field KEY] [--preview]  propose a summary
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

from core.contracts import ContractError  # noqa: E402
from core.profile import INTERVIEW_QUESTIONS, apply_edit, interview_gaps, save_profile, validate_profile  # noqa: E402
from core.files import save_json  # noqa: E402
from core.workspace import PersonalFolder, TeamFolderSource, Workspace  # noqa: E402
from renderers.hub_markdown import render_brief, render_hub  # noqa: E402
from renderers.status_draft import render_status_draft  # noqa: E402
from renderers.markdown import render_preview  # noqa: E402

LIB = Path(sys.modules["core"].__file__).resolve().parent.parent
REGISTRY = json.loads((LIB / "modules" / "registry.json").read_text(encoding="utf-8"))


def _input(arg: str):
    text = sys.stdin.read() if arg == "-" else Path(arg).read_text(encoding="utf-8")
    return json.loads(text)


def cmd_init(args, folder: Path) -> str:
    if (folder / "profile.json").exists():
        raise ContractError(f"{folder} already has a profile. Use profile or edit to change it.")
    folder.mkdir(parents=True, exist_ok=True)
    draft = {
        "id": "my-profile", "identity": args.identity, "title": args.title, "confirmed": False,
        "responsibilities": [], "sharing": {"private_topics": []}, "layout": {"mode": "full"},
    }
    personal = PersonalFolder(folder)
    personal.save_profile(draft)
    personal.save_records({})
    personal.save_state({"last_refresh": None})
    return f"Started {folder}. Next: read what the person gave you, then ask only what gaps lists."


def cmd_gaps(args, folder: Path) -> str:
    profile = PersonalFolder(folder).profile()
    gaps = interview_gaps(profile)
    return "\n".join(f"- {INTERVIEW_QUESTIONS[g]}" for g in gaps) or "No gaps. Show the preview."


def cmd_profile(args, folder: Path) -> str:
    current = PersonalFolder(folder).profile()
    new = _input(args.file)
    new["identity"] = current["identity"]
    new["confirmed"] = False
    new.setdefault("layout", current["layout"])
    for key in ("pinned", "removed", "added", "order"):
        if key in current["layout"] and key not in new["layout"]:
            new["layout"][key] = current["layout"][key]
    validate_profile(new, REGISTRY)
    PersonalFolder(folder).save_profile(new)
    return "Draft profile saved, not yet confirmed. Show the preview next."


def cmd_preview(args, folder: Path) -> str:
    profile = PersonalFolder(folder).profile()
    return render_preview(profile, REGISTRY)


def cmd_edit(args, folder: Path) -> str:
    profile = PersonalFolder(folder).profile()
    updated = apply_edit(profile, args.action, args.module, REGISTRY, args.position)
    PersonalFolder(folder).save_profile(updated)
    return render_preview(updated, REGISTRY)


def cmd_confirm(args, folder: Path) -> str:
    profile = PersonalFolder(folder).profile()
    profile["confirmed"] = True
    save_profile(profile, REGISTRY)
    PersonalFolder(folder).save_profile(profile)
    return "Profile confirmed and saved."


def _today(args) -> str:
    return getattr(args, "today", None) or dt.date.today().isoformat()


def _workspace(folder: Path) -> Workspace:
    return Workspace.from_folder(folder, REGISTRY)


def cmd_add(args, folder: Path) -> str:
    items = _input(args.file)
    if not isinstance(items, list):
        raise ContractError("add expects a JSON list of records")
    count = _workspace(folder).add(items, _today(args))
    return f"Saved {count} record(s). Run refresh to update the workspace."


def cmd_change(args, folder: Path) -> str:
    edits = _input(args.file)
    agreed = {"yes": True, "no": False}.get(args.agreed)
    return "\n".join(_workspace(folder).change(edits if isinstance(edits, list) else [edits], _today(args), agreed))


def cmd_history(args, folder: Path) -> str:
    lines = []
    for replaced_on, record in _workspace(folder).history(args.record):
        when = f"until {replaced_on}" if replaced_on else "now"
        due = f", due {record['due_date']}" if record.get("due_date") else ""
        lines.append(f"- {when}: {record['summary']} ({record['status'].replace('_', ' ')}{due})")
    return "\n".join(lines)


def cmd_identify(args, folder: Path) -> str:
    _workspace(folder).identify(args.identity)
    return f"This workspace now goes by {args.identity}."


def cmd_done(args, folder: Path) -> str:
    _workspace(folder).done(args.record, _today(args))
    return f"Marked {args.record} done."


def cmd_team_init(args, folder: Path) -> str:
    profile = PersonalFolder(folder).profile()
    members = sorted({m.strip() for m in args.members.split(",") if m.strip()} | {profile["identity"]})
    if args.publisher != profile["identity"]:
        raise ContractError(f"only the publisher sets up the group folder, and this workspace goes by "
                            f"\"{profile['identity']}\". If that's you, run identify --identity {args.publisher} first.")
    target = Path(args.team) / args.group
    if (target / "members.json").exists():
        raise ContractError(f"{target} is already set up")
    target.mkdir(parents=True, exist_ok=True)
    save_json(target / "members.json", {"group": args.group, "publisher": args.publisher, "members": members})
    return (f"Set up {target} for {len(members)} people. Make sure your storage permissions let exactly "
            f"these people open it: {', '.join(members)}.")


def cmd_join(args, folder: Path) -> str:
    profile = PersonalFolder(folder).profile()
    team = TeamFolderSource(args.team, args.group)
    if profile["identity"] not in team.members:
        raise ContractError(f"{profile['identity']} isn't a member of {args.group}. If the team knows you by another "
                            f"name, run identify with that name first. Otherwise ask {team.publisher} to add you.")
    state = PersonalFolder(folder).state()
    entry = {"path": str(Path(args.team).resolve()), "group": args.group}
    state["teams"] = [t for t in state.get("teams", []) if t != entry] + [entry]
    PersonalFolder(folder).save_state(state)
    return f"Joined {args.group}. Approved summaries from it will show up when you refresh."


def cmd_share(args, folder: Path) -> str:
    handle, text = _workspace(folder).share(args.record, TeamFolderSource(args.team, args.group),
                                            args.summary, args.field or (), submit=not args.preview)
    if args.preview:
        return text + "\nPreview only. Nothing was written."
    return text + f"\nProposal saved for the publisher: {handle}"


def cmd_pending(args, folder: Path) -> str:
    profile = PersonalFolder(folder).profile()
    team = TeamFolderSource(args.team, args.group)
    lines = []
    for path in team.pending(profile["identity"]):
        lines.append(str(path))
        if team.unfinished(team.load(path)):
            lines.append("  Approved earlier, but publishing wasn't finished. Approve it again to finish.")
        lines += [f"  Can't be approved yet: {c.name} is a duplicate of it. Keep one and delete the other." for c in team.copies(path)]
    return "\n".join(lines) or "Nothing waiting."


def cmd_approve(args, folder: Path) -> str:
    return _workspace(folder).approve(TeamFolderSource.from_proposal_path(args.proposal), args.proposal)


def cmd_refresh(args, folder: Path) -> str:
    text, view, _ = _workspace(folder).refresh(_today(args), lambda view, title: render_hub(view, None, title))
    return render_brief(view, PersonalFolder(folder).profile()["title"]) if args.brief else text


def cmd_status_draft(args, folder: Path) -> str:
    if bool(args.team) != bool(args.group):
        raise ContractError("give both --team and --group, or neither for a draft of your own")
    return render_status_draft(_workspace(folder).status_draft(_today(args), args.since, args.group))


def _snapshot(paths) -> dict:
    """Content of every workspace file, to report what a command changed."""
    seen = {}
    for root in paths:
        root = Path(root)
        if root.exists():
            for path in root.rglob("*"):
                if path.is_file() and path.suffix in (".json", ".md"):
                    seen[str(path.resolve())] = path.read_bytes()
    return seen


def _watched(args) -> list:
    folder = Path(args.dir)
    paths = [folder]
    state = PersonalFolder(folder).state()
    paths += [Path(t["path"]) / t["group"] for t in state.get("teams", [])]
    if getattr(args, "team", None):
        paths.append(Path(args.team) / args.group)
    if getattr(args, "proposal", None):
        paths.append(TeamFolderSource.from_proposal_path(args.proposal).folder)
    return paths


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="hub", description="Personal workspace")
    parser.add_argument("--dir", default="work-hub", help="workspace folder (default: ./work-hub)")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("init"); p.add_argument("--identity", default="me"); p.add_argument("--title", required=True)
    sub.add_parser("gaps")
    p = sub.add_parser("profile"); p.add_argument("--file", required=True)
    sub.add_parser("preview")
    p = sub.add_parser("edit"); p.add_argument("action"); p.add_argument("module"); p.add_argument("--position", type=int)
    sub.add_parser("confirm")
    p = sub.add_parser("add"); p.add_argument("--file", required=True); p.add_argument("--today")
    p = sub.add_parser("change"); p.add_argument("--file", required=True); p.add_argument("--today")
    p.add_argument("--agreed", choices=["yes", "no"], help="did the person a promise was made to accept its new date?")
    p = sub.add_parser("status-draft"); p.add_argument("--since"); p.add_argument("--today")
    p.add_argument("--team"); p.add_argument("--group")
    p = sub.add_parser("history"); p.add_argument("record")
    p = sub.add_parser("identify"); p.add_argument("--identity", required=True)
    p = sub.add_parser("done"); p.add_argument("record"); p.add_argument("--today")
    p = sub.add_parser("refresh"); p.add_argument("--today")
    p.add_argument("--brief", action="store_true", help="print the short morning version")
    p = sub.add_parser("team-init"); p.add_argument("--team", required=True); p.add_argument("--group", required=True)
    p.add_argument("--members", required=True); p.add_argument("--publisher", required=True)
    p = sub.add_parser("join"); p.add_argument("--team", required=True); p.add_argument("--group", required=True)
    p = sub.add_parser("share"); p.add_argument("record"); p.add_argument("--team", required=True)
    p.add_argument("--group", required=True); p.add_argument("--summary", required=True); p.add_argument("--field", action="append")
    p.add_argument("--preview", action="store_true", help="show what would be proposed and write nothing")
    p = sub.add_parser("pending"); p.add_argument("--team", required=True); p.add_argument("--group", required=True)
    p = sub.add_parser("approve"); p.add_argument("proposal")
    args = parser.parse_args(argv)
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")  # Windows defaults to a local code page
    handler = globals()[f"cmd_{args.command.replace('-', '_')}"]
    try:
        before = _snapshot(_watched(args))
        print(handler(args, Path(args.dir)))
        after = _snapshot(_watched(args))
        changed = sorted(p for p, data in after.items() if before.get(p) != data)
        if changed:
            # Lets the assistant save exactly these files back to SharePoint or Drive.
            print("\nFiles changed:\n" + "\n".join(f"- {p}" for p in changed))
            print("CHANGED_FILES_JSON: " + json.dumps(changed))
    except (ContractError, json.JSONDecodeError, FileNotFoundError) as error:
        print(f"Problem: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
