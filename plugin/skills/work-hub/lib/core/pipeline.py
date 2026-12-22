"""The one write-then-detect step every caller shares.

Replay, the reference service and the workspace all do the same thing: apply
some writes with version checks, then run detection once. This is that step,
so version rules, idempotence and detection stay in one place.
"""

from __future__ import annotations

from .contracts import write_record
from .detect import detect


def apply(store: dict, writes, day: int, model: dict, org=None, today=None, detection=True):
    """writes: [(record, base_version)]. Returns (store, created ids, alerts).

    base_version is the version the writer last saw (None for a new record).
    A write identical to what's stored changes nothing.
    """
    before = set(store)
    for record, base_version in writes:
        store, _ = write_record(store, record, model, base_version=base_version)
    alerts = []
    if detection:
        store, alerts = detect(store, day, model, today=today, org=org)
    return store, sorted(set(store) - before), alerts
