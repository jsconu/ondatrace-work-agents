"""Will this commitment hold? One answer, used everywhere.

A deadline or delivery is either a day number (fixtures) or an ISO date (real
use). They're only ever compared with their own kind. Detection asks
`blockers()` and writes the answer into the conflict record; views read the
conflict instead of working the answer out again, so a hub flag can't disagree
with the conflict behind it.
"""

from __future__ import annotations

from .graph import dependency_chain, latest_forecast

UNITS = {int: "full_delivery_day", str: "full_delivery_date"}


def deadline(commitment: dict):
    """Day number or ISO date the promise must hold by, or None."""
    data = commitment.get("data", {})
    for value in (data.get("full_delivery_day"), commitment.get("due_day"),
                  data.get("full_delivery_date"), commitment.get("due_date")):
        if value is not None:
            return value
    return None


def describe(value) -> str:
    """'day 14' for day numbers, the date itself for dates."""
    return f"day {value}" if isinstance(value, int) else str(value)


def finish_phrase(when, confirmed: bool) -> str:
    """How to say when work lands: 'Sprint ends day 22', 'Planned to finish 2027-02-20', 'Confirmed for day 18'."""
    if confirmed:
        return f"Confirmed for {describe(when)}"
    return f"Sprint ends {describe(when)}" if isinstance(when, int) else f"Planned to finish {describe(when)}"


def delivery(work: dict, forecast, like):
    """(when the work lands, confirmed?) in the same unit as `like`, or (None, confirmed)."""
    confirmed = forecast is not None and forecast["status"] == "confirmed"
    if confirmed:
        source = forecast.get("data", {})
        keys = ("full_delivery_day",) if isinstance(like, int) else ("full_delivery_date",)
    else:
        source = {**{k: work[k] for k in ("due_date",) if k in work}, **work.get("data", {})}
        keys = ("sprint_end_day",) if isinstance(like, int) else ("sprint_end_date", "due_date")
    for key in keys:
        value = source.get(key)
        if value is not None and type(value) is type(like):
            return value, confirmed
    return None, confirmed


def blockers(store: dict, commitment: dict) -> list:
    """Every work item, at any depth and through other commitments, that lands too late.

    Pass a store already cut down to what the commitment's readers can see.
    Each blocker: {"work", "forecast", "delivery", "confirmed"}. A promise whose
    owner forecasts a later date themselves is its own blocker, so "work" is
    then the promise.
    """
    due = deadline(commitment)
    if due is None:
        return []
    found = []
    own = latest_forecast(store, commitment["id"])
    expected = own.get("data", {}).get(UNITS[type(due)]) if own is not None else None
    if expected is not None and expected > due:
        found.append({"work": commitment, "forecast": own, "delivery": expected, "confirmed": False})
    for work_id in dependency_chain(store, commitment["id"]):
        work = store[work_id]
        forecast = latest_forecast(store, work_id)
        when, confirmed = delivery(work, forecast, due)
        if when is not None and when > due:
            found.append({"work": work, "forecast": forecast, "delivery": when, "confirmed": confirmed})
    return found
