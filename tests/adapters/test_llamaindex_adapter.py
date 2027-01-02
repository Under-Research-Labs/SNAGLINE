"""Offline tests for the LlamaIndex callback adapter (issue #1383).

These drive ``SnaglineLlamaIndexHandler`` directly with fake callback payloads
and event types, so they run with no LlamaIndex installed. The module guards
its optional import for exactly this reason.
"""

from __future__ import annotations

import time
from typing import Any, cast

import pytest

from snagline.adapters.llamaindex_adapter import (
    LlamaIndexCallbackHandler,
    SnaglineCallbackHandler,
    SnaglineLlamaIndexCallbackHandler,
    SnaglineLlamaIndexHandler,
)
from snagline.events import StepEvent
from snagline.monitor import Monitor
from snagline.risk import FailureRisk


class RecordingSink:
    def __init__(self) -> None:
        self.risks: list[FailureRisk] = []

    def emit(self, risk: FailureRisk) -> None:
        self.risks.append(risk)


class RecMonitor(Monitor):
    """Monitor that records ingested events and ended episodes."""

    def __init__(
        self,
        detectors: list[Any],
        sinks: list[Any],
        fail_open: bool = True,
    ) -> None:
        super().__init__(detectors, sinks, fail_open=fail_open)
        self.events: list[StepEvent] = []
        self.ended: list[str] = []

    def ingest(self, event: StepEvent) -> None:
        self.events.append(event)
        super().ingest(event)

    def end_episode(self, episode_id: str) -> None:
        self.ended.append(episode_id)
        super().end_episode(episode_id)


def _monitor() -> RecMonitor:
    return cast(RecMonitor, RecMonitor.default(sinks=[RecordingSink()]))


class FakeEventType:
    """Duck-types LlamaIndex's ``CBEventType`` enum."""

    def __init__(self, value: str) -> None:
        self.value = value

    def __repr__(self) -> str:
        return f"FakeEventType({self.value!r})"


class FakePayload:
    """Duck-types a LlamaIndex payload object with attributes and model_dump."""

    def __init__(self, **fields: Any) -> None:
        self._fields = fields
        for key, value in fields.items():
            setattr(self, key, value)

    def model_dump(self) -> dict[str, Any]:
        return dict(self._fields)


class FakeModel:
    def __init__(self, **fields: Any) -> None:
        for key, value in fields.items():
            setattr(self, key, value)


T0 = 1024.0
SUB_MS_S = 2**-10


def _script(*values: float):
    reads = iter(values)
    return lambda: next(reads)


def test_aliases_point_at_handler() -> None:
    assert SnaglineLlamaIndexCallbackHandler is SnaglineLlamaIndexHandler
    assert SnaglineCallbackHandler is SnaglineLlamaIndexHandler
    assert LlamaIndexCallbackHandler is SnaglineLlamaIndexHandler
    assert SnaglineLlamaIndexHandler.class_name() == "snagline_llamaindex_handler"


def test_tool_success_emits_event_with_latency() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-tool", clock=_script(10.0, 11.0, 12.0))
    eid = handler.on_event_start(
        FakeEventType("function_call"),
        {"tool_name": "search", "arguments": {"query": "cat"}},
        "evt-1",
    )
    assert eid == "evt-1"
    handler.on_event_end(FakeEventType("function_call"), {}, "evt-1")

    assert len(mon.events) == 1
    event = mon.events[0]
    assert event.action_type == "tool_call"
    assert event.tool_name == "search"
    assert event.latency_ms == 1000.0
    assert event.error is False
    assert event.metadata["adapter"] == "llamaindex"


def test_tool_error_emits_error_event_with_latency() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-err", clock=_script(10.0, 10.25, 11.0))
    handler.on_event_start(FakeEventType("function_call"), {"name": "search"}, "evt-1")
    handler.on_event_error(
        FakeEventType("function_call"), {}, "evt-1", error=RuntimeError("boom")
    )

    event = mon.events[-1]
    assert event.action_type == "tool_call"
    assert event.error is True
    assert event.error_type == "RuntimeError"
    assert event.latency_ms == 250.0


def test_legacy_positional_error_callback_is_supported() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-legacy")
    handler.on_event_start(FakeEventType("llm"), {"prompt": "hi"}, "evt-1")
    handler.on_event_error(
        ValueError("bad"),  # type: ignore[arg-type]
        FakeEventType("llm"),
        {},  # type: ignore[arg-type]
        "evt-1",
    )

    event = mon.events[-1]
    assert event.action_type == "message"
    assert event.error is True
    assert event.error_type == "ValueError"


