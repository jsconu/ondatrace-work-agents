"""Built-in detectors. Each reads plain record fields documented in its docstring.

Field conventions, all optional and all inside a record's data unless noted:
  resource, allocation, start_day, end_day   on work items needing a shared resource
  sets                                       {key: value} on decisions, the direction they set
  based_on                                   {"id", "version"} on anything built on another record
  value                                      contract or deal value on commitments
  capabilities, needs                        lists of tags on work items and risks
Record statuses used: work items "done", "cancelled", "descoped", "blocked",
"waiting"; objectives "retired"; decisions "approved",
"awaiting_customer_confirmation", "closed".
"""

from __future__ import annotations

from itertools import combinations

from ..entity_resolution import similarity
from ..graph import depends_closure, reachable
from . import Finding, pattern

OPEN = {"open", "active", "in_sprint", "planned", "blocked", "waiting", "requested", "proposed", "backlog"}
DECIDED = {"approved", "awaiting_customer_confirmation", "closed"}


def _of(store, kind, statuses=None):
    return sorted((r for r in store.values() if r["kind"] == kind and (statuses is None or r["status"] in statuses)),
                  key=lambda r: r["id"])


@pattern("resource-contention")
def resource_contention(ctx):
    """Several open work items need the same resource at once, over 100% in total.

    Uses data.resource, data.allocation (percent, default 100), data.start_day and data.end_day.
    """
    by_resource = {}
    for work in _of(ctx.store, "work_item", OPEN):
        d = work.get("data", {})
        if d.get("resource") and "start_day" in d and "end_day" in d:
            by_resource.setdefault(d["resource"], []).append(work)
    out = []
    for resource, items in sorted(by_resource.items()):
        # Find the busiest single day: only work active on that same day adds up.
        peak, clash = 0, []
        for day in sorted({w["data"]["start_day"] for w in items}):
            active = [w for w in items if w["data"]["start_day"] <= day <= w["data"]["end_day"]]
            load = sum(w["data"].get("allocation", 100) for w in active)
            if load > peak:
                peak, clash = load, sorted(w["id"] for w in active)
        total = peak
        if len(clash) >= 2 and total > 100:
            owners = sorted({ctx.store[w]["owner"] for w in clash})
            out.append(Finding(
                "resource-contention", resource, "risk",
                f"{resource} is needed by {len(clash)} pieces of work at once ({total}% at the busiest point)",
                owners[0], clash, act=owners, inform=[resource] if resource in ctx.model["identities"] else [],
                data={"resource": resource, "total_allocation": total, "work": clash}))
    return out


@pattern("decision-contradiction")
def decision_contradiction(ctx):
    """Approved decisions that set the same thing in different directions (data.sets).

    A decision listed in another decision's data.replaces no longer counts.
    All decisions that disagree on one key become one finding.
    """
    decided = [d for d in _of(ctx.store, "decision", DECIDED) if d.get("data", {}).get("sets")]
    replaced = {r for d in decided for r in d.get("data", {}).get("replaces", [])}
    live = [d for d in decided if d["id"] not in replaced]
    by_key = {}
    for d in live:
        for key, value in d["data"]["sets"].items():
            by_key.setdefault(key, {})[d["id"]] = value
    out = []
    for key, values in sorted(by_key.items()):
        if len(set(values.values())) < 2:
            continue
        ids = sorted(values)
        owners = sorted({ctx.store[i]["owner"] for i in ids})
        directions = " versus ".join(sorted(set(values.values())))
        out.append(Finding(
            "decision-contradiction", key.replace(":", "-").replace(" ", "-"), "conflict",
            f"{len(ids)} approved decisions disagree on {key}: {directions}",
            ctx.store[ids[0]]["owner"], ids, act=owners, data={"key": key, "values": values}))
    return out


@pattern("scope-discrepancy")
def scope_discrepancy(ctx):
    """An active promise depends on work that was cancelled or descoped."""
    out = []
    for commitment in _of(ctx.store, "commitment", {"active"}):
        for work_id in sorted(depends_closure(ctx.store, commitment["id"])):
            work = ctx.store.get(work_id)
            if work and work["kind"] == "work_item" and work["status"] in ("cancelled", "descoped"):
                out.append(Finding(
                    "scope-discrepancy", f"{commitment['id']}-{work_id}", "conflict",
                    f"A promise still depends on work that was {work['status']}: {work['summary']}",
                    commitment["owner"], [commitment["id"], work_id],
                    act=[commitment["owner"]], inform=[work["owner"]], data={"work": work_id}))
    return out


