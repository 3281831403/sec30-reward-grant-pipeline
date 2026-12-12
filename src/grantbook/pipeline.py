"""End to end wiring for one run.

``build`` turns a batch of raw lines into the state every later call works
against; ``search`` answers one question; ``summarize`` and ``text`` expose the
run summary.  A refused question is rejected by the strict checker before the
query stage, so it cannot move a counter, warm the store or spend units.
"""

from __future__ import annotations

from . import Budget
from .cache import Cache
from . import index as index_mod
from . import ingest as ingest_mod
from . import query as query_mod
from . import report as report_mod

DEFAULT_CAPACITY = 6


def build(lines, capacity=DEFAULT_CAPACITY, budget=None):
    """Build the state for a batch of raw lines."""
    budget = Budget() if budget is None else budget
    records, reasons = ingest_mod.parse(lines, budget)
    index_obj = index_mod.build(records, budget)
    cap = max(0, int(capacity))
    return {
        "capacity": cap,
        "records": records,
        "index": index_obj,
        "cache": Cache(cap),
        "budget": Budget(),
        "stats": {
            "seen": len(lines),
            "accepted": len(records),
            "rejected": sum(reasons.values()),
            "reject_reasons": reasons,
            "requests": 0,
            "lookups": 0,
            "hits": 0,
        },
    }


def search(state, spec):
    """Answer one question; ``{"ok": bool, "reason": str, "hits": [...]}``."""
    ok, reason = query_mod.check(spec)
    if not ok:
        return {"ok": False, "reason": reason, "hits": []}
    hits = query_mod.run(state["index"], state["cache"], spec, state["budget"])
    stats = state["stats"]
    stats["requests"] += 1
    stats["lookups"] += 1
    stats["hits"] += len(hits)
    return {"ok": True, "reason": "", "hits": hits}


def summarize(state):
    """Return the run summary for a state."""
    return report_mod.build(state)


def text(state):
    """Return the rendered run summary for a state."""
    return report_mod.render(report_mod.build(state))
