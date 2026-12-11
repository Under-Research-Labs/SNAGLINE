"""Alert sinks reject empty and whitespace-only destinations at construction."""

# Issue #917: an empty webhook URL or routing key can never deliver, so every
# emit fails inside ``bounded_post`` and is logged-and-swallowed fail-open:
# one log line per alert, forever. The destination is setup-time configuration
# and must fail loudly at construction, once, like the #805 timeout rejection.

from __future__ import annotations

from collections.abc import Callable

import pytest

from snagline.sinks.base import AlertSink
from snagline.sinks.pagerduty import PagerDutySink
from snagline.sinks.slack import SlackSink
from snagline.sinks.webhook import WebhookSink

_FACTORIES: dict[str, Callable[[str], AlertSink]] = {
    "webhook": lambda destination: WebhookSink(destination),
    "slack": lambda destination: SlackSink(destination),
    "pagerduty": lambda destination: PagerDutySink(destination),
}

# Each sink's canonical destination shape. SlackSink only accepts an https
# hooks.slack.com webhook (issue #1041), so it needs its own example.
_VALID_DESTINATIONS: dict[str, str] = {
    "webhook": "http://localhost",
    "slack": "https://hooks.slack.com/services/T000/B000/secret",
    "pagerduty": "routing-key-1234",
}


@pytest.fixture(params=sorted(_FACTORIES))
def make_sink(request: pytest.FixtureRequest) -> Callable[[str], AlertSink]:
    return _FACTORIES[request.param]


@pytest.mark.parametrize("destination", ["", "   ", "\t\n", " \t \n "])
def test_empty_destination_rejected_at_construction(
    make_sink: Callable[[str], AlertSink], destination: str
) -> None:
    with pytest.raises(ValueError, match="must be a non-empty"):
        make_sink(destination)


@pytest.mark.parametrize(
    ("sink_name", "destination"), sorted(_VALID_DESTINATIONS.items())
)
def test_valid_destination_accepted(sink_name: str, destination: str) -> None:
    _FACTORIES[sink_name](destination)