def test_llm_success_emits_message_with_usage_metadata_tokens() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-llm", clock=_script(1.0, 2.0, 3.0))
    handler.on_event_start(
        FakeEventType("llm"),
        {"model_name": "gpt-test", "messages": [{"role": "user", "content": "hi"}]},
        "llm-1",
    )
    handler.on_event_end(
        FakeEventType("llm"),
        {
            "response": {
                "usage_metadata": {"input_tokens": 11, "output_tokens": 7},
            }
        },
        "llm-1",
    )

    event = mon.events[-1]
    assert event.action_type == "message"
    assert event.tool_name == "gpt-test"
    assert event.tokens_in == 11
    assert event.tokens_out == 7
    assert event.latency_ms == 1000.0


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (
            {"prompt_tokens": 10, "completion_tokens": 20},
            (10, 20),
        ),
        (
            {"token_usage": {"promptTokens": 4, "completionTokens": 5}},
            (4, 5),
        ),
        (
            FakePayload(usage_metadata=FakeModel(input_tokens=3, output_tokens=2)),
            (3, 2),
        ),
        (
            {"usage": {"input_tokens": True, "output_tokens": 6}},
            (None, 6),
        ),
        (
            {"usage": {"prompt_tokens": "12", "completion_tokens": 0}},
            (None, 0),
        ),
        ({"model": "m"}, (None, None)),
    ],
)
def test_llm_token_extraction_shapes(
    payload: Any, expected: tuple[int | None, int | None]
) -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-tokens")
    handler.on_event_start(FakeEventType("llm"), {"prompt": "hi"}, "llm-t")
    handler.on_event_end(FakeEventType("llm"), payload, "llm-t")

    event = mon.events[-1]
    assert (event.tokens_in, event.tokens_out) == expected


def test_llm_error_without_start_uses_payload_error_flag() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-llm-err")
    handler.on_event_error(
        FakeEventType("llm"),
        {"error": True, "error_type": "RateLimitError"},
        "missing-start",
    )

    event = mon.events[-1]
    assert event.action_type == "message"
    assert event.error is True
    assert event.error_type == "RateLimitError"
    assert event.latency_ms is None


def test_end_error_flag_from_payload() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-flag")
    handler.on_event_start(FakeEventType("function_call"), {"name": "tool"}, "t")
    handler.on_event_end(
        FakeEventType("function_call"),
        {"is_error": True, "error_type": "ToolError"},
        "t",
    )

    event = mon.events[-1]
    assert event.error is True
    assert event.error_type == "ToolError"


def test_tool_name_and_args_extraction_from_nested_payload_shapes() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-nested")

    handler.on_event_start(
        FakeEventType("function_call"),
        FakePayload(
            tool_call=FakeModel(tool_name="nested_tool", arguments={"id": "record-0"})
        ),
        "n1",
    )
    handler.on_event_end(FakeEventType("function_call"), {}, "n1")

    handler.on_event_start(
        FakeEventType("tool_call"),
        {"tool_selection": [{"name": "listed_tool", "args": {"q": "a"}}]},
        "n2",
    )
    handler.on_event_end(FakeEventType("tool_call"), {}, "n2")

    assert [e.tool_name for e in mon.events] == ["nested_tool", "listed_tool"]
    assert mon.events[0].action_type == "tool_call"


def test_event_type_forms_are_recognized() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-kinds")

    for i, event_type in enumerate(
        (
            "function_call",
            "tool_use",
            FakeEventType("llm"),
            "CBEventType.LLM",
            "chat",
        )
    ):
        handler.on_event_start(event_type, {"name": "t", "prompt": "p"}, f"e{i}")
        handler.on_event_end(event_type, {}, f"e{i}")

    assert [e.action_type for e in mon.events] == [
        "tool_call",
        "tool_call",
        "message",
        "message",
        "message",
    ]


def test_unknown_event_types_are_ignored() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-ignore")
    handler.on_event_start(FakeEventType("embedding"), {"name": "embed"}, "e1")
    handler.on_event_end(FakeEventType("embedding"), {}, "e1")
    handler.on_event_error(FakeEventType("embedding"), {}, "e1", error=RuntimeError())
    assert mon.events == []


def test_end_without_start_is_ignored() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-no-start")
    handler.on_event_end(FakeEventType("function_call"), {}, "unknown")
    assert mon.events == []


def test_repeated_tool_calls_keep_stable_signature_and_trip_loop_detector() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-loop")
    for i in range(4):
        event_id = f"loop-{i}"
        handler.on_event_start(
            FakeEventType("function_call"),
            {"tool_name": "retry", "arguments": {"query": "same"}},
            event_id,
        )
        handler.on_event_end(FakeEventType("function_call"), {}, event_id)

    signatures = {e.action_signature for e in mon.events}
    assert len(signatures) == 1
    sink = cast(RecordingSink, mon._sinks[0])
    assert any(risk.trigger == "loop" for risk in sink.risks)


