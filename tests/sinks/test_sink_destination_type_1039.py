"""Alert sinks reject a destination that is not a string at construction."""

# Issue #1039: the three HTTP sinks reject an empty destination with a clear
# ``ValueError`` (issue #917), but ``None`` or an int never reached that check:
# ``.strip()`` raised ``AttributeError`` first. A wrong-typed destination is the
# same setup mistake and must be reported the same way.

from __future__ import annotations

from typing import Any

import pytest

from snagline.sinks.pagerduty import PagerDutySink
from snagline.sinks.slack import SlackSink
from snagline.sinks.webhook import WebhookSink

WRONG_TYPES = [None, 123, 1.5, True, b"https://example.com/hook", ["https://x"], {}]


@pytest.mark.parametrize("destination", WRONG_TYPES)
def test_webhook_rejects_non_string_url(destination: Any) -> None:
    with pytest.raises(ValueError) as excinfo:
        WebhookSink(destination)
    assert str(excinfo.value).startswith(
        f"url must be a non-empty webhook URL; got {destination!r}"
    )


@pytest.mark.parametrize("destination", WRONG_TYPES)
def test_slack_rejects_non_string_webhook_url(destination: Any) -> None:
    with pytest.raises(ValueError) as excinfo:
        SlackSink(destination)
    assert str(excinfo.value).startswith(
        f"webhook_url must be a non-empty Slack webhook URL; got {destination!r}"
    )


@pytest.mark.parametrize("destination", WRONG_TYPES)
def test_pagerduty_rejects_non_string_routing_key(destination: Any) -> None:
    with pytest.raises(ValueError) as excinfo:
        PagerDutySink(destination)
    assert str(excinfo.value).startswith(
        f"routing_key must be a non-empty PagerDuty routing key; got {destination!r}"
    )


def test_string_destinations_still_construct() -> None:
    assert WebhookSink("https://example.com/hook")._url == "https://example.com/hook"
    assert SlackSink("https://hooks.slack.com/services/T/B/x")._url == (
        "https://hooks.slack.com/services/T/B/x"
    )
    assert PagerDutySink("routing-key")._key == "routing-key"


@pytest.mark.parametrize("sink", [WebhookSink, SlackSink, PagerDutySink])
def test_empty_destination_is_still_rejected(sink: Any) -> None:
    with pytest.raises(ValueError, match="must be a non-empty"):
        sink("   ")
