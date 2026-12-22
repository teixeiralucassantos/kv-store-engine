# kv-store-engine

A key-value store engine with disk persistence through a write-ahead
log (WAL): every write is appended to the log and `fsync`'d before
being acknowledged, and on startup the log is replayed to rebuild the
in-memory state - so committed data survives a process restart, and
even a crash mid-write doesn't corrupt what came before it.

## Decisions worth knowing

- **A truncated final log line is dropped silently; corruption
  anywhere else raises.** A half-written last record most plausibly
  means the process crashed mid-`write()` - and since that write was
  never acknowledged to any caller, it's correct (not just
  convenient) to drop it rather than fail the whole load. Corruption
  in the *middle* of the log is a different, more serious problem (it
  implies an already-acknowledged write was lost or the file was
  otherwise damaged) and is treated as a hard error instead of a
  silently-skipped line.
- **Every write calls `flush()` and `os.fsync()` before returning**,
  so `set`/`delete` only return once the record is actually durable
  on disk, not just buffered in the OS page cache - the entire point
  of a WAL is this exact write-then-acknowledge ordering.
- **Compaction writes the new, smaller log to a temp file, `fsync`s
  it, then `os.replace()`s it over the original** - an atomic rename,
  so a crash during compaction leaves either the untouched original
  log or the fully-written compacted one, never a half-written file
  that would corrupt the store on the next load.
- **The log is append-only until explicitly compacted** - every
  `set`/`delete` adds a new record rather than rewriting the file in
  place, which is both simpler and is what actually makes the
  write-then-fsync durability guarantee cheap (no need to rewrite
  the whole file on every write).

## Usage

```python
from kv_store_engine import KVStore

with KVStore("data.wal") as store:
    store.set("session:alice", {"role": "admin"})
    store.get("session:alice")
    store.delete("session:alice")
    store.compact()   # shrink the log once it's grown large
```

## Tests

`pytest` (18 tests) plus an end-to-end demo: a session-cache scenario
with overwrites and deletes surviving a simulated restart, a
simulated crash (a truncated final log line written directly to the
file) that must not lose earlier, properly-committed data, and
compaction after 200 overwrites of the same key, confirmed to shrink
the file while preserving the final value.

- `test_a_truncated_final_line_is_dropped_without_losing_earlier_entries`
  and `test_corruption_in_the_middle_of_the_log_raises_rather_than_being_silently_skipped`
  are the direct regression coverage for the two different
  corruption-handling decisions.
- `test_compaction_shrinks_the_log_file` and
  `test_store_remains_usable_for_writes_after_compaction` are the
  direct regression coverage for the atomic-compaction decision.

## Known limitations

- Single-process only - no file locking, so two processes opening the
  same WAL path concurrently will corrupt each other's writes.
- Values must be JSON-serializable; there's no support for arbitrary
  Python objects, binary blobs, or custom encodings.
- No indexing beyond the in-memory dict - every key lookup, range
  query, or iteration goes through plain Python dict operations, with
  no on-disk index structure for datasets too large to fit in memory.
