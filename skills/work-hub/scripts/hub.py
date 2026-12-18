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
  refresh   [--today YYYY-MM-DD]             rebuild hub.md from the profile and records

Nothing here reaches the network, edits a ticket or sends a message.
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

from core.contracts import ContractError, commit_record, validate_record  # noqa: E402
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


def _model(profile: dict) -> dict:
    me = profile["identity"]
    return {"identities": {me: {"id": me, "display_name": me, "role": profile["title"], "demo_viewer": False}}, "groups": {}}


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
    record = dict(draft)
    record.setdefault("owner", profile["identity"])
    record.setdefault("basis", "observed")
    record.setdefault("status", "open")
    record["audience"] = f"personal:{profile['identity']}"
    record["updated_date"] = today
    current = store.get(record["id"])
    record["version"] = 1 if current is None else current["version"] + 1
    if current is not None:
        record["supersedes"] = f"{record['id']}@{current['version']}"
    validate_record(record, model)
    return commit_record(store, record, None if current is None else current["version"], model)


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
    draft = {k: v for k, v in store[args.record].items() if k not in ("version", "supersedes", "updated_date")}
    draft["status"] = "done"
    store = _upsert(store, draft, profile, _model(profile), _today(args))
    _write(folder / "records.json", sorted(store.values(), key=lambda r: r["id"]))
    return f"Marked {args.record} done."


def cmd_refresh(args, folder: Path) -> str:
    profile, store = _load(folder)
    if not profile["confirmed"]:
        raise ContractError("confirm the profile before building the hub")
    state = _read(folder / "state.json", {"last_refresh": None})
    since = state.get("last_refresh")
    view = build_view(profile["identity"], profile, store, _model(profile), REGISTRY, since=since)
    text = render_hub(view, "Your", profile["title"]).replace("# Your's hub", "# Your hub", 1)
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
    args = parser.parse_args(argv)
    handler = globals()[f"cmd_{args.command}"]
    try:
        print(handler(args, Path(args.dir)))
    except (ContractError, json.JSONDecodeError, FileNotFoundError) as error:
        print(f"Problem: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
