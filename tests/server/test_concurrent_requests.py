"""Concurrent-client coverage for the sidecar HTTP server.

The sidecar runs on ``ThreadingHTTPServer`` and shares a monitor, a bounded
risk deque, a metrics collector and a hook tracker across handler threads.
These tests drive authenticated event ingestion, risk writes and reads, health
and metrics reads, and rejected requests from a bounded pool of client threads,
then assert exact accounting, bounded retention and no handler-thread errors.
"""

from __future__ import annotations

import http.client
import json
import sys
import threading
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
from typing import TypeVar

import pytest

from snagline.monitor import Monitor
from snagline.server.http_server import PROMETHEUS_CONTENT_TYPE, make_server

TOKEN = "concurrent-secret-token"
_EVENT_COUNT = 16
_RISK_COUNT = 16
_READ_COUNT = 8
_BOUNDED_RISK_COUNT = 17
_BOUNDED_MAX_RISKS = 5
_HEALTH_COUNT = 8
_METRICS_COUNT = 8
_SEED_EVENT_COUNT = 3
# HTTPServer's default listen backlog is 5; keep simultaneous connects below it
# so the test exercises handler-thread concurrency rather than kernel SYN drops.
_CLIENT_CONCURRENCY = 4

_T = TypeVar("_T")


@dataclass
class Sidecar:
    server: ThreadingHTTPServer
    port: int
    handler_errors: list[BaseException]


@dataclass(frozen=True)
class _RequestCase:
    name: str
    expected_status: int
    call: Callable[[], tuple[int, dict[str, str], bytes]]
    expect_allow: bool = False


def _start_server(auth_token: str | None = TOKEN, max_risks: int = 1000) -> Sidecar:
    server = make_server(
        Monitor([], []),
        host="127.0.0.1",
        port=0,
        auth_token=auth_token,
        max_risks=max_risks,
    )
    handler_errors: list[BaseException] = []

    def record_error(request: object, client_address: object) -> None:
        exc = sys.exc_info()[1]
        handler_errors.append(
            exc if exc is not None else RuntimeError("handler thread failed")
        )

    setattr(server, "handle_error", record_error)
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.01},
        daemon=True,
    )
    thread.start()
    return Sidecar(server, int(server.server_address[1]), handler_errors)


@pytest.fixture
def start_sidecar() -> Iterator[Callable[..., Sidecar]]:
    sidecars: list[Sidecar] = []

    def start(*, auth_token: str | None = TOKEN, max_risks: int = 1000) -> Sidecar:
        sidecar = _start_server(auth_token=auth_token, max_risks=max_risks)
        sidecars.append(sidecar)
        return sidecar

    yield start

    for sidecar in sidecars:
        sidecar.server.shutdown()
        sidecar.server.server_close()
    for sidecar in sidecars:
        assert not sidecar.handler_errors, sidecar.handler_errors


def _request(
    port: int,
    method: str,
    path: str,
    *,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        request_headers = dict(headers or {})
        if method == "POST":
            request_headers.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=body, headers=request_headers)
        resp = conn.getresponse()
        data = resp.read()
        return (
            resp.status,
            {key.lower(): value for key, value in resp.getheaders()},
            data,
        )
    finally:
        conn.close()


def _run_concurrent(tasks: Sequence[Callable[[], _T]]) -> list[_T]:
    results: list[_T] = []
    for offset in range(0, len(tasks), _CLIENT_CONCURRENCY):
        batch = tasks[offset : offset + _CLIENT_CONCURRENCY]
        barrier = threading.Barrier(len(batch))

        def run(task: Callable[[], _T], barrier: threading.Barrier = barrier) -> _T:
            barrier.wait(timeout=10)
            return task()

        with ThreadPoolExecutor(max_workers=len(batch)) as pool:
            futures = [pool.submit(run, task) for task in batch]
            results.extend(future.result(timeout=30) for future in futures)
    return results


def _auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def _event(index: int) -> dict[str, object]:
    return {
        "step_id": f"concurrent-step-{index}",
        "episode_id": f"concurrent-episode-{index}",
        "timestamp": 1718300000.0 + index,
        "action_type": "tool_call",
        "action_signature": f"concurrent-signature-{index:04d}",
        "tool_name": "search",
    }


