"""Reward grant ledger.

Targets:
  accuracy      overlap against an independent reading, positions exact
  latency       question units, warm re-asks nearly free, tenfold scale
  payload       serialized bytes, round trip, stability
  intake        units for the base batch, no work for refused lines
  consistency   store, index and the reference agree at every capacity;
                a returned list belongs to its caller
  robustness    broken lines and malformed questions refused, no trace
  determinism   two runs over one batch render identical bytes and text
  observability the summary carries every documented column
"""

from __future__ import annotations

import json
import random
import re

from grantbook import pipeline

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



def test_batch_reports_clean_and_broken_lines():
    lines = make_lines(11, 46) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["granted"] == 46
    assert report["denied"] == BAD
    assert report["grants"] == 46
    assert sum(report["deny_reasons"].values()) == BAD


def test_hit_shape_and_ranking():
    lines = make_lines(12, 120)
    reference = parse_reference(lines)
    state = pipeline.build(lines)
    spec = spec_at(BUCKETS[0], FLOORS[0], 5)
    answer = pipeline.search(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    want = reference_hits(reference, spec)
    assert isinstance(hits, list)
    assert hits
    assert len(hits) <= 5
    for hit in hits:
        assert set(hit) == set(FIELDS)
        assert isinstance(hit["id"], int) and not isinstance(hit["id"], bool)
        assert hit["owner"] == BUCKETS[0]
    assert [sort_key(hit) for hit in hits] == [sort_key(hit) for hit in want]


def test_bound_narrows_the_bucket():
    lines = make_lines(13, 160)
    reference = parse_reference(lines)
    state = pipeline.build(lines)
    spec = spec_at(BUCKETS[1], FLOORS[2], 8)
    got = [hit["id"] for hit in pipeline.search(state, spec)["hits"]]
    want = [hit["id"] for hit in reference_hits(reference, spec)]
    assert got == want
    assert all(hit["value"] >= FLOORS[2]
               for hit in pipeline.search(state, spec)["hits"])


def test_broken_lines_stay_out_of_the_payload():
    good = make_lines(14, 24)
    lines = good[:12] + bad_lines() + good[12:]
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["granted"] == 24
    assert report["denied"] == BAD
    assert report["grants"] == 24


def test_summary_column_set():
    lines = make_lines(15, 40)
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["revision"] == "1"
    assert report["granted"] == 40
    assert isinstance(report["top_sources"], list)
    assert len(report["top_sources"]) <= 3
    rendered = pipeline.text(state)
    assert json.loads(rendered)["granted"] == 40
