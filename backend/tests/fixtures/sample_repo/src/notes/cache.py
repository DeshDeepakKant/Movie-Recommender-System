"""An in-memory cache that forgets its oldest entries."""

import time


class Cache:
    """Keeps up to `size` values for `ttl` seconds each."""

    default_ttl = 60

    def __init__(self, size=100, ttl=None):
        self.size = size
        self.ttl = ttl or self.default_ttl
        self._items = {}

    def get(self, key):
        found = self._items.get(key)
        if found is None or self._expired(found):
            return None
        return found[1]

    def set(self, key, value):
        while len(self._items) >= self.size:
            self._evict()
        self._items[key] = (time.monotonic(), value)

    def _evict(self):
        oldest = min(self._items, key=lambda key: self._items[key][0])
        del self._items[oldest]

    def _expired(self, item):
        return time.monotonic() - item[0] > self.ttl
