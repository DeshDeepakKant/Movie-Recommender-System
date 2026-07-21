"""Store notes as JSON lines."""

import json
from pathlib import Path

from . import timing
from .cache import Cache
from .timing import timed as measure


class StoreError(Exception):
    pass


class NoteStore:
    def __init__(self, path):
        self.path = Path(path)
        self.cache = Cache(size=10)

    @measure
    def search(self, text):
        def matches(note):
            return text.lower() in note["text"].lower()

        return [note for note in self._load() if matches(note)]

    def add(self, text, tags=()):
        if not text:
            raise StoreError("empty note")
        notes = self._load()
        notes.append({"text": text, "tags": list(tags)})
        self.path.write_text("\n".join(json.dumps(note) for note in notes))
        timing.report("add", 0)

    def _load(self):
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text().split("\n") if line]
