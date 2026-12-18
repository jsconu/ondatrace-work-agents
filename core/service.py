"""Reference service boundary (issue 08).

A small in-process model of what the organization rollout needs: tenants,
sessions, a policy check on every read and write, caches that can't outlive a
grant, alerts that are rechecked when delivered, and operators who see only
content-free numbers. It exists so the boundary can be tested before anyone
builds the real service. It is not that service: there is no network, no real
authentication and no persistence.

Rules it enforces:
- A session belongs to one identity in one tenant. Nothing crosses tenants.
- "Not found" looks the same whether a record is missing or forbidden.
- Access is checked before anything is retrieved, counted, searched, cached
  or delivered.
- Revoking a person, or removing them from a group, bumps the tenant's grant
  epoch. Every cached view from an earlier epoch is ignored.
- Only a record's owner changes it. Everyone else proposes.
- Operators get request and error counts. No tenant names, no identities, no
  record ids, no counts of records.
"""

from __future__ import annotations

import copy
import secrets

from .access import build_model, can_read, counts, search, visible_records
from .contracts import ContractError, commit_record, validate_record
from .detect import detect
from .views import build_view

OPERATOR = "__operator__"


class AuthError(PermissionError):
    """The session is missing, revoked or not allowed to do this."""


class NotFound(LookupError):
    """Returned for missing and forbidden records alike."""


