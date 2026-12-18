"""Config fractions with an open lower bound and a closed upper bound."""

import math
from typing import Any

import pytest

from snagline.config import Config


@pytest.mark.parametrize(
    "field",
    [
        "warn_fraction",
        "token_budget_warn_fraction",
        "stagnation_min_novelty",
        "goal_drift_score_threshold",
        "ml_ensemble_score_threshold",
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        True,
        False,
        math.nan,
        math.inf,
        -math.inf,
        -1,
        -0.5,
        0.0,
        math.nextafter(1.0, math.inf),
    ],
)
def test_invalid_fraction_names_field(field: str, value: float) -> None:
    kwargs: dict[str, Any] = {field: value}
    with pytest.raises(ValueError, match=rf"\b{field}\b"):
        Config(**kwargs)


@pytest.mark.parametrize("value", [math.nextafter(0.0, 1.0), 1.0])
def test_fraction_endpoints_preserved(value: float) -> None:
    cfg = Config(
        warn_fraction=value,
        token_budget_warn_fraction=value,
        stagnation_min_novelty=value,
        goal_drift_score_threshold=value,
        ml_ensemble_score_threshold=value,
    )
    assert cfg.warn_fraction == value
    assert cfg.token_budget_warn_fraction == value
    assert cfg.stagnation_min_novelty == value
    assert cfg.goal_drift_score_threshold == value
    assert cfg.ml_ensemble_score_threshold == value
