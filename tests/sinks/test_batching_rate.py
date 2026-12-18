"""A finite delivery rate can still have an infinite reciprocal."""

import math

import pytest

from snagline.sinks.batching import BatchingSink
from snagline.sinks.console import ConsoleSink


def test_rate_with_infinite_delivery_gap_is_rejected() -> None:
    with pytest.raises(ValueError, match="max_per_second"):
        BatchingSink(ConsoleSink(), max_per_second=1e-323)


def test_subnormal_rate_with_finite_delivery_gap_is_valid() -> None:
    sink = BatchingSink(ConsoleSink(), max_per_second=1e-308)
    try:
        assert math.isfinite(sink._min_gap)
        assert sink._min_gap == pytest.approx(1e308)
    finally:
        sink.close()
