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

from .access import audience_members, can_read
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

    def _active(self, day, viewer=None, verified_only=False):
        for rel in self.links:
            if rel.get("since", 0) > day or (rel.get("until") is not None and rel["until"] < day):
                continue
            if verified_only and not rel.get("verified"):
                continue
            if viewer is not None and not can_read(viewer, {"audience": rel["audience"]}, self.model):
                continue
            yield rel

    def is_active_person(self, person):
        return self.status.get(person, "active") == "active"

    def manager_of(self, person, day, viewer=None):
        for rel in self._active(day, viewer):
            if rel["type"] == "reports_to" and rel["from"] == person:
                return rel["to"]
        return None

    def capacities(self, person, day, viewer=None):
        """What someone is doing, and on what: [(capacity, record id, relationship type)]."""
        return sorted((rel.get("capacity", rel["type"]), rel["to"], rel["type"])
                      for rel in self._active(day, viewer)
                      if rel["from"] == person and rel["type"] in ("contributes_to", "owns", "approves"))

    def contributors(self, record_id, store, day, viewer=None):
        """People who contribute to or own the record or anything it rolls up to."""
        targets = {record_id} | reachable(store, record_id)
        return sorted({rel["from"] for rel in self._active(day, viewer)
                       if rel["type"] in ("contributes_to", "owns") and rel["to"] in targets
                       and self.is_active_person(rel["from"])})

    def approvers(self, record_id, store, day, exposure=None, viewer=None):
        """Verified approvers for the record or anything it rolls up to, within their limit.

        Falls back up the reporting line from the record's owner when nobody
        holds an explicit approval. Delegation passes the right to the delegate.
        """
        targets = {record_id} | reachable(store, record_id)
        found = set()
        for rel in self._active(day, viewer, verified_only=True):
            if rel["type"] == "approves" and rel["to"] in targets and self.is_active_person(rel["from"]):
                limit = rel.get("limit")
                if exposure is None or limit is None or exposure <= limit:
                    found.add(rel["from"])
        for rel in self._active(day, viewer, verified_only=True):
            if rel["type"] == "delegates_to" and rel["from"] in found and self.is_active_person(rel["to"]):
                found.discard(rel["from"])
                found.add(rel["to"])
        if found:
            return sorted(found)
        owner = store.get(record_id, {}).get("owner")
        manager = self.manager_of(owner, day, viewer) if owner else None
        return [manager] if manager and self.is_active_person(manager) else []

    # Routing ---------------------------------------------------------------

    def route(self, act, inform, record, store, day):
        """Widen a detector's act/inform lists using the organization.

        - Contributors to what the record rolls up to are informed.
        - Owners who left are replaced by their manager.
        - Above the escalation threshold, the approvers for the record's
          objective are asked to act.
        The caller still checks that every recipient can read the record.
        """
        act, inform = set(act), set(inform)
        about = record.get("about", [record["id"]])
        subject = store.get(about[0]) if about else None
        if subject is not None:
            inform |= set(self.contributors(subject["id"], store, day))
            exposure = subject.get("data", {}).get("value")
            if self.escalation_threshold is not None and exposure is not None and exposure >= self.escalation_threshold:
                act |= set(self.approvers(subject["id"], store, day, exposure))
        for person in list(act | inform):
            if not self.is_active_person(person):
                act.discard(person)
                inform.discard(person)
                manager = self.manager_of(person, day)
                if manager:
                    act.add(manager)
        return sorted(act), sorted(inform - act)
