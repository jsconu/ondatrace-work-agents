"""Recognize the same initiative described in different words.

Teams name the same thing differently: "SSO for the portal", "Portal single
sign-on", "Customer login (SAML)". This module scores how alike two records
are and suggests possible matches. It only ever suggests. A person confirms a
match by linking the records; nothing here merges or rewrites anything.

Scoring is deliberately plain and explainable: normalize words, expand known
synonyms and acronyms, then compare the sets of terms. Every suggestion says
which terms the two records share.
"""

from __future__ import annotations

import re

STOPWORDS = {
    "a", "an", "and", "the", "for", "of", "to", "in", "on", "by", "with", "our", "new", "phase",
    "project", "initiative", "work", "team", "v1", "v2", "is", "be", "at", "from", "this", "that",
}

# Each group lists terms that mean the same thing. The first term is the canonical one.
SYNONYM_GROUPS = [
    ["sso", "single sign-on", "single sign on", "signon", "saml"],
    ["login", "log in", "sign-in", "sign in"],
    ["auth", "authentication", "authn"],
    ["migration", "migrate", "cutover", "conversion"],
    ["portal", "customer portal", "client portal"],
    ["billing", "invoicing", "invoice"],
    ["implementation", "onboarding"],
    ["api", "integration", "integrations", "endpoint"],
    ["report", "reporting", "reports"],
    ["dashboard", "dashboards"],
    ["payroll", "pay run", "payrun"],
]


def _phrase_map():
    mapping = {}
    for group in SYNONYM_GROUPS:
        for term in group:
            mapping[term] = group[0]
    return mapping


PHRASES = _phrase_map()


def _stem(word):
    for suffix in ("ations", "ation", "ings", "ing", "ed", "es", "s"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def terms(text: str) -> set:
    """Canonical terms in a piece of text."""
    lowered = text.lower()
    found = set()
    for phrase in sorted(PHRASES, key=len, reverse=True):
        pattern = r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])"
        if re.search(pattern, lowered):
            found.add(PHRASES[phrase])
            lowered = re.sub(pattern, " ", lowered)
    for word in re.findall(r"[a-z0-9]+", lowered):
        if word not in STOPWORDS and len(word) > 1:
            found.add(PHRASES.get(word, _stem(word)))
    return found


def similarity(a: str, b: str):
    """(score from 0 to 1, shared terms)."""
    ta, tb = terms(a), terms(b)
    if not ta or not tb:
        return 0.0, set()
    shared = ta & tb
    return len(shared) / len(ta | tb), shared


def _linked(a: dict, b: dict) -> bool:
    fields = ("depends_on", "supports", "about", "evidence")
    return any(b["id"] in a.get(f, []) or a["id"] in b.get(f, []) for f in fields) \
        or b["id"] in a.get("data", {}).get("same_as", []) or a["id"] in b.get("data", {}).get("same_as", [])


def suggest_matches(records, threshold=0.5, kinds=None, min_shared=2):
    """Pairs of records that may describe the same thing, best first.

    Skips pairs already linked, pairs a person marked as different
    (data.not_same_as), records of different kinds, and pairs that share
    fewer than min_shared terms (one common word is not a match).
    Returns [{"a", "b", "score", "shared"}].
    """
    items = sorted((r for r in records if kinds is None or r["kind"] in kinds), key=lambda r: r["id"])
    out = []
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if a["kind"] != b["kind"] or _linked(a, b):
                continue
            if b["id"] in a.get("data", {}).get("not_same_as", []) or a["id"] in b.get("data", {}).get("not_same_as", []):
                continue
            score, shared = similarity(a["summary"], b["summary"])
            if score >= threshold and len(shared) >= min_shared:
                out.append({"a": a["id"], "b": b["id"], "score": round(score, 2), "shared": sorted(shared)})
    return sorted(out, key=lambda m: (-m["score"], m["a"], m["b"]))
