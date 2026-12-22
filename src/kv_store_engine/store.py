"""A key-value store with disk persistence through a write-ahead log
(WAL): every write is appended to the log and flushed before being
acknowledged, and on startup the log is replayed to rebuild the
in-memory state - so the store survives a process restart without
losing committed writes."""

from __future__ import annotations

import json
import os
from pathlib import Path

__all__ = ["KVStore"]


class KVStore:
    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._data: dict[str, object] = {}
        self._file = None
        self._load()
        # Append mode: every write is added to the existing log
        # without disturbing previously recorded entries.
        self._file = open(self._path, "a", encoding="utf-8")

    def _load(self) -> None:
        if not self._path.exists():
            return

        with open(self._path, "r", encoding="utf-8") as f:
            lines = f.readlines()

        for i, line in enumerate(lines):
            stripped = line.rstrip("\n")
            if not stripped:
                continue
            try:
                entry = json.loads(stripped)
            except json.JSONDecodeError:
                is_last_line = i == len(lines) - 1
                if is_last_line:
                    # A truncated final line most likely means the
                    # process crashed mid-write - that half-written
                    # record was never acknowledged to any caller, so
                    # it is safe (and correct) to simply drop it
                    # rather than fail the whole load.
                    continue
                raise ValueError(f"corrupt WAL entry on line {i + 1}: {stripped!r}")

            if entry["op"] == "set":
                self._data[entry["key"]] = entry["value"]
            elif entry["op"] == "del":
                self._data.pop(entry["key"], None)

    def _append(self, entry: dict) -> None:
        self._file.write(json.dumps(entry) + "\n")
        self._file.flush()
        os.fsync(self._file.fileno())

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def set(self, key: str, value) -> None:
        self._append({"op": "set", "key": key, "value": value})
        self._data[key] = value

    def delete(self, key: str) -> bool:
        if key not in self._data:
            return False
        self._append({"op": "del", "key": key})
        del self._data[key]
        return True

    def keys(self):
        return list(self._data.keys())

    def __len__(self) -> int:
        return len(self._data)

    def __contains__(self, key: str) -> bool:
        return key in self._data

    def compact(self) -> None:
        """Rewrites the WAL to hold only the current state as a
        single 'set' per key, discarding history (overwritten values,
        deleted keys) - keeping the log from growing without bound.
        Written atomically: build the new content in a temp file,
        flush and fsync it, then os.replace() it over the real log,
        so a crash mid-compaction leaves either the old log intact
        or the fully-written new one, never a half-written file."""
        self._file.close()

        temp_path = self._path.with_suffix(self._path.suffix + ".compact_tmp")
        with open(temp_path, "w", encoding="utf-8") as f:
            for key, value in self._data.items():
                f.write(json.dumps({"op": "set", "key": key, "value": value}) + "\n")
            f.flush()
            os.fsync(f.fileno())

        os.replace(temp_path, self._path)
        self._file = open(self._path, "a", encoding="utf-8")

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None

    def __enter__(self) -> "KVStore":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
