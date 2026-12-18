# Ondatrace Work Agents

An AI workspace that understands your job and connects your work to the rest of the organization.

You tell your assistant what you're responsible for. It builds a work hub around those responsibilities. You share the commitments other teams depend on, and you see when their decisions change your work.

**Status: early build.** What exists today is the Acme story written as fixtures with expected results, the shared record contracts, and the profile and hub composer behind the interview skill, and a demo page where you switch between five people as the story unfolds, and a downloadable skill for one person, all with tests. The full plan is in [docs/PLAN.md](docs/PLAN.md).

## The idea in one example

Acme expects single sign-on by day 14. Work item PLAT-412 just moved to a sprint that ends on day 22, and the portal plan still shows green. A sprint boundary alone can't establish a delivery date, so something should notice the gap and tell the right people.

In this design each person sees the same approved dependency in a hub built for their job.

| Person | What they see | Their next step |
|---|---|---|
| Engineer | PLAT-412 on the sprint board, with the day 14 dependency | Confirm the earliest feasible date or ask for help |
| Product manager | The launch feature on the roadmap, with its customer need | Compare a smaller first release with a delay |
| Project manager | A green plan with conflicting evidence | Verify the forecast and draft a decision request |
| Executive sponsor | One decision, once it's escalated | Approve within delegated authority or ask for another option |
| Someone outside the project | Nothing. No trace of Acme | None |

When the decision comes back, it flows through the same workspaces. Nothing is written to a ticket or sent to a customer automatically.

## What's in the repo

| Path | What it holds |
|---|---|
| `docs/PLAN.md` | The product and engineering plan |
| `docs/TEAM_PILOT.md` | How to run the team pilot on shared folders, and what it doesn't promise |
| `schemas/` | JSON Schemas for shared records, identities and events |
| `modules/registry.json` | The fixed list of hub module types and the responsibility signals that choose them |
| `skills/work-hub/SKILL.md` | Interview, preview, edit and save instructions for the assistant |
| `profiles/` | Editable starting profiles: the four Acme roles, a hybrid lead, an engineer on incident duty and an operations coordinator |
| `renderers/` | The profile preview, the Markdown hub snapshot and the demo page generator |
| `demo/index.html` | The interactive demo, built from the fixtures by `python -m renderers.demo` |
| `core/` | Access rules, contract validation, profile composition, change detection, event replay, approved team sharing, and a reference service boundary |
| `examples/acme/` | Synthetic identities, baseline records, events and hand-written expected results |
| `tests/` | Contract tests and the Acme scenario tests |

Everything in `examples/` is fictional. Live work data never goes in this repository.

## Run it

You need Python 3.10 or newer.

```
pip install -r requirements.txt
python -m unittest discover -s tests -t .
python -m core.validate examples/acme
python -m renderers.demo   # rebuilds demo/index.html
python scripts/package_skill.py   # builds dist/work-hub.skill
```

Open `demo/index.html` in a browser to switch between the five people and step through days 9 to 12.

## Try the skill yourself