@pattern("strategic-misalignment")
def strategic_misalignment(ctx):
    """Open work or promises still support an objective that was retired."""
    retired = {o["id"]: o for o in _of(ctx.store, "objective", {"retired", "cancelled"})}
    out = []
    for record in sorted(ctx.store.values(), key=lambda r: r["id"]):
        if record["kind"] in ("work_item", "commitment", "initiative") and record["status"] in OPEN:
            for objective_id in sorted(reachable(ctx.store, record["id"], ("supports",)) & set(retired)):
                if True:
                    out.append(Finding(
                        "strategic-misalignment", record["id"], "risk",
                        f"Still going, but the objective it supports was retired: {retired[objective_id]['summary']}",
                        record["owner"], [record["id"], objective_id],
                        act=[record["owner"]], inform=[retired[objective_id]["owner"]], data={"objective": objective_id}))
    return out


@pattern("ownership-gap")
def ownership_gap(ctx):
    """Open work, promises or follow-ups whose owner has left. Needs an organization."""
    if ctx.org is None:
        return []
    out = []
    for record in sorted(ctx.store.values(), key=lambda r: r["id"]):
        if record["kind"] in ("work_item", "commitment", "followup", "decision") and record["status"] in OPEN \
                and not ctx.org.is_active_person(record["owner"]):
            status = ctx.org.status.get(record["owner"], "inactive")
            why = "its owner has left" if status == "left" else f"its owner's status changed ({status.replace('_', ' ')})"
            # Route to the manager, then to approvers or contributors for what it rolls up to.
            routed = [m for m in [ctx.org.active_manager(record["owner"], ctx.day, record["audience"])] if m] \
                or ctx.org.approvers(record["id"], ctx.store, ctx.day) \
                or ctx.org.contributors(record["id"], ctx.store, ctx.day)
            out.append(Finding(
                "ownership-gap", record["id"], "risk",
                f"Needs a new owner because {why}: {record['summary']}",
                routed[0] if routed else record["owner"], [record["id"]], act=routed,
                data={"former_owner": record["owner"], "owner_status": status, "unrouted": not routed}))
    return out


@pattern("handoff-failure")
def handoff_failure(ctx):
    """Work finished, but something waiting on it is still marked blocked or waiting."""
    def when(r):
        # Dates if both sides have them, otherwise day numbers.
        return r.get("updated_date") or r.get("updated_day", 0)

    out = []
    for upstream in _of(ctx.store, "work_item", {"done"}):
        for downstream in _of(ctx.store, "work_item", {"blocked", "waiting"}):
            a, b = when(downstream), when(upstream)
            if upstream["id"] in downstream.get("depends_on", []) and type(a) is type(b) and a <= b:
                out.append(Finding(
                    "handoff-failure", downstream["id"], "risk",
                    f"{upstream['summary']} is done, but this is still marked {downstream['status']}",
                    downstream["owner"], [downstream["id"], upstream["id"]],
                    act=[downstream["owner"]], inform=[upstream["owner"]], data={"upstream": upstream["id"]}))
    return out


@pattern("stale-assumption")
def stale_assumption(ctx):
    """Something was built on a version of a record that has since changed (data.based_on)."""
    out = []
    for record in sorted(ctx.store.values(), key=lambda r: r["id"]):
        basis = record.get("data", {}).get("based_on")
        if not basis or record["status"] not in OPEN | {"draft"}:
            continue
        source = ctx.store.get(basis["id"])
        if source is not None and source["version"] > basis["version"]:
            out.append(Finding(
                "stale-assumption", record["id"], "risk",
                f"Built on version {basis['version']} of {source['summary']}, which is now at version {source['version']}",
                record["owner"], [record["id"], source["id"]], act=[record["owner"]], inform=[source["owner"]],
                data={"source": source["id"], "used_version": basis["version"], "current_version": source["version"]}))
    return out


@pattern("duplicate-work")
def duplicate_work(ctx, threshold=0.6):
    """Two people are doing what looks like the same work, and nothing links them."""
    out = []
    items = _of(ctx.store, "work_item", OPEN)
    for a, b in combinations(items, 2):
        if a["owner"] == b["owner"] or a["id"] in b.get("depends_on", []) or b["id"] in a.get("depends_on", []):
            continue
        if b["id"] in a.get("data", {}).get("not_same_as", []) or a["id"] in b.get("data", {}).get("not_same_as", []):
            continue
        score, shared = similarity(a["summary"], b["summary"])
        if score >= threshold and len(shared) >= 2:
            out.append(Finding(
                "duplicate-work", f"{a['id']}-{b['id']}", "observation",
                f"These look like the same work ({', '.join(sorted(shared))}): {a['summary']} / {b['summary']}",
                a["owner"], [a["id"], b["id"]], inform=[a["owner"], b["owner"]],
                data={"score": round(score, 2), "shared_terms": sorted(shared)}))
    return out


