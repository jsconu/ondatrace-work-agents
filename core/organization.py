"""People and how they relate: reporting lines, approval rights and capacities.

A job title says little. What matters for routing is a person acting in a
particular capacity on a particular initiative: "Justin, as program manager,
on the acquisition integration". Those are assignments, kept separately from
titles, and one person can hold several at once.

Every relationship carries where it came from, how sure we are, who may see
it, when it applies and whether someone verified it:

  {"from": "eng-1", "type": "reports_to", "to": "lead-1",
   "source": "hr-feed", "confidence": "high", "audience": "all",
   "since": 0, "until": null, "verified": true}

Types: reports_to, approves, contributes_to, owns, delegates_to.
For approves, contributes_to and owns, "to" is a record id (an objective,
initiative or product) and "capacity" names the role, such as
"program manager". approves also carries "limit", the largest exposure the
person may approve.

Rules:
- A relationship nobody can see doesn't exist for them. Every lookup takes
  the viewer and filters by audience first.
- Unverified relationships are never used to grant anything. They can route
  awareness, never an approval.
- Expired relationships (until in the past) are ignored.
"""

from __future__ import annotations

from .access import audience_members, can_read, covers
from .graph import reachable

TYPES = {"reports_to", "approves", "contributes_to", "owns", "delegates_to"}


class OrganizationError(ValueError):
    pass


class Organization:
    def __init__(self, relationships, model, people_status=None, escalation_threshold=None):
        self.model = model
        self.status = dict(people_status or {})
        self.escalation_threshold = escalation_threshold
        self.links = []
        for rel in relationships:
            if rel["type"] not in TYPES:
                raise OrganizationError(f"unknown relationship type: {rel['type']}")
            if rel["from"] not in model["identities"]:
                raise OrganizationError(f"unknown person: {rel['from']}")
            if audience_members(rel.get("audience", ""), model) is None:
                raise OrganizationError(f"relationship from {rel['from']} has no valid audience")
            self.links.append(dict(rel))

    # Lookups ---------------------------------------------------------------

    def _active(self, day, viewer=None, verified_only=False, readers=None):
        """Relationships in force on a day. readers: an audience that must be able to see each one."""
        for rel in self.links:
            if rel.get("since", 0) > day or (rel.get("until") is not None and rel["until"] < day):
                continue
            if verified_only and not rel.get("verified"):
                continue
            if viewer is not None and not can_read(viewer, {"audience": rel["audience"]}, self.model):
                continue
            if readers is not None and not covers(readers, rel["audience"], self.model):
                continue
            yield rel

    def is_active_person(self, person):
        return self.status.get(person, "active") == "active"

    def manager_of(self, person, day, viewer=None, verified_only=False, readers=None):
        for rel in self._active(day, viewer, verified_only, readers):
            if rel["type"] == "reports_to" and rel["from"] == person:
                return rel["to"]
        return None

    def capacities(self, person, day, viewer=None):
        """What someone is doing, and on what: [(capacity, record id, relationship type)]."""
        return sorted((rel.get("capacity", rel["type"]), rel["to"], rel["type"])
                      for rel in self._active(day, viewer)
                      if rel["from"] == person and rel["type"] in ("contributes_to", "owns", "approves"))

    def contributors(self, record_id, store, day, viewer=None, readers=None):
        """People who contribute to or own the record or anything it rolls up to."""
        targets = {record_id} | reachable(store, record_id)
        return sorted({rel["from"] for rel in self._active(day, viewer, readers=readers)
                       if rel["type"] in ("contributes_to", "owns") and rel["to"] in targets
                       and self.is_active_person(rel["from"])})

    def active_manager(self, person, day, readers=None):
        """The nearest verified, active manager up the line, or None."""
        seen = {person}
        current = self.manager_of(person, day, verified_only=True, readers=readers)
        while current is not None and current not in seen:
            if self.is_active_person(current):
                return current
            seen.add(current)
            current = self.manager_of(current, day, verified_only=True, readers=readers)
        return None

    def approvers(self, record_id, store, day, exposure=None, viewer=None, readers=None):
        """Verified approvers for the record or anything it rolls up to, within their limit.

        Falls back up the reporting line from the record's owner when nobody
        holds an explicit approval. Delegation passes the right to the delegate.
        """
        targets = {record_id} | reachable(store, record_id)
        found = set()
        for rel in self._active(day, viewer, verified_only=True, readers=readers):
            if rel["type"] == "approves" and rel["to"] in targets and self.is_active_person(rel["from"]):
                limit = rel.get("limit")
                if exposure is None or limit is None or exposure <= limit:
                    found.add(rel["from"])
        for rel in self._active(day, viewer, verified_only=True, readers=readers):
            if rel["type"] == "delegates_to" and rel["from"] in found and self.is_active_person(rel["to"]):
                found.discard(rel["from"])
                found.add(rel["to"])
        if found:
            return sorted(found)
        owner = store.get(record_id, {}).get("owner")
        manager = self.active_manager(owner, day, readers) if owner else None
        return [manager] if manager else []

    # Routing ---------------------------------------------------------------

    def capacity_of(self, person, record_id, store, day, readers=None):
        """The capacity someone holds on what a record rolls up to, if any."""
        targets = {record_id} | reachable(store, record_id)
        for rel in self._active(day, readers=readers):
            if rel["from"] == person and rel["to"] in targets and rel["type"] in ("contributes_to", "owns", "approves"):
                return rel.get("capacity", rel["type"])
        return None

    def route(self, act, inform, record, store, day):
        """Widen a detector's act/inform lists using the organization.

        Only relationships everyone who can read the record could see are used,
        so a hidden relationship never decides who is told.
        - Contributors to what the record is about are informed.
        - Above the escalation threshold, verified approvers are asked to act.
          The amount is the record's own value, or the largest value among the
          records it is about.
        - People who left or moved are replaced by their nearest active,
          verified manager.
        Returns (act, inform, capacities). The caller still checks that every
        recipient can read the record.
        """
        readers = record["audience"]
        act, inform = set(act), set(inform)
        about = [store[i] for i in record.get("about", []) if i in store]
        subjects = [r for r in about if r["kind"] == "commitment"] or about or [record]
        for subject in subjects:
            inform |= set(self.contributors(subject["id"], store, day, readers=readers))
        values = [record.get("data", {}).get("total_value"), record.get("data", {}).get("value")] \
            + [r.get("data", {}).get("value") for r in about]
        values = [v for v in values if isinstance(v, (int, float))]
        exposure = max(values) if values else None
        if self.escalation_threshold is not None and exposure is not None and exposure >= self.escalation_threshold:
            for subject in subjects:
                act |= set(self.approvers(subject["id"], store, day, exposure, readers=readers))
        for person in sorted(act | inform):
            if not self.is_active_person(person):
                act.discard(person)
                inform.discard(person)
                manager = self.active_manager(person, day, readers)
                if manager:
                    act.add(manager)
        capacities = {}
        for person in act | inform:
            for subject in subjects:
                held = self.capacity_of(person, subject["id"], store, day, readers)
                if held:
                    capacities[person] = held
                    break
        return sorted(act), sorted(inform - act), capacities
