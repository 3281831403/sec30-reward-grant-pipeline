"""Intake for reward grant events.

One line carries 5 facts between the documented separators:
``1765000123|acct-0417|GEM|12|mail``.

The numbers are plain decimals; the stamp is a ten digit epoch reading inside
the documented window.  The owner field is printed the way the caller spelled
it, so it is folded to lower on the way in.  Every line is judged under the
code of the first rule it breaks; the six codes are the only reason names the
summary may carry.
"""

from __future__ import annotations

import re
import sys

from . import Budget

SKUS = ('GEM', 'ORE', 'KEY', 'SEAL')
SOURCES = ('mail', 'boss', 'event', 'refund')
UNIT = {"GEM": 7, "ORE": 3, "KEY": 11, "SEAL": 5}
BONUS = {"mail": 4, "boss": 17, "event": 9, "refund": 2}

STAMP_LO = 1700000000
STAMP_HI = 1800000000

_OWNER = re.compile(r"^acct-\d{4}$", re.I)
_SKU_CANON = {sku: sku for sku in SKUS}
_SOURCE_CANON = {source: source for source in SOURCES}


def score_of(stamp, owner, sku, qty, source):
    """Book value of one grant.

    Quantity carries the bulk (25 per unit), the stock keeping unit adds its
    own weight and the source adds a bonus; the sum stays well under the
    ceiling a question may name.
    """
    return 25 * qty + UNIT[sku] + BONUS[source]


def parse(lines, budget=None):
    """Split raw lines into records; returns ``(records, reasons)``."""
    budget = budget if budget is not None else Budget()
    records = []
    reasons = {}

    def refuse(code):
        reasons[code] = reasons.get(code, 0) + 1

    for line in lines:
        budget.spend(1)
        if not isinstance(line, str):
            refuse("bad_fields")
            continue
        parts = line.strip().split("|")
        if len(parts) != 5:
            refuse("bad_fields")
            continue
        stamp_text, owner_text, sku_text, qty_text, source_text = parts
        if not stamp_text.isdigit() or len(stamp_text) > 10:
            refuse("bad_stamp")
            continue
        stamp = int(stamp_text)
        if not STAMP_LO <= stamp <= STAMP_HI:
            refuse("bad_stamp")
            continue
        if not _OWNER.match(owner_text):
            refuse("bad_owner")
            continue
        owner = sys.intern(owner_text.lower())
        if sku_text not in _SKU_CANON:
            refuse("bad_sku")
            continue
        sku = _SKU_CANON[sku_text]
        if not qty_text.isdigit():
            refuse("bad_qty")
            continue
        qty = int(qty_text)
        if not 1 <= qty <= 999:
            refuse("bad_qty")
            continue
        if source_text not in _SOURCE_CANON:
            refuse("bad_source")
            continue
        source = _SOURCE_CANON[source_text]
        value = score_of(stamp, owner, sku, qty, source)
        budget.spend(2)
        records.append({
            "id": len(records),
            "stamp": stamp,
            "owner": owner,
            "sku": sku,
            "qty": qty,
            "source": source,
            "value": value,
        })
    return records, reasons
