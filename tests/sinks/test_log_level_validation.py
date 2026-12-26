import json
import logging

import pytest

from snagline.risk import FailureRisk
from snagline.sinks.console import ConsoleSink
from snagline.sinks.logging_sink import LoggingSink


@pytest.mark.parametrize("sink_type", [ConsoleSink, LoggingSink])
@pytest.mark.parametrize("level", ["WARNING", True, -1, 1.5])
def test_sink_rejects_invalid_log_levels(
    sink_type: type[ConsoleSink] | type[LoggingSink], level: object
) -> None:
    with pytest.raises(ValueError, match="level must be a non-negative integer"):
        sink_type(level=level)  # type: ignore[arg-type]


@pytest.mark.parametrize("sink_type", [ConsoleSink, LoggingSink])
@pytest.mark.parametrize("level", [logging.NOTSET, logging.INFO, logging.WARNING, 25])
def test_sink_accepts_non_negative_integer_log_levels(
    sink_type: type[ConsoleSink] | type[LoggingSink], level: int
) -> None:
    sink_type(level=level)


@pytest.mark.parametrize("sink_type", [ConsoleSink, LoggingSink])
def test_sink_rejects_non_logger(
    sink_type: type[ConsoleSink] | type[LoggingSink],
) -> None:
    with pytest.raises(ValueError, match=r"logger must be a logging\.Logger"):
        sink_type(logger="not-a-logger")  # type: ignore[arg-type]


def test_console_sink_keeps_logger_adapter_context(
    caplog: pytest.LogCaptureFixture,
) -> None:
    adapter = logging.LoggerAdapter(
        logging.getLogger("snagline.test.console"), {"channel": "test"}
    )
    sink = ConsoleSink(logger=adapter)

    sink.emit(FailureRisk("episode", "step", 0.9, "loop", "example", 1.0))

    (record,) = caplog.records
    assert vars(record)["channel"] == "test"
    assert json.loads(record.getMessage())["episode_id"] == "episode"