def _risk(index: int) -> dict[str, object]:
    return {
        "episode_id": f"risk-episode-{index}",
        "step_id": f"risk-step-{index}",
        "score": 0.9,
        "trigger": "loop",
        "detail": f"concurrent risk {index}",
        "timestamp": float(index),
    }


def _metric_value(body: str, name: str) -> float:
    prefix = f"{name} "
    for line in body.splitlines():
        if line.startswith(prefix):
            return float(line[len(prefix) :])
    raise AssertionError(f"metric {name!r} missing from /metrics body")


def test_concurrent_authenticated_event_posts_are_counted_exactly(
    start_sidecar: Callable[..., Sidecar],
) -> None:
    sidecar = start_sidecar()
    events = [_event(index) for index in range(_EVENT_COUNT)]

    results = _run_concurrent(
        [
            lambda event=event: _request(
                sidecar.port,
                "POST",
                "/events",
                body=json.dumps(event).encode(),
                headers=_auth_headers(),
            )
            for event in events
        ]
    )

    for event, (status, _, body) in zip(events, results):
        assert status == 202, body
        payload = json.loads(body)
        assert payload["status"] == "ingested"
        assert payload["step_id"] == event["step_id"]

    status, _, body = _request(
        sidecar.port, "GET", "/metrics?format=classic", headers=_auth_headers()
    )
    assert status == 200, body
    classic = json.loads(body)
    assert classic["events_ingested"] == len(events)
    assert classic["events_dropped"] == 0
    assert classic["risks_emitted"] == 0

    status, headers, body = _request(
        sidecar.port, "GET", "/metrics", headers=_auth_headers()
    )
    assert status == 200, body
    assert headers["content-type"] == PROMETHEUS_CONTENT_TYPE
    text = body.decode()
    assert _metric_value(text, "snagline_events_total") == len(events)
    assert _metric_value(text, "snagline_ingest_seconds_count") == len(events)
    assert _metric_value(text, "snagline_episodes_active") == len(events)
    assert _metric_value(text, "snagline_monitor_events_ingested_total") == len(events)
    assert not sidecar.handler_errors


def test_concurrent_risk_posts_are_retained_exactly(
    start_sidecar: Callable[..., Sidecar],
) -> None:
    risks = [_risk(index) for index in range(_RISK_COUNT)]
    sidecar = start_sidecar(max_risks=len(risks))

    results = _run_concurrent(
        [
            lambda risk=risk: _request(
                sidecar.port,
                "POST",
                "/risks",
                body=json.dumps(risk).encode(),
                headers=_auth_headers(),
            )
            for risk in risks
        ]
    )

    for risk, (status, _, body) in zip(risks, results):
        assert status == 202, body
        payload = json.loads(body)
        assert payload["status"] == "received"
        assert payload["trigger"] == risk["trigger"]

    reads = _run_concurrent(
        [
            lambda: _request(sidecar.port, "GET", "/risks", headers=_auth_headers())
            for _ in range(_READ_COUNT)
        ]
    )
    expected_ids = {risk["step_id"] for risk in risks}
    for status, _, body in reads:
        assert status == 200, body
        retained = json.loads(body)["risks"]
        retained_ids = [risk["step_id"] for risk in retained]
        assert len(retained_ids) == len(risks)
        assert len(set(retained_ids)) == len(retained_ids)
        assert set(retained_ids) == expected_ids
    assert not sidecar.handler_errors


def test_concurrent_risk_posts_stay_within_max_risks(
    start_sidecar: Callable[..., Sidecar],
) -> None:
    risks = [_risk(index) for index in range(_BOUNDED_RISK_COUNT)]
    sidecar = start_sidecar(max_risks=_BOUNDED_MAX_RISKS)

    results = _run_concurrent(
        [
            lambda risk=risk: _request(
                sidecar.port,
                "POST",
                "/risks",
                body=json.dumps(risk).encode(),
                headers=_auth_headers(),
            )
            for risk in risks
        ]
    )
    for status, _, body in results:
        assert status == 202, body

    status, _, body = _request(sidecar.port, "GET", "/risks", headers=_auth_headers())
    assert status == 200, body
    retained_ids = [risk["step_id"] for risk in json.loads(body)["risks"]]
    assert len(retained_ids) == _BOUNDED_MAX_RISKS
    assert len(set(retained_ids)) == _BOUNDED_MAX_RISKS
    assert set(retained_ids) <= {risk["step_id"] for risk in risks}
    assert not sidecar.handler_errors


