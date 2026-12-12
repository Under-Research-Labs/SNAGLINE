"""Hashability contract for ``StepEvent`` (issue #1064).

``StepEvent`` is a frozen value object, so callers expect to put one in a
``set`` or use it as a ``dict`` key. Its ``metadata`` field is a mutable dict
and is therefore excluded from the hash -- but not from equality. Including it
in the hash made every instance unhashable (``TypeError: unhashable type:
'dict'``), and hashing a mutable field would invalidate any set the event
sits in as soon as the metadata changed.
"""

from __future__ import annotations

from snagline.events import StepEvent


def _event(step_id: str = "step-1", metadata: dict | None = None) -> StepEvent:
    return StepEvent(
        step_id=step_id,
        episode_id="ep-1",
        timestamp=1.0,
        action_type="tool_call",
        action_signature="sig",
        metadata={} if metadata is None else metadata,
    )


def test_step_event_can_be_hashed() -> None:
    assert isinstance(hash(_event()), int)


def test_step_event_works_in_a_set_and_as_a_dict_key() -> None:
    event = _event()
    assert event in {event}
    assert {event: "seen"}[event] == "seen"


def test_equal_events_share_a_hash() -> None:
    assert _event() == _event()
    assert hash(_event()) == hash(_event())


def test_metadata_is_excluded_from_hash_but_not_from_equality() -> None:
    bare = _event()
    with_metadata = _event(metadata={"tool": "grep"})
    assert bare != with_metadata
    # Unequal objects may share a hash; excluding metadata keeps the hash
    # stable without weakening equality.
    assert hash(bare) == hash(with_metadata)
    assert len({bare, with_metadata}) == 2


def test_mutating_metadata_does_not_change_the_hash_or_set_membership() -> None:
    event = _event(metadata={"attempt": 1})
    before = hash(event)
    members = {event}

    event.metadata["attempt"] = 2

    assert hash(event) == before
    assert event in members