def test_distinct_tool_arguments_produce_distinct_signatures() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-sigs")
    for i, record in enumerate(("record-0", "record-1")):
        event_id = f"t-{i}"
        handler.on_event_start(
            FakeEventType("function_call"),
            {"tool_name": "fetch", "arguments": {"id": record}},
            event_id,
        )
        handler.on_event_end(FakeEventType("function_call"), {}, event_id)

    assert mon.events[0].action_signature != mon.events[1].action_signature


def test_llm_signature_stability_ignores_message_ids() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-llm-sig")

    for i in range(2):
        event_id = f"llm-{i}"
        handler.on_event_start(
            FakeEventType("llm"),
            {
                "messages": [
                    {
                        "id": f"generated-{i}",
                        "type": "human",
                        "content": "same prompt",
                        "additional_kwargs": {},
                    }
                ]
            },
            event_id,
        )
        handler.on_event_end(FakeEventType("llm"), {}, event_id)

    handler.on_event_start(
        FakeEventType("llm"),
        {"messages": [{"type": "human", "content": "different prompt"}]},
        "llm-2",
    )
    handler.on_event_end(FakeEventType("llm"), {}, "llm-2")

    assert mon.events[0].action_signature == mon.events[1].action_signature
    assert mon.events[2].action_signature != mon.events[0].action_signature


def test_events_are_content_free() -> None:
    secret = "SECRET-PROMPT-CONTENT"
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-privacy")
    handler.on_event_start(
        FakeEventType("llm"),
        {"prompt": secret, "model_name": "gpt-test"},
        "p1",
    )
    handler.on_event_end(FakeEventType("llm"), {"prompt": secret}, "p1")

    event = mon.events[-1]
    assert secret not in repr(event)
    assert secret not in str(event.metadata)
    assert event.tool_name == "gpt-test"


def test_side_effect_allowlist_marks_matching_tool_only() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(
        mon, "ep-side", side_effect_tools={"charge_card"}
    )
    for i, tool in enumerate(("charge_card", "search")):
        event_id = f"s-{i}"
        handler.on_event_start(
            FakeEventType("function_call"), {"tool_name": tool}, event_id
        )
        handler.on_event_end(FakeEventType("function_call"), {}, event_id)

    assert [e.side_effect for e in mon.events] == [True, False]


def test_side_effect_not_inferred_from_payload() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(
        mon, "ep-side", side_effect_tools={"charge_card"}
    )
    handler.on_event_start(
        FakeEventType("function_call"),
        {
            "tool_name": "search",
            "metadata": {"side_effect": True},
            "arguments": {"side_effect": True},
        },
        "s",
    )
    handler.on_event_end(FakeEventType("function_call"), {}, "s")
    assert mon.events[-1].side_effect is False


def test_llm_steps_are_never_marked_side_effect() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-side", side_effect_tools={"gpt-test"})
    handler.on_event_start(
        FakeEventType("llm"), {"model_name": "gpt-test", "prompt": "hi"}, "l"
    )
    handler.on_event_end(FakeEventType("llm"), {}, "l")
    assert mon.events[-1].side_effect is False


@pytest.mark.parametrize("bad_episode_id", ["", " \t", None, 42])
def test_rejects_invalid_episode_id(bad_episode_id: Any) -> None:
    with pytest.raises(ValueError, match="episode_id"):
        SnaglineLlamaIndexHandler(_monitor(), bad_episode_id)


@pytest.mark.parametrize("bad_clock", ["bad", "", 0, 1.5, object()])
def test_rejects_non_callable_clock(bad_clock: Any) -> None:
    with pytest.raises(ValueError, match="clock must be callable"):
        SnaglineLlamaIndexHandler(_monitor(), "ep", clock=bad_clock)


@pytest.mark.parametrize("value", [None, lambda: 1.0])
def test_accepts_valid_clocks(value: Any) -> None:
    assert SnaglineLlamaIndexHandler(_monitor(), "ep", clock=value) is not None


@pytest.mark.parametrize(
    "bad_tools",
    ["Bash", b"Bash", 123, {"Bash": 1}, ["", "x"], ["x", " "], [None]],
)
def test_rejects_invalid_side_effect_tools(bad_tools: Any) -> None:
    with pytest.raises(ValueError, match="side_effect_tools"):
        SnaglineLlamaIndexHandler(_monitor(), "ep", side_effect_tools=bad_tools)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, set()),
        ({"charge_card"}, {"charge_card"}),
        (["charge_card", "search"], {"charge_card", "search"}),
        (("charge_card",), {"charge_card"}),
    ],
)
def test_accepts_valid_side_effect_tools(value: Any, expected: set[str]) -> None:
    handler = SnaglineLlamaIndexHandler(_monitor(), "ep", side_effect_tools=value)
    assert handler._side_effect_tools == expected


