# Build your first adapter: a step-by-step tutorial

This tutorial takes you from an empty file to a passing test for a new
SNAGLINE adapter. You will wrap a minimal fake host, map its calls to
`StepEvent`s, verify loop detection and fail-open behavior, and register the
result where contributors look for integrations.

The example is stdlib-only: it needs no optional extra and no network. If you
are integrating a real framework, the same shape applies; the last section
explains where framework imports and optional extras belong.

## Before you start

Read the contracts first, then keep these reference files open as you work:

- [docs/ADAPTER_GUIDE.md](ADAPTER_GUIDE.md) -- adapter rules, signatures,
  privacy, side-effect marking, and teardown.
- `src/snagline/adapters/raw.py` -- the smallest shipped adapter, a context
  manager yielding a `step()` callable.
- `tests/adapters/test_raw_adapter.py` -- an offline fake-host test for the raw
  adapter.
- `tests/test_raw_watch_teardown.py` -- proves `end_episode` runs on normal and
  exceptional exits.
- `src/snagline/events.py` -- the `StepEvent` schema, `make_signature`, and
  `step_clock`.
- `src/snagline/monitor.py` -- `Monitor.ingest`, `Monitor.end_episode`, and the
  fail-open guarantee.

Set up the development environment as described in
[CONTRIBUTING.md](../CONTRIBUTING.md). The core has zero runtime dependencies;
you do not need to install any framework extra for this tutorial.

## Zero-dependency core vs. optional-dependency adapters

SNAGLINE's core is stdlib-only. Adapters sit at the boundary, so they follow one
of two patterns:

| Kind | Examples | Dependency rule |
|------|----------|-----------------|
| Zero-dependency core adapters | `src/snagline/adapters/raw.py`, `src/snagline/adapters/claude_code.py`, `src/snagline/adapters/openai.py`, `src/snagline/adapters/anthropic.py`, `src/snagline/adapters/continuum_adapter.py` | Importable and usable on a stdlib-only install. The OpenAI/Anthropic/continuum extras only support bundled demos or name distributions; the adapter code itself is duck-typed or guarded. |
| Optional-dependency framework adapters | `src/snagline/adapters/langchain_adapter.py`, `src/snagline/adapters/langgraph_adapter.py`, `src/snagline/adapters/autogen.py`, `src/snagline/adapters/crewai.py` | The framework is an optional extra (`snagline[langchain]`, `snagline[langgraph]`, `snagline[autogen]`, `snagline[crewai]`). Modules still guard or duck-type their imports so CI can import and unit-test them without the framework installed. |

For a new adapter, prefer duck-typing or a guarded import so the module stays
import-safe without the framework. If your adapter truly needs a framework
package, declare an optional extra in `pyproject.toml`; never add it to the
required `dependencies` list, which must stay empty. Keep the tutorial's
stdlib-only example in core style.

## Step 1: Create the adapter and a fake host

Create a file named `fake_host_adapter.py` in a scratch directory. The file
below contains the fake host, the adapter, a recording sink, and a `run_demo()`
entry point so the whole block runs on its own.

```python
# fake_host_adapter.py
"""Minimal zero-dependency adapter for the fake host in docs/ADAPTER_TUTORIAL.md."""

from __future__ import annotations

import itertools
import json
import logging
from collections.abc import Callable, Iterator
from typing import Any

from snagline import Config, Monitor
from snagline.events import StepEvent, make_signature, step_clock

logger = logging.getLogger("snagline")


class FakeHost:
    """Stand-in for the framework you are integrating."""

    def run(self) -> Iterator[dict[str, Any]]:
        yield {
            "tool": "search",
            "args": {"q": "snagline adapter tutorial"},
            "request_id": "req-0",
            "latency_ms": 42.0,
            "tokens_in": 120,
            "tokens_out": 8,
        }
        for attempt in range(4):
            yield {
                "tool": "fetch",
                "args": {"url": "https://example.invalid/status"},
                "request_id": f"req-{attempt + 1}",
                "attempt": attempt,
                "latency_ms": 51.0,
                "tokens_in": 80,
                "tokens_out": 4,
            }


class FakeHostAdapter:
    """Translate FakeHost calls into StepEvents and ingest them fail-open."""

    def __init__(
        self,
        monitor: Any,
        episode_id: str,
        *,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if not isinstance(episode_id, str) or not episode_id.strip():
            raise ValueError("episode_id must be a non-empty string")
        self._monitor = monitor
        self._episode_id = episode_id
        self._clock = clock or step_clock
        self._counter = itertools.count()

    def observe(self, call: dict[str, Any]) -> StepEvent | None:
        try:
            tool = call.get("tool")
            if not isinstance(tool, str) or not tool.strip():
                return None
            stable_args = json.dumps(
                call.get("args") or {}, sort_keys=True, default=str
            )
            event = StepEvent(
                step_id=str(next(self._counter)),
                episode_id=self._episode_id,
                timestamp=self._clock(),
                action_type="tool_call",
                action_signature=make_signature("tool_call", tool, stable_args),
                tool_name=tool,
                latency_ms=call.get("latency_ms"),
                error=bool(call.get("error", False)),
                error_type=call.get("error_type"),
                tokens_in=call.get("tokens_in"),
                tokens_out=call.get("tokens_out"),
                metadata={"adapter": "fake_host"},
            )
            self._monitor.ingest(event)
            return event
        except Exception:
            logger.warning(
                "snagline fake_host adapter observation failed; event dropped"
            )
            return None

    def close(self) -> None:
        try:
            self._monitor.end_episode(self._episode_id)
        except Exception:
            logger.warning(
                "snagline fake_host adapter end_episode raised; ignoring (fail-open)"
            )


class RecordingSink:
    """Collect FailureRisks so the demo and tests can assert on them."""

    def __init__(self) -> None:
        self.risks: list[Any] = []

    def emit(self, risk: Any) -> None:
        self.risks.append(risk)


def run_demo() -> list[Any]:
    sink = RecordingSink()
    monitor = Monitor.default(config=Config(), sinks=[sink])
    adapter = FakeHostAdapter(monitor, "demo-episode")
    try:
        for call in FakeHost().run():
            adapter.observe(call)
    finally:
        adapter.close()
    return sink.risks


if __name__ == "__main__":
    print("risks:", [risk.trigger for risk in run_demo()])
```

