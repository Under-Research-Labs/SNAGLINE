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

import pytest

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


def test_warning_is_logged_outside_collector_lock() -> None:
    collector = SidecarMetricsCollector()

    class LockProbeHandler(logging.Handler):
        def __init__(self) -> None:
            super().__init__()
            self.lock_states: list[bool] = []

        def emit(self, _record: logging.LogRecord) -> None:
            acquired = collector._lock.acquire(blocking=False)
            self.lock_states.append(acquired)
            if acquired:
                collector._lock.release()

    logger = logging.getLogger("snagline")
    handler = LockProbeHandler()
    logger.addHandler(handler)
    try:
        collector.record_ingest("ep-1", "bad")  # type: ignore[arg-type]
    finally:
        logger.removeHandler(handler)

    assert handler.lock_states == [True]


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