def test_default_clock_reads_perf_counter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        time, "perf_counter", _script(T0, T0 + SUB_MS_S, T0 + 2 * SUB_MS_S)
    )
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-clock")
    handler.on_event_start(FakeEventType("function_call"), {"name": "t"}, "c")
    handler.on_event_end(FakeEventType("function_call"), {}, "c")
    assert mon.events[0].timestamp == T0 + 2 * SUB_MS_S
    assert mon.events[0].latency_ms == pytest.approx(SUB_MS_S * 1000.0, rel=1e-12)


def test_fail_open_when_monitor_ingest_raises() -> None:
    class BrokenMonitor:
        def ingest(self, event: StepEvent) -> None:
            raise RuntimeError("sink exploded")

        def end_episode(self, episode_id: str) -> None:
            raise RuntimeError("end exploded")

    handler = SnaglineLlamaIndexHandler(BrokenMonitor(), "ep-fail")
    assert (
        handler.on_event_start(FakeEventType("function_call"), {"name": "t"}, "f")
        == "f"
    )
    handler.on_event_end(FakeEventType("function_call"), {}, "f")
    handler.on_event_error(
        FakeEventType("llm"), {}, "l", error=RuntimeError("host error")
    )
    handler.close()


def test_fail_open_when_clock_raises() -> None:
    def broken_clock() -> float:
        raise RuntimeError("clock exploded")

    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-clock", clock=broken_clock)
    handler.on_event_start(FakeEventType("function_call"), {"name": "t"}, "c")
    handler.on_event_end(FakeEventType("function_call"), {}, "c")
    handler.on_event_error(FakeEventType("llm"), {}, "l", error=RuntimeError("boom"))
    assert mon.events == []


def test_fail_open_with_hostile_payload_objects() -> None:
    class HostilePayload:
        def model_dump(self) -> dict[str, Any]:
            raise RuntimeError("bad dump")

        @property
        def __dict__(self) -> dict[str, Any]:  # type: ignore[override]
            raise RuntimeError("bad dict")

    class HostileEventType:
        @property
        def value(self) -> str:
            raise RuntimeError("bad value")

    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-hostile")
    handler.on_event_start(FakeEventType("function_call"), HostilePayload(), "h")
    handler.on_event_end(FakeEventType("function_call"), HostilePayload(), "h")
    handler.on_event_error(
        HostileEventType(), HostilePayload(), "h", error=RuntimeError("boom")
    )


def test_trace_and_flush_callbacks_are_noops() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-noop")
    handler.start_trace("trace-1")
    handler.start_trace(trace_id="trace-1", trace_map={})
    handler.end_trace("trace-1")
    handler.end_trace(trace_id="trace-1", trace_map={"a": ["b"]})
    handler.flush()
    handler.flush(extra="ignored")
    assert mon.events == []


def test_close_ends_episode_and_clears_inflight_runs() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-close")
    handler.on_event_start(FakeEventType("function_call"), {"name": "t"}, "c1")
    handler.close()
    handler.on_event_end(FakeEventType("function_call"), {}, "c1")

    assert mon.ended == ["ep-close"]
    assert mon.events == []


def test_close_clears_episode_detector_state() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-clear")
    for event_id in ("c1", "c2"):
        handler.on_event_start(
            FakeEventType("function_call"),
            {"name": "retry", "arguments": "same"},
            event_id,
        )
        handler.on_event_end(FakeEventType("function_call"), {}, event_id)
    handler.close()
    handler.on_event_start(
        FakeEventType("function_call"),
        {"name": "retry", "arguments": "same"},
        "c3",
    )
    handler.on_event_end(FakeEventType("function_call"), {}, "c3")

    sink = cast(RecordingSink, mon._sinks[0])
    assert not sink.risks


def test_missing_event_id_still_pairs_by_kind() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-anon")
    assert handler.on_event_start(FakeEventType("function_call"), {"name": "t"}) == ""
    handler.on_event_end(FakeEventType("function_call"), {})
    assert len(mon.events) == 1
    assert mon.events[0].tool_name == "t"


def test_non_string_event_id_is_tolerated() -> None:
    mon = _monitor()
    handler = SnaglineLlamaIndexHandler(mon, "ep-id")
    assert (
        handler.on_event_start(
            FakeEventType("function_call"), {"name": "t"}, cast(Any, 123)
        )
        == ""
    )
    handler.on_event_end(FakeEventType("function_call"), {}, cast(Any, 123))
    assert len(mon.events) == 1