Why each part exists:

- **Episode identity.** `episode_id` names one run or session, not one tool
  call. Validate it at construction so a bad id fails before the host loop
  starts, like `src/snagline/adapters/raw.py` does. All events from that run
  share the same `episode_id`, and `step_id` is a dense per-run counter.
- **Signature design.** `make_signature` receives the logical action: tool name
  plus canonicalized arguments (`sort_keys=True`). The fake host's `request_id`
  and `attempt` fields are deliberately ignored: timestamps, request ids,
  nonces, and retry counters are volatile and must not enter the signature, or
  every retry looks unique and loop detection never fires. Conversely, do not
  pass a constant empty string for real arguments, or unrelated calls collapse
  into one false loop.
- **Latency and token fields.** `latency_ms` feeds the CUSUM latency detector
  for `tool_call` steps; `tokens_in` and `tokens_out` feed token-volume
  detectors when enabled. They are optional, but pass them through when the host
  provides them. `StepEvent` validates their types, and a malformed value makes
  event construction raise, which the adapter catches fail-open.
- **Privacy.** Raw arguments enter only the one-way SHA-256 signature. The
  `metadata` dict carries structural provenance (`{"adapter": "fake_host"}`),
  never prompt text, tool arguments, or responses. Detectors never read
  `metadata`, and sinks must not forward it.
- **Fail-open behavior.** `observe` catches mapping and ingest failures, logs a
  warning on the `snagline` logger, and returns `None`; `close` does the same
  for `end_episode`. Do not catch host exceptions outside the observation path:
  a monitoring failure must never break the host, but the adapter should not
  swallow the host's own errors.
- **Teardown.** `close` calls `monitor.end_episode(episode_id)` so per-episode
  detector state (loop windows, CUSUM baselines, retained episode ids) is
  released. Call it from a `finally` block, or expose a context manager like
  `src/snagline/adapters/raw.py` does. Without teardown the Monitor retains the
  episode until LRU eviction, and reused episode ids can inherit stale state.

## Step 2: Run the adapter

From the repository root, with the file in the current directory and `src` on
`PYTHONPATH`:

```bash
PYTHONPATH=src python fake_host_adapter.py
```

The four identical `fetch` calls have the same signature, so the default loop
detector fires once and the script prints:

```text
risks: ['loop']
```

No optional extra was installed: this is the zero-dependency core path.

## Step 3: Test it with a fake host

Create `test_fake_host_adapter.py` next to the adapter. The tests are offline
and deterministic: they drive the fake host directly, assert the mapped fields
and signature, check privacy, cover malformed input and monitor faults, and
verify that `close()` clears per-episode state.

