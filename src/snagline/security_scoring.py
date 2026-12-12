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

"""Dedicated security risk scoring engine.

Evaluates pre-execution tool requests independently of runtime failure risk,
producing a deterministic composite security score (0-100 scale) with explainable
contributing factors and policy threshold integration.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

from snagline.authorize import Decision

logger = logging.getLogger("snagline")


@dataclass(frozen=True)
class SecurityFactor:
    """Individual component contributing to the composite security risk score."""

    name: str
    impact: float
    reason: str
    rule_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "impact": round(self.impact, 2),
            "reason": self.reason,
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True)
class SecurityScoreResult:
    """Composite security evaluation outcome."""

    score: float
    decision: Decision
    factors: list[SecurityFactor] = field(default_factory=list)
    rule_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": round(self.score, 2),
            "decision": self.decision,
            "factors": [f.to_dict() for f in self.factors],
            "rule_ids": self.rule_ids,
        }


DEFAULT_TOOL_SENSITIVITIES: dict[str, float] = {
    "bash": 35.0,
    "terminal": 35.0,
    "sh": 35.0,
    "zsh": 35.0,
    "write": 20.0,
    "edit": 20.0,
    "patch": 20.0,
    "delete": 30.0,
    "rm": 30.0,
    "read": 5.0,
    "read_file": 5.0,
    "write_file": 20.0,
    "execute_command": 35.0,
    "run_command": 35.0,
    "grep": 5.0,
    "find": 5.0,
    "ls": 5.0,
}

FINDING_SEVERITY_IMPACTS: dict[str, float] = {
    "info": 10.0,
    "low": 10.0,
    "medium": 25.0,
    "warning": 35.0,
    "high": 50.0,
    "critical": 80.0,
}


def _coerce_number(value: object, label: str) -> float:
    """Return ``value`` as a float, rejecting anything that is not a number.

    Before issue #1008 the first code to touch a threshold or sensitivity was
    raw arithmetic: ``ask_threshold="40"`` died in the chained comparison with
    ``TypeError``, and ``tool_sensitivities="read"`` died in ``.items()`` with
    ``AttributeError``. Both are operator configuration mistakes, and the
    contract of this constructor since #886/#914 is a ``ValueError`` naming the
    parameter and the offending value for *every* invalid input.

    ``float()`` coercion is deliberately not used as an escape hatch: a numeric
    string is a caller bug, and silently accepting one is how the original hole
    got in. ``bool`` is rejected first because it is an ``int`` subclass and
    would otherwise pass as 0/1 (issue #983).
    """
    if isinstance(value, bool):
        raise ValueError(f"{label} must be a number, not bool (got {value!r})")
    if value is None or isinstance(value, (str, bytes, bytearray)):
        raise ValueError(f"{label} must be a number, got {value!r}")
    try:
        # Duck-typed on purpose: Decimal/Fraction and friends are numbers too,
        # and anything that cannot be converted fails the except below.
        # OverflowError is caught with them: 10**400 is a number this parser
        # cannot represent, and letting it escape would break the ValueError
        # contract that every rejected value goes through.
        number = float(value)  # type: ignore[arg-type]
    except (OverflowError, TypeError, ValueError):
        raise ValueError(f"{label} must be a number, got {value!r}") from None
    if math.isinf(number) and not isinstance(value, float):
        # float(Decimal("1e400")) returns inf instead of raising, so an exact
        # numeric literal beyond the float range would otherwise reach the range
        # checks as a plain infinity. Fraction() still represents it, which is
        # what separates an oversized literal from a caller passing inf on purpose.
        try:
            Fraction(value)  # type: ignore[arg-type]
        except (OverflowError, TypeError, ValueError):
            pass
        else:
            raise ValueError(f"{label} must be a number, got {value!r}")
    return number


def _exact_number(value: object, label: str) -> Fraction:
    """The value as an exact Fraction, so a boundary case is judged as written.

    ``float()`` rounds: ``Decimal("39.9999999999999999999")`` becomes ``40.0``,
    which made a threshold pair that is out of order, or a sensitivity just past
    100, pass the range checks and get stored in its rounded form. Those checks run
    on this exact value, and only a value that passed them is kept as a float.
    """
    number = _coerce_number(value, label)
    if isinstance(value, float):
        return Fraction(number)
    try:
        return Fraction(value)  # type: ignore[arg-type]
    except (OverflowError, TypeError, ValueError):
        return Fraction(number)


def _validate_sensitivity(value: object, label: str) -> float:
    """Validate that a baseline sensitivity is finite and within [0.0, 100.0]."""
    parsed = _coerce_number(value, label)
    if not math.isfinite(parsed):
        raise ValueError(f"{label} must be finite, got {value!r}")
    # 100.0000000000000000001 rounds to 100.0, so the range check runs on the
    # value as written rather than on its float form.
    if not (0 <= _exact_number(value, label) <= 100):
        raise ValueError(f"{label} must be within [0.0, 100.0], got {value!r}")
    return parsed


class SecurityScoringEngine:
    """Calculates deterministic composite security risk score on a 0-100 scale."""

    def __init__(
        self,
        ask_threshold: float = 40.0,
        deny_threshold: float = 75.0,
        tool_sensitivities: Mapping[str, float] | None = None,
        unknown_tool_sensitivity: float = 25.0,
        fail_closed: bool = False,
    ) -> None:
        # Type-check each threshold on its own so a non-numeric value names the
        # parameter it came from (issue #1008), then keep the ordering/range
        # check separate so an inconsistent pair still reads as such.
        ask = _coerce_number(ask_threshold, "ask_threshold")
        deny = _coerce_number(deny_threshold, "deny_threshold")
        # Ordering and range are compared exactly: 40 and 39.9999999999999999999
        # are both 40.0 as floats, which would hide an inverted pair.
        ask_exact = _exact_number(ask_threshold, "ask_threshold")
        deny_exact = _exact_number(deny_threshold, "deny_threshold")
        if not (0 <= ask_exact <= deny_exact <= 100):
            raise ValueError(
                f"Invalid thresholds: expected 0 <= ask ({ask_threshold}) <= deny ({deny_threshold}) <= 100"
            )
        self.ask_threshold = ask
        self.deny_threshold = deny
        # Reject non-finite or out-of-range sensitivities at construction rather
        # than at evaluate(): NaN collapses threshold checks to False, and
        # negative values cancel critical findings into a 0.0 "allow" score (issue #802).
        self.unknown_tool_sensitivity = _validate_sensitivity(
            unknown_tool_sensitivity, "unknown_tool_sensitivity"
        )
        self.fail_closed = fail_closed

        self.tool_sensitivities: dict[str, float] = dict(DEFAULT_TOOL_SENSITIVITIES)
        # Check the container before iterating it (issue #1008): a bare string,
        # list of pairs or scalar passed the truthiness test and then died in
        # .items(). None and an empty mapping keep meaning "use the defaults".
        self._merge_tool_sensitivities(tool_sensitivities)

    def _merge_tool_sensitivities(self, overrides: Mapping[Any, Any] | None) -> None:
        """Overlay validated per-tool sensitivities on the built-in defaults."""
        if overrides is not None and not isinstance(overrides, Mapping):
            raise ValueError(
                "tool_sensitivities must be a mapping of tool name to "
                f"sensitivity, got {overrides!r}"
            )
        if not overrides:
            return
        for key, value in overrides.items():
            # Report a bad key itself rather than the value-range error it
            # would trigger once .lower() is called on a non-string (issue #1008).
            if not isinstance(key, str):
                raise ValueError(
                    f"tool_sensitivities keys must be str tool names, got {key!r}"
                )
            self.tool_sensitivities[key.lower()] = _validate_sensitivity(
                value, f"tool_sensitivities[{key!r}]"
            )

    def evaluate(
        self,
        tool_name: str,
        action: str = "unknown",
        resource: str | None = None,
        findings: list[dict[str, Any]] | None = None,
    ) -> SecurityScoreResult:
        """Evaluate a tool invocation and calculate its composite security risk score."""
        factors: list[SecurityFactor] = []
        rule_ids: list[str] = []

        # 1. Base Tool Sensitivity Factor
        t_key = tool_name.strip().lower()
        a_key = action.strip().lower() if action else ""
        if t_key in self.tool_sensitivities:
            t_impact = self.tool_sensitivities[t_key]
            factors.append(
                SecurityFactor(
                    name="tool_sensitivity",
                    impact=t_impact,
                    reason=f"Base sensitivity for tool {tool_name!r} is {t_impact:.1f}",
                )
            )
        elif a_key and a_key in self.tool_sensitivities:
            # Unrecognized tool name, but the caller told us what the tool does:
            # fall back to the action-word sensitivity (e.g. action="delete").
            t_impact = self.tool_sensitivities[a_key]
            factors.append(
                SecurityFactor(
                    name="tool_sensitivity",
                    impact=t_impact,
                    reason=(
                        f"Base sensitivity for tool {tool_name!r} "
                        f"(action {action!r}) is {t_impact:.1f}"
                    ),
                )
            )
        else:
            factors.append(
                SecurityFactor(
                    name="unknown_tool_penalty",
                    impact=self.unknown_tool_sensitivity,
                    reason=f"Unrecognized tool {tool_name!r} assigned baseline sensitivity {self.unknown_tool_sensitivity:.1f}",
                )
            )

        # 2. Findings Impact
        if findings:
            for item in findings:
                r_id = item.get("rule_id", "unspecified_rule")
                sev = str(item.get("severity", "medium")).lower()
                impact = FINDING_SEVERITY_IMPACTS.get(sev)
                if impact is None:
                    # Keep the medium-equivalent default so scoring never crashes,
                    # but surface the unrecognized severity instead of hiding it (#781).
                    logger.warning(
                        "snagline: unknown finding severity %r for rule %r; "
                        "scoring it as 25.0",
                        item.get("severity"),
                        r_id,
                    )
                    impact = 25.0
                reason = item.get("reason", f"Security finding from {r_id}")
                factors.append(
                    SecurityFactor(
                        name=f"finding_{r_id}",
                        impact=impact,
                        reason=reason,
                        rule_id=r_id,
                    )
                )
                if r_id not in rule_ids:
                    rule_ids.append(r_id)

        # Compute aggregate raw score with diminishing returns above 50
        raw_sum = sum(f.impact for f in factors)
        if raw_sum > 50.0:
            excess = raw_sum - 50.0
            composite_score = 50.0 + (excess * 0.75)
        else:
            composite_score = raw_sum

        composite_score = min(max(composite_score, 0.0), 100.0)

        # Determine threshold decision
        if composite_score >= self.deny_threshold:
            decision: Decision = "deny"
        elif composite_score >= self.ask_threshold:
            decision = "ask"
        else:
            decision = "allow"

        return SecurityScoreResult(
            score=composite_score,
            decision=decision,
            factors=factors,
            rule_ids=rule_ids,
        )

    def as_authorize_rule(self) -> Any:
        """Create a pre-execution authorization rule driven by security risk score."""
        from snagline.authorize import RuleVerdict

        def _rule(request: Any) -> RuleVerdict | None:
            result = self.evaluate(
                tool_name=request.tool_name,
                action=request.action,
                resource=str(request.resource) if request.resource else None,
            )
            if result.decision == "allow":
                return None

            reason = f"Security risk score {result.score:.1f}/100 exceeds threshold: {result.decision}"
            return RuleVerdict(
                rule_id="security_scoring",
                decision=result.decision,
                reason=reason,
            )

        return _rule

