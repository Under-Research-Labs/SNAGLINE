from typing import Any

import pytest

from snagline.decay import ScoreDecay


def test_score_decay_half_life() -> None:
    decay = ScoreDecay(half_life_seconds=100.0)
    score = decay.decay_score(1.0, 100.0)
    assert abs(score - 0.5) < 1e-4


def test_score_decay_zero_elapsed() -> None:
    decay = ScoreDecay(half_life_seconds=100.0)
    assert decay.decay_score(0.8, 0.0) == 0.8


def test_decay_batch_mapping() -> None:
    decay = ScoreDecay(half_life_seconds=200.0)
    batch = {"loop": 0.8, "cascade": 0.4}
    decayed = decay.decay_batch(batch, 200.0)
    assert abs(decayed["loop"] - 0.4) < 1e-4
    assert abs(decayed["cascade"] - 0.2) < 1e-4


@pytest.mark.parametrize(
    "bad_half_life",
    [float("nan"), float("inf"), float("-inf"), 0.0, -10.0, True, False],
)
def test_score_decay_rejects_invalid_half_life(bad_half_life: Any) -> None:
    with pytest.raises(
        ValueError, match="half_life_seconds must be a finite positive number"
    ):
        ScoreDecay(half_life_seconds=bad_half_life)


@pytest.mark.parametrize(
    "bad_elapsed",
    [float("nan"), float("inf"), float("-inf"), -1.0, True, False],
)
def test_score_decay_rejects_invalid_elapsed(bad_elapsed: Any) -> None:
    decay = ScoreDecay(half_life_seconds=100.0)
    with pytest.raises(
        ValueError, match="elapsed_seconds must be a finite non-negative number"
    ):
        decay.decay_score(1.0, bad_elapsed)
