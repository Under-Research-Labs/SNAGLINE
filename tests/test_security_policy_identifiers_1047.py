"""``validate_policy_dict`` rejects a ``name`` or ``version`` that is not a string."""

# Issue #1047: both fields were wrapped in ``str()``, so ``{"name": None}``
# produced a policy named "None" and ``{"version": 1}`` a version "1". A
# templating mistake was accepted in silence, while ``default_decision`` in the
# same function was already validated strictly.

from __future__ import annotations

from typing import Any

import pytest

from snagline.security_policy import PolicyValidationError, validate_policy_dict

FIELDS = ["name", "version"]


@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize(
    ("value", "type_name"),
    [
        (None, "NoneType"),
        (1, "int"),
        (1.0, "float"),
        (True, "bool"),
        (["prod"], "list"),
        ({"a": 1}, "dict"),
        (b"prod", "bytes"),
    ],
)
def test_non_string_identifier_is_rejected(
    field: str, value: Any, type_name: str
) -> None:
    with pytest.raises(PolicyValidationError) as excinfo:
        validate_policy_dict({field: value})
    assert str(excinfo.value) == (
        f"Field {field!r} must be a non-empty string; got {type_name}"
    )


@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize("value", ["", "   ", "\t\n"])
def test_empty_or_blank_identifier_is_rejected(field: str, value: str) -> None:
    with pytest.raises(PolicyValidationError) as excinfo:
        validate_policy_dict({field: value})
    assert str(excinfo.value) == (
        f"Field {field!r} must be a non-empty string; got {value!r}"
    )


def test_surrounding_whitespace_is_not_stripped_from_a_real_value() -> None:
    schema = validate_policy_dict({"name": " prod guard ", "version": "1.0 "})
    assert schema.name == " prod guard "
    assert schema.version == "1.0 "


def test_string_identifiers_are_kept_as_written() -> None:
    schema = validate_policy_dict({"name": "prod_guard", "version": "2.1"})
    assert schema.name == "prod_guard"
    assert schema.version == "2.1"


def test_absent_identifiers_keep_their_defaults() -> None:
    schema = validate_policy_dict({})
    assert schema.name == "default_security_policy"
    assert schema.version == "1.0"


def test_a_string_that_looks_like_a_number_is_still_a_string() -> None:
    schema = validate_policy_dict({"name": "123", "version": "1"})
    assert schema.name == "123"
    assert schema.version == "1"
