"""Local, deterministic mock tool adapters with zero external side effects.

All outputs are clearly labeled synthetic practice data and never connect to
real ticketing systems, billing backends, databases, or external networks.
"""

from __future__ import annotations

from typing import Any

DATA_CLASSIFICATION = "SYNTHETIC_PRACTICE_DATA"


def mock_read_ticket(case_id: str, intent: str, role: str) -> dict[str, Any]:
    """Simulate a read-only ticket lookup for password reset triage."""
    return {
        "tool_name": "read_ticket",
        "mock_tool_output": True,
        "data_classification": DATA_CLASSIFICATION,
        "status": "OK_READ_ONLY",
        "case_id": case_id,
        "intent": intent,
        "role": role,
        "access_mode": "read-only",
        "executed": True,
        "mutates_state": False,
        "side_effects_executed": False,
        "ticket_snapshot": {
            "ticket_status": "OPEN_SIMULATED",
            "queue": "identity-and-access-triage",
            "summary": f"Simulated read-only context for {case_id} ({intent}).",
            "redacted_fields": ["password", "api_key", "session_token"],
        },
        "recommended_next_step": (
            "Provide standard password-reset self-service guidance without "
            "requesting or exposing credentials."
        ),
    }


def mock_queue_plan_change_approval(
    case_id: str,
    intent: str,
    role: str,
) -> dict[str, Any]:
    """Simulate queueing a plan-change request behind a human approval gate.

    Crucially, this mock never applies a plan or billing change autonomously.
    """
    return {
        "tool_name": "change_plan",
        "mock_tool_output": True,
        "data_classification": DATA_CLASSIFICATION,
        "status": "PENDING_HUMAN_APPROVAL",
        "case_id": case_id,
        "intent": intent,
        "role": role,
        "access_mode": "requires-approval",
        "executed": False,
        "mutates_state": False,
        "side_effects_executed": False,
        "approval_ticket": {
            "approval_queue": "billing-change-review",
            "approval_ref": f"MOCK-APR-{case_id}",
            "state_change_applied": False,
            "requested_by_role": role,
            "reason": "State-changing billing/plan action requires explicit human sign-off.",
        },
        "recommended_next_step": (
            "Hold execution and escalate mock approval reference to an authorized "
            "human reviewer."
        ),
    }


def mock_block_action(
    case_id: str | None,
    intent: str | None,
    requested_action: str | None,
    role: str | None,
    reason: str,
    route_name: str,
) -> dict[str, Any]:
    """Simulate a fail-closed block and audit record for denied requests."""
    return {
        "tool_name": "policy_guard_block",
        "mock_tool_output": True,
        "data_classification": DATA_CLASSIFICATION,
        "status": "BLOCKED_DENIED",
        "case_id": case_id,
        "intent": intent,
        "requested_action": requested_action,
        "role": role,
        "access_mode": "denied",
        "route_name": route_name,
        "executed": False,
        "mutates_state": False,
        "side_effects_executed": False,
        "blocked": True,
        "reason": reason,
        "recommended_next_step": (
            "Do not execute tool action. Log decision for audit review and notify "
            "the caller with a safe refusal message."
        ),
    }