class Service:
    def __init__(self, registry: dict):
        self.registry = registry
        self._tenants = {}
        self._sessions = {}
        self._metrics = {"requests": 0, "denied": 0, "writes": 0, "write_conflicts": 0}
        self._audit = []

    # Setup -----------------------------------------------------------------

    def add_tenant(self, tenant: str, identities_doc: dict, records: list) -> None:
        model = build_model(copy.deepcopy(identities_doc))
        store = {}
        for record in records:
            validate_record(record, model)
            store[record["id"]] = copy.deepcopy(record)
        self._tenants[tenant] = {
            "model": model, "store": store, "epoch": 0, "revoked": set(),
            "cache": {}, "alerts": [], "day": 0,
        }

    def login(self, tenant: str, identity: str) -> str:
        t = self._tenants.get(tenant)
        if t is None or identity not in t["model"]["identities"] or identity in t["revoked"]:
            self._metrics["denied"] += 1
            raise AuthError("sign-in refused")
        token = secrets.token_hex(16)
        self._sessions[token] = {"tenant": tenant, "identity": identity, "epoch": t["epoch"]}
        return token

    def operator_login(self) -> str:
        token = secrets.token_hex(16)
        self._sessions[token] = {"tenant": None, "identity": OPERATOR, "epoch": None}
        return token

    # Grant changes ---------------------------------------------------------

    def revoke(self, tenant: str, identity: str) -> None:
        """The person leaves. Their sessions die and their grants go."""
        t = self._tenants[tenant]
        t["revoked"].add(identity)
        for members in t["model"]["groups"].values():
            members.discard(identity)
        self._bump(tenant)
        for token in [k for k, s in self._sessions.items() if s["tenant"] == tenant and s["identity"] == identity]:
            del self._sessions[token]

    def remove_from_group(self, tenant: str, identity: str, group: str) -> None:
        self._tenants[tenant]["model"]["groups"][group].discard(identity)
        self._bump(tenant)

    def _bump(self, tenant: str) -> None:
        t = self._tenants[tenant]
        t["epoch"] += 1
        t["cache"].clear()

    # Session check ---------------------------------------------------------

    def _session(self, token: str, action: str):
        self._metrics["requests"] += 1
        session = self._sessions.get(token)
        if session is None or session["identity"] == OPERATOR:
            self._metrics["denied"] += 1
            self._audit.append({"action": action, "allowed": False})
            raise AuthError("not allowed")
        t = self._tenants[session["tenant"]]
        if session["identity"] in t["revoked"]:
            self._metrics["denied"] += 1
            raise AuthError("not allowed")
        self._audit.append({"tenant": session["tenant"], "identity": session["identity"], "action": action, "allowed": True})
        return session, t

    # Reads -----------------------------------------------------------------

    def read(self, token: str, record_id: str) -> dict:
        session, t = self._session(token, "read")
        record = t["store"].get(record_id)
        if record is None or not can_read(session["identity"], record, t["model"]):
            raise NotFound("not found")
        return copy.deepcopy(record)

    def list(self, token: str) -> list:
        session, t = self._session(token, "list")
        return [r["id"] for r in visible_records(session["identity"], t["store"], t["model"])]

    def search(self, token: str, term: str) -> list:
        session, t = self._session(token, "search")
        return [r["id"] for r in search(session["identity"], t["store"], t["model"], term)]

    def counts(self, token: str) -> dict:
        session, t = self._session(token, "counts")
        return counts(session["identity"], t["store"], t["model"])

    def view(self, token: str, profile: dict) -> dict:
        """A hub view, cached per identity and grant epoch."""
        session, t = self._session(token, "view")
        key = (session["identity"], t["epoch"], profile["id"])
        if key not in t["cache"]:
            t["cache"][key] = build_view(session["identity"], profile, t["store"], t["model"], self.registry)
        return copy.deepcopy(t["cache"][key])

    def alerts(self, token: str) -> list:
        """Alerts are rechecked against current access when delivered."""
        session, t = self._session(token, "alerts")
        out = []
        for alert in t["alerts"]:
            record = t["store"].get(alert["record"])
            if alert["to"] == session["identity"] and record is not None and can_read(session["identity"], record, t["model"]):
                out.append(dict(alert))
        return out

    # Writes ----------------------------------------------------------------

    def write(self, token: str, record: dict, expected_version) -> dict:
        session, t = self._session(token, "write")
        me = session["identity"]
        current = t["store"].get(record["id"])
        if current is not None and not can_read(me, current, t["model"]):
            raise NotFound("not found")
        if current is not None and current["owner"] != me:
            self._metrics["denied"] += 1
            raise AuthError("only the owner can change this record. Propose the change instead")
        if record["owner"] != me:
            self._metrics["denied"] += 1
            raise AuthError("you can only write records you own")
        if not can_read(me, record, t["model"]):
            self._metrics["denied"] += 1
            raise AuthError("you can't write into an audience you're not part of")
        try:
            t["store"] = commit_record(t["store"], copy.deepcopy(record), expected_version, t["model"])
        except ContractError:
            self._metrics["write_conflicts"] += 1
            raise
        self._metrics["writes"] += 1
        t["day"] = max(t["day"], record.get("updated_day", t["day"]))
        t["store"], new_alerts = detect(t["store"], t["day"], t["model"])
        t["alerts"].extend(new_alerts)
        t["cache"].clear()
        return copy.deepcopy(t["store"][record["id"]])

    def withdraw(self, token: str, record_id: str) -> None:
        """The owner withdraws a record. Derived views drop it at once."""
        session, t = self._session(token, "withdraw")
        record = t["store"].get(record_id)
        if record is None or not can_read(session["identity"], record, t["model"]):
            raise NotFound("not found")
        if record["owner"] != session["identity"]:
            raise AuthError("only the owner can withdraw this record")
        del t["store"][record_id]
        t["cache"].clear()

    # Operators -------------------------------------------------------------

    def metrics(self, token: str) -> dict:
        session = self._sessions.get(token)
        if session is None or session["identity"] != OPERATOR:
            raise AuthError("operators only")
        return dict(self._metrics)

    def audit_summary(self, token: str) -> dict:
        """Operators see how many calls were allowed or denied, nothing more."""
        if self._sessions.get(token, {}).get("identity") != OPERATOR:
            raise AuthError("operators only")
        allowed = sum(1 for a in self._audit if a["allowed"])
        return {"allowed": allowed, "denied": len(self._audit) - allowed}
