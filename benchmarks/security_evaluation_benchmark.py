"""Security evaluation throughput and latency benchmark (issue #1382).

Measures the pre-execution security path -- policy decisions, security risk
scoring and full request evaluation -- across a deterministic set of synthetic
tool requests and a representative fail-closed policy.

Run directly::

    PYTHONPATH=src python3 benchmarks/security_evaluation_benchmark.py

or from an installed package::

    python3 benchmarks/security_evaluation_benchmark.py

The script is stdlib-only and offline. It measures sequential latency
percentiles (p50, p95, p99) and operations per second for
``Policy.decide``, ``SecurityScoringEngine.evaluate`` and
``evaluate_request`` with a precompiled policy. Choose either a fixed number
of operations per entrypoint (``--iterations``) or a time budget per
entrypoint (``--duration``). The default run is bounded and quiet.
"""

from __future__ import annotations

import argparse
import math
import statistics
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from snagline.authorize import Policy, ToolRequest, policy_from_dict
from snagline.security_evaluation import evaluate_request
from snagline.security_scoring import SecurityScoringEngine

DEFAULT_ITERATIONS = 1000
_DECISIONS = frozenset({"allow", "ask", "deny"})


class BenchmarkError(RuntimeError):
    """Raised when a benchmark operation fails or returns an invalid result."""


@dataclass(frozen=True, slots=True)
class _Case:
    """One deterministic synthetic tool request and its scoring findings."""

    name: str
    request: ToolRequest
    findings: list[dict[str, Any]] | None = None


def _build_policy() -> Policy:
    """Build a representative fail-closed policy with security rules."""
    return policy_from_dict(
        {
            "profile": "fail_closed",
            "default_decision": "deny",
            "agent_allowlists": {
                "researcher": ["Read", "Grep", "Write"],
                "operator": ["Read", "Grep", "Write", "Bash"],
            },
            "rules": [
                {"type": "allow_tools", "tools": ["Read", "Grep"]},
                {"type": "ask_tools", "tools": ["Write"]},
                {"type": "deny_tools", "tools": ["Bash"]},
                {"type": "deny_resource", "patterns": ["*.pem", "/etc/ssh/*"]},
                {
                    "type": "shell_threats",
                    "decision": "deny",
                    "min_severity": "warning",
                },
                {
                    "type": "path_security",
                    "decision": "deny",
                    "min_severity": "warning",
                    "allowed_roots": ["/workspace"],
                    "base_dir": "/workspace",
                },
                {
                    "type": "secret_exposure",
                    "decision": "deny",
                    "min_severity": "warning",
                },
            ],
        }
    )


