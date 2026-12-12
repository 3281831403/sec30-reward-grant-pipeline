"""Question checking and grant assembly.

A question names one owner, a bound on the book value and a take.  The check
is strict: exactly the three documented keys, an owner shaped like the ones on
the wire, a bound inside the scale and a take inside the documented window.
A refused question never reaches the assembly stage, so it moves no counter
and warms no entry.

Assembly walks the owner bucket, which is already heaviest first, and stops
as soon as the take is filled or the first grant falls past the floor.
"""

from __future__ import annotations

import re

from . import Budget

TAKE_MAX = 40
BOUND_MIN = 0
BOUND_MAX = 26000
TAKE_MIN = 1

_BUCKET = re.compile(r"^acct-\d{4}$", re.I)
_SPEC_KEYS = frozenset(("owner", "min_value", "page"))
_HIT_KEYS = ("id", "stamp", "owner", "sku", "qty", "source", "value")


def check(spec):
    """Return ``(ok, reason)`` for a question without touching any state."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if frozenset(spec.keys()) != _SPEC_KEYS:
        return False, "bad_fields"
    owner = spec["owner"]
    bound = spec["min_value"]
    page = spec["page"]
    if not isinstance(owner, str) or not _BUCKET.match(owner):
        return False, "bad_owner"
    if isinstance(bound, bool) or not isinstance(bound, int):
        return False, "bad_bound"
    if not BOUND_MIN <= bound <= BOUND_MAX:
        return False, "bad_bound"
    if isinstance(page, bool) or not isinstance(page, int):
        return False, "bad_page"
    if not TAKE_MIN <= page <= TAKE_MAX:
        return False, "bad_page"
    return True, ""


def spec_key(spec):
    """The cache key: the complete question, owner folded to the ledger
    spelling."""
    return (spec["owner"].lower(), int(spec["min_value"]), int(spec["page"]))


def _hit(record):
    return {name: record[name] for name in _HIT_KEYS}


def run(index, cache, spec, budget=None):
    """Assemble the answer for an already checked question."""
    budget = budget if budget is not None else Budget()
    key = spec_key(spec)
    cached = cache.fetch(key)
    if cached is not None:
        return cached

    owner, floor, take = key
    hits = []
    for rid in index["postings"].get(owner, ()):
        budget.spend(1)  # one unit per posting touched on the ranked walk
        record = index["records_by_id"][rid]
        if record["value"] < floor:
            # Buckets are ordered by descending value; every later row is
            # no heavier than this one.
            break
        hits.append(_hit(record))
        budget.spend(1)  # one unit per assembled hit
        if len(hits) >= take:
            break
    cache.store(key, hits)
    return hits
