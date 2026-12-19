"""``SidecarMetricsCollector`` validates ``max_episodes`` (issue #1019)."""

from __future__ import annotations

import pytest

from snagline.server.http_server import _MAX_TRACKED_EPISODES, SidecarMetricsCollector


@pytest.mark.parametrize(
    "value",
    [True, False, "5", b"5", 5.0, 2.5, None, [5], 0, -1],
    ids=[
        "True",
        "False",
        "str",
        "bytes",
        "whole-float",
        "fraction",
        "None",
        "list",
        "zero",
        "negative",
    ],
)
def test_invalid_max_episodes_is_rejected(value: object) -> None:
    with pytest.raises(
        ValueError, match=r"max_episodes must be an integer >= 1; got "
    ) as raised:
        SidecarMetricsCollector(max_episodes=value)  # type: ignore[arg-type]
    assert repr(value) in str(raised.value)


@pytest.mark.parametrize("value", [1, 2, 10_000])
def test_valid_max_episodes_is_stored_as_given(value: int) -> None:
    assert SidecarMetricsCollector(max_episodes=value)._max_episodes == value


def test_default_max_episodes_is_unchanged() -> None:
    assert SidecarMetricsCollector()._max_episodes == _MAX_TRACKED_EPISODES


def test_valid_cap_still_bounds_the_episode_table() -> None:
    collector = SidecarMetricsCollector(max_episodes=2)
    for episode_id in ("a", "b", "c"):
        collector.record_ingest(episode_id, 0.0)
    assert list(collector._episodes) == ["b", "c"]
