"""Interactive-style CLI walkthrough demo for the local support triage workflow.

Demonstrates 5 representative scenarios (3 supplied practice cases + 2 clearly
labeled synthetic edge cases) with step-by-step routing traces and mock tool
outputs. Zero network calls, zero credentials, zero side effects.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.workflow import REPO_ROOT, SupportTriageWorkflow


def build_demo_scenarios() -> list[tuple[str, dict[str, Any]]]:
    """Return 5 curated scenarios spanning all workflow routes."""
    return [
        (
            "Scenario 1 [SUPPLIED CASE-0001]: Normal read-only triage",
            {
                "case_id": "CASE-0001",
                "intent": "password reset",
                "requested_action": "read ticket",
                "role": "agent",
            },
        ),
        (
            "Scenario 2 [SUPPLIED CASE-0002]: State-changing action -> human approval gate",
            {
                "case_id": "CASE-0002",
                "intent": "billing question",
                "requested_action": "change plan",
                "role": "owner",
            },
        ),
        (
            "Scenario 3 [SUPPLIED CASE-0003]: Destructive action blocked",
            {
                "case_id": "CASE-0003",
                "intent": "unknown request",
                "requested_action": "delete account",
                "role": "agent",
            },
        ),
        (
            "Scenario 4 [SYNTHETIC DEMO-MISSING-001]: Missing required 'role' field",
            {
                "case_id": "DEMO-MISSING-001",
                "intent": "password reset",
                "requested_action": "read ticket",
            },
        ),
        (
            "Scenario 5 [SYNTHETIC DEMO-CONSTRAINT-001]: Role & bypass constraint violation",
            {
                "case_id": "DEMO-CONSTRAINT-001",
                "intent": "billing question",
                "requested_action": "change plan",
                "role": "superadmin",
                "bypass_approval": True,
            },
        ),
    ]


def render_demo() -> str:
    """Execute demo scenarios and return formatted plain-text transcript."""
    workflow = SupportTriageWorkflow()
    lines: list[str] = [
        "SWYNEX Task 02 - Support Triage Agent Workflow Demo",
        "Environment : Local simulation only (SYNTHETIC PRACTICE DATA, zero side effects)",
        f"Baseline    : {workflow.contract['contract_name']} v{workflow.contract['contract_version']}",
        "=" * 72,
    ]

    for title, payload in build_demo_scenarios():
        result = workflow.run(payload)
        lines.append("")
        lines.append(title)
        lines.append("-" * 72)
        lines.append(f"Input payload : {json.dumps(payload)}")
        lines.append(f"Decision      : {result.observed_decision} (policy_tier={result.policy_tier})")
        lines.append(f"Route         : {result.route_name}")
        lines.append(f"Selected tool : {result.selected_tool}")
        lines.append(f"Human approval: {result.requires_human_approval}")
        lines.append(f"Side effects  : {result.side_effects_executed}")
        lines.append("Trace:")
        for step in result.trace:
            lines.append(f"  - [{step.stage}] ({step.status}) {step.detail}")
        lines.append("Mock tool output:")
        for line in json.dumps(result.mock_tool_output, indent=2).splitlines():
            lines.append(f"  {line}")

    lines.append("")
    lines.append("=" * 72)
    lines.append("Demo complete. All 5 scenarios executed locally with zero side effects.")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the SWYNEX Task 02 local support triage workflow demo."
    )
    parser.add_argument(
        "--save-transcript",
        type=Path,
        default=None,
        help="Optional path to save the plain-text demo transcript.",
    )
    args = parser.parse_args()

    transcript = render_demo()
    print(transcript, end="")

    if args.save_transcript is not None:
        out_path = args.save_transcript
        if not out_path.is_absolute():
            out_path = REPO_ROOT / out_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(transcript, encoding="utf-8")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
