"""Issue #1251: invalid /security/eval request fields must answer HTTP 400."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from typing import Any

import pytest

from snagline.monitor import Monitor
from snagline.risk import FailureRisk
from snagline.server.http_server import make_server


class _Sink:
    def emit(self, risk: FailureRisk) -> None:
        pass


def _start_server() -> tuple[Any, str]:
    server = make_server(Monitor.default(sinks=[_Sink()]), host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def _post(base: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(
        base + "/security/eval",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return int(resp.status), json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return int(exc.code), json.loads(exc.read())


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"tool_name": "   "}, "tool_name"),
        ({"tool_name": "Read", "agent_id": "   "}, "agent_id"),
        ({"tool_name": "Read", "resource": ""}, "resource"),
        ({"tool_name": "Read", "action": "   "}, "action"),
    ],
)
def test_security_eval_rejects_invalid_fields_with_400(
    payload: dict[str, Any], field: str
) -> None:
    server, base = _start_server()
    try:
        status, body = _post(base, payload)
        assert status == 400
        assert field in body.get("error", "")
    finally:
        server.shutdown()
        server.server_close()


def test_security_eval_still_accepts_valid_request() -> None:
    server, base = _start_server()
    try:
        status, body = _post(base, {"tool_name": "Read", "action": "read"})
        assert status == 200
        assert body["tool_name"] == "Read"
        assert body["policy_configured"] is False
    finally:
        server.shutdown()
        server.server_close()


def test_security_eval_policy_validation_error_answers_500(monkeypatch) -> None:
    from snagline.security_policy import PolicyValidationError

    def broken_policy(*_args, **_kwargs):
        raise PolicyValidationError("invalid security policy")

    monkeypatch.setattr("snagline.security_evaluation._resolve_policy", broken_policy)
    server, base = _start_server()
    try:
        status, body = _post(base, {"tool_name": "Read", "action": "read"})
        assert status == 500
        assert "invalid security policy" in body.get("error", "")
    finally:
        server.shutdown()
        server.server_close()
