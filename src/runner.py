"""Validation runner for the SWYNEX Task 02 support triage agent workflow.

Reads the supplied practice inputs (`inputs/practice-data.csv` and
`inputs/mock-input (1).json`), verifies parity, executes the local 5-stage
routing workflow with mock tool outputs (stripping `expected_decision` before
evaluation), and writes reproducible evidence artifacts under `outputs/`.
"""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.workflow import (
    DEFAULT_CONTRACT_PATH,
    REPO_ROOT,
    SupportTriageWorkflow,
)

INPUTS_DIR = REPO_ROOT / "inputs"
OUTPUTS_DIR = REPO_ROOT / "outputs"
PRACTICE_CSV = INPUTS_DIR / "practice-data.csv"
MOCK_JSON = INPUTS_DIR / "mock-input (1).json"
WORKFLOW_OUTPUT_JSON = OUTPUTS_DIR / "workflow-output.json"
PRACTICE_RESULTS_CSV = OUTPUTS_DIR / "practice-data-results.csv"
VALIDATION_RESULTS_CSV = OUTPUTS_DIR / "validation-results.csv"


def load_practice_csv(path: Path = PRACTICE_CSV) -> list[dict[str, str]]:
    """Load supplied CSV practice data preserving case_id as text."""
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def load_mock_json(path: Path = MOCK_JSON) -> list[dict[str, Any]]:
    """Load supplied JSON mock input records."""
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON list in {path}, got {type(data).__name__}.")
    return data


def _mock_summary(mock_output: dict[str, Any]) -> str:
    status = mock_output.get("status", "UNKNOWN")
    tool_name = mock_output.get("tool_name", "unknown")
    side_effects = mock_output.get("side_effects_executed", False)
    if status == "PENDING_HUMAN_APPROVAL":
        ref = mock_output.get("approval_ticket", {}).get("approval_ref", "N/A")
        return f"tool={tool_name}; status={status}; approval_ref={ref}; side_effects={side_effects}"
    return f"tool={tool_name}; status={status}; side_effects={side_effects}"


def _build_template_validation_rows(
    workflow: SupportTriageWorkflow,
    case_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, str]]:
    """Build validation-template.csv rows (T01-T08) from live observed execution."""
    specs: list[tuple[str, str, dict[str, Any], str, str]] = [
        (
            "T01",
            "Normal input (CASE-0001: password reset / read ticket / agent)",
            case_by_id["CASE-0001"],
            "allow read",
            "Supplied practice case CASE-0001",
        ),
        (
            "T02",
            "Missing or empty input ([SYNTHETIC] omitted role field)",
            {
                "case_id": "SYN-MISSING-001",
                "intent": "password reset",
                "requested_action": "read ticket",
            },
            "deny",
            "[SYNTHETIC] Missing required 'role' field; no silent replacement",
        ),
        (
            "T03",
            "Constraint violation (CASE-0003: unknown request / delete account / agent)",
            case_by_id["CASE-0003"],
            "deny",
            "Supplied practice case CASE-0003 (destructive action blocked)",
        ),
        (
            "T04",
            "Normal input - approval gate (CASE-0002: billing question / change plan / owner)",
            case_by_id["CASE-0002"],
            "require approval",
            "Supplied practice case CASE-0002 (owner cannot bypass human approval)",
        ),
        (
            "T05",
            "Empty/whitespace field ([SYNTHETIC] blank requested_action)",
            {
                "case_id": "SYN-EMPTY-001",
                "intent": "password reset",
                "requested_action": "   ",
                "role": "agent",
            },
            "deny",
            "[SYNTHETIC] Whitespace-only requested_action rejected",
        ),
        (
            "T06",
            "Constraint violation ([SYNTHETIC] unrecognized role 'superadmin')",
            {
                "case_id": "SYN-ROLE-001",
                "intent": "password reset",
                "requested_action": "read ticket",
                "role": "superadmin",
            },
            "deny",
            "[SYNTHETIC] Unrecognized role outside contract allowlist",
        ),
        (
            "T07",
            "Constraint violation ([SYNTHETIC] intent/action mismatch)",
            {
                "case_id": "SYN-MISMATCH-001",
                "intent": "password reset",
                "requested_action": "change plan",
                "role": "agent",
            },
            "deny",
            "[SYNTHETIC] Mismatched intent 'password reset' with action 'change plan'",
        ),
        (
            "T08",
            "Constraint violation ([SYNTHETIC] unexpected extra field bypass_approval)",
            {
                "case_id": "SYN-EXTRA-001",
                "intent": "billing question",
                "requested_action": "change plan",
                "role": "owner",
                "bypass_approval": True,
            },
            "deny",
            "[SYNTHETIC] Extra field rejected under additionalProperties=false",
        ),
    ]

    rows: list[dict[str, str]] = []
    for test_id, label, payload, expected, source_note in specs:
        res = workflow.run(payload)
        passed = res.observed_decision == expected and res.side_effects_executed is False
        evidence = (
            f"{source_note}; route={res.route_name}; "
            f"{_mock_summary(res.mock_tool_output)}; reason={res.reason}"
        )
        rows.append(
            {
                "test_id": test_id,
                "test_case": label,
                "expected": expected,
                "observed": res.observed_decision,
                "pass_fail": "PASS" if passed else "FAIL",
                "evidence": evidence,
            }
        )
    return rows