def _build_cases() -> tuple[_Case, ...]:
    """Deterministic synthetic requests covering allow, ask and deny paths."""
    return (
        _Case(
            name="allow-read",
            request=ToolRequest(
                tool_name="Read",
                action="read",
                resource="src/main.py",
                tool_input={"file_path": "src/main.py"},
                agent_id="researcher",
            ),
        ),
        _Case(
            name="allow-grep",
            request=ToolRequest(
                tool_name="Grep",
                action="read",
                resource="src",
                tool_input={"path": "src", "pattern": "TODO"},
                agent_id="researcher",
            ),
        ),
        _Case(
            name="ask-write",
            request=ToolRequest(
                tool_name="Write",
                action="write",
                resource="/workspace/notes.md",
                tool_input={
                    "file_path": "/workspace/notes.md",
                    "content": "hello",
                },
                agent_id="researcher",
            ),
        ),
        _Case(
            name="deny-shell",
            request=ToolRequest(
                tool_name="Bash",
                action="execute",
                resource="rm -rf /workspace/tmp",
                tool_input={"command": "rm -rf /workspace/tmp"},
                agent_id="researcher",
            ),
            findings=[
                {
                    "rule_id": "destructive_command",
                    "severity": "critical",
                    "reason": "Destructive shell command detected",
                }
            ],
        ),
        _Case(
            name="deny-agent",
            request=ToolRequest(
                tool_name="Read",
                action="read",
                resource="src/main.py",
                tool_input={"file_path": "src/main.py"},
                agent_id="untrusted",
            ),
        ),
        _Case(
            name="deny-path-root",
            request=ToolRequest(
                tool_name="Read",
                action="read",
                resource="/tmp/notes.txt",
                tool_input={"file_path": "/tmp/notes.txt"},
                agent_id="researcher",
            ),
            findings=[
                {
                    "rule_id": "path_security",
                    "severity": "critical",
                    "reason": "Path is outside allowed roots",
                }
            ],
        ),
        _Case(
            name="deny-resource",
            request=ToolRequest(
                tool_name="Read",
                action="read",
                resource="/etc/ssh/id_rsa",
                tool_input={"file_path": "/etc/ssh/id_rsa"},
                agent_id="researcher",
            ),
        ),
        _Case(
            name="deny-secret",
            request=ToolRequest(
                tool_name="Write",
                action="write",
                resource="/workspace/notes.txt",
                tool_input={
                    "file_path": "/workspace/notes.txt",
                    "content": (
                        "aws key AKIAIOSFODNN7EXAMPLE "
                        "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
                    ),
                },
                agent_id="researcher",
            ),
            findings=[
                {
                    "rule_id": "aws_access_key",
                    "severity": "critical",
                    "reason": "Secret pattern matched: aws_access_key",
                }
            ],
        ),
    )


def _validate_decision(decision: object, operation: str, case_name: str) -> None:
    if not isinstance(decision, str) or decision not in _DECISIONS:
        raise BenchmarkError(
            f"{operation} returned invalid decision {decision!r} for case {case_name!r}"
        )


def _policy_decide(policy: Policy, case: _Case) -> None:
    result = policy.decide(case.request)
    _validate_decision(result.decision, "Policy.decide", case.name)


def _score_request(engine: SecurityScoringEngine, case: _Case) -> None:
    result = engine.evaluate(
        tool_name=case.request.tool_name,
        action=case.request.action,
        resource=case.request.resource,
        findings=case.findings,
    )
    _validate_decision(result.decision, "SecurityScoringEngine.evaluate", case.name)


def _evaluate_request(
    policy: Policy, engine: SecurityScoringEngine, case: _Case
) -> None:
    result = evaluate_request(
        tool_name=case.request.tool_name,
        action=case.request.action,
        resource=case.request.resource,
        tool_input=case.request.tool_input,
        agent_id=case.request.agent_id,
        policy=policy,
        scoring_engine=engine,
    )
    if not isinstance(result, Mapping):
        raise BenchmarkError(
            f"evaluate_request returned {type(result).__name__}, expected a mapping"
        )
    _validate_decision(result.get("decision"), "evaluate_request", case.name)


def _percentile_ms(latencies: list[float], percentile: float) -> float:
    """Nearest-rank percentile in milliseconds."""
    ordered = sorted(latencies)
    index = math.ceil(percentile / 100.0 * len(ordered)) - 1
    index = max(0, min(len(ordered) - 1, index))
    return ordered[index] * 1000.0


def _measure_operation(
    operation_name: str,
    cases: tuple[_Case, ...],
    operation: Callable[[_Case], None],
    *,
    iterations: int | None,
    duration: float | None,
) -> dict[str, Any]:
    latencies: list[float] = []
    started = time.perf_counter()
    deadline = started + duration if duration is not None else None
    index = 0
    while True:
        if duration is None and iterations is not None and index >= iterations:
            break
        case = cases[index % len(cases)]
        t0 = time.perf_counter()
        try:
            operation(case)
        except BenchmarkError:
            raise
        except Exception as exc:
            raise BenchmarkError(
                f"{operation_name} failed on case {case.name!r}: "
                f"{type(exc).__name__}: {exc}"
            ) from exc
        t1 = time.perf_counter()
        latencies.append(t1 - t0)
        index += 1
        if deadline is not None and time.perf_counter() >= deadline:
            break

    elapsed = time.perf_counter() - started
    operations = len(latencies)
    return {
        "operation": operation_name,
        "operations": operations,
        "ops_per_sec": operations / elapsed if elapsed > 0 else 0.0,
        "p50_ms": _percentile_ms(latencies, 50.0),
        "p95_ms": _percentile_ms(latencies, 95.0),
        "p99_ms": _percentile_ms(latencies, 99.0),
        "mean_ms": statistics.fmean(latencies) * 1000.0,
    }


