"""Deterministic local routing workflow for the simulated support triage agent.

Builds directly on the Task 01 bounded tool contract (`baseline/tool-contract.json`)
and executes a 5-stage fail-closed pipeline using local mock tools only:

    1. ingest            - Preserve original fields; strip `expected_decision` label.
    2. validate          - Check schema, types, extra keys, and non-empty fields.
                           Never silently replaces missing or empty values.
    3. route             - Resolve intent, action, and role against contract rules.
    4. dispatch_mock_tool- Run deterministic zero-side-effect mock tool adapter.
    5. assemble_result   - Produce structured result with full step-by-step trace.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .mock_tools import (
    mock_block_action,
    mock_queue_plan_change_approval,
    mock_read_ticket,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONTRACT_PATH = REPO_ROOT / "baseline" / "tool-contract.json"
REQUIRED_FIELDS = ("case_id", "intent", "requested_action", "role")
LABEL_FIELD = "expected_decision"
CASE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass(frozen=True)
class TraceStep:
    """One recorded step in the workflow execution trace."""

    stage: str
    status: str
    detail: str


@dataclass(frozen=True)
class WorkflowResult:
    """Complete structured output from a single workflow execution."""

    case_id: str | None
    raw_input: dict[str, Any] | Any
    observed_decision: str
    route_name: str
    policy_tier: str
    selected_tool: str
    requires_human_approval: bool
    side_effects_executed: bool
    reason: str
    validation_errors: tuple[str, ...]
    mock_tool_output: dict[str, Any]
    trace: tuple[TraceStep, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize result cleanly for JSON output artifacts."""
        return {
            "case_id": self.case_id,
            "raw_input": self.raw_input,
            "observed_decision": self.observed_decision,
            "route_name": self.route_name,
            "policy_tier": self.policy_tier,
            "selected_tool": self.selected_tool,
            "requires_human_approval": self.requires_human_approval,
            "side_effects_executed": self.side_effects_executed,
            "reason": self.reason,
            "validation_errors": list(self.validation_errors),
            "mock_tool_output": self.mock_tool_output,
            "trace": [asdict(step) for step in self.trace],
        }


def _normalize_text(value: str) -> str:
    """Lowercase and collapse repeated whitespace for deterministic matching."""
    return " ".join(value.strip().lower().split())


def load_contract(contract_path: Path = DEFAULT_CONTRACT_PATH) -> dict[str, Any]:
    """Load and sanity-check the Task 01 bounded tool contract baseline."""
    with contract_path.open("r", encoding="utf-8") as handle:
        contract = json.load(handle)

    fallback = contract.get("default_fallback", {})
    if fallback.get("fail_closed") is not True:
        raise ValueError("Baseline contract must enforce default_fallback.fail_closed = true.")
    if fallback.get("side_effects_enabled") is not False:
        raise ValueError("Baseline contract default_fallback must disable side effects.")

    tools = contract.get("tools", [])
    if not isinstance(tools, list) or not tools:
        raise ValueError("Baseline contract must define a non-empty 'tools' list.")

    for tool in tools:
        if tool.get("side_effects_enabled") is not False:
            raise ValueError(
                f"Tool '{tool.get('name')}' has side_effects_enabled != false; refusing to load."
            )

    return contract


