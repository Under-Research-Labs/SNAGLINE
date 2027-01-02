"""Opt-in live end-to-end test against the real CONTINUUM package (issue #1323).

Unlike the fake-storage unit tests, this module imports the real ``continuum``
package, drives a real ``ActionLedger.claim`` through ``ContinuumAdapter``
ingestion and ``ContinuumSink`` escalation, and verifies that the ledger
records ``requires_review`` for the claimed action key. It uses CONTINUUM's
own concrete ``Storage`` implementation with temporary files under
``tmp_path``; if no real ``Storage`` can be constructed it fails rather than
falling back to a fake, so this test always exercises the real API surface.

The whole module skips cleanly when the optional ``snagline[continuum]`` extra
is not installed, so the core zero-dependency test matrix stays green.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from pathlib import Path
from typing import Any

import pytest

from snagline import Monitor
from snagline.adapters.continuum_adapter import ContinuumAdapter
from snagline.events import StepEvent, make_signature
from snagline.risk import FailureRisk
from snagline.sinks.continuum_sink import ContinuumSink

pytest.importorskip("continuum")
_actions_mod = pytest.importorskip("continuum.actions")
pytest.importorskip("continuum.events")

ActionLedger = _actions_mod.ActionLedger


def _close_quietly(storage: Any) -> None:
    close = getattr(storage, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass


def _construct_storage(cls: type[Any], path: Path) -> Any | None:
    attempts: list[tuple[tuple[Any, ...], dict[str, Any]]] = [
        ((path,), {}),
        ((str(path),), {}),
        ((), {"db_path": path}),
        ((), {"db_path": str(path)}),
        ((), {"path": path}),
        ((), {"path": str(path)}),
        ((), {"database_path": path}),
        ((), {"database_path": str(path)}),
        ((), {"file_path": path}),
        ((), {"file_path": str(path)}),
        ((), {"database": path}),
        ((), {"database": str(path)}),
    ]
    for args, kwargs in attempts:
        try:
            storage = cls(*args, **kwargs)
        except Exception:
            continue
        if all(
            callable(getattr(storage, method, None))
            for method in ("read_events", "last_sequence", "append_event")
        ):
            return storage
        _close_quietly(storage)
    return None


def _open_temporary_storage(tmp_path: Path) -> Any:
    """Construct a real CONTINUUM Storage rooted inside ``tmp_path``."""
    base_mod = importlib.import_module("continuum.storage.base")
    base = base_mod.Storage

    modules: list[Any] = []
    root = importlib.import_module("continuum.storage")
    modules.append(root)
    package_path = getattr(root, "__path__", None)
    if package_path is not None:
        for info in pkgutil.walk_packages(package_path, root.__name__ + "."):
            try:
                modules.append(importlib.import_module(info.name))
            except Exception:
                continue

    candidates: list[type[Any]] = []
    for module in modules:
        for value in vars(module).values():
            if not inspect.isclass(value) or value is base:
                continue
            try:
                is_storage = issubclass(value, base)
            except Exception:
                continue
            if is_storage and not inspect.isabstract(value) and value not in candidates:
                candidates.append(value)

    def priority(cls: type[Any]) -> tuple[int, str]:
        name = cls.__name__.lower()
        file_like = any(
            tag in name for tag in ("sqlite", "file", "disk", "json", "journal")
        )
        return (0 if file_like else 1, name)

    for cls in sorted(candidates, key=priority):
        storage = _construct_storage(cls, tmp_path / "continuum-live.db")
        if storage is not None:
            return storage
    pytest.fail(
        "no concrete CONTINUUM Storage could be constructed under tmp_path "
        f"(candidates: {[cls.__name__ for cls in candidates]})"
    )


class _RiskOnClaim:
    """Deterministic detector that turns the live claim event into one risk."""

    name = "live-claim-risk"

    def __init__(self) -> None:
        self.events: list[StepEvent] = []
        self._fired = False

    def observe(self, event: StepEvent) -> FailureRisk | None:
        self.events.append(event)
        status = str(event.metadata.get("status", "")).lower()
        if (
            not self._fired
            and event.action_type == "tool_call"
            and status != "requires_review"
        ):
            self._fired = True
            return FailureRisk(
                episode_id=event.episode_id,
                step_id=event.step_id,
                score=0.9,
                trigger="loop",
                detail="live continuum claim escalation",
                timestamp=event.timestamp,
            )
        return None

    def reset(self, episode_id: str) -> None:
        pass


def test_live_continuum_claim_ingest_and_sink_escalation(tmp_path: Path) -> None:
    """Real ActionLedger -> adapter -> Monitor -> ContinuumSink -> review."""
    storage = _open_temporary_storage(tmp_path)
    try:
        run_id = "run-continuum-live"
        ledger = ActionLedger(storage, run_id)
        outcome = ledger.claim("send_email", {"to": "ops@example.com"})
        action_key = str(outcome.key)

        detector = _RiskOnClaim()
        sink = ContinuumSink(
            storage,
            run_id,
            key_from_risk=lambda _risk: action_key,
        )
        monitor = Monitor([detector], [sink])
        adapter = ContinuumAdapter(
            monitor,
            storage,
            run_id,
            start_at_tail=False,
        )

        assert adapter.poll() >= 1
        claimed = [
            event
            for event in detector.events
            if event.action_type == "tool_call"
            and str(event.metadata.get("status", "")).lower() != "requires_review"
        ]
        assert claimed, "the real claim was not translated into a tool_call step"
        expected_key_hash = make_signature("key", None, action_key)[:16]
        assert any(
            event.metadata.get("action_key_hash") == expected_key_hash
            for event in claimed
        ), "the claimed action key was not preserved by the adapter"

        # The sink escalated inside Monitor.ingest(); poll again so the
        # adapter consumes the ledger event written by flag_for_review().
        assert adapter.poll() >= 1
        review_steps = [
            event
            for event in detector.events
            if event.action_type == "tool_call"
            and str(event.metadata.get("status", "")).lower() == "requires_review"
        ]
        assert review_steps, "the real ledger did not record REQUIRES_REVIEW"
        assert any(
            event.metadata.get("action_key_hash") == expected_key_hash
            for event in review_steps
        ), "REQUIRES_REVIEW was not recorded for the claimed action key"

        recorded = list(storage.read_events(run_id, after_sequence=0))
        assert any(
            str((getattr(event, "payload", None) or {}).get("status")).lower()
            == "requires_review"
            for event in recorded
        )
    finally:
        _close_quietly(storage)
