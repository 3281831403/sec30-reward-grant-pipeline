"""Run summary.

The summary carries the fixed eleven documented columns: intake totals and
the six refusal counts, the ledger account count, question and store
counters, the raw line count, the three busiest sources and the schema
revision.  Nothing in it depends on the wall clock, so the same batch renders
the same text every time.  The text form is the same document with sorted
keys.
"""

from __future__ import annotations

import json

from . import __version__

TOP_N = 3


def _top_sources(index_obj):
    """The three sources with the most accepted grants; name breaks ties."""
    counts = {}
    for record in index_obj["records"]:
        source = record["source"]
        counts[source] = counts.get(source, 0) + 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [source for source, count in ranked[:TOP_N] if count > 0]


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]
    cache = state["cache"]
    reasons = stats.get("reject_reasons", {}) or {}
    accepted = int(stats.get("accepted", 0))
    rejected = int(stats.get("rejected", sum(int(count) for count in reasons.values())))
    lookups = int(stats.get("lookups", stats.get("requests", 0)))
    return {
        "granted": accepted,
        "denied": rejected,
        "deny_reasons": {code: int(reasons[code]) for code in sorted(reasons)},
        "grants": accepted,
        "owners": len(state["index"]["postings"]),
        "lookups": lookups,
        "lines": int(stats.get("seen", 0)),
        "store_hits": int(cache.hits),
        "store_misses": int(cache.misses),
        "top_sources": _top_sources(state["index"]),
        "revision": str(__version__),
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1, sort_keys=True)
