"""Tests for the security evaluation benchmark (issue #1382).

These pin the summary shape, argument validation and failure behavior, not the
timing numbers: latency is machine-dependent while the measured entrypoints and
bounded execution are contracts the script must keep.
"""

from __future__ import annotations

from typing import Any

import pytest
from benchmarks import security_evaluation_benchmark as bench


def test_run_benchmark_covers_security_entrypoints_with_bounded_iterations() -> None:
    stats = bench.run_benchmark(iterations=3)

    assert stats["iterations"] == 3
    assert stats["duration"] is None
    assert stats["cases"] >= 1
    operations = [row["operation"] for row in stats["results"]]
    assert operations == [
        "Policy.decide",
        "SecurityScoringEngine.evaluate",
        "evaluate_request",
    ]
    for row in stats["results"]:
        assert row["operations"] == 3
        assert row["ops_per_sec"] > 0
        assert row["mean_ms"] >= 0
        assert row["p50_ms"] <= row["p95_ms"] <= row["p99_ms"]


def test_run_benchmark_duration_mode_runs_at_least_one_operation() -> None:
    stats = bench.run_benchmark(duration=0.05)

    assert stats["duration"] == 0.05
    assert stats["iterations"] is None
    assert len(stats["results"]) == 3
    for row in stats["results"]:
        assert row["operations"] >= 1
        assert row["ops_per_sec"] > 0


def test_representative_cases_cover_allow_ask_and_deny_decisions() -> None:
    policy = bench._build_policy()
    decisions = {policy.decide(case.request).decision for case in bench._build_cases()}
    assert decisions == {"allow", "ask", "deny"}


def test_cases_are_deterministic() -> None:
    first = bench._build_cases()
    second = bench._build_cases()
    assert [case.name for case in first] == [case.name for case in second]
    assert [case.request for case in first] == [case.request for case in second]


def test_run_benchmark_rejects_invalid_mode_arguments() -> None:
    with pytest.raises(ValueError, match="either iterations or duration"):
        bench.run_benchmark(iterations=1, duration=0.1)
    with pytest.raises(ValueError, match="iterations must be positive"):
        bench.run_benchmark(iterations=0)
    with pytest.raises(ValueError, match="duration must be positive"):
        bench.run_benchmark(duration=0)
    with pytest.raises(ValueError, match="iterations must be an integer"):
        bench.run_benchmark(iterations=True)
    with pytest.raises(ValueError, match="iterations must be an integer"):
        bench.run_benchmark(iterations=1.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="duration must be a positive finite number"):
        bench.run_benchmark(duration=float("nan"))
    with pytest.raises(ValueError, match="duration must be a positive finite number"):
        bench.run_benchmark(duration=float("inf"))
    with pytest.raises(ValueError, match="duration must be a positive finite number"):
        bench.run_benchmark(duration=True)


def test_unexpected_operation_error_fails_clearly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*args: object, **kwargs: object) -> dict[str, Any]:
        raise RuntimeError("evaluator exploded")

    monkeypatch.setattr(bench, "evaluate_request", boom)

    with pytest.raises(
        bench.BenchmarkError,
        match=(
            r"evaluate_request failed on case 'allow-read': "
            r"RuntimeError: evaluator exploded"
        ),
    ):
        bench.run_benchmark(iterations=1)


def test_invalid_decision_fails_clearly(monkeypatch: pytest.MonkeyPatch) -> None:
    class BadResult:
        decision = "maybe"

    monkeypatch.setattr(bench.Policy, "decide", lambda self, request: BadResult())

    with pytest.raises(
        bench.BenchmarkError,
        match=r"Policy\.decide returned invalid decision 'maybe'",
    ):
        bench.run_benchmark(iterations=1)


def test_main_reports_benchmark_failure_with_nonzero_exit(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(**kwargs: object) -> dict[str, object]:
        raise bench.BenchmarkError("evaluate_request failed on case 'allow-read'")

    monkeypatch.setattr(bench, "run_benchmark", fail)

    assert bench.main(["--iterations", "1"]) == 1
    captured = capsys.readouterr()
    assert "security evaluation benchmark failed" in captured.err
    assert "evaluate_request failed" in captured.err


def test_main_prints_summary_table(capsys: pytest.CaptureFixture[str]) -> None:
    assert bench.main(["--iterations", "2"]) == 0
    captured = capsys.readouterr()
    assert "snagline security evaluation benchmark" in captured.out
    assert "Policy.decide" in captured.out
    assert "SecurityScoringEngine.evaluate" in captured.out
    assert "evaluate_request" in captured.out
