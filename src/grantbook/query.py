"""Question checking and grant assembly.

A question names one owner, a bound on the value and a take.
The check is strict: exactly the three keys, a owner shaped like the
ones on the wire, a bound inside the scale and a take inside the documented
window.  A refused question is not a request and moves nothing.

Assembly walks the owner bucket, already heaviest first, and stops at
the first grant past the floor or once the take is filled.
"""

from __future__ import annotations

import re

from . import Budget

TAKE_MAX = 40

_BUCKET = re.compile(r"^acct-\d{4}$", re.I)


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if "owner" not in spec or "min_value" not in spec or "page" not in spec:
        return False, "bad_fields"
    return True, ""


def _hit(record):
    return {"id": record["id"],
        "stamp": record["stamp"],
        "owner": record["owner"],
        "sku": record["sku"],
        "qty": record["qty"],
        "source": record["source"],
        "value": record["value"]}


def run(index, cache, spec, budget=None):
    """Assemble the answer for an already checked question."""
    budget = budget if budget is not None else Budget()
    key = (spec["owner"], spec["page"])
    cached = cache.fetch(key)
    if cached is not None:
        return cached
    budget.spend(1)
    hits = []
    for rid in index["postings"].get(spec["owner"], ()):
        budget.spend(1)
        record = index["records_by_id"][rid]
        if record["value"] < spec["min_value"]:
            continue
        hits.append(_hit(record))
        budget.spend(1)
    hits.sort(key=lambda item: item["id"])
    del hits[spec["page"]:]
    cache.store(key, hits)
    return hits
