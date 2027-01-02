"""Opt-in live SDK integration tests for every shipped framework adapter.

These tests exercise real provider SDKs and frameworks. They are deliberately
gated behind ``SNAGLINE_LIVE_SDK_TESTS=1`` so the default offline suite never
makes network calls or depends on optional extras. Each test also skips when
its SDK or provider key is unavailable.
"""

from __future__ import annotations

import asyncio
import inspect
import os
from typing import Any, TypedDict

import pytest

from snagline import Monitor
from snagline.adapters.anthropic import wrap_anthropic_client
from snagline.adapters.autogen import run_and_monitor
from snagline.adapters.crewai import snagline_step_callback
from snagline.adapters.langchain_adapter import SnaglineCallbackHandler
from snagline.adapters.langgraph_adapter import watch_graph
from snagline.adapters.openai import wrap_openai_client
from snagline.events import StepEvent
from snagline.risk import FailureRisk

pytestmark = pytest.mark.skipif(
    os.environ.get("SNAGLINE_LIVE_SDK_TESTS") != "1",
    reason="live SDK tests are opt-in; set SNAGLINE_LIVE_SDK_TESTS=1 to run",
)


class _RecordingSink:
    def __init__(self) -> None:
        self.risks: list[FailureRisk] = []

    def emit(self, risk: FailureRisk) -> None:
        self.risks.append(risk)


class _ExplodingMonitor:
    """Monitor stand-in whose ingest always fails, for adapter fail-open checks."""

    def ingest(self, event: StepEvent) -> None:
        raise RuntimeError("monitor ingest failed")

    def end_episode(self, episode_id: str) -> None:
        pass


class _ExplodingDetector:
    """Detector that always fails, exercising Monitor's fail-open guard."""

    name = "exploding"

    def observe(self, event: StepEvent) -> FailureRisk | None:
        raise RuntimeError("detector failed")

    def reset(self, episode_id: str) -> None:
        pass


def _monitor() -> tuple[Monitor, _RecordingSink]:
    sink = _RecordingSink()
    return Monitor.default(sinks=[sink]), sink


def _openai_model() -> str:
    return os.environ.get("SNAGLINE_LIVE_OPENAI_MODEL", "gpt-4o-mini")


def _anthropic_model() -> str:
    return os.environ.get("SNAGLINE_LIVE_ANTHROPIC_MODEL", "claude-3-5-haiku-latest")


def _require_openai_key() -> None:
    if not os.environ.get("OPENAI_API_KEY"):
        pytest.skip("OPENAI_API_KEY is not set")


def _require_anthropic_key() -> None:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY is not set")


def test_live_openai_sync() -> None:
    sdk: Any = pytest.importorskip("openai")
    _require_openai_key()
    monitor, _ = _monitor()
    client = sdk.OpenAI()
    wrap_openai_client(monitor, client, "live-openai-sync")

    response = client.chat.completions.create(
        model=_openai_model(),
        messages=[{"role": "user", "content": "Reply with OK."}],
        max_tokens=1,
    )

    assert response.choices
    assert monitor.metrics()["events_ingested"] >= 1


def test_live_openai_async() -> None:
    sdk: Any = pytest.importorskip("openai")
    _require_openai_key()
    monitor, _ = _monitor()

    async def _run() -> Any:
        client = sdk.AsyncOpenAI()
        wrap_openai_client(monitor, client, "live-openai-async")
        try:
            return await client.chat.completions.create(
                model=_openai_model(),
                messages=[{"role": "user", "content": "Reply with OK."}],
                max_tokens=1,
            )
        finally:
            await client.close()

    response = asyncio.run(_run())
    assert response.choices
    assert monitor.metrics()["events_ingested"] >= 1


def test_live_openai_streaming() -> None:
    sdk: Any = pytest.importorskip("openai")
    _require_openai_key()
    monitor, _ = _monitor()
    client = sdk.OpenAI()
    wrap_openai_client(monitor, client, "live-openai-stream")

    stream = client.chat.completions.create(
        model=_openai_model(),
        messages=[{"role": "user", "content": "Reply with OK."}],
        max_tokens=1,
        stream=True,
    )
    chunks = list(stream)

    assert chunks
    assert monitor.metrics()["events_ingested"] >= 1


def test_live_openai_fail_open() -> None:
    sdk: Any = pytest.importorskip("openai")
    _require_openai_key()
    client = sdk.OpenAI()
    wrap_openai_client(_ExplodingMonitor(), client, "live-openai-fail-open")

    response = client.chat.completions.create(
        model=_openai_model(),
        messages=[{"role": "user", "content": "Reply with OK."}],
        max_tokens=1,
    )

    assert response.choices


def test_live_anthropic_sync() -> None:
    sdk: Any = pytest.importorskip("anthropic")
    _require_anthropic_key()
    monitor, _ = _monitor()
    client = sdk.Anthropic()
    wrap_anthropic_client(monitor, client, "live-anthropic-sync")

    response = client.messages.create(
        model=_anthropic_model(),
        max_tokens=1,
        messages=[{"role": "user", "content": "Reply with OK."}],
    )

    assert response.content
    assert monitor.metrics()["events_ingested"] >= 1


def test_live_anthropic_streaming() -> None:
    sdk: Any = pytest.importorskip("anthropic")
    _require_anthropic_key()
    monitor, _ = _monitor()
    client = sdk.Anthropic()
    wrap_anthropic_client(monitor, client, "live-anthropic-stream")

    stream = client.messages.create(
        model=_anthropic_model(),
        max_tokens=1,
        messages=[{"role": "user", "content": "Reply with OK."}],
        stream=True,
    )
    chunks = list(stream)

    assert chunks
    assert monitor.metrics()["events_ingested"] >= 1


