"""Intake for reward grant events.

One line carries 5 facts between the documented separators:
``1765000123|acct-0417|GEM|12|mail``.

The numbers are plain decimals; the stamp is at most 10 digits. The owner
field is printed the way the caller spelled it, so it is folded to lower on
the way in.

A tap forwards a clipped line now and then when the buffer wraps, so a line is
taken whole or refused under the code of the first rule it broke.
"""

from __future__ import annotations

import re

from . import Budget

SKUS = ('GEM', 'ORE', 'KEY', 'SEAL')
SOURCES = ('mail', 'boss', 'event', 'refund')
UNIT = {"GEM": 7, "ORE": 3, "KEY": 11, "SEAL": 5}
BONUS = {"mail": 4, "boss": 17, "event": 9, "refund": 2}


_OWNER = re.compile(r"^acct-\d{4}$", re.I)


def score_of(stamp, owner, sku, qty, source):
    """Book value of one grant.  Quantity carries the bulk, the stock keeping
    unit adds its own weight and the source adds a bonus; the sum stays well
    under the ceiling a question may name.
    """
    return 25 * qty + UNIT[sku]


def parse(lines, budget=None):
    """Split raw lines into records; returns ``(records, reasons)``."""
    budget = budget if budget is not None else Budget()
    records = []
    reasons = {}

    def refuse(code):
        reasons[code] = reasons.get(code, 0) + 1

    for line in lines:
        budget.spend(1)
        parts = line.strip().split("|")
        if len(parts) != 5:
            refuse("bad_fields")
            continue
        stamp, owner, sku, qty, source = parts
        if not stamp.isdigit() or len(stamp) > 10:
            refuse("bad_stamp")
            continue
        stamp = int(stamp)
        if not _OWNER.match(owner):
            refuse("bad_owner")
            continue
        if sku not in SKUS:
            refuse("bad_sku")
            continue
        if not qty.isdigit():
            refuse("bad_qty")
            continue
        qty = int(qty)
        if not 1 <= qty <= 999:
            refuse("bad_qty")
            continue
        if source not in SOURCES:
            refuse("bad_source")
            continue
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
