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
    (b"/srv/ws", "bytes"),
    (bytearray(b"/srv/ws"), "bytearray"),
    (5, "int"),
    (["/srv/ws"], "list"),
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
        inspect_path("/srv/x", PathSecurityConfig(base_dir=b"/srv/ws"))  # type: ignore[arg-type]


def test_a_string_base_dir_works_as_before() -> None:
    assert normalize_lexical_path("a", base_dir="/x") == "/x/a"
    config = PathSecurityConfig(base_dir="/srv/ws", allowed_roots=("/srv/ws",))
    assert inspect_path("notes/a.txt", config) == ()
    assert "allowed_roots" in [f.rule_id for f in inspect_path("/etc/passwd", config)]


def test_a_path_object_base_dir_works_as_before() -> None:
    base = pathlib.PurePosixPath("/x")
    assert normalize_lexical_path("a", base_dir=base) == "/x/a"
    assert PathSecurityConfig(base_dir=base).base_dir == base
    config = PathSecurityConfig(base_dir=base, allowed_roots=("/x",))
    assert inspect_path("notes/a.txt", config) == ()


def test_no_base_dir_is_still_the_default() -> None:
    assert PathSecurityConfig().base_dir is None
    assert normalize_lexical_path("a/../b") == "b"


def test_inspect_path_itself_refuses_a_bytes_base_dir() -> None:
    # The constructor stops a bytes base_dir first, so put one into a built
    # config the way a careless caller could, and check that the inspection
    # reports it rather than calling the path clean.
    config = PathSecurityConfig(allowed_roots=("/srv/ws",))
    object.__setattr__(config, "base_dir", b"/srv/ws")
    with pytest.raises(ValueError, match="base_dir must be a string; got bytes"):
        inspect_path("/srv/x", config)
    with pytest.raises(ValueError, match="base_dir must be a string; got bytes"):
        inspect_path("notes/a.txt", config)


class _BytesPathLike:
    def __fspath__(self) -> bytes:
        return b"/srv/ws"


class _BadPathLike:
    def __fspath__(self) -> Any:
        return 5


@pytest.mark.parametrize("base_dir", [_BytesPathLike(), _BadPathLike()])
def test_a_path_like_base_dir_must_stand_for_text(base_dir: Any) -> None:
    name = type(base_dir).__name__
    with pytest.raises(ValueError, match=f"base_dir must be a string; got {name}"):
        PathSecurityConfig(base_dir=base_dir)
    with pytest.raises(ValueError, match=f"base_dir must be a string; got {name}"):
        normalize_lexical_path("a", base_dir=base_dir)
