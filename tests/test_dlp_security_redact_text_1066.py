"""``dlp_security.redact_text`` rejects an argument that is not a string."""

# Issue #1066: ``redact_text`` begins with ``if not isinstance(text, str) or not
# text: return text``, so an int or ``None`` came straight back. The caller saw
# the object it passed in and had no way to tell that nothing was inspected.
# The fix mirrors ``scan_text`` in the same module rather than widening the
# annotation.

from __future__ import annotations

from typing import Any

import pytest

from snagline.dlp_security import redact_text

SECRET = "SSN 123-45-6789"


@pytest.mark.parametrize(
    ("value", "type_name"),
    [
        (123, "int"),
        (None, "NoneType"),
        (1.5, "float"),
        (True, "bool"),
        (b"123-45-6789", "bytes"),
        (bytearray(b"123-45-6789"), "bytearray"),
        (["123-45-6789"], "list"),
        ({"ssn": "123-45-6789"}, "dict"),
    ],
)
def test_non_string_text_is_rejected(value: Any, type_name: str) -> None:
    with pytest.raises(ValueError) as excinfo:
        redact_text(value)
    assert str(excinfo.value) == f"text must be a string; got {type_name}"


def test_the_error_does_not_echo_the_value() -> None:
    with pytest.raises(ValueError) as excinfo:
        redact_text(["123-45-6789"])  # type: ignore[arg-type]
    assert "123-45-6789" not in str(excinfo.value)


def test_a_string_with_a_secret_is_still_redacted() -> None:
    redacted = redact_text(SECRET)
    assert isinstance(redacted, str)
    assert "123-45-6789" not in redacted
    assert "[REDACTED:us_ssn]" in redacted


def test_an_empty_string_is_still_returned_unchanged() -> None:
    assert redact_text("") == ""
