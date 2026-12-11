"""``base_dir`` must be a string: a bytes one is rejected where it is given."""

# Issue #1060: ``normalize_lexical_path("a", base_dir=b"/x")`` raised a raw
# ``TypeError``, and ``inspect_path`` with a bytes ``base_dir`` in its config
# reported a path clean, because the rules that hit the error were skipped and
# the path was never checked against a normalized root.

from __future__ import annotations

import pathlib
from typing import Any

import pytest

from snagline.path_security import (
    PathSecurityConfig,
    inspect_path,
    normalize_lexical_path,
)

WRONG = [
    (b"/tmp/ws", "bytes"),
    (bytearray(b"/tmp/ws"), "bytearray"),
    (5, "int"),
    (["/tmp/ws"], "list"),
    (True, "bool"),
]


@pytest.mark.parametrize(("base_dir", "type_name"), WRONG)
def test_the_config_rejects_a_non_string_base_dir(
    base_dir: Any, type_name: str
) -> None:
    with pytest.raises(ValueError) as excinfo:
        PathSecurityConfig(base_dir=base_dir)
    assert str(excinfo.value) == f"base_dir must be a string; got {type_name}"


@pytest.mark.parametrize(("base_dir", "type_name"), WRONG)
def test_normalize_rejects_a_non_string_base_dir(base_dir: Any, type_name: str) -> None:
    with pytest.raises(ValueError) as excinfo:
        normalize_lexical_path("a", base_dir=base_dir)
    assert str(excinfo.value) == f"base_dir must be a string; got {type_name}"


def test_normalize_rejects_it_even_when_the_path_does_not_need_it() -> None:
    # An absolute or empty path never reads base_dir; the mistake is reported
    # all the same, not only for the relative paths that would have crashed.
    for path in ("/abs/x", ""):
        with pytest.raises(ValueError, match="base_dir must be a string; got bytes"):
            normalize_lexical_path(path, base_dir=b"/x")  # type: ignore[arg-type]


def test_the_reproduction_from_the_issue_is_no_longer_reported_clean() -> None:
    with pytest.raises(ValueError, match="base_dir must be a string; got bytes"):
        inspect_path("/tmp/x", PathSecurityConfig(base_dir=b"/tmp/ws"))  # type: ignore[arg-type]


def test_a_string_base_dir_works_as_before() -> None:
    assert normalize_lexical_path("a", base_dir="/x") == "/x/a"
    config = PathSecurityConfig(base_dir="/tmp/ws", allowed_roots=("/tmp/ws",))
    assert inspect_path("notes/a.txt", config) == ()
    assert [f.rule_id for f in inspect_path("/etc/passwd", config)] != []


def test_a_path_object_base_dir_works_as_before() -> None:
    base = pathlib.PurePosixPath("/x")
    assert normalize_lexical_path("a", base_dir=base) == "/x/a"  # type: ignore[arg-type]
    assert PathSecurityConfig(base_dir=base).base_dir == base  # type: ignore[arg-type]


def test_no_base_dir_is_still_the_default() -> None:
    assert PathSecurityConfig().base_dir is None
    assert normalize_lexical_path("a/../b") == "b"