def test_live_anthropic_fail_open() -> None:
    sdk: Any = pytest.importorskip("anthropic")
    _require_anthropic_key()
    client = sdk.Anthropic()
    wrap_anthropic_client(_ExplodingMonitor(), client, "live-anthropic-fail-open")

    response = client.messages.create(
        model=_anthropic_model(),
        max_tokens=1,
        messages=[{"role": "user", "content": "Reply with OK."}],
    )

    assert response.content


def test_live_langchain_runnable() -> None:
    pytest.importorskip("langchain_core")
    from langchain_core.language_models.fake_chat_models import (
        FakeMessagesListChatModel,
    )
    from langchain_core.messages import AIMessage, HumanMessage
    from langchain_core.runnables import RunnableLambda

    monitor, _ = _monitor()
    handler = SnaglineCallbackHandler(monitor, "live-langchain")
    model = FakeMessagesListChatModel(responses=[AIMessage(content="OK")])
    chain = RunnableLambda(lambda text: [HumanMessage(content=text)]) | model

    result = chain.invoke("ping", config={"callbacks": [handler]})
    handler.close()

    assert result.content == "OK"
    assert monitor.metrics()["events_ingested"] >= 1


def test_live_langchain_fail_open() -> None:
    pytest.importorskip("langchain_core")
    from langchain_core.language_models.fake_chat_models import (
        FakeMessagesListChatModel,
    )
    from langchain_core.messages import AIMessage, HumanMessage
    from langchain_core.runnables import RunnableLambda

    monitor = Monitor([_ExplodingDetector()], [_RecordingSink()])
    handler = SnaglineCallbackHandler(monitor, "live-langchain-fail-open")
    model = FakeMessagesListChatModel(responses=[AIMessage(content="OK")])
    chain = RunnableLambda(lambda text: [HumanMessage(content=text)]) | model

    result = chain.invoke("ping", config={"callbacks": [handler]})
    handler.close()

    assert result.content == "OK"
    assert monitor.metrics()["detector_errors"] >= 1


class _GraphState(TypedDict):
    value: str


def test_live_langgraph_state_graph() -> None:
    pytest.importorskip("langgraph")
    pytest.importorskip("langchain_core")
    from langchain_core.language_models.fake_chat_models import (
        FakeMessagesListChatModel,
    )
    from langchain_core.messages import AIMessage, HumanMessage
    from langgraph.graph import END, START, StateGraph

    model = FakeMessagesListChatModel(responses=[AIMessage(content="OK")])

    def _node(state: _GraphState) -> dict[str, str]:
        reply = model.invoke([HumanMessage(content=state["value"])])
        return {"value": str(reply.content)}

    builder = StateGraph(_GraphState)
    builder.add_node("echo", _node)
    builder.add_edge(START, "echo")
    builder.add_edge("echo", END)
    graph = builder.compile()

    monitor = Monitor([_ExplodingDetector()], [_RecordingSink()])
    updates = list(
        watch_graph(monitor, "live-langgraph", graph.stream({"value": "ping"}))
    )

    assert updates
    assert updates[-1]["echo"]["value"] == "OK"
    assert monitor.metrics()["events_ingested"] >= 1
    assert monitor.metrics()["detector_errors"] >= 1


def test_live_autogen_run_and_monitor() -> None:
    pytest.importorskip("autogen_agentchat")
    pytest.importorskip("autogen_ext.models.openai")
    _require_openai_key()
    from autogen_agentchat.agents import AssistantAgent
    from autogen_ext.models.openai import OpenAIChatCompletionClient

    monitor = Monitor([_ExplodingDetector()], [_RecordingSink()])

    async def _run() -> Any:
        model_client = OpenAIChatCompletionClient(
            model=_openai_model(), api_key=os.environ["OPENAI_API_KEY"]
        )
        try:
            agent = AssistantAgent(
                name="assistant",
                model_client=model_client,
                system_message="Reply briefly.",
            )
            return await run_and_monitor(
                agent, "Say OK.", monitor=monitor, episode_id="live-autogen"
            )
        finally:
            close = getattr(model_client, "close", None)
            if callable(close):
                closed = close()
                if inspect.isawaitable(closed):
                    await closed

    result = asyncio.run(_run())
    assert result is not None
    assert monitor.metrics()["events_ingested"] >= 1
    assert monitor.metrics()["detector_errors"] >= 1


def test_live_crewai_step_callback() -> None:
    pytest.importorskip("crewai")
    _require_openai_key()
    from crewai import Agent, Crew, Task

    monitor = Monitor([_ExplodingDetector()], [_RecordingSink()])
    callback = snagline_step_callback(monitor, "live-crewai")
    agent = Agent(
        role="tester",
        goal="Reply briefly",
        backstory="Concise assistant",
        llm=_openai_model(),
        step_callback=callback,
    )
    task = Task(description="Say OK.", expected_output="OK", agent=agent)
    crew = Crew(agents=[agent], tasks=[task])

    result = crew.kickoff()
    close = getattr(callback, "close", None)
    if callable(close):
        close()

    assert result is not None
    assert monitor.metrics()["events_ingested"] >= 1
    assert monitor.metrics()["detector_errors"] >= 1
