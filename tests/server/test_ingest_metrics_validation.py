"""Invalid ingest timings must not become zero-latency samples (issue #1068).

``SidecarMetricsCollector.record_ingest`` validates ``elapsed_seconds``
before moving any counter, so a rejected sample leaves ``_events_total``,
``_ingest_count`` and ``_ingest_sum`` exactly as they were and never raises.
The first rejection logs one warning, without the raw value; later ones stay
quiet.
"""

from __future__ import annotations

import logging
import sys
import threading
from typing import Any

import pytest

from snagline.server import http_server
from snagline.server.http_server import SidecarMetricsCollector


def _counters(collector: SidecarMetricsCollector) -> tuple[int, int, float]:
    return (
        collector._events_total,
        collector._ingest_count,
        collector._ingest_sum,
    )


def _warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if record.name == "snagline"
        and record.levelno == logging.WARNING
        and "elapsed_seconds" in record.getMessage()
    ]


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


def test_oversized_integer_is_rejected_without_raising() -> None:
    collector = SidecarMetricsCollector()

    collector.record_ingest("ep-1", 10**400)

    assert _counters(collector) == (0, 0, 0.0)
    assert collector.snapshot()["episodes_active"] == 0


def test_invalid_episode_id_list_leaves_all_metrics_untouched() -> None:
    collector = SidecarMetricsCollector()
    before = collector.snapshot()

    collector.record_ingest(["ep-1"], 0.25)  # type: ignore[arg-type]

    assert collector.snapshot() == before
    assert _counters(collector) == (0, 0, 0.0)
    assert collector.snapshot()["episodes_active"] == 0
    assert len(collector._episodes) == 0


def test_episode_id_with_raising_str_is_rejected_before_coercion() -> None:
    class RaisingEpisodeId:
        def __init__(self) -> None:
            self.str_calls = 0

        def __str__(self) -> str:
            self.str_calls += 1
            raise RuntimeError("must not be coerced")

    collector = SidecarMetricsCollector()
    invalid = RaisingEpisodeId()
    before = collector.snapshot()

    collector.record_ingest(invalid, 0.25)  # type: ignore[arg-type]

    assert invalid.str_calls == 0
    assert collector.snapshot() == before
    assert collector.snapshot()["episodes_active"] == 0


def test_none_episode_id_is_still_accepted() -> None:
    collector = SidecarMetricsCollector()

    collector.record_ingest(None, 0.5)

    assert _counters(collector) == (1, 1, 0.5)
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

    warnings = _warnings(caplog)
    assert len(warnings) == 1
    assert "type=float" in warnings[0].getMessage()
    assert _counters(collector) == (0, 0, 0.0)


def test_warning_omits_raw_rejected_value(caplog: pytest.LogCaptureFixture) -> None:
    collector = SidecarMetricsCollector()
    raw_value = "SENSITIVE-RAW-INPUT-1068"

    with caplog.at_level(logging.WARNING, logger="snagline"):
        collector.record_ingest("ep-1", raw_value)  # type: ignore[arg-type]

    warnings = _warnings(caplog)
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert raw_value not in message
    assert raw_value not in caplog.text
    assert "type=str" in message


def test_warning_is_logged_outside_collector_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    collector = SidecarMetricsCollector()
    lock_states: list[bool] = []
    original_warning = http_server.logger.warning

    def probe(message: str, *args: object, **kwargs: Any) -> None:
        acquired = collector._lock.acquire(blocking=False)
        lock_states.append(acquired)
        if acquired:
            collector._lock.release()
        original_warning(message, *args, **kwargs)

    monkeypatch.setattr(http_server.logger, "warning", probe)
    collector.record_ingest("ep-1", "bad")  # type: ignore[arg-type]

    assert lock_states == [True]


def test_aggregate_overflow_is_rejected_without_mutation(
    caplog: pytest.LogCaptureFixture,
) -> None:
    collector = SidecarMetricsCollector()
    largest = sys.float_info.max

    collector.record_ingest("ep-1", largest)
    assert _counters(collector) == (1, 1, largest)
    assert collector.snapshot()["episodes_active"] == 1

    with caplog.at_level(logging.WARNING, logger="snagline"):
        collector.record_ingest("ep-2", largest)
        collector.record_ingest("ep-3", largest)

    warnings = _warnings(caplog)
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert "overflow" in message
    assert repr(largest) not in message
    assert _counters(collector) == (1, 1, largest)
    assert collector.snapshot()["episodes_active"] == 1

    # A later ordinary sample is still accepted after the rejected overflow.
    collector.record_ingest("ep-4", 1.0)
    assert _counters(collector) == (2, 2, largest)
    assert collector.snapshot()["episodes_active"] == 2


def test_concurrent_invalid_calls_warn_once(caplog: pytest.LogCaptureFixture) -> None:
    collector = SidecarMetricsCollector()
    barrier = threading.Barrier(8)

    def worker() -> None:
        barrier.wait()
        collector.record_ingest("ep-1", float("nan"))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    with caplog.at_level(logging.WARNING, logger="snagline"):
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    warnings = _warnings(caplog)
    assert len(warnings) == 1
    assert _counters(collector) == (0, 0, 0.0)
    assert collector.snapshot()["episodes_active"] == 0


def test_concurrent_valid_samples_are_counted_exactly() -> None:
    collector = SidecarMetricsCollector()
    barrier = threading.Barrier(16)

    def worker(index: int) -> None:
        barrier.wait()
        collector.record_ingest(f"ep-{index}", 0.5)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert _counters(collector) == (16, 16, 8.0)
    assert collector.snapshot()["episodes_active"] == 16


def test_valid_sample_after_invalid_still_counts() -> None:
    collector = SidecarMetricsCollector()

    collector.record_ingest("ep-1", float("inf"))
    collector.record_ingest("ep-1", 0.5)

    assert _counters(collector) == (1, 1, 0.5)
