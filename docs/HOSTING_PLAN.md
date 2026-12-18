# Plan: hosting Work Agents

Status: on hold. This is a plan for whoever picks it up, not a commitment. The shared-folder skill works without any of it.

## Why hosting is smaller than it sounds

Everything that decides what people see is plain Python in `core/`: access, detection, routing and hub views. Storage sits behind two seams in `core/workspace.py`, personal records and team records, each with a folder version and an in-memory version. Hosting means adding a database version of each seam, putting sign-in and an MCP connector in front, and running it reliably. The rules don't change.

The server never needs to call a model. Detection and hub building are ordinary code, and the conversation happens in each person's own Claude. Hosting cost is a database and a small app server, not AI usage.

## Reuse Delivery Agents first

[Ondatrace Delivery Agents](https://github.com/jsconu/ondatrace-delivery-agents) already runs most of what a hosted Work Agents needs. Reviewed at its current `main` (December 2026):

| Need | What Delivery Agents has | Gap for Work Agents |
|---|---|---|
| App server | FastAPI on Python 3.13, Dockerfile, docker-compose, Railway predeploy script | None. Add Work Agents routes and tools to the same service |
| Database | PostgreSQL 16 with about 160 migrations; tenants separated by `org_id` in application queries | New tables for records, profiles, proposals and relationships. Consider Postgres row-level security as a second lock, since today isolation rests on every query being right |
| Sign-in for Claude | MCP server with OAuth (`mcp_auth.py`, client ID metadata in `mcp_cimd.py`), scopes and audit (`mcp_audit.py`) | Add Work Agents scopes |
| Hub inside Claude | An MCP app view (`mcp_app.html`) | A hub layout using the same module registry |
| No server AI cost | `SERVER_AI_ENABLED=false` runs connector-only, with reasoning on each person's own Claude plan | Work Agents needs no server AI at all |
| Plans, limits, billing | Stripe billing, entitlements, quotas | Decide whether Work Agents is free, bundled or priced |
| Operator boundary | Operator accounts can't enter team workspaces | Carry the rule over unchanged |

Recommendation: install Work Agents' `core/` as a library inside the Delivery Agents service rather than building a second backend. One Ondatrace account, one connector, two experiences. Map delivery records into Work Agents' shared ids with an adapter so a project manager's evidence and a teammate's hub point at the same records. Don't keep two copies of the schedule detection logic.

## The work

1. **Database adapters.** Postgres versions of the personal and team storage seams. Version checks inside transactions, using `core.contracts.write_record` semantics. Tenant id on every row, plus row-level security if adopted.
2. **Membership.** Groups, publishers and revocation from the Delivery Agents account model instead of `members.json`. Revocation bumps a grant epoch so cached hubs expire immediately (as `core/service.py` models).
3. **MCP tools.** refresh my hub, add, done, share, list pending, approve, matching `core.workspace.Workspace`. Render the hub as an MCP app card.
4. **Contract tests against the live API.** Run `tests/test_service_boundary.py` and the `tests/scenarios` privacy checks against the hosted service: revoked, unrelated, other-tenant and operator accounts get nothing through reads, counts, search, caches or alerts.
5. **Detection without a refresh.** Run detection after each write and on a schedule. Alerts stay inside the hub; email or chat delivery is a write to an outside system and needs the owner's approval.
6. **Organization admin.** Load reporting lines, approval limits and contributors, and mark relationships verified, replacing `organization.json`.
7. **Retention, deletion, export and content-free audit.**
8. **Security review before real data,** plus a privacy policy and a data processing agreement.

## Rough size

For one person building it, assuming the Delivery Agents service is reused:

| Scope | Rough effort |
|---|---|
| Pilot host for one company: database adapters, membership, MCP tools, detection on write | 2 to 3 weeks |
| Multi-tenant and paid: contract tests, organization admin, retention and audit | 3 to 4 more weeks |
| Enterprise: directory sync (SCIM), outside security review, legal documents | 4 to 8 more weeks, much of it waiting on others |

## Decisions before starting

- Same service as Delivery Agents, or a separate one. This plan assumes the same.
- Free, bundled with Delivery Agents, or priced on its own.
- Whether a shared-folder pilot (see `TEAM_PILOT.md`) has shown that people use the hubs. Run that first.
