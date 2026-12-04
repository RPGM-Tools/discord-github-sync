"""The shared state file: one writer, one lock, atomic replace."""

import json
import os
import threading
from contextlib import contextmanager

DEFAULTS = {
    "issues": {},
    "updates": [],
    "github_announced": {},
    "announce_baselines": {},
    "pr_mirrors": {},
    "pr_baselines": {},
    "comment_cursors": {},
    "mirrored_comments": {},
    "pending_context": {},
}


class State:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
        except FileNotFoundError:
            data = {}
        if not isinstance(data, dict):
            raise ValueError(f"state file {self.path} does not hold a JSON object")
        for key, value in DEFAULTS.items():
            data.setdefault(key, type(value)())
        return data

    def _save(self, data):
        folder = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(folder, exist_ok=True)
        # One temp file per writer, so two writers can never interleave into one file.
        temporary = f"{self.path}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with open(temporary, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def read(self):
        with self.lock:
            return self._load()

    @contextmanager
    def edit(self):
        """Load, let the caller change the dict, then save. An exception skips the save.

        Never make a network call inside this block."""
        with self.lock:
            data = self._load()
            yield data
            self._save(data)
