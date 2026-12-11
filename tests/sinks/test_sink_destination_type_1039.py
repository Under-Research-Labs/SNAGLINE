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

# Stands in for the private part of a destination; the errors must not echo it.
MARKER = "private-part-of-the-destination"

# (destination, how the error names it): the type only, never the value.
WRONG_TYPES: list[tuple[Any, str]] = [
    (None, "None"),
    (123, "int"),
    (1.5, "float"),
    (True, "bool"),
    (f"https://example.com/hook/{MARKER}".encode(), "bytes"),
    ([f"https://example.com/hook/{MARKER}"], "list"),
    ({"url": MARKER}, "dict"),
]


@pytest.mark.parametrize(("destination", "shown"), WRONG_TYPES)
def test_webhook_rejects_non_string_url(destination: Any, shown: str) -> None:
    with pytest.raises(ValueError) as excinfo:
        WebhookSink(destination)
    assert str(excinfo.value).startswith(
        f"url must be a non-empty webhook URL; got {shown}. "
    )
    assert MARKER not in str(excinfo.value)


@pytest.mark.parametrize(("destination", "shown"), WRONG_TYPES)
def test_slack_rejects_non_string_webhook_url(destination: Any, shown: str) -> None:
    with pytest.raises(ValueError) as excinfo:
        SlackSink(destination)
    assert str(excinfo.value).startswith(
        f"webhook_url must be a non-empty Slack webhook URL; got {shown}. "
    )
    assert MARKER not in str(excinfo.value)


@pytest.mark.parametrize(("destination", "shown"), WRONG_TYPES)
def test_pagerduty_rejects_non_string_routing_key(destination: Any, shown: str) -> None:
    with pytest.raises(ValueError) as excinfo:
        PagerDutySink(destination)
    assert str(excinfo.value).startswith(
        f"routing_key must be a non-empty PagerDuty routing key; got {shown}. "
    )
    assert MARKER not in str(excinfo.value)


def test_string_destinations_still_construct() -> None:
    assert WebhookSink("https://example.com/hook")._url == "https://example.com/hook"
    assert SlackSink("https://hooks.slack.com/xyz")._url == (
        "https://hooks.slack.com/xyz"
    )
    assert PagerDutySink("routing-key")._key == "routing-key"


@pytest.mark.parametrize("sink", [WebhookSink, SlackSink, PagerDutySink])
def test_empty_destination_is_still_rejected_and_shown(sink: Any) -> None:
    with pytest.raises(ValueError, match=r"must be a non-empty .*; got '   '\. "):
        sink("   ")
