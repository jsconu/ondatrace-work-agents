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
from ..graph import depends_closure
from . import Finding, pattern

OPEN = {"open", "active", "in_sprint", "planned", "blocked", "waiting", "requested", "proposed", "backlog"}
DECIDED = {"approved", "awaiting_customer_confirmation", "closed"}


def _of(store, kind, statuses=None):
    return sorted((r for r in store.values() if r["kind"] == kind and (statuses is None or r["status"] in statuses)),
                  key=lambda r: r["id"])


def _overlap(a, b):
    return a["data"]["start_day"] <= b["data"]["end_day"] and b["data"]["start_day"] <= a["data"]["end_day"]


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
        clash = sorted({w["id"] for a, b in combinations(items, 2) if _overlap(a, b) for w in (a, b)})
        total = sum(ctx.store[w]["data"].get("allocation", 100) for w in clash)
        if len(clash) >= 2 and total > 100:
            owners = sorted({ctx.store[w]["owner"] for w in clash})
            out.append(Finding(
                "resource-contention", resource, "risk",
                f"{resource} is needed by {len(clash)} pieces of work at once ({total}% in total)",
                owners[0], clash, act=owners, inform=[resource] if resource in ctx.model["identities"] else [],
                data={"resource": resource, "total_allocation": total, "work": clash}))
    return out


@pattern("decision-contradiction")
def decision_contradiction(ctx):
    """Two approved decisions set the same thing in different directions (data.sets)."""
    out = []
    decided = [d for d in _of(ctx.store, "decision", DECIDED) if d.get("data", {}).get("sets")]
    for a, b in combinations(decided, 2):
        for key in sorted(set(a["data"]["sets"]) & set(b["data"]["sets"])):
            if a["data"]["sets"][key] != b["data"]["sets"][key]:
                subject = "-".join(sorted([a["id"], b["id"]])) + "-" + key.replace(":", "-").replace(" ", "-")
                out.append(Finding(
                    "decision-contradiction", subject, "conflict",
                    f"Two approved decisions disagree on {key}: {a['data']['sets'][key]} versus {b['data']['sets'][key]}",
                    a["owner"], [a["id"], b["id"]], act=[a["owner"], b["owner"]],
                    data={"key": key, "values": {a["id"]: a["data"]["sets"][key], b["id"]: b["data"]["sets"][key]}}))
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
            for objective_id in record.get("supports", []):
                if objective_id in retired:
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
            manager = ctx.org.manager_of(record["owner"], ctx.day)
            out.append(Finding(
                "ownership-gap", record["id"], "risk",
                f"Nobody owns this now that its owner has left: {record['summary']}",
                manager or record["owner"], [record["id"]],
                act=[manager] if manager else [], data={"former_owner": record["owner"]}))
    return out


@pattern("handoff-failure")
def handoff_failure(ctx):
    """Work finished, but something waiting on it is still marked blocked or waiting."""
    out = []
    for upstream in _of(ctx.store, "work_item", {"done"}):
        finished = upstream.get("updated_day", 0)
        for downstream in _of(ctx.store, "work_item", {"blocked", "waiting"}):
            if upstream["id"] in downstream.get("depends_on", []) and downstream.get("updated_day", 0) <= finished:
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
        if score >= threshold:
            out.append(Finding(
                "duplicate-work", f"{a['id']}-{b['id']}", "observation",
                f"These look like the same work ({', '.join(sorted(shared))}): {a['summary']} / {b['summary']}",
                a["owner"], [a["id"], b["id"]], inform=[a["owner"], b["owner"]],
                data={"score": round(score, 2), "shared_terms": sorted(shared)}))
    return out


@pattern("financial-exposure")
def financial_exposure(ctx):
    """One late piece of work puts several promises' value at risk (data.value on commitments)."""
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
        out.append(Finding(
            "financial-exposure", work_id, "risk",
            f"{work['summary']} puts {len(valued)} promise(s) worth {total:,} at risk",
            work["owner"], [work_id] + [c["id"] for c in valued],
            act=[work["owner"]], inform=sorted({c["owner"] for c in valued}),
            data={"total_value": total, "commitments": [c["id"] for c in valued], "value": total}))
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
    """An open conflict looks like one that was already resolved. Point to how it went."""
    out = []
    resolved = _of(ctx.store, "conflict", {"resolved"})
    for current in _of(ctx.store, "conflict", {"open"}):
        best = None
        for past in resolved:
            if past["id"] == current["id"]:
                continue
            score, shared = similarity(current["summary"], past["summary"])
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
