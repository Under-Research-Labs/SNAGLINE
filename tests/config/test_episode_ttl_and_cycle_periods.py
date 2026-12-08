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

    @staticmethod
    def test_none_disables_ttl() -> None:
        cfg = Config(episode_ttl_seconds=None)
        assert cfg.episode_ttl_seconds is None

    @staticmethod
    def test_positive_value_accepted() -> None:
        cfg = Config(episode_ttl_seconds=300.0)
        assert cfg.episode_ttl_seconds == 300.0

    @staticmethod
    def test_rejects_negative() -> None:
        with pytest.raises(ValueError, match="must be non-negative"):
            Config(episode_ttl_seconds=-1.0)

    @staticmethod
    def test_accepts_zero() -> None:
        cfg = Config(episode_ttl_seconds=0.0)
        assert cfg.episode_ttl_seconds == 0.0

    @staticmethod
    def test_rejects_nan() -> None:
        with pytest.raises(ValueError, match="must be finite"):
            Config(episode_ttl_seconds=float("nan"))

    @staticmethod
    def test_rejects_inf() -> None:
        with pytest.raises(ValueError, match="must be finite"):
            Config(episode_ttl_seconds=float("inf"))

    @staticmethod
    def test_rejects_negative_inf() -> None:
        with pytest.raises(ValueError, match="must be finite"):
            Config(episode_ttl_seconds=float("-inf"))

    @staticmethod
    def test_rejects_bool_true() -> None:
        with pytest.raises(ValueError, match="must be a positive number"):
            Config(episode_ttl_seconds=True)

    @staticmethod
    def test_rejects_bool_false() -> None:
        with pytest.raises(ValueError, match="must be a positive number"):
            Config(episode_ttl_seconds=False)

    @staticmethod
    def test_rejects_string() -> None:
        with pytest.raises(ValueError, match="must be a positive number"):
            Config(episode_ttl_seconds="300")  # type: ignore[arg-type]

    @staticmethod
    def test_rejects_huge_int_without_overflow() -> None:
        cfg = Config(episode_ttl_seconds=10**400)
        assert cfg.episode_ttl_seconds == 10**400

    @staticmethod
    def test_resolve_rejects_negative() -> None:
        with pytest.raises(ValueError, match="must be non-negative"):
            Config.resolve(
                environ={"SNAGLINE_EPISODE_TTL_SECONDS": "-5"},
                prefix="SNAGLINE_",
            )


class TestCyclePeriodValidation:
    """Issue #986: cycle period config knobs must be valid integers."""

    @staticmethod
    def test_defaults_accepted() -> None:
        cfg = Config()
        assert cfg.loop_cycle_min_period == 2
        assert cfg.loop_cycle_max_period == 6

    @staticmethod
    def test_accepts_min_period_one() -> None:
        cfg = Config(
            loop_cycle_enabled=True, loop_cycle_min_period=1, loop_cycle_max_period=6
        )
        assert cfg.loop_cycle_min_period == 1

    @staticmethod
    def test_rejects_min_period_zero() -> None:
        with pytest.raises(ValueError, match="must be >= 1"):
            Config(loop_cycle_enabled=True, loop_cycle_min_period=0)

    @staticmethod
    def test_rejects_min_period_negative() -> None:
        with pytest.raises(ValueError, match="must be >= 1"):
            Config(loop_cycle_enabled=True, loop_cycle_min_period=-1)

    @staticmethod
    def test_rejects_max_period_below_min() -> None:
        with pytest.raises(ValueError, match="must be >="):
            Config(
                loop_cycle_enabled=True,
                loop_cycle_min_period=3,
                loop_cycle_max_period=2,
            )

    @staticmethod
    def test_rejects_bool_min_period() -> None:
        with pytest.raises(ValueError, match="must be a positive integer"):
            Config(loop_cycle_enabled=True, loop_cycle_min_period=True)

    @staticmethod
    def test_rejects_bool_max_period() -> None:
        with pytest.raises(ValueError, match="must be a positive integer"):
            Config(loop_cycle_enabled=True, loop_cycle_max_period=False)

    @staticmethod
    def test_valid_custom_range() -> None:
        cfg = Config(
            loop_cycle_enabled=True,
            loop_cycle_min_period=3,
            loop_cycle_max_period=10,
            loop_cycle_window_size=24,
        )
        assert cfg.loop_cycle_min_period == 3
        assert cfg.loop_cycle_max_period == 10

    @staticmethod
    def test_resolve_rejects_zero_min_period() -> None:
        with pytest.raises(ValueError, match="must be >= 1"):
            Config.resolve(
                environ={
                    "SNAGLINE_LOOP_CYCLE_ENABLED": "true",
                    "SNAGLINE_LOOP_CYCLE_MIN_PERIOD": "0",
                },
                prefix="SNAGLINE_",
            )

    @staticmethod
    def test_rejects_fractional_min_period() -> None:
        with pytest.raises(ValueError, match="must be a positive integer"):
            Config(loop_cycle_enabled=True, loop_cycle_min_period=2.5)  # type: ignore[arg-type]

    @staticmethod
    def test_cycle_disabled_accepts_invalid_periods() -> None:
        cfg = Config(loop_cycle_enabled=False, loop_cycle_min_period=0)
        assert cfg.loop_cycle_min_period == 0

    @staticmethod
    def test_rejects_string_min_period() -> None:
        with pytest.raises(ValueError, match="must be a positive integer"):
            Config(loop_cycle_enabled=True, loop_cycle_min_period="2")  # type: ignore[arg-type]

    @staticmethod
    def test_rejects_max_period_zero() -> None:
        with pytest.raises(ValueError, match="must be >= 1"):
            Config(loop_cycle_enabled=True, loop_cycle_max_period=0)

    @staticmethod
    def test_rejects_max_period_negative() -> None:
        with pytest.raises(ValueError, match="must be >= 1"):
            Config(loop_cycle_enabled=True, loop_cycle_max_period=-1)

    @staticmethod
    def test_rejects_fractional_max_period() -> None:
        with pytest.raises(ValueError, match="must be a positive integer"):
            Config(loop_cycle_enabled=True, loop_cycle_max_period=2.5)  # type: ignore[arg-type]

    @staticmethod
    def test_rejects_string_max_period() -> None:
        with pytest.raises(ValueError, match="must be a positive integer"):
            Config(loop_cycle_enabled=True, loop_cycle_max_period="6")  # type: ignore[arg-type]
