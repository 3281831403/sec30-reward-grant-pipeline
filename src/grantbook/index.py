"""Owner postings over accepted records.

A question names one owner, so every grant is filed under the owner it names.
Each bucket is ordered heaviest first (value standing first, then stamp and
then the record key), so a reader can stop as soon as the take is filled or
the floor is crossed.

The payload is one compact, deterministic JSON document: rows are positional
arrays, string fields are pooled into per-column tables and consecutive
stamps are stored as deltas.  A sha-256 seal over the canonical body is the
fixed closing segment; dumping a decoded index reproduces the bytes one for
one.
"""

from __future__ import annotations

import hashlib
import json

from . import Budget

_MAGIC = "GB1"
_FIELDS = ('id', 'stamp', 'owner', 'sku', 'qty', 'source', 'value')
# Column order of the positional rows inside the payload (the record id is
# the row position and is therefore not repeated).
_ROW_FIELDS = ('stamp', 'owner', 'sku', 'qty', 'source', 'value')
_BODY_KEYS = ("m", "f", "o", "k", "s", "r", "p")


def bucket_of(record):
    """The owner one record belongs to."""
    return record["owner"]


def rank_key(record):
    """Ordering key: value descending, then stamp, then intake key."""
    return (-record["value"], record["stamp"], record["id"])


def build(records, budget=None):
    """File every grant under its owner; one unit per record and per filing."""
    budget = budget if budget is not None else Budget()
    postings = {}
    for record in records:
        budget.spend(1)
        bucket = bucket_of(record)
        budget.spend(1)
        postings.setdefault(bucket, []).append(record["id"])
    by_id = {record["id"]: record for record in records}
    for ids in postings.values():
        ids.sort(key=lambda rid: rank_key(by_id[rid]))
    return {
        "records": records,
        "records_by_id": by_id,
        "postings": postings,
        "vocab": sorted(postings),
    }


def _canonical_body(index):
    """The stable, sealable document body for an index."""
    records = index["records"]
    owners = sorted({record["owner"] for record in records})
    skus = sorted({record["sku"] for record in records})
    sources = sorted({record["source"] for record in records})
    owner_at = {name: pos for pos, name in enumerate(owners)}
    sku_at = {name: pos for pos, name in enumerate(skus)}
    source_at = {name: pos for pos, name in enumerate(sources)}

    rows = []
    previous_stamp = 0
    for record in records:
        stamp = int(record["stamp"])
        rows.append([
            stamp - previous_stamp,
            owner_at[record["owner"]],
            sku_at[record["sku"]],
            int(record["qty"]),
            source_at[record["source"]],
            int(record["value"]),
        ])
        previous_stamp = stamp

    postings = {
        bucket: [int(rid) for rid in ids]
        for bucket, ids in index["postings"].items()
    }
    return {
        "m": _MAGIC,
        "f": list(_ROW_FIELDS),
        "o": owners,
        "k": skus,
        "s": sources,
        "r": rows,
        "p": postings,
    }


def _dump(body):
    return json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")


def serialize(index):
    """Write the index out as deterministic bytes with a fixed closing seal."""
    body = _canonical_body(index)
    seal = hashlib.sha256(_dump(body)).hexdigest()
    payload = dict(body)
    payload["sig"] = seal
    return _dump(payload)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    try:
        payload = json.loads(bytes(data).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, TypeError):
        raise ValueError("damaged index payload")
    if not isinstance(payload, dict) or payload.get("m") != _MAGIC:
        raise ValueError("unknown index payload")
    try:
        owners = list(payload["o"])
        skus = list(payload["k"])
        sources = list(payload["s"])
        rows = payload["r"]
        raw_postings = payload["p"]
        seal = payload.get("sig")
    except (KeyError, TypeError):
        raise ValueError("unknown index payload")

    body = {key: payload[key] for key in _BODY_KEYS if key in payload}
    if seal is not None and hashlib.sha256(_dump(body)).hexdigest() != seal:
        raise ValueError("index seal mismatch")

    records = []
    stamp = 0
    for pos, row in enumerate(rows):
        delta, owner_pos, sku_pos, qty, source_pos, value = row
        stamp += int(delta)
        records.append({
            "id": pos,
            "stamp": stamp,
            "owner": owners[int(owner_pos)],
            "sku": skus[int(sku_pos)],
            "qty": int(qty),
            "source": sources[int(source_pos)],
            "value": int(value),
        })

    postings = {
        bucket: [int(rid) for rid in ids]
        for bucket, ids in raw_postings.items()
    }
    return {
        "records": records,
        "records_by_id": {record["id"]: record for record in records},
        "postings": postings,
        "vocab": sorted(postings),
    }
