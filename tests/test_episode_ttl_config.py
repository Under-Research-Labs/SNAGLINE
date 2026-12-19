"""episode_ttl_seconds rejects negatives, non-finites, and bools (issue #984).

None and 0 stay valid: both disable the sidecar episodes-active TTL.
"""

from __future__ import annotations

import pytest

from snagline.config import Config


def test_episode_ttl_disabled_and_positive_construct() -> None:
    assert Config(episode_ttl_seconds=None).episode_ttl_seconds is None
    assert Config(episode_ttl_seconds=0).episode_ttl_seconds == 0
    assert Config(episode_ttl_seconds=30).episode_ttl_seconds == 30


@pytest.mark.parametrize("bad", [-1, float("nan"), float("inf"), True, False, "30"])
def test_episode_ttl_rejects_bad_values(bad: object) -> None:
    with pytest.raises(ValueError, match="episode_ttl_seconds"):
        Config(episode_ttl_seconds=bad)  # type: ignore[arg-type]
