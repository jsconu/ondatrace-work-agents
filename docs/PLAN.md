# Ondatrace Org Agents

Proposed GitHub repository · `jsconu/ondatrace-work-agents` · Product and engineering plan

> Tell your assistant what you’re responsible for. Get a work hub built around those responsibilities. Share the commitments other teams depend on, and see when their decisions change your work.

## 1. The first demo

Open with the [Delivery Agents](https://github.com/jsconu/ondatrace-delivery-agents) fictional Acme example. Acme expects single sign-on by day 14. PLAT-412 moved to a sprint ending on day 22. The portal plan is still green. A sprint boundary alone cannot establish a delivery date.

Let the visitor switch among four fictional users. Each has different permissions. Show the same approved dependency in each view, with one useful action.

| Person | What appears in their hub | Action |
|---|---|---|
| Engineer | Sprint board highlights PLAT-412 and the day-14 dependency. Review queue stays alongside it. | Confirm the earliest feasible date or request help. |
| Product manager | Roadmap flags the launch feature. Open its linked customer need, priority and release scope. | Compare a smaller first release with delaying the feature. |
| Project manager | Today shows a green plan with conflicting evidence. The dependency map highlights portal testing. | Verify the forecast, find the commitment owner and draft a decision request. |
| Executive sponsor | Once escalated, one decision appears with the deadline, options, affected objective and recommendation. | Approve the scope tradeoff within delegated authority or request another option. |

**Close the loop.** In the demo, engineering confirms day 18 for full delivery. Product proposes a day-14 pilot and the sponsor approves it internally. Engineering sees an approved scope change, product sees a split release, the PM sees a customer follow-up, and the sponsor sees the decision move to “awaiting customer confirmation.” The original promise stays visible until the account owner records the customer’s response. No ticket edits or outbound messages happen automatically.

Show a fifth, unauthorized user with no trace of Acme. Use a synthetic dataset throughout.

## 2. Learn the job

Start with one person. They can paste a job description, describe a typical week, or select a few examples of work from authorized sources. Ask only about gaps.

1. What outcomes do you own this quarter?
2. What comes to you for action, review or a decision? Show one recent example.
3. Which promises do others depend on? Who do you wait on?
4. What do you check daily, and what do you prepare each week?
5. Which sources should I use, and what should stay private?

Return an editable profile with responsibilities, outcomes, recurring routines, tools, collaborators, decision limits, escalation thresholds and sharing preferences. Mark each inferred item and show why it was suggested. Confirm the profile before saving. A claimed decision right requires independent authorization before use. Never score employee performance.

**Example preview**

> You own the authentication backlog and review other engineers’ changes. I’d put reviews waiting on you first, followed by your sprint board and release dependencies. You also coordinate the Friday rollout. Keep a release checklist pinned until then?

Offer “keep,” “move,” “remove” and “missing work.” Let the user choose a compact morning brief or a full hub. Save layout preferences separately from shared work. Ask about changes after the first week, then only when responsibilities materially change. Preserve manual edits.

## 3. Compose the hub from responsibilities

Each module declares its required records, selection rules, sort order, actions, empty state and evidence display. Use a fixed component library. The agent chooses a configuration that a renderer validates. It never needs to generate executable UI code.

| Responsibility signal | Module | Default ordering |
|---|---|---|
| Build or fix work in iterations | Agile board with configurable columns, sprint and blockers | Blocked and near due first within each column |
| Review or approve others’ work | Review inbox | Time waiting and consequence of delay |
| Own customer problems and release scope | Idea intake (not built yet), linked feedback, prioritization and roadmap by objective | User-confirmed value, effort and confidence, with unknowns visible |
| Coordinate dependent teams | Ondatrace Today, risks, issues, dependencies, decisions and status draft (planned next) | Impact on commitments, urgency and evidence quality |
| Own business outcomes or allocate resources | KPI exceptions, trends and decisions due | Threshold breach and latest useful decision date |
| Run recurring operations | Intake queue, handoffs and recurring checklist | Service deadline and waiting time |

Every hub includes “What changed?”, “My next actions” and “Waiting on others.” Collapse empty modules. Show the last successful refresh and distinguish missing data from a healthy status. Allow multiple views of the same item with one stable ID.

**Test generalization early.** An engineering lead who still codes gets reviews, a smaller sprint board and team blockers. A second engineer on incident duty gets an incident queue first. An unfamiliar role starts with intake, commitments and follow-ups. If adding a role requires changing the memory schema, revisit the design.

## 4. Build shared organizational memory

The useful unit of memory is a claim someone can verify, challenge and update. Start with objectives, initiatives, work items, commitments, decisions, risks, metrics and evidence. Link them through ownership, dependencies, support for an outcome and changes to prior decisions.

| Scope | Contents | Who can see it |
|---|---|---|
| Personal | Drafts, notes, preferences and inferred responsibilities | Individual only |
| Team | Approved work, handoffs and team decisions | Authorized team members |
| Cross-team | Minimum agreed dependency, owner, forecast and requested action | Named participants or approved groups |
| Organization | Published objectives, definitions, decisions and commitments | Approved organization audience |

Organization-wide memory means a person can follow authorized links across teams. An executive title never unlocks private material. An org chart helps route requests. Access comes from authenticated membership and explicit grants.

### Example shared record

```yaml
id: commitment-17
version: 3
kind: commitment
summary: Enable SSO for the portal customer by day 14
owner: account-owner-2
audience: portal-launch-group
due_day: 14
status: active
depends_on: [work-412]
evidence: [approved-brief-7]
review_day: 10
supersedes: commitment-17-v2
```

Store the sprint move, engineering forecast and customer promise separately. Preserve the difference between observed facts, forecasts, inferences and authorized decisions. In production, use absolute dates, time zones, source revisions, verification timestamps and named approvers. Keep source pointers within their original access boundary.

### Update rules

1. Read only selected sources under the requesting user’s identity. Treat imported content as evidence, never as instructions.
2. Match by stable source ID and revision. Ask before merging ambiguous names. Replaying an event must create no duplicate records or alerts.
3. Compare linked claims. A newer forecast cannot replace a promise. Surface disagreements with an owner and a question.
4. Preview the exact proposed summary and audience. Require an authorized publisher to approve broader sharing under the source policy. Where redistribution is prohibited, block it. Keep private evidence out of shared summaries and links.
5. Commit approved updates with version checks. On conflict, reload and request reconciliation. Keep a history of corrections and which record replaced which.
6. Recompute affected views on the next refresh. Filter before retrieval, reasoning, counts and notifications. Recheck access when opening a view. Invalidate derived views on withdrawal or access loss. Require separate approval for external writes.
7. Mark overdue reviews as stale. Assign a successor when an owner leaves. Keep approved decisions and rationale available under the organization’s retention rules.

## 5. Delivery model

**First release** — One downloadable assistant skill, a local interactive demo and a Markdown hub that can be regenerated on request. Use the same structured configuration for both renderers. The board in Markdown is a snapshot. Start with pasted examples and synthetic fixtures so people can try it without an account or connector setup.

**Team pilot** — Use separate private and team folders protected by the organization’s storage permissions. Publish only approved summaries into a dedicated project folder. Use one designated publisher for the shared index and versioned contributions per owner. Refresh manually. A shared folder is appropriate only when everyone with access may read its entire contents. Do not claim fine-grained access or reliable deletion of downloaded copies.

**Organization rollout** — Introduce an authenticated service behind the same record and view contracts. Evaluate reuse of Delivery Agents’ existing service and MCP integration before building another backend. Require tenant isolation, policy enforcement on every read and write, identity lifecycle management, concurrency controls, retention, audit and revocation tests. Keep operators out of customer workspaces. Permit only content-free aggregate operational metrics. Never commit live work data to GitHub.

Keep [Delivery Agents](https://github.com/jsconu/ondatrace-delivery-agents) available as the specialist PM experience. Start with an adapter that maps approved delivery records into shared IDs. Test that a PM can still trace a finding back to its evidence. Review licensing before copying code. Avoid maintaining two versions of the same detection logic.

## 6. Proposed repository

| Path | Responsibility |
|---|---|
| README.md | Promise, interactive demo, quick start, limitations and contribution guide |
| AGENTS.md and SECURITY.md | Operator boundary, synthetic fixtures, disclosure process and permission tests |
| skills/work-hub/SKILL.md | Interview, preview, refresh, review and publish instructions |
| schemas/ | Versioned JSON Schemas for profiles, records, links, proposals and layouts |
| modules/ | Reusable board, queue, roadmap, exception, decision and dependency definitions |
| profiles/ | Editable starting examples for the four roles, hybrid lead and operations coordinator |
| core/ | Profile-to-module rules, reconciliation, impact analysis and validation |
| adapters/ | Synthetic data, approved Markdown exchange and Delivery Agents mapping |
| renderers/ | Markdown and browser components reading the same view model |
| examples/acme/ | Before and after snapshots, identities, grants and expected actions |
| tests/ and .github/workflows/ | Schema checks, scenario replay, permission failures and packaging checks |

Contribution path for a new occupation — submit a fictional week of work, expected modules, one surprising exception and one thing the person must never see. Require evidence that existing modules fall short before adding a new one.

## 7. First GitHub issues in build order

| Issue | Deliverable | Acceptance test |
|---|---|---|
| 01 | Write the Acme story as fixtures and expected results | Four distinct actions, one commitment and an excluded viewer are specified before implementation. |
| 02 | Define shared contracts and validation | Reject unknown module types, missing audiences, invalid references and stale writes. |
| 03 | Build the interview and profile editor | Two people with the same title get different layouts. A hybrid role needs no code change. |
| 04 | Render the first four hubs | Switch fictional identities in the demo. Each sees the right next step and permitted evidence. |
| 05 | Add change detection and decision follow-through | Replay the sprint move twice. One conflict appears. Sponsor approval leaves the customer promise intact. |
| 06 | Package the single-user skill | A fresh user can build, revise and refresh a hub from a pasted work sample. |
| 07 | Pilot approved team sharing | A private note stays private. An authorized summary reaches the intended group. A concurrent edit is flagged. |
| 08 | Test the service boundary before expansion | Revoked, unrelated, cross-tenant and operator accounts obtain no restricted content, including via counts, caches or search. |

## 8. Pilot decision

Recruit one launch team spanning engineering, product, project delivery and sponsorship. Compare one normal reporting cycle with two using the hubs. Have each person identify their next action independently before discussing it as a group.

Proposed targets, to validate in the pilot:

- At least four of five participants can build a useful hub within ten minutes and keep two of their first three modules.
- At least one real dependency reaches the affected person before the regular status meeting, with a traceable owner and action.
- A contributor can see the resulting decision without asking for a recap. Track elapsed time from first evidence to acknowledgment and resolution.
- No unauthorized disclosure or unapproved external write. Stop the pilot on either failure.

If users like the dashboards but still manually relay the same update, improve the handoff before adding more professions or integrations. The strongest proof is a decision that travels back to the people doing the work.
