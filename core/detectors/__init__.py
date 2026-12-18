"""A library of detectors that look across the organization's shared records.

Each detector is a plain function: detector(ctx) -> list of Finding. The
framework handles everything detectors must never get wrong:

- Audience. Detectors run once per audience over only what that audience can
  see, so a finding can't be shaped by a record some of its readers can't
  read, even indirectly. A finding goes to the widest audience that produces
  it. Detectors never choose an audience themselves.
- Idempotence. Findings are written through write_record, so an unchanged
  finding writes nothing and alerts nobody.
- Resolution. A finding a detector stops producing is marked resolved. Only
  records this framework wrote (data.derived_by and a matching id) are ever
  touched, so imported content can't steer it.
- Routing. act and inform lists go through the organization when one is
  given, and every alert is checked against the reader's access.

Findings use existing record kinds (risk, conflict, observation) and carry
data.pattern, so no new record kind is needed for a new pattern.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..access import audience_members, covers
from ..graph import shared_subset


@dataclass
class Finding:
    pattern: str
    subject: str
    kind: str
    summary: str
    owner: str
    inputs: list
    act: list = field(default_factory=list)
    inform: list = field(default_factory=list)
    data: dict = field(default_factory=dict)

    @property
    def id(self):
        return f"{self.pattern}-{self.subject}"


@dataclass
class Context:
    store: dict
    model: dict
    day: int
    org: object = None


def audience_for(records, model):
    """The narrowest audience among the inputs that every input covers, or None."""
    candidates = sorted({r["audience"] for r in records},
                        key=lambda a: (len(audience_members(a, model) or ()), a))
    for audience in candidates:
        if all(covers(audience, r["audience"], model) for r in records):
            return audience
    return None


def _audiences(store, model):
    """Every audience present, widest first, so a finding lands with the most people who may see it."""
    found = {r["audience"] for r in store.values() if audience_members(r["audience"], model) is not None}
    return sorted(found, key=lambda a: (-len(audience_members(a, model)), a))


def resolve_missing(writer, produced, belongs):
    """Mark open records this code owns, but didn't produce this run, as resolved.

    belongs(record) says whether a record is one of ours. Used by the detector
    framework and by detection's own derived records, so there is one cleanup.
    """
    for record in list(writer.store.values()):
        if record["status"] == "open" and record["id"] not in produced and belongs(record):
            writer.write(dict(record, status="resolved"), inform=[record["owner"]])


def is_finding(record, patterns):
    """Only records this framework wrote: a known pattern, the marker, and a matching id."""
    data = record.get("data", {})
    return data.get("derived_by") == "detectors" and data.get("pattern") in patterns \
        and record["id"].startswith(f"{data['pattern']}-")


def run(writer, detectors):
    """Run detectors once per audience and write their findings.

    Each pass sees only shared_subset(store, audience), so nothing a reader
    can't see shapes what they're shown, including through records that are
    never listed as inputs. A finding produced for several audiences goes to
    the widest one. Adding a private record therefore never narrows or
    rewrites a finding others already see.
    """
    patterns = {d.pattern for d in detectors if getattr(d, "pattern", None)}
    store = {rid: r for rid, r in writer.store.items() if not is_finding(r, patterns)}
    produced = {}
    for audience in _audiences(store, writer.model):
        ctx = Context(shared_subset(store, audience, writer.model), writer.model, writer.day, writer.org)
        for detector in detectors:
            for finding in detector(ctx):
                if finding.id in produced:
                    continue
                inputs = [ctx.store[i] for i in finding.inputs if i in ctx.store]
                if len(inputs) != len(finding.inputs) or not all(covers(audience, r["audience"], writer.model) for r in inputs):
                    continue
                produced[finding.id] = (finding, audience)
    for finding_id, (finding, audience) in sorted(produced.items()):
        members = audience_members(audience, writer.model) or set()
        data = {"pattern": finding.pattern, "derived_by": "detectors", **finding.data}
        unreachable = sorted({p for p in finding.act if p not in members})
        if unreachable:
            data["unreachable"] = unreachable  # should act but can't read this; its readers need to know
        writer.write({
            "id": finding_id,
            "kind": finding.kind,
            "summary": finding.summary,
            "basis": "inference",
            "owner": finding.owner if finding.owner in members else sorted(members)[0],
            "audience": audience,
            "status": "open",
            "about": sorted(set(finding.inputs)),
            "data": data,
        }, finding.act, finding.inform)
    resolve_missing(writer, produced, lambda r: is_finding(r, patterns))


def pattern(name):
    """Mark a function as the detector for one pattern."""
    def wrap(fn):
        fn.pattern = name
        return fn
    return wrap


from .patterns import ALL  # noqa: E402  (registry of built-in detectors)
