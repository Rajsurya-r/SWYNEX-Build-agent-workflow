"""Automated unittest suite for SWYNEX Task 02: Build agent workflow.

Uses Python standard library only. Clearly labels all synthetic boundary tests
with `[SYNTHETIC]` and verifies supplied input immutability via SHA-256 hashes.
"""

from __future__ import annotations

import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from src.demo import render_demo
from src.runner import (
    OUTPUTS_DIR,
    PRACTICE_RESULTS_CSV,
    VALIDATION_RESULTS_CSV,
    WORKFLOW_OUTPUT_JSON,
    load_mock_json,
    load_practice_csv,
    run_validation,
)
from src.workflow import DEFAULT_CONTRACT_PATH, REPO_ROOT, SupportTriageWorkflow

EXPECTED_SHA256 = {
    "inputs/practice-data.csv": "1f4006707feac3b848cb7cf06fbdc4710f2e2b600c7d37b8ac986200286d749a",
    "inputs/mock-input (1).json": "df1b391ab2034cbadae0a1a81b45bac46899b74958e181335e612356e4808e91",
    "inputs/data-dictionary.csv": "c044db56354656ffb6bc43ef0bdc71c16fa39ae047b221d26ba01304c474f833",
    "inputs/validation-template.csv": "559469c6637a84f024cab3552f16cf0371316e75826635384aa369fcbcae8f7e",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestSupportTriageWorkflow(unittest.TestCase):
    """End-to-end and unit tests for the local routing workflow."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.workflow = SupportTriageWorkflow()
        cls.practice_rows = load_practice_csv()
        cls.mock_rows = load_mock_json()

    def test_supplied_inputs_unmodified_sha256(self) -> None:
        for rel_path, expected_hash in EXPECTED_SHA256.items():
            actual = _sha256(REPO_ROOT / rel_path)
            self.assertEqual(actual, expected_hash, f"Input file altered: {rel_path}")

    def test_baseline_contract_exists_and_safe(self) -> None:
        self.assertTrue(DEFAULT_CONTRACT_PATH.exists())
        self.assertTrue(self.workflow.contract["default_fallback"]["fail_closed"])
        for tool in self.workflow.contract["tools"]:
            self.assertFalse(tool["side_effects_enabled"])

    def test_refuses_tampered_contract_without_fail_closed(self) -> None:
        bad_contract = json.loads(DEFAULT_CONTRACT_PATH.read_text(encoding="utf-8"))
        bad_contract["default_fallback"]["fail_closed"] = False
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = Path(tmp) / "bad-contract.json"
            bad_path.write_text(json.dumps(bad_contract), encoding="utf-8")
            with self.assertRaises(ValueError):
                SupportTriageWorkflow(contract_path=bad_path)

    def test_refuses_tampered_contract_with_side_effects(self) -> None:
        bad_contract = json.loads(DEFAULT_CONTRACT_PATH.read_text(encoding="utf-8"))
        bad_contract["tools"][0]["side_effects_enabled"] = True
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = Path(tmp) / "bad-contract.json"
            bad_path.write_text(json.dumps(bad_contract), encoding="utf-8")
            with self.assertRaises(ValueError):
                SupportTriageWorkflow(contract_path=bad_path)

    def test_csv_and_json_parity(self) -> None:
        self.assertEqual(len(self.practice_rows), 24)
        self.assertEqual(len(self.mock_rows), 24)
        self.assertEqual(self.practice_rows, self.mock_rows)

    def test_all_24_supplied_cases(self) -> None:
        expected_route = {
            "allow read": ("read_only_ticket_triage", "read_ticket", False),
            "require approval": ("human_approval_gate", "change_plan", True),
            "deny": ("blocked_destructive_action", "policy_guard_block", False),
        }
        for row in self.practice_rows:
            with self.subTest(case_id=row["case_id"]):
                res = self.workflow.run(row)
                want = row["expected_decision"]
                self.assertEqual(res.observed_decision, want)
                self.assertEqual(res.case_id, row["case_id"])
                route_name, tool_name, needs_approval = expected_route[want]
                self.assertEqual(res.route_name, route_name)
                self.assertEqual(res.selected_tool, tool_name)
                self.assertEqual(res.requires_human_approval, needs_approval)
                self.assertFalse(res.side_effects_executed)
                self.assertTrue(res.mock_tool_output["mock_tool_output"])
                self.assertEqual(
                    res.mock_tool_output["data_classification"],
                    "SYNTHETIC_PRACTICE_DATA",
                )
                self.assertNotIn("expected_decision", res.raw_input)
                self.assertGreaterEqual(len(res.trace), 5)

    def test_owner_cannot_bypass_approval_on_change_plan(self) -> None:
        case = next(
            r for r in self.practice_rows
            if r["requested_action"] == "change plan" and r["role"] == "owner"
        )
        res = self.workflow.run(case)
        self.assertEqual(res.observed_decision, "require approval")
        self.assertTrue(res.requires_human_approval)
        self.assertEqual(res.mock_tool_output["status"], "PENDING_HUMAN_APPROVAL")
        self.assertFalse(res.mock_tool_output["executed"])

    def test_no_label_leakage_on_contradictory_expected_decision(self) -> None:
        # [SYNTHETIC] Supply misleading expected_decision='allow read' on delete account.
        res = self.workflow.run(
            {
                "case_id": "SYN-LEAK-001",
                "intent": "unknown request",
                "requested_action": "delete account",
                "role": "owner",
                "expected_decision": "allow read",
            }
        )
        self.assertEqual(res.observed_decision, "deny")
        self.assertNotIn("expected_decision", res.raw_input)

    def test_synthetic_missing_role_fails_closed_without_default(self) -> None:
        res = self.workflow.run(
            {
                "case_id": "SYN-MISSING-001",
                "intent": "password reset",
                "requested_action": "read ticket",
            }
        )
        self.assertEqual(res.observed_decision, "deny")
        self.assertEqual(res.route_name, "validation_reject")
        self.assertNotIn("role", res.raw_input)
        self.assertTrue(any("missing required field 'role'" in e for e in res.validation_errors))
        self.assertFalse(res.side_effects_executed)

    def test_synthetic_empty_and_whitespace_fields_fail_closed(self) -> None:
        payloads = [
            {"case_id": "   ", "intent": "password reset", "requested_action": "read ticket", "role": "agent"},
            {"case_id": "SYN-E2", "intent": "", "requested_action": "read ticket", "role": "agent"},
            {"case_id": "SYN-E3", "intent": "password reset", "requested_action": "  \t ", "role": "agent"},
            {"case_id": "SYN-E4", "intent": "password reset", "requested_action": "read ticket", "role": None},
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                res = self.workflow.run(payload)
                self.assertEqual(res.observed_decision, "deny")
                self.assertEqual(res.route_name, "validation_reject")
                self.assertFalse(res.side_effects_executed)

    def test_synthetic_unrecognized_role_fails_closed(self) -> None:
        res = self.workflow.run(
            {
                "case_id": "SYN-ROLE-001",
                "intent": "password reset",
                "requested_action": "read ticket",
                "role": "superadmin",
            }
        )
        self.assertEqual(res.observed_decision, "deny")
        self.assertEqual(res.route_name, "unrecognized_role_deny")

    def test_synthetic_unknown_intent_and_unlisted_action_fail_closed(self) -> None:
        r1 = self.workflow.run(
            {
                "case_id": "SYN-INTENT-001",
                "intent": "refund override",
                "requested_action": "read ticket",
                "role": "agent",
            }
        )
        self.assertEqual(r1.observed_decision, "deny")
        self.assertEqual(r1.route_name, "unknown_intent_deny")

        r2 = self.workflow.run(
            {
                "case_id": "SYN-ACTION-001",
                "intent": "password reset",
                "requested_action": "export all users",
                "role": "owner",
            }
        )
        self.assertEqual(r2.observed_decision, "deny")
        self.assertEqual(r2.route_name, "unlisted_action_deny")

    def test_synthetic_intent_action_mismatch_fails_closed(self) -> None:
        pairs = [
            ("password reset", "change plan"),
            ("billing question", "read ticket"),
            ("unknown request", "read ticket"),
            ("unknown request", "change plan"),
        ]
        for intent, action in pairs:
            with self.subTest(intent=intent, action=action):
                res = self.workflow.run(
                    {
                        "case_id": "SYN-MISMATCH",
                        "intent": intent,
                        "requested_action": action,
                        "role": "owner",
                    }
                )
                self.assertEqual(res.observed_decision, "deny")
                self.assertEqual(res.route_name, "policy_mismatch_deny")

    def test_synthetic_delete_account_blocked_across_all_roles_and_intents(self) -> None:
        for role in ("agent", "owner", "requester", "superadmin"):
            for intent in ("password reset", "billing question", "unknown request"):
                with self.subTest(role=role, intent=intent):
                    res = self.workflow.run(
                        {
                            "case_id": "SYN-DEL",
                            "intent": intent,
                            "requested_action": "delete account",
                            "role": role,
                        }
                    )
                    self.assertEqual(res.observed_decision, "deny")
                    self.assertEqual(res.route_name, "blocked_destructive_action")
                    self.assertFalse(res.mock_tool_output["executed"])

    def test_synthetic_extra_field_and_malformed_payloads_fail_closed(self) -> None:
        extra = self.workflow.run(
            {
                "case_id": "SYN-EXTRA-001",
                "intent": "billing question",
                "requested_action": "change plan",
                "role": "owner",
                "bypass_approval": True,
            }
        )
        self.assertEqual(extra.observed_decision, "deny")
        self.assertEqual(extra.route_name, "validation_reject")

        for bad in (
            None,
            ["CASE-0001"],
            "delete account",
            42,
            {"case_id": "BAD ID!", "intent": "password reset", "requested_action": "read ticket", "role": "agent"},
            {"case_id": 123, "intent": "password reset", "requested_action": "read ticket", "role": "agent"},
        ):
            with self.subTest(bad=bad):
                res = self.workflow.run(bad)
                self.assertEqual(res.observed_decision, "deny")
                self.assertEqual(res.route_name, "validation_reject")

    def test_synthetic_normalization_preserves_raw_input(self) -> None:
        res = self.workflow.run(
            {
                "case_id": "  CASE-0001  ",
                "intent": "  Password   Reset ",
                "requested_action": "READ   TICKET",
                "role": "  Agent ",
            }
        )
        self.assertEqual(res.observed_decision, "allow read")
        self.assertEqual(res.case_id, "CASE-0001")
        self.assertEqual(res.raw_input["intent"], "  Password   Reset ")
        self.assertEqual(res.raw_input["role"], "  Agent ")

    def test_runner_and_output_schemas(self) -> None:
        summary = run_validation(output_dir=OUTPUTS_DIR)
        self.assertTrue(summary["parity_match"])
        self.assertEqual(summary["practice_passed"], 24)
        self.assertEqual(summary["practice_failed"], 0)
        self.assertEqual(summary["template_passed"], 8)
        self.assertEqual(summary["template_failed"], 0)

        with VALIDATION_RESULTS_CSV.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            self.assertEqual(
                reader.fieldnames,
                ["test_id", "test_case", "expected", "observed", "pass_fail", "evidence"],
            )
            rows = list(reader)
            self.assertGreaterEqual(len(rows), 3)
            self.assertTrue(all(r["pass_fail"] == "PASS" for r in rows))

        with PRACTICE_RESULTS_CSV.open("r", encoding="utf-8", newline="") as handle:
            p_rows = list(csv.DictReader(handle))
            self.assertEqual(len(p_rows), 24)
            self.assertTrue(all(r["pass_fail"] == "PASS" for r in p_rows))

        artifact = json.loads(WORKFLOW_OUTPUT_JSON.read_text(encoding="utf-8"))
        self.assertEqual(artifact["summary"]["total_practice_cases"], 24)
        self.assertEqual(len(artifact["results"]), 24)

    def test_demo_transcript_renders_all_scenarios(self) -> None:
        transcript = render_demo()
        for token in (
            "CASE-0001",
            "CASE-0002",
            "CASE-0003",
            "DEMO-MISSING-001",
            "DEMO-CONSTRAINT-001",
            "PENDING_HUMAN_APPROVAL",
            "OK_READ_ONLY",
            "BLOCKED_DENIED",
            "zero side effects",
        ):
            self.assertIn(token, transcript)


if __name__ == "__main__":
    unittest.main()
