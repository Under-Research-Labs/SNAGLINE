from pathlib import Path

from snagline.dedup import EventDeduplicator


def test_dedup_duplicate_detection():
    dedup = EventDeduplicator()
    payload = {"key": "val", "count": 1}
    assert not dedup.is_duplicate(payload)
    assert dedup.is_duplicate(payload)
    assert not dedup.is_duplicate({"key": "val", "count": 2})


def test_non_json_values_are_stable_across_reordered_payloads() -> None:
    dedup = EventDeduplicator()
    tags = {"retry", "read", 1}
    payload = {"tags": tags, "steps": [b"\xff", Path("run/log")]}

    assert not dedup.is_duplicate(payload)
    assert dedup.is_duplicate(
        {"steps": [b"\xff", Path("run/log")], "tags": {1, "read", "retry"}}
    )
    assert not dedup.is_duplicate({**payload, "tags": {"retry"}})
    assert not dedup.is_duplicate({**payload, "steps": [b"\x00", Path("run/log")]})
    assert not dedup.is_duplicate({**payload, "steps": [b"\xff", Path("run/other")]})


def test_non_json_values_do_not_hide_distinct_json_events() -> None:
    dedup = EventDeduplicator()
    assert not dedup.is_duplicate({"value": {1, 2}})
    assert not dedup.is_duplicate({"value": [1, 2]})
    assert not dedup.is_duplicate({"value": b"data"})
    assert not dedup.is_duplicate({"value": "b'data'"})
    assert not dedup.is_duplicate({"value": Path("log")})
    assert not dedup.is_duplicate({"value": "log"})


def test_tag_shaped_json_does_not_hide_distinct_values() -> None:
    dedup = EventDeduplicator()
    assert not dedup.is_duplicate({"value": b"data"})
    assert not dedup.is_duplicate({"value": {"$bytes": "64617461"}})
    # Both events here need non-JSON handling, even after replacing the set.
    assert not dedup.is_duplicate({"file": Path("log"), "tags": {1, 2}})
    assert not dedup.is_duplicate({"file": Path("log"), "tags": {"$set": ["1", "2"]}})
