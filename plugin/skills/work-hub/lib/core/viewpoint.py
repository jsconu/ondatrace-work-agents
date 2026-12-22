"""What one person can see, and which of it is their business.

Every section reads the records through this, so access and scope are decided
once. Only visible records ever get in.
"""

from __future__ import annotations

from .graph import approved_proposals, depends_closure, reachable
from .profile import active_responsibilities
from .status import is_live, is_promise


class Viewpoint:
    """Lookups over the visible records, plus the viewer's scope.

    changes: {record id: what changed} since they last looked. told: records
    they were informed about. today: an ISO date, or None with day numbers.
    for_team: the records are what a whole team shares, not just this person's.
    """

    def __init__(self, records, identity, profile, registry, layout=(), changes=None, told=(), today=None, for_team=False):
        self.by_id = {r["id"]: r for r in records}
        self.records = records
        self.identity = identity
        self.profile = profile
        self.layout = set(layout)
        self.changes = changes or {}
        self.told = set(told)
        self.today = today
        self.for_team = for_team
        self.scope = set()
        self.module_scopes = {}
        self.spans = {name: spec.get("spans_responsibilities", False) for name, spec in registry["modules"].items()}
        for resp in active_responsibilities(profile):
            scope = set(resp.get("scope", []))
            self.scope.update(scope)
            for module in registry["signals"][resp["signal"]]["modules"]:
                self.module_scopes.setdefault(module, set()).update(scope)
        self.owned_ids = {r["id"] for r in records if r["owner"] == identity}
        self.approved = approved_proposals(self.by_id)
        self._reach = {}
        self._assign = {}

    def of_kind(self, kind):
        return [r for r in self.records if r["kind"] == kind]

    def reachable(self, record_id):
        if record_id not in self._reach:
            self._reach[record_id] = reachable(self.by_id, record_id)
        return self._reach[record_id]

    def assignments(self, record_id):
        """What a record rolls up to through supports and about links (cached)."""
        if record_id not in self._assign:
            self._assign[record_id] = reachable(self.by_id, record_id, ("supports", "about"))
        return self._assign[record_id]

    def in_scope(self, record, module, flag=True):
        """Is this record this person's business in this module?

        flag=False asks only whether to list it: a person's own records are
        always listed. Flags and next steps (flag=True) follow the scope of the
        responsibility that selected the module.
        """
        if not flag and record["owner"] == self.identity:
            return True
        # A dependency can affect another team without transferring ownership
        # of that team's release. Use the module's own assignment links first.
        # Unscoped modules fall back to personal work. The change feed spans roles.
        if not self.spans.get(module) and self.scope:
            scope = self.module_scopes.get(module, set())
            if not scope:
                return record["owner"] == self.identity
            if record["id"] in scope:
                return True
            assignments = self.assignments(record["id"])
            if assignments & scope:
                return True
            if assignments or record["id"] in self.scope:
                return False
            return record["owner"] == self.identity or bool(depends_closure(self.by_id, record["id"]) & scope)

        if record["owner"] == self.identity or record["id"] in self.scope:
            return True
        reach = self.reachable(record["id"])
        return bool(reach & self.scope) or bool(reach & self.owned_ids)

    def upstream_of_mine(self):
        """Everything my unfinished work depends on, however far back."""
        return {ref for r in self.records if r["owner"] == self.identity and is_live(r)
                for ref in depends_closure(self.by_id, r["id"])}

    def depends_on_mine(self, record_id):
        return bool(depends_closure(self.by_id, record_id) & self.owned_ids)

    def shadows_my_record(self, record):
        """A shared copy of one of my own records, already shown in full."""
        source = record.get("source", {}).get("id", "")
        original = self.by_id.get(source[len("record:"):]) if source.startswith("record:") else None
        return original is not None and original["owner"] == self.identity and record["owner"] == self.identity

    def open_conflicts(self):
        return [r for r in self.of_kind("conflict") if r["status"] == "open"]

    def at_risk_commitments(self):
        """{promise id: the work that makes it late}, for live promises with an open conflict."""
        found = {}
        for conflict in self.open_conflicts():
            for ref in conflict.get("about", []):
                record = self.by_id.get(ref)
                if record is not None and is_promise(record) and is_live(record):
                    found.setdefault(ref, set()).update(conflict.get("data", {}).get("blocking", []))
        return found
