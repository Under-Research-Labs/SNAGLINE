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

"""Security evaluation engine for inspecting proposed tool requests.

Evaluates pre-execution requests across all security inspectors (shell security,
secret exposure, prompt injection, policy rules, and risk scoring) without executing
the underlying tool.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from snagline.authorize import (
    Decision,
    Policy,
    ToolRequest,
)
from snagline.prompt_injection import inspect_text as inspect_injection
from snagline.prompt_injection import inspect_tool_input as inspect_input_injection
from snagline.security_policy import compile_policy, load_security_policy
from snagline.security_scoring import SecurityScoringEngine


def _decode_resource(resource: str | bytes | bytearray | None) -> str | None:
    """Decode a bytes-like resource as UTF-8 with replacement, or stringify it."""
    if isinstance(resource, (bytes, bytearray)):
        return bytes(resource).decode("utf-8", errors="replace")
    if resource is not None:
        return str(resource)
    return None


def _extract_shell_command(
    resource: str | bytes | bytearray | None,
    res_str: str | None,
    input_map: Mapping[str, Any],
) -> str | bytes | bytearray | None:
    """Extract the raw command value from resource or tool_input for inspection."""
    if isinstance(resource, (bytes, bytearray)):
        return resource
    if res_str:
        return res_str
    raw_cmd = input_map.get("command")
    if raw_cmd is None:
        raw_cmd = input_map.get("cmd")
    if isinstance(raw_cmd, (str, bytes, bytearray)):
        return raw_cmd
    return str(raw_cmd) if raw_cmd is not None else None


def _resolve_policy(
    policy: Policy | None,
    policy_path: str | Path | None,
) -> Policy:
    """Resolve the active authorization policy from explicit policy or path."""
    if policy is not None:
        return policy
    if policy_path is not None:
        schema = load_security_policy(Path(policy_path))
        return compile_policy(schema)
    return Policy(default_decision="allow")


def _collect_shell_findings(
    tool_name: str,
    action: str,
    resource: str | bytes | bytearray | None,
    res_str: str | None,
    input_map: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Run shell security inspection when the request targets a shell tool."""
    try:
        from snagline.shell_security import inspect_command, is_shell_request
    except ImportError:
        return []

    # An uninformative action label must not suppress shell inspection
    # (issue #734): the CLI's `eval` defaults --action to "unknown", so a
    # tool name or a "command" key still marks the request as shell work.
    if not is_shell_request(tool_name, action, input_map):
        return []
    cmd_value = _extract_shell_command(resource, res_str, input_map)
    if not cmd_value:
        return []
    return [
        {
            "rule_id": sf.rule_id,
            "severity": sf.severity,
            "reason": sf.reason,
            "command_signature": sf.command_signature,
        }
        for sf in inspect_command(cmd_value)
    ]


def _collect_secret_findings(
    res_str: str | None,
    input_map: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Scan resource and tool_input for exposed secrets, deduplicated by rule."""
    try:
        from snagline.secret_security import SecretFinding
        from snagline.secret_security import inspect_text as inspect_secret
        from snagline.secret_security import (
            inspect_tool_input as inspect_secrets_in_input,
        )
    except ImportError:
        return []

    secret_hits: list[SecretFinding] = []
    if res_str:
        secret_hits.extend(inspect_secret(res_str))
    if input_map:
        secret_hits.extend(inspect_secrets_in_input(input_map))

    seen_secrets: set[tuple[str, str]] = set()
    findings: list[dict[str, Any]] = []
    for match in secret_hits:
        key = (match.rule_id, match.secret_signature)
        if key in seen_secrets:
            continue
        seen_secrets.add(key)
        findings.append(
            {
                "rule_id": match.rule_id,
                "severity": match.severity,
                "reason": f"Secret pattern matched: {match.rule_id}",
            }
        )
    return findings


def evaluate_request(
    tool_name: str,
    action: str = "unknown",
    resource: str | bytes | bytearray | None = None,
    tool_input: Mapping[str, Any] | None = None,
    agent_id: str | None = None,
    policy: Policy | None = None,
    policy_path: str | Path | None = None,
    scoring_engine: SecurityScoringEngine | None = None,
) -> dict[str, Any]:
    """Inspect and evaluate a proposed tool invocation against security controls."""
    if not tool_name:
        raise ValueError("tool_name is required for security evaluation")

    input_map = dict(tool_input or {})
    res_str = _decode_resource(resource)
    active_policy = _resolve_policy(policy, policy_path)

    findings: list[dict[str, Any]] = []
    if res_str:
        findings.extend(f.to_dict() for f in inspect_injection(res_str))
    if input_map:
        findings.extend(f.to_dict() for f in inspect_input_injection(input_map))
    findings.extend(
        _collect_shell_findings(tool_name, action, resource, res_str, input_map)
    )
    findings.extend(_collect_secret_findings(res_str, input_map))

    # 3. Authorization Verdict
    request = ToolRequest(
        tool_name=tool_name,
        action=action,
        resource=res_str,
        tool_input=input_map,
        agent_id=agent_id,
    )
    verdict = active_policy.decide(request)

    # 4. Security Risk Score
    engine = scoring_engine or SecurityScoringEngine()
    score_result = engine.evaluate(
        tool_name=tool_name,
        action=action,
        resource=res_str,
        findings=findings,
    )

    # Combine decisions: strictest wins
    rank = {"allow": 0, "ask": 1, "deny": 2}
    final_decision: Decision
    if rank.get(verdict.decision, 0) >= rank.get(score_result.decision, 0):
        final_decision = verdict.decision
        decision_reason = verdict.reason
    else:
        final_decision = score_result.decision
        decision_reason = f"Security risk score ({score_result.score:.1f}/100) triggered {score_result.decision}"

    return {
        "tool_name": tool_name,
        "action": action,
        "decision": final_decision,
        "policy_decision": verdict.decision,
        "score_decision": score_result.decision,
        "security_score": score_result.score,
        "reason": decision_reason,
        "matched_rules": list(verdict.matched_rules) + score_result.rule_ids,
        "factors": [f.to_dict() for f in score_result.factors],
        "findings": findings,
    }
