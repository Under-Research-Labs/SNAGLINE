"""Invalid ingest timings must not become zero-latency samples (issue #1068).

``SidecarMetricsCollector.record_ingest`` validates ``elapsed_seconds``
before moving any counter, so a rejected sample leaves ``_events_total``,
``_ingest_count`` and ``_ingest_sum`` exactly as they were and never raises.
The first rejection logs one warning; later ones stay quiet.
"""

from __future__ import annotations

import logging

import pytest

from snagline.server.http_server import SidecarMetricsCollector


def _counters(collector: SidecarMetricsCollector) -> tuple[int, int, float]:
    return (
        collector._events_total,
        collector._ingest_count,
        collector._ingest_sum,
    )


@pytest.mark.parametrize(
    "bad_value",
    [
        "not-a-number",
        "0.25",
        None,
        True,
        False,
        float("nan"),
        float("inf"),
        float("-inf"),
        -0.001,
        -1,
    ],
)
def test_invalid_elapsed_leaves_counters_untouched(bad_value: object) -> None:
    collector = SidecarMetricsCollector()

    collector.record_ingest("ep-1", bad_value)  # type: ignore[arg-type]

    assert _counters(collector) == (0, 0, 0.0)
    # The episode was not observed either: the event was rejected whole.
    assert collector.snapshot()["episodes_active"] == 0


def test_valid_elapsed_still_increments_counters() -> None:
    collector = SidecarMetricsCollector()

    collector.record_ingest("ep-1", 0.25)
    collector.record_ingest("ep-2", 0)
    collector.record_ingest("ep-3", 1)

    assert _counters(collector) == (3, 3, 1.25)


def test_invalid_elapsed_warns_once(caplog: pytest.LogCaptureFixture) -> None:
    collector = SidecarMetricsCollector()

    with caplog.at_level(logging.WARNING, logger="snagline"):
        for _ in range(5):
            collector.record_ingest("ep-1", float("nan"))
        collector.record_ingest("ep-2", "bad")  # type: ignore[arg-type]

    warnings = [
        record
        for record in caplog.records
        if record.name == "snagline"
        and record.levelno == logging.WARNING
        and "elapsed_seconds" in record.getMessage()
    ]
    assert len(warnings) == 1
    assert _counters(collector) == (0, 0, 0.0)


def test_valid_sample_after_invalid_still_counts() -> None:
    collector = SidecarMetricsCollector()

    collector.record_ingest("ep-1", float("inf"))
    collector.record_ingest("ep-1", 0.5)

    assert _counters(collector) == (1, 1, 0.5)