def test_concurrent_health_and_metrics_reads_succeed(
    start_sidecar: Callable[..., Sidecar],
) -> None:
    sidecar = start_sidecar()
    seed_events = [_event(index) for index in range(_SEED_EVENT_COUNT)]
    for event in seed_events:
        status, _, body = _request(
            sidecar.port,
            "POST",
            "/events",
            body=json.dumps(event).encode(),
            headers=_auth_headers(),
        )
        assert status == 202, body

    health_calls = [
        lambda: _request(sidecar.port, "GET", "/health") for _ in range(_HEALTH_COUNT)
    ]
    metrics_calls = [
        lambda: _request(sidecar.port, "GET", "/metrics", headers=_auth_headers())
        for _ in range(_METRICS_COUNT)
    ]
    results = _run_concurrent(health_calls + metrics_calls)

    for status, _, body in results[: len(health_calls)]:
        assert status == 200, body
        assert json.loads(body) == {"status": "ok"}
    for status, headers, body in results[len(health_calls) :]:
        assert status == 200, body
        assert headers["content-type"] == PROMETHEUS_CONTENT_TYPE
        text = body.decode()
        assert _metric_value(text, "snagline_events_total") == len(seed_events)
        assert _metric_value(text, "snagline_monitor_events_ingested_total") == len(
            seed_events
        )
        assert _metric_value(text, "snagline_episodes_active") == len(seed_events)
    assert not sidecar.handler_errors


def test_concurrent_rejected_requests_do_not_leak_state(
    start_sidecar: Callable[..., Sidecar],
) -> None:
    sidecar = start_sidecar()
    accepted = _event(0)
    rejected_wrong_token = _event(1)
    rejected_missing_token = _event(2)

    cases = [
        _RequestCase(
            "accepted-event",
            202,
            lambda: _request(
                sidecar.port,
                "POST",
                "/events",
                body=json.dumps(accepted).encode(),
                headers=_auth_headers(),
            ),
        ),
        _RequestCase(
            "wrong-token-event",
            401,
            lambda: _request(
                sidecar.port,
                "POST",
                "/events",
                body=json.dumps(rejected_wrong_token).encode(),
                headers={"Authorization": "Bearer wrong-token"},
            ),
        ),
        _RequestCase(
            "missing-token-event",
            401,
            lambda: _request(
                sidecar.port,
                "POST",
                "/events",
                body=json.dumps(rejected_missing_token).encode(),
            ),
        ),
        _RequestCase(
            "wrong-token-metrics",
            401,
            lambda: _request(
                sidecar.port,
                "GET",
                "/metrics",
                headers={"X-Snagline-Token": "wrong-token"},
            ),
        ),
        _RequestCase(
            "missing-token-risks",
            401,
            lambda: _request(sidecar.port, "GET", "/risks"),
        ),
        _RequestCase(
            "wrong-method-events",
            405,
            lambda: _request(sidecar.port, "PUT", "/events", headers=_auth_headers()),
            expect_allow=True,
        ),
        _RequestCase(
            "wrong-method-metrics",
            405,
            lambda: _request(sidecar.port, "PUT", "/metrics", headers=_auth_headers()),
            expect_allow=True,
        ),
        _RequestCase(
            "wrong-method-health",
            405,
            lambda: _request(sidecar.port, "PUT", "/health"),
            expect_allow=True,
        ),
        _RequestCase(
            "health-wrong-token",
            200,
            lambda: _request(
                sidecar.port,
                "GET",
                "/health",
                headers={"Authorization": "Bearer wrong-token"},
            ),
        ),
    ]

    results = _run_concurrent([case.call for case in cases])
    for case, (status, headers, body) in zip(cases, results):
        assert status == case.expected_status, (case.name, status, body)
        if case.expect_allow:
            assert "allow" in headers, (case.name, headers)

    status, _, body = _request(
        sidecar.port, "GET", "/metrics?format=classic", headers=_auth_headers()
    )
    assert status == 200, body
    assert json.loads(body)["events_ingested"] == 1

    status, _, body = _request(sidecar.port, "GET", "/risks", headers=_auth_headers())
    assert status == 200, body
    assert json.loads(body)["risks"] == []
    assert not sidecar.handler_errors
