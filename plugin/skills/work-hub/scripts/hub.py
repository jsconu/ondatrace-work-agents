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
from core.workspace import TeamFolderSource, Workspace  # noqa: E402
from renderers.hub_markdown import render_hub  # noqa: E402
from renderers.markdown import render_preview  # noqa: E402

LIB = Path(sys.modules["core"].__file__).resolve().parent.parent
REGISTRY = json.loads((LIB / "modules" / "registry.json").read_text(encoding="utf-8"))


def _read(path: Path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def _write(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _input(arg: str):
    text = sys.stdin.read() if arg == "-" else Path(arg).read_text(encoding="utf-8")
    return json.loads(text)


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


def _workspace(folder: Path) -> Workspace:
    return Workspace.from_folder(folder, REGISTRY)


def cmd_add(args, folder: Path) -> str:
    items = _input(args.file)
    if not isinstance(items, list):
        raise ContractError("add expects a JSON list of records")
    count = _workspace(folder).add(items, _today(args))
    return f"Saved {count} record(s). Run refresh to rebuild the hub."


def cmd_done(args, folder: Path) -> str:
    _workspace(folder).done(args.record, _today(args))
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
    team = TeamFolderSource(args.team, args.group)
    if profile["identity"] not in team.members:
        raise ContractError(f"{profile['identity']} isn't a member of {args.group}. Ask {team.publisher} to add you.")
    state = _read(folder / "state.json", {"last_refresh": None})
    entry = {"path": str(Path(args.team).resolve()), "group": args.group}
    state["teams"] = [t for t in state.get("teams", []) if t != entry] + [entry]
    _write(folder / "state.json", state)
    return f"Joined {args.group}. Approved summaries from it will show up when you refresh."


def cmd_share(args, folder: Path) -> str:
    handle, text = _workspace(folder).share(args.record, TeamFolderSource(args.team, args.group),
                                            args.summary, args.field or (), submit=not args.preview)
    if args.preview:
        return text + "\nPreview only. Nothing was written."
    return text + f"\nProposal saved for the publisher: {handle}"


def cmd_pending(args, folder: Path) -> str:
    profile, _ = _load(folder)
    team = TeamFolderSource(args.team, args.group)
    return "\n".join(str(p) for p in team.pending(profile["identity"])) or "Nothing waiting."


def cmd_approve(args, folder: Path) -> str:
    return _workspace(folder).approve(TeamFolderSource.from_proposal_path(args.proposal), args.proposal)


def cmd_refresh(args, folder: Path) -> str:
    render = lambda view, title: render_hub(view, "Your", title).replace("# Your's hub", "# Your hub", 1)
    text, _, _ = _workspace(folder).refresh(_today(args), render)
    return _brief(text) if args.brief else text


def _brief(text: str) -> str:
    """The morning version: next step, flagged items and anything needing attention. hub.md keeps the rest."""
    lines = text.splitlines()
    keep = [lines[0], ""] + [l for l in lines if l.startswith("**Next step:**")]
    flagged = [l for l in lines if l.startswith("- **Flagged:**")]
    if flagged:
        keep += ["", "Flagged:"] + flagged
    if "## Needs your attention" in lines:
        start = lines.index("## Needs your attention") + 1
        keep += ["", "Needs your attention:"] + [l for l in lines[start:] if l.startswith("- ")]
    keep += ["", "The full hub is in hub.md."]
    return "\n".join(keep) + "\n"


def _snapshot(paths) -> dict:
    """Content of every hub file, to report what a command changed."""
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
    state = _read(folder / "state.json", {})
    paths += [Path(t["path"]) / t["group"] for t in state.get("teams", [])]
    if getattr(args, "team", None):
        paths.append(Path(args.team) / args.group)
    if getattr(args, "proposal", None):
        paths.append(Path(args.proposal).parents[2])
    return paths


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
    before = _snapshot(_watched(args)) if args.command != "init" else {}
    try:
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
