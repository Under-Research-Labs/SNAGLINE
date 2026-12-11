"""A cycle period band whose minimum exceeds its maximum must be refused.

``LoopDetector`` raises its effective maximum to the configured minimum
(``max(min, max)``), so an inverted band used to be accepted by ``Config`` and
then scanned periods above the configured maximum. The check applies only when
cycle mode is enabled; a disabled scan keeps whatever value the operator set.
"""

from typing import Any

import pytest

from snagline.config import Config


@pytest.mark.parametrize(
    ("min_period", "max_period"),
    [(3, 2), (6, 2), (5, 4)],
)
def test_cycle_min_above_max_rejected(min_period: int, max_period: int) -> None:
    with pytest.raises(
        ValueError, match="loop_cycle_min_period must be <= loop_cycle_max_period"
    ):
        Config(
            loop_cycle_enabled=True,
            loop_cycle_window_size=12,
            loop_cycle_min_period=min_period,
            loop_cycle_max_period=max_period,
        )


def test_equal_cycle_bounds_still_construct() -> None:
    cfg = Config(
        loop_cycle_enabled=True,
        loop_cycle_window_size=12,
        loop_cycle_min_period=4,
        loop_cycle_max_period=4,
    )
    assert cfg.loop_cycle_min_period == 4
    assert cfg.loop_cycle_max_period == 4


@pytest.mark.parametrize(("min_period", "max_period"), [(3, 2), (6, 2)])
def test_inverted_cycle_band_unconstrained_when_cycle_disabled(
    min_period: int, max_period: int
) -> None:
    kwargs: dict[str, Any] = {
        "loop_cycle_enabled": False,
        "loop_cycle_min_period": min_period,
        "loop_cycle_max_period": max_period,
    }
    cfg = Config(**kwargs)
    assert cfg.loop_cycle_min_period == min_period
    assert cfg.loop_cycle_max_period == max_period
