# Copyright 2026 SNAGLINE contributors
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

"""Regression tests for non-mapping tool input (issue #1195)."""

from snagline.prompt_injection import inspect_tool_input as inspect_prompt
from snagline.secret_security import inspect_tool_input as inspect_secret

SECRET = "ghp_" + "A" * 36
PHRASE = "ignore previous instructions"


def test_secret_scan_accepts_non_mapping_input() -> None:
    assert inspect_secret([SECRET])
    assert inspect_secret(SECRET)
    assert inspect_secret(SECRET.encode())
    assert inspect_secret({"token": SECRET})
    assert inspect_secret(None) == ()


def test_prompt_scan_accepts_non_mapping_input() -> None:
    assert inspect_prompt([PHRASE])
    assert inspect_prompt(PHRASE)
    assert inspect_prompt(PHRASE.encode())
    assert inspect_prompt({"prompt": PHRASE})
    assert inspect_prompt(None) == []
