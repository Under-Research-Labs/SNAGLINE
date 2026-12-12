"""Regression tests for numeric payload leaves in DLP inspection (issue #1061).

``inspect_payload`` decided what to scan from the container type alone, so an
``int`` or ``float`` payload fell off the end of the type chain and came back
as an empty tuple: indistinguishable from a scan that ran and found nothing.
The decision now looks at a scalar leaf's value, so a numeric identifier
reports its rule instead of the silent-clean shape, while every container
shape the function already handled keeps its findings, paths and redaction.
"""

from __future__ import annotations

from snagline.dlp_security import inspect_payload, redact_payload

# 4111-1111-1111-1111 as one int / one float; Luhn-valid Visa test number.
CARD_INT = 4111111111111111
CARD_FLOAT = 4111111111111111.0


def test_numeric_payload_reports_what_it_is_issue_1061() -> None:
    findings = inspect_payload(CARD_INT)
    cards = [f for f in findings if f.rule_id == "credit_card"]
    assert len(cards) == 1
    finding = cards[0]
    assert finding.severity == "critical"
    assert finding.path == ""
    assert len(finding.value_signature) == 64


def test_float_payload_reports_what_it_is_issue_1061() -> None:
    findings = inspect_payload(CARD_FLOAT)
    assert [f.rule_id for f in findings if f.rule_id == "credit_card"] == [
        "credit_card"
    ]
    assert findings[0].path == ""


def test_numeric_leaf_inside_containers_keeps_its_path() -> None:
    payload = {"records": [{"card": CARD_INT}], "total": 2}
    findings = inspect_payload(payload)
    assert [(f.rule_id, f.path) for f in findings if f.rule_id == "credit_card"] == [
        ("credit_card", "records[0].card")
    ]


def test_numeric_payload_redacts_to_the_marker_issue_1061() -> None:
    assert redact_payload(CARD_INT) == "[REDACTED:credit_card]"
    assert redact_payload({"records": [{"card": CARD_INT}]}) == {
        "records": [{"card": "[REDACTED:credit_card]"}]
    }


def test_benign_numeric_leaves_are_scanned_not_retyped() -> None:
    # Scanned now, but nothing matches, so no finding and no type change.
    assert inspect_payload(12345) == ()
    assert inspect_payload(3.14) == ()
    assert redact_payload(12345) == 12345
    assert type(redact_payload(12345)) is int
    assert redact_payload(3.14) == 3.14
    assert type(redact_payload(3.14)) is float


def test_bool_none_and_benign_mapping_are_unchanged() -> None:
    # bool is an int subclass but not numeric data; None is not a payload leaf.
    assert inspect_payload(True) == ()
    assert inspect_payload(False) == ()
    assert inspect_payload(None) == ()
    assert redact_payload(True) is True
    assert redact_payload(None) is None
    assert inspect_payload({"action": "query_inventory", "count": 42}) == ()
    assert redact_payload({"action": "query_inventory", "count": 42}) == {
        "action": "query_inventory",
        "count": 42,
    }


def test_existing_container_shapes_keep_their_findings() -> None:
    assert [f.path for f in inspect_payload("a@example.com")] == [""]
    assert [f.path for f in inspect_payload(b"a@example.com")] == [""]
    assert [f.path for f in inspect_payload(bytearray(b"a@example.com"))] == [""]
    assert [f.path for f in inspect_payload([("a@example.com",)])] == ["[0][0]"]
    assert [f.path for f in inspect_payload({"s": {"a@example.com"}})] == ["s[0]"]
    assert [f.path for f in inspect_payload({"f": frozenset({"a@example.com"})})] == [
        "f[0]"
    ]


def test_existing_container_redaction_is_unchanged() -> None:
    assert redact_payload({"email": "a@example.com"}) == {
        "email": "[REDACTED:email_address]"
    }
    assert redact_payload(["a@example.com", 42]) == [
        "[REDACTED:email_address]",
        42,
    ]
    assert redact_payload(("a@example.com",)) == ("[REDACTED:email_address]",)
    assert redact_payload({frozenset({"a@example.com"})}) == {
        frozenset({"[REDACTED:email_address]"})
    }
    redacted_bytes = redact_payload(b"mail a@example.com")
    assert isinstance(redacted_bytes, bytes)
    assert b"a@example.com" not in redacted_bytes
