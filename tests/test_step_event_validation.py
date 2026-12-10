# Copyright 2026 SNAGLINE contributors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from typing import Any

import pytest

from snagline.events import StepEvent


@pytest.mark.parametrize("bad_step_id", ["", None, 123])
def test_step_event_rejects_invalid_step_id(bad_step_id: Any) -> None:
    with pytest.raises(ValueError, match="step_id must be a non-empty string"):
        StepEvent(
            step_id=bad_step_id,
            episode_id="ep-1",
            timestamp=1.0,
            action_type="tool",
            action_signature="sig",
        )


@pytest.mark.parametrize("bad_episode_id", ["", None, 123])
def test_step_event_rejects_invalid_episode_id(bad_episode_id: Any) -> None:
    with pytest.raises(ValueError, match="episode_id must be a non-empty string"):
        StepEvent(
            step_id="step-1",
            episode_id=bad_episode_id,
            timestamp=1.0,
            action_type="tool",
            action_signature="sig",
        )


def test_step_event_accepts_non_empty_identity_strings() -> None:
    ev = StepEvent(
        step_id="step-1",
        episode_id="ep-1",
        timestamp=1.0,
        action_type="tool",
        action_signature="sig",
    )
    assert ev.step_id == "step-1"
    assert ev.episode_id == "ep-1"


def test_continuum_adapter_rejects_empty_run_id() -> None:
    from snagline.adapters.continuum_adapter import ContinuumAdapter

    with pytest.raises(ValueError, match="run_id must be a non-empty string"):
        ContinuumAdapter(monitor=object(), storage=object(), run_id="")


def test_cli_watch_rejects_empty_episode_id(capsys: pytest.CaptureFixture[str]) -> None:
    import argparse

    from snagline.cli import _cmd_watch

    args = argparse.Namespace(episode_id="", file=None, follow=False, heartbeat=None)
    rc = _cmd_watch(args)
    assert rc == 2
    assert "non-empty string" in capsys.readouterr().err