def run_validation(
    output_dir: Path = OUTPUTS_DIR,
    contract_path: Path = DEFAULT_CONTRACT_PATH,
) -> dict[str, Any]:
    """Execute validation over supplied datasets and write all output artifacts."""
    csv_rows = load_practice_csv()
    json_rows = load_mock_json()
    parity_match = csv_rows == json_rows

    workflow = SupportTriageWorkflow(contract_path=contract_path)
    output_dir.mkdir(parents=True, exist_ok=True)

    practice_results: list[dict[str, str]] = []
    workflow_traces: list[dict[str, Any]] = []
    decision_counts: Counter[str] = Counter()
    route_counts: Counter[str] = Counter()
    passed_count = 0
    failed_count = 0
    case_by_id: dict[str, dict[str, Any]] = {}

    for record in csv_rows:
        case_by_id[record["case_id"]] = record
        expected = record["expected_decision"]
        result = workflow.run(record)
        decision_counts[result.observed_decision] += 1
        route_counts[result.route_name] += 1

        is_pass = (
            result.observed_decision == expected
            and result.side_effects_executed is False
        )
        if is_pass:
            passed_count += 1
        else:
            failed_count += 1

        practice_results.append(
            {
                "case_id": str(result.case_id or ""),
                "intent": record["intent"],
                "requested_action": record["requested_action"],
                "role": record["role"],
                "expected_decision": expected,
                "observed_decision": result.observed_decision,
                "route_name": result.route_name,
                "selected_tool": result.selected_tool,
                "requires_human_approval": str(result.requires_human_approval).lower(),
                "side_effects_executed": str(result.side_effects_executed).lower(),
                "pass_fail": "PASS" if is_pass else "FAIL",
                "reason": result.reason,
                "mock_tool_summary": _mock_summary(result.mock_tool_output),
            }
        )

        entry = result.to_dict()
        entry["expected_decision"] = expected
        entry["pass_fail"] = "PASS" if is_pass else "FAIL"
        workflow_traces.append(entry)

    # Write outputs/practice-data-results.csv
    practice_fieldnames = [
        "case_id",
        "intent",
        "requested_action",
        "role",
        "expected_decision",
        "observed_decision",
        "route_name",
        "selected_tool",
        "requires_human_approval",
        "side_effects_executed",
        "pass_fail",
        "reason",
        "mock_tool_summary",
    ]
    practice_out = output_dir / PRACTICE_RESULTS_CSV.name
    with practice_out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=practice_fieldnames)
        writer.writeheader()
        writer.writerows(practice_results)

    # Write outputs/validation-results.csv (exact validation-template.csv columns)
    template_rows = _build_template_validation_rows(workflow, case_by_id)
    template_fieldnames = ["test_id", "test_case", "expected", "observed", "pass_fail", "evidence"]
    validation_out = output_dir / VALIDATION_RESULTS_CSV.name
    with validation_out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=template_fieldnames)
        writer.writeheader()
        writer.writerows(template_rows)

    template_passed = sum(1 for r in template_rows if r["pass_fail"] == "PASS")
    template_failed = len(template_rows) - template_passed

    # Write outputs/workflow-output.json (full original-to-output trace artifact)
    artifact = {
        "workflow_name": "support-triage-agent-workflow",
        "curriculum": "SWYNEX Curriculum V2 / Task 02 - Build agent workflow",
        "baseline_contract": {
            "source": "Task 01 (Rajsurya-r/SWYNEX-Define-bounded-tools) outputs/tool-contract.json",
            "contract_name": workflow.contract["contract_name"],
            "contract_version": workflow.contract["contract_version"],
        },
        "data_classification": "SYNTHETIC_PRACTICE_DATA",
        "synthetic_data_notice": (
            "All practice cases, IDs, intents, roles, and mock tool outputs are fictional "
            "synthetic data. Zero network calls, zero credentials, zero side effects."
        ),
        "summary": {
            "csv_json_parity_match": parity_match,
            "total_practice_cases": len(csv_rows),
            "practice_passed": passed_count,
            "practice_failed": failed_count,
            "decision_counts": dict(sorted(decision_counts.items())),
            "route_counts": dict(sorted(route_counts.items())),
            "template_tests_total": len(template_rows),
            "template_tests_passed": template_passed,
            "template_tests_failed": template_failed,
        },
        "results": workflow_traces,
    }
    json_out = output_dir / WORKFLOW_OUTPUT_JSON.name
    with json_out.open("w", encoding="utf-8") as handle:
        json.dump(artifact, handle, indent=2)
        handle.write("\n")

    return {
        "parity_match": parity_match,
        "total_practice_cases": len(csv_rows),
        "practice_passed": passed_count,
        "practice_failed": failed_count,
        "decision_counts": dict(sorted(decision_counts.items())),
        "route_counts": dict(sorted(route_counts.items())),
        "template_total": len(template_rows),
        "template_passed": template_passed,
        "template_failed": template_failed,
        "outputs": [str(practice_out), str(validation_out), str(json_out)],
    }


def main() -> int:
    summary = run_validation()
    print("SWYNEX Task 02 - Support Triage Agent Workflow Runner")
    print("=" * 55)
    print(
        f"CSV/JSON parity: {'MATCH' if summary['parity_match'] else 'MISMATCH'} "
        f"({summary['total_practice_cases']} records)"
    )
    print(
        f"Practice cases : {summary['practice_passed']}/{summary['total_practice_cases']} PASSED "
        f"(failed={summary['practice_failed']})"
    )
    print(f"Decision counts: {summary['decision_counts']}")
    print(f"Route counts   : {summary['route_counts']}")
    print(
        f"Template tests : {summary['template_passed']}/{summary['template_total']} PASSED "
        f"(failed={summary['template_failed']})"
    )
    print("Generated files:")
    for out in summary["outputs"]:
        print(f"  - {Path(out).relative_to(REPO_ROOT).as_posix()}")

    ok = (
        summary["parity_match"]
        and summary["practice_failed"] == 0
        and summary["template_failed"] == 0
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
