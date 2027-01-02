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

"""LlamaIndex callback adapter (optional extra: ``pip install snagline[llamaindex]``).

Turns a LlamaIndex run into ``StepEvent``s and feeds them to a ``Monitor``.
The handler subclasses LlamaIndex's ``BaseHandler`` when available and maps
``on_event_start`` / ``on_event_end`` / ``on_event_error`` callbacks for tool
and LLM events into content-free ``StepEvent`` fields. The import is guarded:
this module imports fine without LlamaIndex installed (useful for CI), and
stays duck-typed against LlamaIndex payloads across releases.

No raw prompt/response content is retained -- only the one-way
``action_signature`` hash, tool name, latency, error flag, and token counts.
Every callback is fail-open: a mapping, clock, logger or monitor failure is
logged and swallowed so the host agent never sees an exception from SNAGLINE.
"""

from __future__ import annotations

import contextlib
import itertools
import logging
import time
from collections.abc import Callable, Mapping
from typing import Any

from snagline.adapters._validation import validate_side_effect_tools
from snagline.events import (
    StepEvent,
    _validate_clock,
    _validate_episode_id,
    make_signature,
    sanitize_optional_int,
    sanitize_optional_string,
    stable_signature_text,
)

try:  # optional dependency
    from llama_index.core.callbacks import BaseHandler
except Exception:  # pragma: no cover - exercised only without LlamaIndex
    BaseHandler = object  # type: ignore[assignment,misc]

logger = logging.getLogger("snagline")


def _warn_observation_failure() -> None:
    # A host logging handler may itself fail. Do not leak payloads or let
    # reporting an observation failure replace the host outcome.
    with contextlib.suppress(Exception):
        logger.warning("snagline llamaindex adapter observation failed; event dropped")


def _safe_getattr(obj: Any, name: str) -> Any:
    try:
        return getattr(obj, name, None)
    except Exception:
        return None


def _payload_mapping(payload: Any) -> Mapping[str, Any]:
    if isinstance(payload, Mapping):
        return payload
    if payload is None:
        return {}
    model_dump = _safe_getattr(payload, "model_dump")
    if callable(model_dump):
        try:
            dumped = model_dump()
        except Exception:
            dumped = None
        if isinstance(dumped, Mapping):
            return dumped
    try:
        if hasattr(payload, "__dict__"):
            return vars(payload)
    except Exception:
        pass
    return {}


def _event_kind(event_type: Any) -> str | None:
    raw: Any = _safe_getattr(event_type, "value")
    if not isinstance(raw, str):
        raw = _safe_getattr(event_type, "name")
    if raw is None:
        raw = event_type
    if not isinstance(raw, str):
        try:
            raw = str(raw)
        except Exception:
            return None
    text = raw.strip().lower()
    if "." in text:
        text = text.rsplit(".", 1)[-1]
    if text in {"function_call", "function", "tool", "tool_call"} or text.startswith(
        "tool_"
    ):
        return "tool"
    if text in {
        "llm",
        "llm_call",
        "chat",
        "chat_model",
        "completion",
    } or text.startswith("llm_"):
        return "llm"
    return None


def _run_key(event_id: Any, kind: str) -> str:
    if isinstance(event_id, str) and event_id:
        return event_id
    if event_id is not None and not isinstance(event_id, str):
        try:
            text = str(event_id)
        except Exception:
            text = ""
        if text:
            return text
    return f"__anon__:{kind}"


def _name_from_obj(obj: Any) -> str | None:
    if isinstance(obj, str):
        return obj if obj.strip() else None
    if isinstance(obj, Mapping):
        for key in ("tool_name", "name", "tool"):
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                return val
        if "metadata" in obj:
            return _name_from_obj(obj.get("metadata"))
        return None
    for attr in ("tool_name", "name"):
        val = _safe_getattr(obj, attr)
        if isinstance(val, str) and val.strip():
            return val
    metadata = _safe_getattr(obj, "metadata")
    if metadata is not None:
        name = _name_from_obj(metadata)
        if name is not None:
            return name
    fn_name = _safe_getattr(obj, "__name__")
    if isinstance(fn_name, str) and fn_name.strip():
        return fn_name
    return None


