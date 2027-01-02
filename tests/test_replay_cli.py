"""Replay tests against the fixture trajectories (project.md §9/§10)."""

from __future__ import annotations

import json
import os
from typing import cast

from snagline.cli import replay
from snagline.monitor import Monitor

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "trajectories")


class RecordingSink:
    def __init__(self) -> None:
        self.risks: list = []

    def emit(self, risk) -> None:
        self.risks.append(risk)


def _monitor() -> Monitor:
    return Monitor.default(sinks=[RecordingSink()])


def test_replay_healthy_no_false_positive() -> None:
    mon = _monitor()
    n = replay(os.path.join(FIX, "healthy_run.jsonl"), monitor=mon)
    assert n == 24
    assert cast(RecordingSink, mon._sinks[0]).risks == [], (
        f"false positives: {cast(RecordingSink, mon._sinks[0]).risks}"
    )


def test_replay_injected_loop_detected() -> None:
    mon = _monitor()
    replay(os.path.join(FIX, "injected_loop.jsonl"), monitor=mon)
    assert any(r.trigger == "loop" for r in cast(RecordingSink, mon._sinks[0]).risks)


def test_replay_injected_cascade_detected() -> None:
    mon = _monitor()
    replay(os.path.join(FIX, "injected_error_cascade.jsonl"), monitor=mon)
    assert any(
        r.trigger == "error_cascade" for r in cast(RecordingSink, mon._sinks[0]).risks
    )


def test_replay_injected_latency_detected() -> None:
    mon = _monitor()
    replay(os.path.join(FIX, "injected_latency_spike.jsonl"), monitor=mon)
    assert any(
        r.trigger == "latency_anomaly" for r in cast(RecordingSink, mon._sinks[0]).risks
    )


def test_replay_healthy_no_latency_false_positive() -> None:
    mon = _monitor()
    replay(os.path.join(FIX, "healthy_run.jsonl"), monitor=mon)
    assert not any(
        r.trigger == "latency_anomaly" for r in cast(RecordingSink, mon._sinks[0]).risks
    )


def test_replay_clears_episode_state_across_calls() -> None:
    # Issue #18: replay() must call end_episode() so detector state from one
    # trajectory does not leak into a later replay() on the same monitor.
    import tempfile

    from snagline.cli import _CountingSink

    def _write(lines):
        f = tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False)
        f.write("\n".join(lines) + "\n")
        f.close()
        return f.name

    file_a = _write(
        [
            '{"step_id":"0","episode_id":"ep-1","timestamp":1.0,'
            '"action_type":"tool_call","action_signature":"SIG"}',
            '{"step_id":"1","episode_id":"ep-1","timestamp":1.0,'
            '"action_type":"tool_call","action_signature":"SIG"}',
            '{"step_id":"2","episode_id":"ep-1","timestamp":1.0,'
            '"action_type":"tool_call","action_signature":"SIG"}',
        ]
    )
    file_b = _write(
        [
            '{"step_id":"3","episode_id":"ep-1","timestamp":1.0,'
            '"action_type":"tool_call","action_signature":"SIG"}',
            '{"step_id":"4","episode_id":"ep-1","timestamp":1.0,'
            '"action_type":"tool_call","action_signature":"SIG"}',
            '{"step_id":"5","episode_id":"ep-1","timestamp":1.0,'
            '"action_type":"tool_call","action_signature":"UNIQUE"}',
        ]
    )

    counter = _CountingSink()
    mon = Monitor.default(sinks=[counter])
    replay(file_a, monitor=mon)
    assert counter.count == 1  # loop fired on file A
    counter.count = 0
    counter.risks = []
    replay(file_b, monitor=mon)
    # No leak: file B alone (2x SIG + 1 unique) is below the repeat threshold.
    assert counter.count == 0

    os.unlink(file_a)
    os.unlink(file_b)


def test_replay_json_valid_fixture_is_parseable_and_structural(capsys) -> None:
    from snagline.cli import main

    rc = main(["replay", os.path.join(FIX, "injected_loop.jsonl"), "--json"])
    assert rc == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    data = json.loads(captured.out)
    assert set(data) == {"steps", "risk_count", "risks"}
    assert data["steps"] == 24
    assert data["risk_count"] == len(data["risks"]) >= 1
    for risk in data["risks"]:
        assert set(risk) == {
            "trigger",
            "severity",
            "score",
            "episode_id",
            "step_id",
            "timestamp",
        }
        assert risk["trigger"] == "loop"
        assert "detail" not in risk
        assert "metadata" not in risk
    assert captured.out.count("\n") == 1


def test_replay_json_empty_trajectory(capsys, tmp_path) -> None:
    from snagline.cli import main

    traj = tmp_path / "empty.jsonl"
    traj.write_text("", encoding="utf-8")
    assert main(["replay", str(traj), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data == {"steps": 0, "risk_count": 0, "risks": []}


def test_replay_json_malformed_input_exits_2(capsys, tmp_path) -> None:
    from snagline.cli import main

    missing = tmp_path / "missing.jsonl"
    assert main(["replay", str(missing), "--json"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "snagline replay:" in captured.err


def test_replay_json_omits_raw_event_content(capsys, tmp_path) -> None:
    from snagline.cli import main

    secret = "SECRET_PROMPT_CONTENT"
    traj = tmp_path / "raw.jsonl"
    traj.write_text(
        "\n".join(
            json.dumps(
                {
                    "step_id": str(i),
                    "episode_id": "ep-raw",
                    "timestamp": 1.0,
                    "action_type": "tool_call",
                    "action_signature": "SIG",
                    "metadata": {"prompt": secret, "tool_payload": secret},
                }
            )
            for i in range(3)
        )
        + "\n",
        encoding="utf-8",
    )
    assert main(["replay", str(traj), "--json"]) == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["risk_count"] >= 1
    assert secret not in out
    assert "prompt" not in out
    assert "tool_payload" not in out


def test_replay_json_does_not_change_non_json_modes(capsys, tmp_path) -> None:
    from snagline.cli import main

    traj = tmp_path / "quiet.jsonl"
    traj.write_text(
        "\n".join(
            json.dumps(
                {
                    "step_id": str(i),
                    "episode_id": "ep-cli",
                    "timestamp": 1.0,
                    "action_type": "tool_call",
                    "action_signature": "SIG",
                }
            )
            for i in range(3)
        )
        + "\n",
        encoding="utf-8",
    )
    assert main(["replay", str(traj), "--quiet"]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_fixture_signatures_match_current_signature_width() -> None:
    # Drift guard for issue #158: every committed trajectory fixture line
    # must carry an action_signature of exactly the width the live
    # make_signature() produces, so the corpus cannot fall behind the
    # schema again (four legacy files once kept the retired 16-char form).
    import glob
    import json

    from snagline.events import make_signature

    expected_len = len(make_signature("probe", None))
    for path in sorted(glob.glob(os.path.join(FIX, "*.jsonl"))):
        with open(path, encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, start=1):
                sig = json.loads(line)["action_signature"]
                assert len(sig) == expected_len, (
                    f"{path}:{lineno}: action_signature has {len(sig)} chars, "
                    f"current make_signature() emits {expected_len}"
                )
