"""Print the current value of every counted target next to its threshold.

Run from the repository root::

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold, verdict.
The last line repeats the readings in machine readable form.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from grantbook import Budget, index, pipeline  # noqa: E402

NAME = "sec30-reward-grant-pipeline"
CORPUS = 360
BAD = 20
QUERIES = 32
CAPACITY = 8

LARGE_CORPUS = 3600
LARGE_BAD = 200
LARGE_QUERIES = 320

ACC_MIN = 0.95
QOPS_MAX = 266
QOPS_ONE_MAX = 92
WARM_RATIO_MAX = 0.05
BYTES_MAX = 20129
BUILD_MAX = 1806
LARGE_QOPS_MAX = 2876
LARGE_MEM_MAX = 2212110
ACCEPTED = 340
LARGE_ACCEPTED = 3400

CAPACITIES = (0, 2, 4, 6)

OWNERS = ('acct-0417', 'acct-0523', 'acct-0688', 'acct-0731', 'acct-0806', 'acct-0912', 'acct-1044', 'acct-1177')
BUCKETS = OWNERS  # the buckets a question may name
FLOORS = (0, 4000, 9000, 15000)
TAKE_MAX = 40
SKUS = ("GEM", "ORE", "KEY", "SEAL")
SOURCES = ("mail", "boss", "event", "refund")
UNIT = {"GEM": 7, "ORE": 3, "KEY": 11, "SEAL": 5}
BONUS = {"mail": 4, "boss": 17, "event": 9, "refund": 2}


BAD_LINES = [
    'no-pipes-here',
    '1765000123|acct-0417|GEM|12',
    '1765000123|acct-0417|GEM|12|mail|extra',
    '176500012|acct-0417|GEM|12|mail',
    '1950000123|acct-0417|GEM|12|mail',
    '17650x0123|acct-0417|GEM|12|mail',
    '1765000123|acct-417|GEM|12|mail',
    '1765000123|acct-0417X|GEM|12|mail',
    '1765000123|acct-0417|gem|12|mail',
    '1765000123|acct-0417|GEMS|12|mail',
    '1765000123|acct-0417|GEM|0|mail',
    '1765000123|acct-0417|GEM|1000|mail',
    '1765000123|acct-0417|GEM|12|shop',
    '1765000123|acct-0417|GEM|twelve|mail',
    '1765000123|acct-0417|GEM|12|',
    '1765000123|acct-0417|GEM|-5|mail',
    '1765000123||GEM|12|mail',
    '1765000123|acct-0417|GEM|12|Mail',
    '1765000123|acct-0417|GEM||mail',
    '1765000123|acct-0417|GEM| 12|mail',
]

MALFORMED = BAD_LINES * 2

_OWNER = re.compile(r"^acct-\d{4}$", re.I)

FIELDS = ('id', 'stamp', 'owner', 'sku', 'qty', 'source', 'value')

EXPECTED_FIELDS = {
    "granted",
    "denied",
    "deny_reasons",
    "grants",
    "owners",
    "lookups",
    "lines",
    "store_hits",
    "store_misses",
    "top_sources",
    "revision",
}

CODES = ('bad_fields', 'bad_stamp', 'bad_owner', 'bad_sku', 'bad_qty', 'bad_source')


def make_lines(seed, n):
    """Deterministic batch of well formed 奖励发放台账 records."""
    rng = random.Random(seed)

    def vary(text, lower=True):
        if rng.random() < 0.10:
            return text.lower() if lower else text.upper()
        return text

    stamp = 1765000000
    out = []
    for _ in range(n):
        stamp += rng.randint(1, 7)
        out.append("%s|%s|%s|%s|%s" % (str(stamp), vary(rng.choice(OWNERS), False), rng.choice(SKUS), str(rng.randint(1, 999)), rng.choice(SOURCES)))
    return out


def bad_lines():
    """Broken lines spread over the six refusal codes."""
    return list(BAD_LINES)


def batch_with_rejects(seed, total, broken):
    """A batch of ``total`` lines that carries ``broken`` broken ones."""
    good = make_lines(seed, total - broken)
    half = len(good) // 2
    noisy = bad_lines() * (broken // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def case_variant(seed, n):
    """The batch with the bucket field spelled the other way."""
    out = []
    for line in make_lines(seed, n):
        parts = line.split("|")
        parts[1] = parts[1].upper()
        out.append("|".join(parts))
    return out


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) != 5:
            continue
        stamp, owner, sku, qty, source = parts
        if not (stamp.isdigit() and len(stamp) <= 10):
            continue
        stamp = int(stamp)
        if not 1700000000 <= stamp <= 1800000000:
            continue
        owner = owner.lower()
        if not _OWNER.match(owner):
            continue
        if sku not in SKUS:
            continue
        if not (qty.isdigit()):
            continue
        qty = int(qty)
        if not 1 <= qty <= 999:
            continue
        if source not in SOURCES:
            continue
        value = 25 * qty + UNIT[sku] + BONUS[source]
        records.append({
            "id": len(records),
            "stamp": stamp,
            "owner": owner,
            "sku": sku,
            "qty": qty,
            "source": source,
            "value": value,
        })
    return records


def sort_key(row):
    return (-row['value'], row['stamp'], row['id'])


def reference_hits(records, spec):
    hits = [
        {name: row[name] for name in FIELDS}
        for row in records
        if row["owner"] == spec["owner"]
        and row["value"] >= spec["min_value"]
    ]
    hits.sort(key=sort_key)
    return hits[: spec["page"]]


def spec_at(bucket, bound, take):
    return {"owner": bucket, "min_value": bound, "page": take}


def make_specs(seed, n, take=5):
    rng = random.Random(seed)
    return [spec_at(rng.choice(BUCKETS), rng.choice(FLOORS), take)
            for _ in range(n)]


def f1(got, want):
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["id"] for hit in hits]


BAD_SPECS = [
    "not a question",
    None,
    17,
    {},
    {"owner": BUCKETS[0], "min_value": FLOORS[1]},
    {"owner": BUCKETS[0], "min_value": FLOORS[1], "page": 5, "extra": 1},
    {"owner": "", "min_value": FLOORS[1], "page": 5},
    {"owner": "nope", "min_value": FLOORS[1], "page": 5},
    {"owner": BUCKETS[0], "min_value": FLOORS[1], "page": 0},
    {"owner": BUCKETS[0], "min_value": FLOORS[1], "page": TAKE_MAX + 1},
    {"owner": BUCKETS[0], "min_value": -1, "page": 5},
    {"owner": BUCKETS[0], "min_value": 26001, "page": 5},
    {"owner": BUCKETS[0], "min_value": True, "page": 5},
    {"owner": BUCKETS[0], "min_value": FLOORS[1], "page": True},
    {"owner": 7, "min_value": FLOORS[1], "page": 5},
]



def rows():
    out = []
    lines = batch_with_rejects(21, CORPUS, BAD)
    reference = parse_reference(lines)

    budget = Budget()
    state = pipeline.build(lines, capacity=CAPACITY, budget=budget)
    out.append(("intake units", budget.units, "<=", BUILD_MAX))
    report = pipeline.summarize(state)
    out.append(("accepted lines", report.get("granted", -1), "==", ACCEPTED))
    out.append(("payload bytes", len(index.serialize(state["index"])), "<=", BYTES_MAX))

    asked = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(31, QUERIES):
        scores.append(f1(pipeline.search(asked, spec)["hits"],
                         reference_hits(reference, spec)))
    out.append(("mean overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN))
    out.append(("question units", asked["budget"].units, "<=", QOPS_MAX))

    tight = pipeline.build(lines, capacity=CAPACITY)
    for spec in make_specs(32, QUERIES, take=1):
        pipeline.search(tight, spec)
    out.append(("take1 units", tight["budget"].units, "<=", QOPS_ONE_MAX))

    warm = pipeline.build(lines, capacity=CAPACITY)
    specs = [spec_at(BUCKETS[i % 3], FLOORS[i % 4], 5) for i in range(8)]
    before = warm["budget"].units
    first = [pipeline.search(warm, spec)["hits"] for spec in specs]
    first_cost = warm["budget"].units - before
    before = warm["budget"].units
    second = [pipeline.search(warm, spec)["hits"] for spec in specs]
    second_cost = warm["budget"].units - before
    out.append(("warm ratio", round(0.0 if not first_cost else second_cost / first_cost, 3),
                "<=", WARM_RATIO_MAX))
    wrong = sum(1 for spec, hits in zip(specs, second)
                if ids(hits) != ids(reference_hits(reference, spec)))
    out.append(("warm mismatch", wrong + (0 if first == second else 1), "==", 0))

    large_lines = batch_with_rejects(71, LARGE_CORPUS, LARGE_BAD)
    large_reference = parse_reference(large_lines)
    large = pipeline.build(large_lines, capacity=CAPACITY)
    large_scores = []
    for spec in make_specs(201, LARGE_QUERIES):
        large_scores.append(f1(pipeline.search(large, spec)["hits"],
                               reference_hits(large_reference, spec)))
    out.append(("tenfold overlap",
                round(sum(large_scores) / len(large_scores), 4), ">=", ACC_MIN))
    out.append(("tenfold units", large["budget"].units, "<=", LARGE_QOPS_MAX))

    memory_lines = batch_with_rejects(72, LARGE_CORPUS, LARGE_BAD)
    gc.collect()
    tracemalloc.start()
    memory_state = pipeline.build(memory_lines, capacity=CAPACITY)
    for spec in make_specs(202, 100):
        pipeline.search(memory_state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    out.append(("tenfold peak", peak, "<=", LARGE_MEM_MAX))

    faulty = pipeline.build(bad_lines())
    out.append(("faulty refused", pipeline.summarize(faulty).get("denied", -1),
                "==", BAD))

    probe = pipeline.build(make_lines(22, 80), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS[:12]:
        try:
            if pipeline.search(probe, spec).get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    out.append(("invalid accepted", leaked, "==", 0))

    one = pipeline.build(make_lines(23, CORPUS), capacity=CAPACITY)
    two = pipeline.build(make_lines(23, CORPUS), capacity=CAPACITY)
    out.append(("same payload",
                1 if index.serialize(one["index"]) == index.serialize(two["index"]) else 0,
                "==", 1))
    out.append(("same summary", 1 if pipeline.text(one) == pipeline.text(two) else 0,
                "==", 1))
    out.append(("summary keys", len(pipeline.summarize(one)), "==", 11))
    return out


def main():
    print("%-22s %14s   %-12s %s" % ("target", "value", "threshold", "verdict"))
    failures = 0
    try:
        measured = rows()
    except Exception as exc:  # pragma: no cover - the shipped build can raise
        print("measurement failed: %r" % (exc,))
        return 1
    metrics = {}
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        print("%-22s %14s   %-12s %s" % (name, value, op + " " + str(limit),
                                         "PASS" if ok else "FAIL"))
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
