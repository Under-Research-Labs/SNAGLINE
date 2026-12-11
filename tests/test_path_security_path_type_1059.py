"""``inspect_path`` and ``normalize_lexical_path`` reject a value that is not a path."""

# Issue #1059: anything that was not ``str`` or ``os.PathLike`` reached
# ``os.fspath`` and raised a bare ``TypeError`` from the standard library, which
# a caller guarding with ``except ValueError`` did not catch. bytes are out of
# scope here: issue #1044 owns that contract.

from __future__ import annotations

import pathlib
from typing import Any

import pytest

from snagline.path_security import (
    PathSecurityConfig,
    inspect_path,
    normalize_lexical_path,
)

NOT_A_PATH = [
    (None, "NoneType"),
    (5, "int"),
    (1.5, "float"),
    (True, "bool"),
    (["/etc/passwd"], "list"),
    ({"path": "/etc/passwd"}, "dict"),
]


@pytest.mark.parametrize(("value", "type_name"), NOT_A_PATH)
def test_inspect_path_rejects_a_non_path(value: Any, type_name: str) -> None:
    with pytest.raises(ValueError) as excinfo:
        inspect_path(value)
    assert str(excinfo.value) == f"path must be a string; got {type_name}"


@pytest.mark.parametrize(("value", "type_name"), NOT_A_PATH)
def test_normalize_lexical_path_rejects_a_non_path(value: Any, type_name: str) -> None:
    with pytest.raises(ValueError) as excinfo:
        normalize_lexical_path(value)
    assert str(excinfo.value) == f"path must be a string; got {type_name}"


def test_the_error_does_not_echo_the_value() -> None:
    with pytest.raises(ValueError) as excinfo:
        inspect_path(["/home/alice/.ssh/id_rsa"])  # type: ignore[arg-type]
    assert "id_rsa" not in str(excinfo.value)


def test_a_string_and_a_path_object_work_as_before() -> None:
    assert normalize_lexical_path("a/../b") == "b"
    assert normalize_lexical_path(pathlib.PurePosixPath("a/../b")) == "b"
    config = PathSecurityConfig(allowed_roots=("/tmp/ws",))
    for path in ("/etc/passwd", pathlib.PurePosixPath("/etc/passwd")):
        assert [f.rule_id for f in inspect_path(path, config)] != []
    for path in ("/tmp/ws/a.txt", pathlib.PurePosixPath("/tmp/ws/a.txt")):
        assert inspect_path(path, config) == ()


@pytest.mark.parametrize("path", ["", "   "])
def test_an_empty_path_still_has_no_findings(path: str) -> None:
    assert inspect_path(path) == ()
    assert normalize_lexical_path(path) == ""