def _tool_name_from(payload: Mapping[str, Any]) -> str | None:
    for key in ("tool_name", "name"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return val
    for key in ("tool", "tool_call", "function_call", "tool_selection"):
        if key in payload:
            value = payload.get(key)
            if isinstance(value, (list, tuple)) and value:
                value = value[0]
            name = _name_from_obj(value)
            if name is not None:
                return name
    return None


def _tool_args_from(payload: Mapping[str, Any]) -> Any:
    for key in (
        "arguments",
        "args",
        "tool_kwargs",
        "tool_args",
        "tool_input",
        "input",
    ):
        if key in payload and payload.get(key) is not None:
            return payload.get(key)
    for key in ("tool_call", "function_call", "tool_selection"):
        val = payload.get(key)
        if isinstance(val, (list, tuple)) and val:
            val = val[0]
        if isinstance(val, Mapping):
            for sub in ("arguments", "args", "tool_kwargs", "tool_args", "input"):
                if sub in val and val.get(sub) is not None:
                    return val.get(sub)
        else:
            for attr in ("arguments", "tool_kwargs", "tool_args", "args"):
                got = _safe_getattr(val, attr)
                if got is not None:
                    return got
    return None


def _normalize_llm_value(value: Any, depth: int = 0) -> Any:
    if depth > 8:
        try:
            return str(value)
        except Exception:
            return ""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {
            str(key): _normalize_llm_value(item, depth + 1)
            for key, item in value.items()
            if key not in {"id", "run_id", "runId"}
        }
    if isinstance(value, (list, tuple)):
        return [_normalize_llm_value(item, depth + 1) for item in value]
    content = _safe_getattr(value, "content")
    if content is not None:
        role = _safe_getattr(value, "role")
        if role is None:
            role = _safe_getattr(value, "type")
        role = _safe_getattr(role, "value")
        normalized: dict[str, Any] = {
            "role": str(role) if role is not None else "unknown",
            "content": _normalize_llm_value(content, depth + 1),
        }
        name = _safe_getattr(value, "name")
        if isinstance(name, str) and name:
            normalized["name"] = name
        return normalized
    try:
        return str(value)
    except Exception:
        return ""


def _stable_text(value: Any, *, preserve_keys: bool = False) -> str:
    if value is None:
        return ""
    try:
        return stable_signature_text(value, preserve_keys=preserve_keys)
    except Exception:
        try:
            return str(value)
        except Exception:
            return ""


def _llm_signature_text(payload: Mapping[str, Any]) -> str:
    for key in ("messages", "prompt", "prompts", "input", "query", "serialized"):
        if key in payload and payload.get(key) is not None:
            return _stable_text(_normalize_llm_value(payload.get(key)))
    fallback = {str(key): value for key, value in payload.items() if key != "event_id"}
    return _stable_text(_normalize_llm_value(fallback))


def _first_present(mapping: Mapping[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


_IN_TOKENS = (
    "prompt_tokens",
    "input_tokens",
    "tokens_in",
    "promptTokens",
    "inputTokens",
)
_OUT_TOKENS = (
    "completion_tokens",
    "output_tokens",
    "tokens_out",
    "completionTokens",
    "outputTokens",
)
_USAGE_KEYS = (
    "usage",
    "usage_metadata",
    "token_usage",
    "token_counts",
    "additional_kwargs",
    "raw",
    "response",
    "data",
    "metadata",
)
_USAGE_ATTRS = (
    "usage",
    "usage_metadata",
    "token_usage",
    "token_counts",
    "additional_kwargs",
    "raw",
    "response",
    "data",
    "metadata",
)


def _tokens_from_value(value: Any, depth: int = 0) -> tuple[int | None, int | None]:
    if value is None or depth > 5:
        return None, None
    if isinstance(value, Mapping):
        tokens_in = sanitize_optional_int(_first_present(value, _IN_TOKENS))
        tokens_out = sanitize_optional_int(_first_present(value, _OUT_TOKENS))
        if tokens_in is not None or tokens_out is not None:
            return tokens_in, tokens_out
        for key in _USAGE_KEYS:
            if key in value:
                pair = _tokens_from_value(value.get(key), depth + 1)
                if pair != (None, None):
                    return pair
        return None, None
    tokens_in = sanitize_optional_int(
        next(
            (
                val
                for val in (_safe_getattr(value, key) for key in _IN_TOKENS)
                if val is not None
            ),
            None,
        )
    )
    tokens_out = sanitize_optional_int(
        next(
            (
                val
                for val in (_safe_getattr(value, key) for key in _OUT_TOKENS)
                if val is not None
            ),
            None,
        )
    )
    if tokens_in is not None or tokens_out is not None:
        return tokens_in, tokens_out
    for attr in _USAGE_ATTRS:
        nested = _safe_getattr(value, attr)
        if nested is not None:
            pair = _tokens_from_value(nested, depth + 1)
            if pair != (None, None):
                return pair
    return None, None


def _model_name_from(payload: Mapping[str, Any]) -> str | None:
    for key in ("model", "model_name", "model_id"):
        if key in payload and payload.get(key) is not None:
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value
            name = _name_from_obj(value)
            if name is not None:
                return name
    serialized = payload.get("serialized")
    if isinstance(serialized, Mapping):
        for key in ("model", "model_name", "name"):
            value = serialized.get(key)
            if isinstance(value, str) and value.strip():
                return value
    return None


def _payload_error_type(payload: Mapping[str, Any]) -> str | None:
    raw_error = payload.get("error")
    if isinstance(raw_error, BaseException):
        return type(raw_error).__name__
    if raw_error not in (None, False) or payload.get("is_error") is True:
        explicit = sanitize_optional_string(payload.get("error_type"))
        return explicit or "Error"
    return None


class SnaglineLlamaIndexHandler(BaseHandler):
    """Drop-in LlamaIndex callback handler that monitors an agent run.

    Usage::

        from snagline import Monitor
        from snagline.adapters.llamaindex_adapter import SnaglineLlamaIndexHandler

        monitor = Monitor.default()
        handler = SnaglineLlamaIndexHandler(monitor, "ep-1")
        Settings.callback_manager.add_handler(handler)
        ...
        handler.close()  # optional: clears per-episode detector state
    """

    def __init__(
        self,
        monitor: Any,
        episode_id: str,
        agent_name: str | None = None,
        clock: Callable[[], float] | None = None,
        side_effect_tools: set[str] | list[str] | tuple[str, ...] | None = None,
    ) -> None:
        """Wire the handler to ``monitor`` for one ``episode_id``.

        ``clock`` defaults to :func:`time.perf_counter`: monotonic and
        high-resolution on every platform. ``perf_counter`` has no meaningful
        epoch, so event timestamps produced with it are only comparable within
        one process; detectors consume them solely as in-process latency
        differences.

        ``side_effect_tools`` is the host-declared allowlist for
        ``SideEffectGuardDetector`` (issue #150): matching tool calls get
        ``side_effect=True``; nothing is ever inferred from payloads.
        """
        _validate_episode_id(episode_id)
        _validate_clock(clock)
        try:
            super().__init__([], [])
        except TypeError:
            with contextlib.suppress(Exception):
                super().__init__()
        for attr in ("event_starts_to_ignore", "event_ends_to_ignore"):
            if not hasattr(self, attr):
                setattr(self, attr, [])
        self._monitor = monitor
        self._episode_id = episode_id
        self._agent_name = agent_name
        self._clock = clock or time.perf_counter
        self._counter = itertools.count()
        self._runs: dict[str, dict[str, Any]] = {}
        self._side_effect_tools: set[str] = validate_side_effect_tools(
            side_effect_tools
        )

    @classmethod
    def class_name(cls) -> str:
        return "snagline_llamaindex_handler"

    def _emit(
        self,
        action_type: str,
        tool_name: str | None,
        *,
        args: str = "",
        latency_ms: float | None = None,
        error: bool = False,
        error_type: str | None = None,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
        side_effect: bool = False,
    ) -> StepEvent:
        if (
            not side_effect
            and action_type == "tool_call"
            and tool_name is not None
            and tool_name in self._side_effect_tools
        ):
            side_effect = True
        tool_name = sanitize_optional_string(tool_name)
        sig = make_signature(action_type, tool_name, str(args))
        event = StepEvent(
            step_id=str(next(self._counter)),
            episode_id=self._episode_id,
            timestamp=self._clock(),
            action_type=action_type,
            action_signature=sig,
            tool_name=tool_name,
            latency_ms=latency_ms,
            error=error,
            error_type=sanitize_optional_string(error_type),
            tokens_in=sanitize_optional_int(tokens_in),
            tokens_out=sanitize_optional_int(tokens_out),
            metadata={"agent_name": self._agent_name, "adapter": "llamaindex"},
            side_effect=side_effect,
        )
        try:
            self._monitor.ingest(event)
        except Exception:
            _warn_observation_failure()
        return event

    def _latency_from(self, info: Mapping[str, Any] | None) -> float | None:
        if not info:
            return None
        start = info.get("start")
        if start is None:
            return None
        return (self._clock() - start) * 1000.0

    def _handle_start(self, event_type: Any, payload: Any, event_id: Any) -> None:
        kind = _event_kind(event_type)
        if kind is None:
            return
        data = _payload_mapping(payload)
        key = _run_key(event_id, kind)
        if kind == "tool":
            tool_name = _tool_name_from(data) or "tool"
            args = _stable_text(_tool_args_from(data), preserve_keys=True)
            self._runs[key] = {
                "start": self._clock(),
                "kind": "tool",
                "tool": tool_name,
                "args": args,
            }
        else:
            self._runs.setdefault(
                key,
                {
                    "start": self._clock(),
                    "kind": "llm",
                    "tool": _model_name_from(data) or "llm",
                    "args": _llm_signature_text(data),
                },
            )

    def _handle_end(self, event_type: Any, payload: Any, event_id: Any) -> None:
        kind = _event_kind(event_type)
        info = self._runs.pop(_run_key(event_id, kind or ""), None)
        if info is None:
            return
        if kind is None:
            kind = str(info.get("kind") or "")
        if kind not in {"tool", "llm"}:
            return
        data = _payload_mapping(payload)
        latency_ms = self._latency_from(info)
        error_type = _payload_error_type(data)
        if kind == "tool":
            tool_name = str(info.get("tool") or _tool_name_from(data) or "tool")
            args = str(info.get("args") or "")
            if not args:
                args = _stable_text(_tool_args_from(data), preserve_keys=True)
            self._emit(
                "tool_call",
                tool_name,
                args=args,
                latency_ms=latency_ms,
                error=error_type is not None,
                error_type=error_type,
            )
        else:
            tokens_in, tokens_out = _tokens_from_value(data)
            self._emit(
                "message",
                str(info.get("tool") or _model_name_from(data) or "llm"),
                args=str(info.get("args") or ""),
                latency_ms=latency_ms,
                error=error_type is not None,
                error_type=error_type,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
            )

    def _handle_error(
        self, error: Any, event_type: Any, payload: Any, event_id: Any
    ) -> None:
        kind = _event_kind(event_type)
        info = self._runs.pop(_run_key(event_id, kind or ""), None)
        if kind is None and info is not None:
            kind = str(info.get("kind") or "")
        if kind not in {"tool", "llm"}:
            return
        data = _payload_mapping(payload)
        if error is not None:
            error_type = type(error).__name__
        else:
            error_type = _payload_error_type(data) or "Exception"
        latency_ms = self._latency_from(info)
        if kind == "tool":
            tool_name = str((info or {}).get("tool") or _tool_name_from(data) or "tool")
            args = str((info or {}).get("args") or "")
            if not args:
                args = _stable_text(_tool_args_from(data), preserve_keys=True)
            self._emit(
                "tool_call",
                tool_name,
                args=args,
                latency_ms=latency_ms,
                error=True,
                error_type=error_type,
            )
        else:
            args = str((info or {}).get("args") or "") or _llm_signature_text(data)
            self._emit(
                "message",
                str((info or {}).get("tool") or _model_name_from(data) or "llm"),
                args=args,
                latency_ms=latency_ms,
                error=True,
                error_type=error_type,
            )

    # -- LlamaIndex callback surface ----------------------------------------
    def start_trace(
        self,
        trace_id: str | None = None,
        trace_map: Mapping[str, list[str]] | None = None,
        **kwargs: Any,
    ) -> None:
        """No-op: one handler instance observes one SNAGLINE episode."""
        return None

    def end_trace(
        self,
        trace_id: str | None = None,
        trace_map: Mapping[str, list[str]] | None = None,
        **kwargs: Any,
    ) -> None:
        """No-op: per-episode state is cleared by :meth:`close`."""
        return None

    def flush(self, **kwargs: Any) -> None:
        """No-op: events are ingested synchronously."""
        return None

    def on_event_start(
        self,
        event_type: Any = None,
        payload: Any = None,
        event_id: str = "",
        parent_id: str = "",
        **kwargs: Any,
    ) -> str:
        try:
            self._handle_start(event_type, payload, event_id)
        except Exception:
            _warn_observation_failure()
        return event_id if isinstance(event_id, str) else ""

    def on_event_end(
        self,
        event_type: Any = None,
        payload: Any = None,
        event_id: str = "",
        parent_id: str | None = None,
        **kwargs: Any,
    ) -> None:
        try:
            self._handle_end(event_type, payload, event_id)
        except Exception:
            _warn_observation_failure()

    def on_event_error(
        self,
        event_type: Any = None,
        payload: Any = None,
        event_id: str = "",
        parent_id: Any = None,
        error: BaseException | None = None,
        **kwargs: Any,
    ) -> None:
        try:
            # LlamaIndex documents on_event_error(event_type, payload, event_id).
            # Also tolerate the older positional (error, event_type, payload,
            # event_id) shape and an explicit error= keyword.
            if isinstance(event_type, BaseException):
                legacy_error = event_type
                event_type, payload, event_id = payload, event_id, parent_id
                if error is None:
                    error = legacy_error
            if error is None:
                for key in ("error", "exception", "exc"):
                    candidate = kwargs.get(key)
                    if isinstance(candidate, BaseException):
                        error = candidate
                        break
            if error is None:
                raw_error = _payload_mapping(payload).get("error")
                if isinstance(raw_error, BaseException):
                    error = raw_error
            self._handle_error(error, event_type, payload, event_id)
        except Exception:
            _warn_observation_failure()

    def close(self) -> None:
        """Clear per-episode detector state via the Monitor."""
        try:
            self._monitor.end_episode(self._episode_id)
        except Exception:
            _warn_observation_failure()
        finally:
            self._runs.clear()


# Compatibility aliases for hosts that prefer the LangChain-style name.
SnaglineLlamaIndexCallbackHandler = SnaglineLlamaIndexHandler
SnaglineCallbackHandler = SnaglineLlamaIndexHandler
LlamaIndexCallbackHandler = SnaglineLlamaIndexHandler

__all__ = [
    "SnaglineLlamaIndexHandler",
    "SnaglineLlamaIndexCallbackHandler",
    "SnaglineCallbackHandler",
    "LlamaIndexCallbackHandler",
]
