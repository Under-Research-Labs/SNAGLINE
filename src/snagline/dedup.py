# Copyright 2026 SNAGLINE contributors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Fingerprint deduplication for event payloads.

Maintains an in-memory hash set of normalized payload digests to suppress
duplicate consecutive transmissions.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def _normalize(value: Any) -> Any:
    """Tag containers as well as extra types so user keys cannot imitate a tag."""
    if isinstance(value, dict):
        pairs = [(_normalize(k), _normalize(v)) for k, v in value.items()]
        return ("dict", sorted(pairs, key=json.dumps))
    if isinstance(value, (list, tuple)):
        return ("list", [_normalize(item) for item in value])
    if isinstance(value, (set, frozenset)):
        # Mixed element types may not be directly comparable.
        return ("set", sorted((_normalize(item) for item in value), key=json.dumps))
    if isinstance(value, (bytes, bytearray)):
        return ("bytes", value.hex())
    if isinstance(value, memoryview):
        return ("memoryview", value.tobytes().hex())
    if isinstance(value, BaseException):
        return (
            "exception",
            type(value).__module__,
            type(value).__qualname__,
            _normalize(value.args),
        )
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return ("object", type(value).__module__, type(value).__qualname__, str(value))


def _serialize(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True)
    except TypeError:
        # Keep existing JSON fingerprints and separate the two encodings.
        return "extended:" + json.dumps(_normalize(value))


class EventDeduplicator:
    """In-memory payload deduplication filter."""

    def __init__(self) -> None:
        self._seen_hashes: set[str] = set()

    def is_duplicate(self, payload: Any) -> bool:
        """Check if payload digest has already been observed."""
        normalized = _serialize(payload)
        h = hashlib.sha256(normalized.encode()).hexdigest()
        if h in self._seen_hashes:
            return True
        self._seen_hashes.add(h)
        return False

    def clear(self) -> None:
        """Reset seen hashes to release fingerprint cache memory."""
        self._seen_hashes.clear()