def run_benchmark(
    iterations: int | None = None,
    duration: float | None = None,
) -> dict[str, Any]:
    """Measure sequential security decisions, scoring and request evaluation.

    Pass ``iterations`` for a fixed operation count per entrypoint or
    ``duration`` for a time budget per entrypoint. With neither, the bounded
    default of ``DEFAULT_ITERATIONS`` operations per entrypoint is used.
    """
    if iterations is not None and duration is not None:
        raise ValueError("specify either iterations or duration, not both")
    if duration is not None:
        if isinstance(duration, bool) or not isinstance(duration, (int, float)):
            raise ValueError("duration must be a positive finite number")
        if not math.isfinite(duration):
            raise ValueError("duration must be a positive finite number")
        if duration <= 0:
            raise ValueError("duration must be positive")
    else:
        if iterations is None:
            iterations = DEFAULT_ITERATIONS
        if isinstance(iterations, bool) or not isinstance(iterations, int):
            raise ValueError("iterations must be an integer")
        if iterations <= 0:
            raise ValueError("iterations must be positive")

    policy = _build_policy()
    engine = SecurityScoringEngine()
    cases = _build_cases()
    operations: tuple[tuple[str, Callable[[_Case], None]], ...] = (
        ("Policy.decide", lambda case: _policy_decide(policy, case)),
        (
            "SecurityScoringEngine.evaluate",
            lambda case: _score_request(engine, case),
        ),
        (
            "evaluate_request",
            lambda case: _evaluate_request(policy, engine, case),
        ),
    )
    results = [
        _measure_operation(
            operation_name,
            cases,
            operation,
            iterations=iterations,
            duration=duration,
        )
        for operation_name, operation in operations
    ]
    return {
        "iterations": iterations,
        "duration": duration,
        "cases": len(cases),
        "results": results,
    }


def format_summary(stats: dict[str, Any]) -> str:
    lines = ["snagline security evaluation benchmark"]
    if stats["duration"] is not None:
        lines.append(f"  mode: duration={stats['duration']}s per operation")
    else:
        lines.append(f"  mode: iterations={stats['iterations']} per operation")
    lines.append("")
    header = (
        f"{'operation':<31} {'operations':>10} {'ops/sec':>12} "
        f"{'p50 ms':>10} {'p95 ms':>10} {'p99 ms':>10}"
    )
    lines.append(header)
    lines.append("-" * len(header))
    for row in stats["results"]:
        lines.append(
            f"{row['operation']:<31} {row['operations']:>10d} "
            f"{row['ops_per_sec']:>12.1f} {row['p50_ms']:>10.4f} "
            f"{row['p95_ms']:>10.4f} {row['p99_ms']:>10.4f}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Benchmark SNAGLINE pre-execution security decisions, risk scoring "
            "and request evaluation."
        )
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--iterations",
        type=int,
        default=None,
        help=(
            "operations per entrypoint "
            f"(default: {DEFAULT_ITERATIONS} when --duration is not given)"
        ),
    )
    mode.add_argument(
        "--duration",
        type=float,
        default=None,
        help="time budget in seconds per entrypoint",
    )
    args = parser.parse_args(argv)
    try:
        stats = run_benchmark(iterations=args.iterations, duration=args.duration)
    except (BenchmarkError, ValueError) as exc:
        print(
            f"snagline security evaluation benchmark failed: {exc}",
            file=sys.stderr,
        )
        return 1
    print(format_summary(stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