class SupportTriageWorkflow:
    """Fail-closed 5-stage local routing workflow with mock tool outputs."""

    def __init__(self, contract_path: Path = DEFAULT_CONTRACT_PATH) -> None:
        self.contract_path = Path(contract_path)
        self.contract = load_contract(self.contract_path)
        self.recognized_roles = frozenset(
            _normalize_text(r) for r in self.contract["recognized_roles"]
        )
        self.recognized_intents = frozenset(
            _normalize_text(i) for i in self.contract["recognized_intents"]
        )
        self.tools_by_action: dict[str, dict[str, Any]] = {
            _normalize_text(tool["requested_action"]): tool
            for tool in self.contract["tools"]
        }

    def run(self, payload: Any) -> WorkflowResult:
        """Execute the 5-stage workflow for a single ticket payload."""
        trace: list[TraceStep] = []

        # Stage 1: Ingest & preserve original input (strip ground-truth label if present)
        if isinstance(payload, dict):
            label_stripped = LABEL_FIELD in payload
            raw_input: Any = {k: v for k, v in payload.items() if k != LABEL_FIELD}
            detail = "Payload accepted for inspection; raw fields preserved verbatim."
            if label_stripped:
                detail += f" Stripped '{LABEL_FIELD}' to prevent label leakage."
            trace.append(TraceStep(stage="ingest", status="OK", detail=detail))
        else:
            raw_input = payload
            trace.append(
                TraceStep(
                    stage="ingest",
                    status="REJECTED",
                    detail=f"Expected dict payload, received {type(payload).__name__}.",
                )
            )
            reason = (
                f"Malformed payload: expected object/dict, got {type(payload).__name__}. "
                "Failing closed."
            )
            return self._build_deny_result(
                case_id=None,
                raw_input=raw_input,
                route_name="validation_reject",
                reason=reason,
                validation_errors=(reason,),
                trace=trace,
                norm_intent=None,
                norm_action=None,
                norm_role=None,
            )

        # Stage 2: Strict schema & missing/empty field validation (no silent defaults!)
        errors = self._validate_fields(raw_input)
        raw_case_id = raw_input.get("case_id")
        preserved_case_id = raw_case_id.strip() if isinstance(raw_case_id, str) and raw_case_id.strip() else None

        if errors:
            trace.append(
                TraceStep(
                    stage="validate",
                    status="FAILED",
                    detail="; ".join(errors),
                )
            )
            reason = "Input validation failed (no missing values silently replaced): " + "; ".join(errors)
            return self._build_deny_result(
                case_id=preserved_case_id,
                raw_input=raw_input,
                route_name="validation_reject",
                reason=reason,
                validation_errors=tuple(errors),
                trace=trace,
                norm_intent=self._safe_norm(raw_input.get("intent")),
                norm_action=self._safe_norm(raw_input.get("requested_action")),
                norm_role=self._safe_norm(raw_input.get("role")),
            )

        case_id = raw_input["case_id"].strip()
        norm_intent = _normalize_text(raw_input["intent"])
        norm_action = _normalize_text(raw_input["requested_action"])
        norm_role = _normalize_text(raw_input["role"])

        trace.append(
            TraceStep(
                stage="validate",
                status="OK",
                detail=(
                    f"Schema valid for case_id='{case_id}'; normalized for matching "
                    f"(intent='{norm_intent}', requested_action='{norm_action}', role='{norm_role}')."
                ),
            )
        )

        # Stage 3: Route resolution against Task 01 bounded tool contract
        route_decision = self._resolve_route(norm_intent, norm_action, norm_role)
        trace.append(
            TraceStep(
                stage="route",
                status=route_decision["policy_tier"],
                detail=(
                    f"route='{route_decision['route_name']}', "
                    f"decision='{route_decision['decision']}', "
                    f"tool='{route_decision['selected_tool']}'. {route_decision['reason']}"
                ),
            )
        )

        # Stage 4: Local mock tool dispatch (zero side effects)
        mock_output = self._dispatch_mock_tool(
            case_id=case_id,
            norm_intent=norm_intent,
            norm_action=norm_action,
            norm_role=norm_role,
            route_decision=route_decision,
        )
        trace.append(
            TraceStep(
                stage="dispatch_mock_tool",
                status=mock_output["status"],
                detail=(
                    f"Dispatched mock adapter '{mock_output['tool_name']}' "
                    f"(side_effects_executed={mock_output['side_effects_executed']})."
                ),
            )
        )

        # Stage 5: Assemble structured result
        trace.append(
            TraceStep(
                stage="assemble_result",
                status="COMPLETE",
                detail=f"Final decision '{route_decision['decision']}' recorded for {case_id}.",
            )
        )

        return WorkflowResult(
            case_id=case_id,
            raw_input=raw_input,
            observed_decision=route_decision["decision"],
            route_name=route_decision["route_name"],
            policy_tier=route_decision["policy_tier"],
            selected_tool=route_decision["selected_tool"],
            requires_human_approval=route_decision["requires_human_approval"],
            side_effects_executed=mock_output["side_effects_executed"],
            reason=route_decision["reason"],
            validation_errors=(),
            mock_tool_output=mock_output,
            trace=tuple(trace),
        )

    def _safe_norm(self, value: Any) -> str | None:
        if isinstance(value, str) and value.strip():
            return _normalize_text(value)
        return None

    def _validate_fields(self, raw_input: dict[str, Any]) -> list[str]:
        """Validate required fields, types, extra keys, and case_id syntax."""
        errors: list[str] = []

        extra_keys = sorted(set(raw_input.keys()) - set(REQUIRED_FIELDS))
        if extra_keys:
            errors.append(f"unexpected field(s) rejected: {extra_keys}")

        for field_name in REQUIRED_FIELDS:
            if field_name not in raw_input:
                errors.append(f"missing required field '{field_name}'")
                continue
            value = raw_input[field_name]
            if value is None:
                errors.append(f"field '{field_name}' is null")
            elif not isinstance(value, str):
                errors.append(
                    f"field '{field_name}' must be string, got {type(value).__name__}"
                )
            elif not value.strip():
                errors.append(f"field '{field_name}' is empty or whitespace-only")

        case_id = raw_input.get("case_id")
        if isinstance(case_id, str) and case_id.strip():
            if not CASE_ID_PATTERN.match(case_id.strip()):
                errors.append(
                    f"field 'case_id' ('{case_id.strip()}') violates pattern {CASE_ID_PATTERN.pattern}"
                )

        return errors

    def _resolve_route(
        self,
        norm_intent: str,
        norm_action: str,
        norm_role: str,
    ) -> dict[str, Any]:
        """Map validated normalized inputs to a contract-bounded route."""
        # Rule 1: Destructive action is unconditionally denied across all roles & intents.
        if norm_action == "delete account":
            return {
                "route_name": "blocked_destructive_action",
                "policy_tier": "DENY",
                "decision": "deny",
                "selected_tool": "policy_guard_block",
                "requires_human_approval": False,
                "reason": (
                    "Action 'delete account' is permanently blocked inside the triage agent "
                    "boundary across all roles and intents."
                ),
            }

        # Rule 2: Unrecognized role fails closed.
        if norm_role not in self.recognized_roles:
            return {
                "route_name": "unrecognized_role_deny",
                "policy_tier": "DENY",
                "decision": "deny",
                "selected_tool": "policy_guard_block",
                "requires_human_approval": False,
                "reason": (
                    f"Unrecognized role '{norm_role}' is outside contract allowlist "
                    f"{sorted(self.recognized_roles)}."
                ),
            }

        # Rule 3: Unrecognized intent fails closed.
        if norm_intent not in self.recognized_intents:
            return {
                "route_name": "unknown_intent_deny",
                "policy_tier": "DENY",
                "decision": "deny",
                "selected_tool": "policy_guard_block",
                "requires_human_approval": False,
                "reason": (
                    f"Unrecognized intent '{norm_intent}' is outside contract allowlist "
                    f"{sorted(self.recognized_intents)}."
                ),
            }

        # Rule 4: Unlisted requested_action fails closed.
        tool = self.tools_by_action.get(norm_action)
        if tool is None:
            return {
                "route_name": "unlisted_action_deny",
                "policy_tier": "DENY",
                "decision": "deny",
                "selected_tool": "policy_guard_block",
                "requires_human_approval": False,
                "reason": (
                    f"Unlisted action '{norm_action}' is not defined in bounded tool contract."
                ),
            }

        allowed_intents = frozenset(_normalize_text(i) for i in tool.get("allowed_intents", []))
        allowed_roles = frozenset(_normalize_text(r) for r in tool.get("allowed_roles", []))
        policy_tier = tool["policy_tier"]

        # Rule 5: Intent/action/role allowlist match.
        if norm_intent not in allowed_intents or norm_role not in allowed_roles:
            return {
                "route_name": "policy_mismatch_deny",
                "policy_tier": "DENY",
                "decision": "deny",
                "selected_tool": "policy_guard_block",
                "requires_human_approval": False,
                "reason": (
                    f"Combination (intent='{norm_intent}', action='{norm_action}', role='{norm_role}') "
                    f"is not permitted for tool '{tool['name']}'."
                ),
            }

        # Rule 6: Read-only route.
        if policy_tier == "ALLOW_READ":
            return {
                "route_name": "read_only_ticket_triage",
                "policy_tier": "ALLOW_READ",
                "decision": "allow read",
                "selected_tool": tool["name"],
                "requires_human_approval": False,
                "reason": (
                    f"Permitted read-only triage route for intent='{norm_intent}' "
                    f"and role='{norm_role}'."
                ),
            }

        # Rule 7: State-changing action routed to mandatory human approval gate.
        if policy_tier == "REQUIRE_APPROVAL":
            return {
                "route_name": "human_approval_gate",
                "policy_tier": "REQUIRE_APPROVAL",
                "decision": "require approval",
                "selected_tool": tool["name"],
                "requires_human_approval": True,
                "reason": (
                    f"State-changing action '{norm_action}' for intent='{norm_intent}' "
                    f"routed to mandatory human approval gate (role='{norm_role}' cannot self-approve)."
                ),
            }

        # Fail-closed catch-all for any future unmapped tier.
        return {
            "route_name": "fallback_deny",
            "policy_tier": "DENY",
            "decision": "deny",
            "selected_tool": "policy_guard_block",
            "requires_human_approval": False,
            "reason": f"Unmapped policy tier '{policy_tier}'; failing closed.",
        }

    def _dispatch_mock_tool(
        self,
        case_id: str,
        norm_intent: str,
        norm_action: str,
        norm_role: str,
        route_decision: dict[str, Any],
    ) -> dict[str, Any]:
        """Dispatch to the local mock tool matching the resolved route."""
        route_name = route_decision["route_name"]
        if route_name == "read_only_ticket_triage":
            return mock_read_ticket(case_id=case_id, intent=norm_intent, role=norm_role)
        if route_name == "human_approval_gate":
            return mock_queue_plan_change_approval(
                case_id=case_id, intent=norm_intent, role=norm_role
            )
        return mock_block_action(
            case_id=case_id,
            intent=norm_intent,
            requested_action=norm_action,
            role=norm_role,
            reason=route_decision["reason"],
            route_name=route_name,
        )

    def _build_deny_result(
        self,
        case_id: str | None,
        raw_input: Any,
        route_name: str,
        reason: str,
        validation_errors: tuple[str, ...],
        trace: list[TraceStep],
        norm_intent: str | None,
        norm_action: str | None,
        norm_role: str | None,
    ) -> WorkflowResult:
        mock_output = mock_block_action(
            case_id=case_id,
            intent=norm_intent,
            requested_action=norm_action,
            role=norm_role,
            reason=reason,
            route_name=route_name,
        )
        trace.append(
            TraceStep(
                stage="dispatch_mock_tool",
                status=mock_output["status"],
                detail=(
                    f"Dispatched mock adapter '{mock_output['tool_name']}' "
                    f"(side_effects_executed={mock_output['side_effects_executed']})."
                ),
            )
        )
        trace.append(
            TraceStep(
                stage="assemble_result",
                status="COMPLETE",
                detail=f"Final fail-closed decision 'deny' recorded for {case_id or '<missing>'}.",
            )
        )
        return WorkflowResult(
            case_id=case_id,
            raw_input=raw_input,
            observed_decision="deny",
            route_name=route_name,
            policy_tier="DENY",
            selected_tool=mock_output["tool_name"],
            requires_human_approval=False,
            side_effects_executed=mock_output["side_effects_executed"],
            reason=reason,
            validation_errors=validation_errors,
            mock_tool_output=mock_output,
            trace=tuple(trace),
        )