Download `work-hub.skill` from the [latest release](https://github.com/jsconu/ondatrace-work-agents/releases/latest), or build it yourself with `python scripts/package_skill.py`. Then add it to your assistant as a skill. Paste a description of your week and ask for a work hub. It runs on its own, with no account, connector or shared folder. `examples/solo/` shows a fictional customer success manager going through it.

## What the tests check so far

- Unknown module types, missing audiences, bad references and stale writes are rejected.
- A shared record can't point at something some of its readers can't see.
- The excluded viewer gets no records, no counts and no search hits, in every phase of the story.
- A private note stays private and its text never shows up in a shared record.
- Replaying the sprint move twice creates nothing new.
- A newer forecast doesn't replace a promise. The promise changes only when the account owner records the customer's answer.
- Four distinct actions are specified, one per viewer, and each points at a record that viewer can read.
- Two software engineers with the same title get different hubs. The composer never reads the title.
- A hybrid engineering lead needs only a profile file, no code change.
- Inferred responsibilities shape nothing until the person says yes, and a profile can't be saved until it's confirmed.
- A claimed decision right stays unusable until someone authorizes it.
- Keep, move, remove and missing-work edits survive when the hub is regenerated.
- Each hub's flagged items and next step match the expected results, and come from generic rules about record kinds and links, not from anything specific to Acme.
- Every flagged item and linked record in a hub is one that person can read. The outsider's hub mentions nothing from the project.
- The demo page can't drift from the fixtures. A test fails if it's out of date.
- Conflicts, customer follow-ups and decision closure are derived by code. The story data holds only what people did.
- Replaying the whole story twice changes no record and sends no new alert. Alerts reach only people who can read the record.
- Every derived record is worked out only from records all of its readers can see. A private forecast or decision can't shape a shared conflict, follow-up, closure or alert. An audience that doesn't resolve covers nothing.
- Detection follows dependencies through any number of steps, including promises that depend on other promises, and alerts everyone whose work is late. Alerts say whether the person needs to act or just needs to know.
- Seeing a record isn't the same as being responsible for it. Flags and next steps come only from records inside the objectives or initiatives a person's responsibilities name, or from their own work.
- An approved decision reaches the engineer whose work it changes, with or without a proposal attached, and creates a follow-up for every customer commitment it touches.
- The newest forecast for a piece of work wins over older ones.
- `tests/scenarios/` holds the eleven cross-functional scenarios from an outside engineering review, plus every case its follow-up code review reproduced, on a second synthetic organization.
- A summary reaches a team folder only after the group's publisher approves it. Links some members can't see are left out, and a source marked no-redistribute can't be proposed.
- Two edits to the same shared record from the same version are flagged, and neither overwrites the other.
- In the reference service, revoked, unrelated, other-tenant and operator accounts get no restricted content through reads, lists, counts, search, cached views or queued alerts. "Not found" looks the same for missing and forbidden records, and only a record's owner can change it.
- Through the packaged skill, an engineer's approved summary lands in a teammate's hub and flags a promise that depends on it. If that promise is private, the hub suggests sharing it; once it's shared, the engineer's hub flags their own late work. Private notes, unapproved proposals and non-members stay out.
- A shared summary carries no structured fields unless the author names them, and the preview lists every one that travels.
- Saving the same record twice changes nothing, so versions only move when something actually changed.
- The packaged skill, unzipped into an empty folder, takes a fresh user from a pasted work sample to a confirmed profile and a hub. New work and finished items show up on the next refresh, and layout edits survive.

## Limits worth knowing

Change detection covers one pattern so far: a promise that depends, at any depth, on work whose forecast or planned finish lands after the promised date. Resource contention, contradictory decisions, ownership gaps and the other patterns in the outside review aren't built yet. Nothing pulls from a real ticket system. The access rules are an in-memory model of the design, not a security boundary. The demo page bundles all five precomputed views, so its source shows everything. It demonstrates what each person would see, not how access is enforced. `core/service.py` is a reference model of the boundary a hosted service needs, written so the tests have something to attack. It has no network, no real authentication and no storage. The plan also calls for checking whether the Delivery Agents service and its MCP integration can be reused before building another backend; that review hasn't happened yet.

## Build order

The plan lists eight issues in build order. All eight issues in the plan have a first version: fixtures, contracts, the interview and profile editor, the first four hubs, change detection with decision follow-through, the single-user skill, approved team sharing, and the service boundary tests. What's next is the pilot itself, described in `docs/TEAM_PILOT.md`.

## Contributing a new occupation

Submit a fictional week of work, the modules you'd expect, one surprising exception, and one thing the person must never see. Show that the existing modules fall short before proposing a new one.

## License

Ondatrace Work Agents is free and open source under the [GNU Affero General Public License v3.0](LICENSE), the same license as [Ondatrace Delivery Agents](https://github.com/jsconu/ondatrace-delivery-agents). You can use, change and share it. If you run a changed version as a service for other people, you have to offer them your source code too.

Copyright (C) 2026 Justin Scoville.
