import json

import pytest

from kv_store_engine import KVStore


@pytest.fixture
def wal_path(tmp_path):
    return tmp_path / "store.wal"


class TestBasicOperations:
    def test_set_and_get(self, wal_path):
        with KVStore(wal_path) as store:
            store.set("name", "Lucas")
            assert store.get("name") == "Lucas"

    def test_get_missing_key_returns_default(self, wal_path):
        with KVStore(wal_path) as store:
            assert store.get("missing") is None
            assert store.get("missing", "fallback") == "fallback"

    def test_overwriting_a_key_keeps_only_the_latest_value(self, wal_path):
        with KVStore(wal_path) as store:
            store.set("a", 1)
            store.set("a", 2)
            assert store.get("a") == 2

    def test_delete_removes_the_key(self, wal_path):
        with KVStore(wal_path) as store:
            store.set("a", 1)
            assert store.delete("a") is True
            assert "a" not in store

    def test_delete_missing_key_returns_false(self, wal_path):
        with KVStore(wal_path) as store:
            assert store.delete("missing") is False

    def test_values_can_be_arbitrary_json_serializable_structures(self, wal_path):
        with KVStore(wal_path) as store:
            store.set("config", {"nested": [1, 2, 3], "flag": True})
            assert store.get("config") == {"nested": [1, 2, 3], "flag": True}


class TestPersistenceAcrossRestarts:
    def test_reopening_the_store_recovers_all_writes(self, wal_path):
        with KVStore(wal_path) as store:
            store.set("a", 1)
            store.set("b", 2)

        with KVStore(wal_path) as reopened:
            assert reopened.get("a") == 1
            assert reopened.get("b") == 2

    def test_reopening_reflects_the_latest_value_after_an_overwrite(self, wal_path):
        with KVStore(wal_path) as store:
            store.set("a", 1)
            store.set("a", 2)

        with KVStore(wal_path) as reopened:
            assert reopened.get("a") == 2

    def test_a_deleted_key_stays_deleted_after_reopening(self, wal_path):
        with KVStore(wal_path) as store:
            store.set("a", 1)
            store.delete("a")

        with KVStore(wal_path) as reopened:
            assert "a" not in reopened

    def test_writes_continue_appending_after_reopening_rather_than_overwriting_history(self, wal_path):
        with KVStore(wal_path) as store:
            store.set("a", 1)

        with KVStore(wal_path) as reopened:
            reopened.set("b", 2)

        with KVStore(wal_path) as third_open:
            assert third_open.get("a") == 1
            assert third_open.get("b") == 2


class TestCrashRecovery:
    def test_a_truncated_final_line_is_dropped_without_losing_earlier_entries(self, wal_path):
        """Simulates a process crash mid-write: the log's last line
        is incomplete JSON. Recovery should drop only that one
        unacknowledged record, not fail to load the whole store."""
        with KVStore(wal_path) as store:
            store.set("a", 1)
            store.set("b", 2)

        with open(wal_path, "a", encoding="utf-8") as f:
            f.write('{"op": "set", "key": "c", "val')  # no closing, no newline

        with KVStore(wal_path) as recovered:
            assert recovered.get("a") == 1
            assert recovered.get("b") == 2
            assert "c" not in recovered

    def test_corruption_in_the_middle_of_the_log_raises_rather_than_being_silently_skipped(self, wal_path):
        with KVStore(wal_path) as store:
            store.set("a", 1)

        with open(wal_path, "a", encoding="utf-8") as f:
            f.write("not valid json at all\n")
            f.write(json.dumps({"op": "set", "key": "b", "value": 2}) + "\n")

        with pytest.raises(ValueError, match="corrupt WAL entry"):
            KVStore(wal_path)


class TestCompaction:
    def test_compaction_preserves_the_current_state(self, wal_path):
        with KVStore(wal_path) as store:
            store.set("a", 1)
            store.set("a", 2)
            store.set("b", 3)
            store.delete("b")
            store.compact()

        with KVStore(wal_path) as reopened:
            assert reopened.get("a") == 2
            assert "b" not in reopened

    def test_compaction_shrinks_the_log_file(self, wal_path):
        with KVStore(wal_path) as store:
            for i in range(50):
                store.set("a", i)  # 50 overwrites of the same key
            size_before = wal_path.stat().st_size
            store.compact()
            size_after = wal_path.stat().st_size

        assert size_after < size_before

    def test_store_remains_usable_for_writes_after_compaction(self, wal_path):
        with KVStore(wal_path) as store:
            store.set("a", 1)
            store.compact()
            store.set("c", 3)
            assert store.get("c") == 3

        with KVStore(wal_path) as reopened:
            assert reopened.get("a") == 1
            assert reopened.get("c") == 3


class TestMisc:
    def test_keys_lists_all_current_keys(self, wal_path):
        with KVStore(wal_path) as store:
            store.set("a", 1)
            store.set("b", 2)
            assert sorted(store.keys()) == ["a", "b"]

    def test_len_reflects_current_key_count(self, wal_path):
        with KVStore(wal_path) as store:
            store.set("a", 1)
            store.set("b", 2)
            store.delete("a")
            assert len(store) == 1

    def test_opening_a_nonexistent_path_starts_with_an_empty_store(self, wal_path):
        with KVStore(wal_path) as store:
            assert len(store) == 0
