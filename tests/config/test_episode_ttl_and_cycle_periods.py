"""Issues #984 and #986: episode_ttl_seconds and loop cycle period validation.

episode_ttl_seconds accepted negative, NaN, and bool values without raising,
leading to silent misconfiguration. loop_cycle_min_period and
loop_cycle_max_period accepted zero, negative, and bool values, deadening
the cycle detector or causing index errors.
"""

from __future__ import annotations

import pytest

from snagline.config import Config


class TestEpisodeTtlValidation:
    """Issue #984: episode_ttl_seconds must be positive and finite when set."""

    def test_none_disables_ttl(self) -> None:
        cfg = Config(episode_ttl_seconds=None)
        assert cfg.episode_ttl_seconds is None

    def test_positive_value_accepted(self) -> None:
        cfg = Config(episode_ttl_seconds=300.0)
        assert cfg.episode_ttl_seconds == 300.0

    def test_rejects_negative(self) -> None:
        with pytest.raises(ValueError, match="must be non-negative"):
            Config(episode_ttl_seconds=-1.0)

    def test_accepts_zero(self) -> None:
        cfg = Config(episode_ttl_seconds=0.0)
        assert cfg.episode_ttl_seconds == 0.0

    def test_rejects_nan(self) -> None:
        with pytest.raises(ValueError, match="must be finite"):
            Config(episode_ttl_seconds=float("nan"))

    def test_rejects_inf(self) -> None:
        with pytest.raises(ValueError, match="must be finite"):
            Config(episode_ttl_seconds=float("inf"))

    def test_rejects_negative_inf(self) -> None:
        with pytest.raises(ValueError, match="must be finite"):
            Config(episode_ttl_seconds=float("-inf"))

    def test_rejects_bool_true(self) -> None:
        with pytest.raises(ValueError, match="must be a positive number"):
            Config(episode_ttl_seconds=True)

    def test_rejects_bool_false(self) -> None:
        with pytest.raises(ValueError, match="must be a positive number"):
            Config(episode_ttl_seconds=False)

    def test_rejects_string(self) -> None:
        with pytest.raises(ValueError, match="must be a positive number"):
            Config(episode_ttl_seconds="300")  # type: ignore[arg-type]

    def test_resolve_rejects_negative(self) -> None:
        with pytest.raises(ValueError, match="must be non-negative"):
            Config.resolve(
                environ={"SNAGLINE_EPISODE_TTL_SECONDS": "-5"},
                prefix="SNAGLINE_",
            )


class TestCyclePeriodValidation:
    """Issue #986: cycle period config knobs must be valid integers."""

    def test_defaults_accepted(self) -> None:
        cfg = Config()
        assert cfg.loop_cycle_min_period == 2
        assert cfg.loop_cycle_max_period == 6

    def test_accepts_min_period_one(self) -> None:
        cfg = Config(
            loop_cycle_enabled=True, loop_cycle_min_period=1, loop_cycle_max_period=6
        )
        assert cfg.loop_cycle_min_period == 1

    def test_rejects_min_period_zero(self) -> None:
        with pytest.raises(ValueError, match="must be >= 1"):
            Config(loop_cycle_enabled=True, loop_cycle_min_period=0)

    def test_rejects_min_period_negative(self) -> None:
        with pytest.raises(ValueError, match="must be >= 1"):
            Config(loop_cycle_enabled=True, loop_cycle_min_period=-1)

    def test_rejects_max_period_below_min(self) -> None:
        with pytest.raises(ValueError, match="must be >="):
            Config(
                loop_cycle_enabled=True,
                loop_cycle_min_period=3,
                loop_cycle_max_period=2,
            )

    def test_rejects_bool_min_period(self) -> None:
        with pytest.raises(ValueError, match="must be a positive integer"):
            Config(loop_cycle_enabled=True, loop_cycle_min_period=True)

    def test_rejects_bool_max_period(self) -> None:
        with pytest.raises(ValueError, match="must be a positive integer"):
            Config(loop_cycle_enabled=True, loop_cycle_max_period=False)

    def test_valid_custom_range(self) -> None:
        cfg = Config(
            loop_cycle_enabled=True,
            loop_cycle_min_period=3,
            loop_cycle_max_period=10,
            loop_cycle_window_size=24,
        )
        assert cfg.loop_cycle_min_period == 3
        assert cfg.loop_cycle_max_period == 10

    def test_resolve_rejects_zero_min_period(self) -> None:
        with pytest.raises(ValueError, match="must be >= 1"):
            Config.resolve(
                environ={
                    "SNAGLINE_LOOP_CYCLE_ENABLED": "true",
                    "SNAGLINE_LOOP_CYCLE_MIN_PERIOD": "0",
                },
                prefix="SNAGLINE_",
            )

    def test_rejects_fractional_min_period(self) -> None:
        with pytest.raises(ValueError, match="must be a positive integer"):
            Config(loop_cycle_enabled=True, loop_cycle_min_period=2.5)  # type: ignore[arg-type]

    def test_cycle_disabled_accepts_invalid_periods(self) -> None:
        cfg = Config(loop_cycle_enabled=False, loop_cycle_min_period=0)
        assert cfg.loop_cycle_min_period == 0

    def test_rejects_string_min_period(self) -> None:
        with pytest.raises(ValueError, match="must be a positive integer"):
            Config(loop_cycle_enabled=True, loop_cycle_min_period="2")  # type: ignore[arg-type]