@pattern("financial-exposure")
def financial_exposure(ctx):
    """One late piece of work puts several promises' value at risk (data.value on commitments).

    Each finding totals the promises one blocker threatens. A promise blocked
    by two pieces of work appears in both findings and is listed in
    also_blocked_by_other_work, so totals across findings aren't added up. A
    deal that depends on a promise is its own contract and counts separately.
    """
    at_risk = {}
    for conflict in _of(ctx.store, "conflict", {"open"}):
        commitment = ctx.store.get((conflict.get("about") or [None])[0])
        if commitment is None or commitment["kind"] != "commitment":
            continue
        for work_id in conflict.get("data", {}).get("blocking", []):
            at_risk.setdefault(work_id, []).append(commitment)
    out = []
    for work_id, commitments in sorted(at_risk.items()):
        valued = [c for c in commitments if c.get("data", {}).get("value") is not None]
        if not valued or work_id not in ctx.store:
            continue
        total = sum(c["data"]["value"] for c in valued)
        work = ctx.store[work_id]
        elsewhere = sorted({c["id"] for c in valued for other, cs in at_risk.items()
                            if other != work_id and c in cs})
        out.append(Finding(
            "financial-exposure", work_id, "risk",
            f"{work['summary']} puts {len(valued)} promise(s) worth {total:,} at risk",
            work["owner"], [work_id] + [c["id"] for c in valued],
            act=[work["owner"]], inform=sorted({c["owner"] for c in valued}),
            data={"total_value": total, "commitments": [c["id"] for c in valued],
                  "also_blocked_by_other_work": elsewhere}))
    return out


@pattern("opportunity")
def opportunity(ctx):
    """One team built something another team needs (data.capabilities and data.needs)."""
    out = []
    builders = [w for w in _of(ctx.store, "work_item") if w.get("data", {}).get("capabilities")]
    seekers = [r for r in sorted(ctx.store.values(), key=lambda r: r["id"])
               if r["status"] in OPEN and r.get("data", {}).get("needs")]
    for built in builders:
        for seeker in seekers:
            if built["owner"] == seeker["owner"] or built["id"] in seeker.get("depends_on", []):
                continue
            shared = sorted(set(built["data"]["capabilities"]) & set(seeker["data"]["needs"]))
            if shared:
                out.append(Finding(
                    "opportunity", f"{built['id']}-{seeker['id']}", "observation",
                    f"{built['summary']} may already provide what this needs: {', '.join(shared)}",
                    seeker["owner"], [built["id"], seeker["id"]], inform=[seeker["owner"], built["owner"]],
                    data={"capabilities": shared}))
    return out


@pattern("precedent")
def precedent(ctx, threshold=0.5):
    """An open conflict is about something like a conflict that was already resolved.

    Compares what the conflicts are about (their first linked record), not the
    conflict text, which is mostly a shared template.
    """
    def subject(conflict):
        about = conflict.get("about") or []
        record = ctx.store.get(about[0]) if about else None
        return record["summary"] if record is not None and record["id"] != conflict["id"] else None

    out = []
    resolved = _of(ctx.store, "conflict", {"resolved"})
    for current in _of(ctx.store, "conflict", {"open"}):
        best = None
        now = subject(current)
        for past in resolved:
            then = subject(past)
            if past["id"] == current["id"] or now is None or then is None:
                continue
            score, shared = similarity(now, then)
            if len(shared) < 2:
                continue
            if score >= threshold and (best is None or score > best[0]):
                best = (score, past, shared)
        if best:
            out.append(Finding(
                "precedent", current["id"], "observation",
                f"A similar problem was resolved before: {best[1]['summary']}",
                current["owner"], [current["id"], best[1]["id"]], inform=[current["owner"]],
                data={"past": best[1]["id"], "score": round(best[0], 2)}))
    return out


ALL = [resource_contention, decision_contradiction, scope_discrepancy, strategic_misalignment, ownership_gap,
       handoff_failure, stale_assumption, duplicate_work, financial_exposure, opportunity, precedent]
