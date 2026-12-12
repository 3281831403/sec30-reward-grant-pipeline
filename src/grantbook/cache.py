"""Bounded store for assembled grant lists.

Keys are the full question triple (owner, value floor, take).  When a new key
arrives at a full store the least recently used resident leaves.  A capacity
of zero keeps nothing.

A stored list is never handed out by reference: every fetch returns fresh
copies of the rows and every store keeps its own copies, so a caller that
clears or mutates its result cannot poison the next answer.
"""

from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy


class Cache:
    """A small key/value store with a resident cap."""

    def __init__(self, capacity=8):
        self.capacity = max(0, int(capacity))
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0

    def fetch(self, key):
        if key in self._data:
            self.hits += 1
            self._data.move_to_end(key)
            return deepcopy(self._data[key])
        self.misses += 1
        return None

    def store(self, key, hits):
        if self.capacity <= 0:
            return
        if key in self._data:
            self._data.move_to_end(key)
            self._data[key] = deepcopy(hits)
            return
        if len(self._data) >= self.capacity:
            self._data.popitem(last=False)
        self._data[key] = deepcopy(hits)

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return list(self._data)
