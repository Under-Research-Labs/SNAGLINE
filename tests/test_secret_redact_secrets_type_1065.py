"""``secret_security.redact_secrets`` rejects an argument that is not a string."""

# Issue #1065: an int, ``None`` or a list handed to ``redact_secrets`` came back
# unchanged, so a wrong-typed call looked like a successful redaction with
# nothing sensitive inside. The function is annotated ``-> str``; it now raises
# the same ``text must be a string`` error the inspect side raises (#1046).
# bytes are out of scope here: issue #1023 owns that contract.

from __future__ import annotations

from typing import Any

import pytest

from snagline.secret_security import redact_mapping, redact_secrets

# The example key from the AWS docs, assembled so no key-shaped literal sits here.
KEY_ID = "AKIA" + "IOSFODNN7" + "EXAMPLE"
SECRET = f"export AWS_ACCESS_KEY_ID={KEY_ID}"


@pytest.mark.parametrize(
    ("value", "type_name"),
    [
        (123, "int"),
        (None, "NoneType"),
        (1.5, "float"),
        (True, "bool"),
        ([SECRET], "list"),
        ({"key": SECRET}, "dict"),
    ],
)
def test_non_string_text_is_rejected(value: Any, type_name: str) -> None:
    with pytest.raises(ValueError) as excinfo:
        redact_secrets(value)
    assert str(excinfo.value) == f"text must be a string; got {type_name}"


def test_the_error_does_not_echo_the_value() -> None:
    with pytest.raises(ValueError) as excinfo:
        redact_secrets([SECRET])  # type: ignore[arg-type]
    assert KEY_ID not in str(excinfo.value)


def test_a_string_with_a_secret_is_still_redacted() -> None:
    redacted = redact_secrets(SECRET)
    assert redacted == "export AWS_ACCESS_KEY_ID=[REDACTED:aws_access_key]"
    assert KEY_ID not in redacted


@pytest.mark.parametrize("text", ["", "   ", "nothing to see here", "git clone x"])
def test_a_clean_or_empty_string_comes_back_unchanged(text: str) -> None:
    assert redact_secrets(text) == text


def test_redact_mapping_still_redacts_and_keeps_other_types() -> None:
    payload: dict[str, Any] = {
        "count": 123,
        "env": {"AWS_KEY": SECRET, "RETRY": 3},
    }
    redacted = redact_mapping(payload)
    assert redacted["count"] == 123
    assert (
        redacted["env"]["AWS_KEY"]
        == "export AWS_ACCESS_KEY_ID=[REDACTED:aws_access_key]"
    )
    assert redacted["env"]["RETRY"] == 3


def test_bytes_keep_their_current_behaviour() -> None:
    # Issue #1023 owns the bytes contract. Until it lands, bytes are returned
    # unchanged rather than treated as a wrong-typed argument.
    raw = b"sk-abcdefghijklmnop"
    assert redact_secrets(raw) == raw  # type: ignore[arg-type]
