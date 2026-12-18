"""A library of detectors that look across the organization's shared records.

Each detector is a plain function: detector(ctx) -> list of Finding. The
framework handles everything detectors must never get wrong:

- Audience. A finding is shown only to people who can read every record it
  is based on. The framework picks the narrowest input audience that every
  other input covers, and drops the finding if there is none. Detectors never
  choose an audience themselves.
- Idempotence. Findings are written through write_record, so an unchanged
  finding writes nothing and alerts nobody.
- Resolution. A finding a detector stops producing is marked resolved.
- Routing. act and inform lists go through the organization when one is
  given, and every alert is checked against the reader's access.

Findings use existing record kinds (risk, conflict, observation) and carry
data.pattern, so no new record kind is needed for a new pattern.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..access import audience_members, covers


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


def run(writer, detectors):
    """Run detectors against the writer's store and write their findings."""
    ctx = Context(writer.store, writer.model, writer.day, writer.org)
    produced = {}
    for detector in detectors:
        for finding in detector(ctx):
            inputs = [ctx.store[i] for i in finding.inputs if i in ctx.store]
            audience = audience_for(inputs, ctx.model) if len(inputs) == len(finding.inputs) else None
            if audience is None or finding.id in produced:
                continue
            produced[finding.id] = finding
            writer.write({
                "id": finding.id,
                "kind": finding.kind,
                "summary": finding.summary,
                "basis": "inference",
                "owner": finding.owner,
                "audience": audience,
                "status": "open",
                "about": sorted(set(finding.inputs)),
                "data": {"pattern": finding.pattern, **finding.data},
            }, finding.act, finding.inform)
    patterns = {getattr(d, "pattern", None) for d in detectors}
    for record in list(writer.store.values()):
        data = record.get("data", {})
        if data.get("pattern") in patterns and record["id"] not in produced and record["status"] == "open":
            writer.write(dict(record, status="resolved"), inform=[record["owner"]])


def pattern(name):
    """Mark a function as the detector for one pattern."""
    def wrap(fn):
        fn.pattern = name
        return fn
    return wrap


from .patterns import ALL  # noqa: E402  (registry of built-in detectors)
