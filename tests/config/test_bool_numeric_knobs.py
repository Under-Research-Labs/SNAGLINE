"""``Config`` numeric knobs must reject bool values (bool is an int subclass).

Every comparison-based knob validator accepts ``True``/``False`` and stores
them raw, silently folding a threshold to 1.0/0.0 in detector math. The
central guard in ``Config.__post_init__`` rejects bools for every field
annotated with a numeric type, while genuine bool fields stay untouched.
"""

from __future__ import annotations

import pytest

from snagline import Config

_BOOL_REJECTED_FIELDS = [
    "token_budget_warn_fraction",
    "cusum_k",
    "cusum_h",
    "token_cusum_k",
    "meltdown_low_entropy",
    "stagnation_min_novelty",
    "goal_drift_latency_k",
    "cusum_sigma_floor_abs",
    "episode_ttl_seconds",
    "cusum_refit_every",
    "loop_window_size",
]


@pytest.mark.parametrize("field_name", _BOOL_REJECTED_FIELDS)
@pytest.mark.parametrize("bad", [True, False])
def test_config_rejects_bool_for_numeric_fields(field_name: str, bad: bool) -> None:
    with pytest.raises(ValueError, match=f"{field_name} must be a number, not bool"):
        Config(**{field_name: bad})  # type: ignore[arg-type]


def test_config_bool_fields_still_accept_bools() -> None:
    config = Config(cascade_count_non_tool_errors=True, fail_open=True)
    assert config.cascade_count_non_tool_errors is True
    assert config.fail_open is True


def test_config_numeric_fields_still_accept_numbers() -> None:
    config = Config(cusum_k=0.5, loop_window_size=12, episode_ttl_seconds=60.0)
    assert config.cusum_k == 0.5
    assert config.loop_window_size == 12
    assert config.episode_ttl_seconds == 60.0