```python
# test_fake_host_adapter.py
"""Offline tests for the tutorial adapter in docs/ADAPTER_TUTORIAL.md."""

from __future__ import annotations

from typing import Any

import pytest

from fake_host_adapter import FakeHost, FakeHostAdapter, RecordingSink, run_demo
from snagline import Monitor
from snagline.detectors.loop import LoopDetector


class _BoomMonitor:
    def ingest(self, event: Any) -> None:
        raise RuntimeError("monitor ingest failed")

    def end_episode(self, episode_id: str) -> None:
        raise RuntimeError("monitor end_episode failed")


def test_demo_reports_a_loop_risk() -> None:
    risks = run_demo()
    assert [risk.trigger for risk in risks] == ["loop"]
    assert all(risk.episode_id == "demo-episode" for risk in risks)


def test_events_carry_identity_signature_latency_and_tokens() -> None:
    sink = RecordingSink()
    monitor = Monitor([LoopDetector()], [sink])
    adapter = FakeHostAdapter(monitor, "ep-1")
    events = [adapter.observe(call) for call in FakeHost().run()]
    adapter.close()

    assert all(event is not None for event in events)
    first = events[0]
    assert first is not None
    assert first.episode_id == "ep-1"
    assert first.step_id == "0"
    assert first.latency_ms == 42.0
    assert first.tokens_in == 120
    assert first.tokens_out == 8
    fetch = [
        event
        for event in events
        if event is not None and event.tool_name == "fetch"
    ]
    assert len(fetch) == 4
    assert len({event.action_signature for event in fetch}) == 1
    assert fetch[0].action_signature != first.action_signature
    assert first.metadata == {"adapter": "fake_host"}
    assert "snagline adapter tutorial" not in str(first.metadata)


@pytest.mark.parametrize("episode_id", ["", "   ", None, 42])
def test_invalid_episode_id_is_rejected_at_setup(episode_id: Any) -> None:
    with pytest.raises(ValueError, match="episode_id"):
        FakeHostAdapter(Monitor([], []), episode_id)


def test_malformed_host_calls_and_monitor_faults_are_fail_open() -> None:
    sink = RecordingSink()
    monitor = Monitor([LoopDetector()], [sink])
    adapter = FakeHostAdapter(monitor, "ep-fail-open")

    assert adapter.observe({"tool": "", "args": {}}) is None
    assert adapter.observe({"tool": "search", "latency_ms": "slow"}) is None
    assert sink.risks == []

    boom = FakeHostAdapter(_BoomMonitor(), "ep-boom")
    assert boom.observe({"tool": "search", "args": {"q": "x"}}) is None
    boom.close()


def test_close_clears_per_episode_state() -> None:
    sink = RecordingSink()
    monitor = Monitor(
        [LoopDetector(window_size=4, repeat_threshold=3)],
        [sink],
    )
    adapter = FakeHostAdapter(monitor, "ep-reused")
    for _ in range(2):
        adapter.observe({"tool": "retry", "args": {"q": "x"}})
    assert monitor.retained_episodes == 1

    adapter.close()
    assert monitor.retained_episodes == 0

    second_run = FakeHostAdapter(monitor, "ep-reused")
    for _ in range(2):
        second_run.observe({"tool": "retry", "args": {"q": "x"}})
    second_run.close()
    assert sink.risks == []
```

Run the focused test without the package-wide coverage gate:

```bash
PYTHONPATH=src python -m pytest test_fake_host_adapter.py -q --no-cov
```

If you move the test into the repository, place it under `tests/adapters/` as
`test_fake_host_adapter.py` and run:

```bash
PYTHONPATH=src python -m pytest tests/adapters/test_fake_host_adapter.py -q --no-cov
```

Before opening a pull request, run the full gates from
[CONTRIBUTING.md](../CONTRIBUTING.md): `ruff check src tests`,
`ruff format --check src tests`, `mypy src tests`, and
`python -m pytest tests/ -q`.

## Step 4: Register the adapter

A new adapter is discoverable only if contributors and users can find it. Update
the places that list integrations:

1. Add a row to the **Framework Integration** table in `README.md`:

   ```markdown
   | My framework | `my_adapter.py` | `pip install snagline[myframework]` | One-line wiring note. |
   ```

   Use `(built-in)` in the Install column for a zero-dependency adapter like
   `raw.py`; use the optional extra name only when the adapter genuinely needs
   one. Never add a required dependency to `dependencies = []`.

2. Add a row to the **Languages and runtimes** table in
   [docs/INTEGRATION_MATRIX.md](INTEGRATION_MATRIX.md), and mention the adapter
   under **Write your own adapter** if it has a special wiring shape.

3. Add the module to the **Reference adapters** table in
   [docs/ADAPTER_GUIDE.md](ADAPTER_GUIDE.md), naming the host and the pattern
   it follows (callback handler, stream wrapper, context manager, or bridge).

4. Add a changelog fragment under `changelog.d/` named
   `<issue>.<type>.md` (for example `1325.added.md`); do not edit
   `CHANGELOG.md` directly. The fragment body is one bullet without a leading
   dash.

5. If the adapter is stdlib-only, keep it free of framework imports. If it needs
   a framework, guard the import or duck-type the host objects, add the optional
   extra to `pyproject.toml`, and keep unit tests offline by using fake host
   objects like the ones in this tutorial.

## Checklist

- [ ] `episode_id` is validated at setup and shared by every event in one run.
- [ ] The signature includes the logical action and excludes volatile fields.
- [ ] `latency_ms`, `tokens_in`, and `tokens_out` are passed through when the
      host supplies them.
- [ ] `metadata` contains no raw prompt, response, or argument content.
- [ ] Mapping, ingest, and teardown failures are fail-open and never raise into
      the host.
- [ ] Teardown calls `monitor.end_episode(episode_id)` in a `finally` block or
      context manager exit.
- [ ] Tests use a fake host, run offline, and cover both detection and silence.
- [ ] The adapter is listed in the README and integration matrix, with a
      changelog fragment.

For detector contracts, see [docs/DETECTOR_GUIDE.md](DETECTOR_GUIDE.md). For
non-Python agents and process-level bridges, see
[docs/FRAMEWORK_BRIDGES.md](FRAMEWORK_BRIDGES.md).

---
*Licensed under the Apache License, Version 2.0. Contributions are welcome.*
