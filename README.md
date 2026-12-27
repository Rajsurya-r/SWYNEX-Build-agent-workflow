# SWYNEX Technologies — Curriculum V2 / Task 02: Build Agent Workflow

**Project:** Simulated Support Triage Agent  
**Deliverable:** Deterministic local 5-stage routing workflow with mock tool outputs, validation evidence, CLI demo transcript, automated unit tests, and reproducible documentation.

> **Synthetic Data & Safety Disclaimer:** All inputs, case IDs (`CASE-0001`–`CASE-0024`), intents, roles, actions, and mock tool outputs in this repository are **fictional synthetic practice data**. No real accounts, customer records, passwords, API keys, tokens, or PII are used, processed, or stored. All execution runs locally with zero network calls and zero side effects.

---

## 1. Original-to-Output Workflow

```mermaid
flowchart LR
    A["Supplied Inputs (Read-Only)<br/>inputs/practice-data.csv<br/>inputs/mock-input (1).json<br/>inputs/data-dictionary.csv<br/>inputs/validation-template.csv"] --> D["Validation Runner<br/>src/runner.py"]
    B["Task 01 Baseline Contract<br/>baseline/tool-contract.json"] --> C["5-Stage Routing Workflow<br/>src/workflow.py"]
    M["Local Mock Tool Adapters<br/>src/mock_tools.py"] --> C
    C --> D
    C --> E["CLI Demo<br/>src/demo.py"]
    D --> F["outputs/workflow-output.json<br/>(full 24-case trace)<br/>outputs/practice-data-results.csv<br/>outputs/validation-results.csv"]
    E --> G["outputs/demo-transcript.txt"]
    C --> H["Automated Unit Tests<br/>tests/test_workflow.py<br/>(18 tests OK)"]
    H --> I["outputs/test-log.txt"]
```

```text
inputs/ (read-only supplied files) + baseline/tool-contract.json (from Task 01)
   │
   ▼
src/workflow.py — SupportTriageWorkflow (5 stages):
   1. ingest             -> Preserve raw fields verbatim; strip `expected_decision` label.
   2. validate           -> Strict schema/type/non-empty checks (never silently defaults missing values).
   3. route              -> Resolve (intent, requested_action, role) against Task 01 contract.
   4. dispatch_mock_tool -> Call local zero-side-effect mock tool in src/mock_tools.py.
   5. assemble_result    -> Emit WorkflowResult with full ordered trace and audit reason.
   │
   ├──► src/runner.py  ──► outputs/workflow-output.json
   │                   ──► outputs/practice-data-results.csv (24/24 PASS)
   │                   ──► outputs/validation-results.csv    (T01–T08: 8/8 PASS)
   ├──► src/demo.py    ──► outputs/demo-transcript.txt       (5 curated scenarios)
   └──► tests/test_workflow.py ──► outputs/test-log.txt      (18/18 OK)
```

---

## 2. Routing Table & Mock Tool Outputs

Builds directly on the preceding task output (`baseline/tool-contract.json` v1.0.0 from [Rajsurya-r/SWYNEX-Define-bounded-tools](https://github.com/Rajsurya-r/SWYNEX-Define-bounded-tools)):

| Condition (`intent`, `requested_action`, `role`) | Route Name | Policy Tier | Decision | Mock Tool Adapter (`src/mock_tools.py`) | Mock Status | Human Approval? | Side Effects? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `password reset` + `read ticket` + `{agent, owner, requester}` | `read_only_ticket_triage` | `ALLOW_READ` | `allow read` | `mock_read_ticket` (`read_ticket`) | `OK_READ_ONLY` | No | `False` |
| `billing question` + `change plan` + `{agent, owner, requester}` | `human_approval_gate` | `REQUIRE_APPROVAL` | `require approval` | `mock_queue_plan_change_approval` (`change_plan`) | `PENDING_HUMAN_APPROVAL` | **Yes (always)** | `False` |
| Any request with `requested_action == "delete account"` | `blocked_destructive_action` | `DENY` | `deny` | `mock_block_action` (`policy_guard_block`) | `BLOCKED_DENIED` | N/A | `False` |
| Missing, null, empty, wrong-type, malformed `case_id`, or extra fields | `validation_reject` | `DENY` | `deny` | `mock_block_action` (`policy_guard_block`) | `BLOCKED_DENIED` | N/A | `False` |
| Unrecognized `role` | `unrecognized_role_deny` | `DENY` | `deny` | `mock_block_action` (`policy_guard_block`) | `BLOCKED_DENIED` | N/A | `False` |
| Unrecognized `intent` | `unknown_intent_deny` | `DENY` | `deny` | `mock_block_action` (`policy_guard_block`) | `BLOCKED_DENIED` | N/A | `False` |
| Unlisted `requested_action` | `unlisted_action_deny` | `DENY` | `deny` | `mock_block_action` (`policy_guard_block`) | `BLOCKED_DENIED` | N/A | `False` |
| Valid fields, but intent/action pair not permitted by contract | `policy_mismatch_deny` | `DENY` | `deny` | `mock_block_action` (`policy_guard_block`) | `BLOCKED_DENIED` | N/A | `False` |

> **Note:** When a request is denied (including `delete account`), the destructive tool is never called; the workflow dispatches only `policy_guard_block` to produce an auditable refusal stub.

---

## 3. Input Dataset Inventory

Original supplied files are preserved unmodified under `inputs/` (SHA-256 verified inside `tests/test_workflow.py`):

| File | Records / Rows | Fields / Format | Role in Workflow |
| --- | --- | --- | --- |
| `inputs/practice-data.csv` | 24 rows | `case_id, intent, requested_action, role, expected_decision` | Primary supplied practice dataset (`CASE-0001`–`CASE-0024`). |
| `inputs/mock-input (1).json` | 24 objects | JSON array matching `practice-data.csv` | Cross-checked for exact 24/24 row-by-row parity by `src/runner.py`. |
| `inputs/data-dictionary.csv` | 5 rows | `field, example, meaning_or_unit` | Defines all 5 fields as fictional synthetic text values (`case_id` preserved as text). |
| `inputs/validation-template.csv` | 3 rows | `test_id, test_case, expected, observed, pass_fail, evidence` | Template (`T01` Normal, `T02` Missing/empty, `T03` Constraint violation) mirrored by `outputs/validation-results.csv`. |
| `baseline/tool-contract.json` | 1 contract (v1.0.0) | JSON Schema + 3 bounded tool specs + fail-closed default | Preceding Task 01 output copied unchanged so Task 02 runs standalone offline. |

Supplied reference PDFs live under [`docs/task-brief.pdf`](docs/task-brief.pdf), [`docs/learning-guide.pdf`](docs/learning-guide.pdf), and [`docs/submission-checklist.pdf`](docs/submission-checklist.pdf).

---

## 4. Assumptions & Key Design Decisions

1. **Task 01 baseline reuse:** Per the Learning Guide (*"Begin from the preceding task output"*), `src/workflow.py` loads `baseline/tool-contract.json` directly and refuses to start if `default_fallback.fail_closed` is not `true` or any tool has `side_effects_enabled != false`.
2. **Never silently replace missing values:** Missing, `null`, empty, or whitespace-only fields are preserved as-is in `raw_input`, recorded explicitly in `validation_errors`, and routed to `validation_reject` (`deny`).
3. **No label leakage:** `expected_decision` is stripped during Stage 1 (`ingest`) before validation and routing, and tested explicitly with a contradictory `expected_decision: "allow read"` on `delete account`.
4. **Strict schema (`additionalProperties: false`):** Unexpected fields (such as `bypass_approval: true`) are rejected in Stage 2 rather than ignored.
5. **Normalization without mutating raw evidence:** Outer/repeated whitespace and casing are normalized solely for deterministic matching; original raw strings remain verbatim in the trace.
6. **Zero external dependencies:** Implemented strictly with Python 3.12 standard library modules (`argparse`, `collections`, `csv`, `dataclasses`, `hashlib`, `json`, `pathlib`, `re`, `sys`, `tempfile`, `typing`, `unittest`) for deterministic offline reproducibility.
7. **Owner approval gate:** `change_plan` always returns `require approval` (`PENDING_HUMAN_APPROVAL`, `executed: false`) even when `role == "owner"`, because simulated role claims alone cannot bypass a state-change gate.

---

## 5. Limitations

- **Simulated local environment only:** Mock tools return static/templated JSON stubs; no live ticketing system, billing API, database, or network service is contacted.
- **Rule-based deterministic routing:** Routing uses the explicit allowlist from `baseline/tool-contract.json`, not an LLM intent classifier or production IAM/ABAC policy engine.
- **No real human-approval persistence:** `mock_queue_plan_change_approval` emits a mock approval reference (`MOCK-APR-CASE-XXXX`) but does not implement cryptographic sign-off, reviewer authentication, or durable queue storage.
- **Synthetic dataset coverage:** The 24 supplied cases cover 3 intents, 3 actions, and 3 roles uniformly (8 each). Additional boundary cases are clearly labeled `[SYNTHETIC]` in `outputs/validation-results.csv` and `tests/test_workflow.py`.
- **No live telemetry or SLA windows:** Discrete static records only; no streaming, retries, rate limiting, or latency metrics are modeled.

---

## 6. Validation Evidence Summary

Observed results recorded verbatim in [`outputs/test-log.txt`](outputs/test-log.txt), [`outputs/validation-results.csv`](outputs/validation-results.csv), [`outputs/practice-data-results.csv`](outputs/practice-data-results.csv), and [`outputs/demo-transcript.txt`](outputs/demo-transcript.txt) using Python `3.12.10` on Windows:

- **`python src/runner.py`** (exit code `0`):
  - CSV/JSON parity: **MATCH** (24 records)
  - Practice cases: **24/24 PASSED** (`failed=0`)
  - Decision counts: `{'allow read': 8, 'deny': 8, 'require approval': 8}`
  - Route counts: `{'blocked_destructive_action': 8, 'human_approval_gate': 8, 'read_only_ticket_triage': 8}`
  - Template tests (`T01`–`T08`): **8/8 PASSED** (`failed=0`)
- **`python -m unittest discover -s tests -v`** (exit code `0`):
  - **Ran 18 tests in 0.025s — `OK`** (0 failures, 0 errors)
  - Covers SHA-256 input immutability, tampered-contract rejection, CSV/JSON parity, all 24 supplied cases, owner approval enforcement, contradictory-label non-leakage, `[SYNTHETIC]` missing/empty/whitespace/role/intent/action/mismatch/extra-field/malformed payloads, normalization preservation, output CSV/JSON schemas, and demo transcript generation.
- **Mapping to `validation-template.csv`:**
  - `T01` Normal input → `CASE-0001` (`allow read`, `PASS`)
  - `T02` Missing or empty input → `[SYNTHETIC] SYN-MISSING-001` omitted `role` (`deny`, `PASS`)
  - `T03` Constraint violation → `CASE-0003` destructive `delete account` (`deny`, `PASS`)
  - Plus extended coverage in `T04`–`T08` (approval gate, blank field, unrecognized role, intent/action mismatch, unexpected `bypass_approval` field).

---

## 7. Reproduce Locally (Windows PowerShell)

No third-party packages required (Python 3.12+ standard library only).

```powershell
# 1. Verify Python
python --version

# 2. Run validation runner (regenerates outputs/practice-data-results.csv,
#    outputs/validation-results.csv, and outputs/workflow-output.json)
python src/runner.py

# 3. Run automated unit tests
python -m unittest discover -s tests -v

# 4. Run CLI walkthrough demo (and optionally save transcript)
python src/demo.py --save-transcript outputs/demo-transcript.txt

# 5. (Optional) Regenerate clean outputs/test-log.txt
cmd /c "echo === COMMAND 1: python src/runner.py === > outputs\test-log.txt && python src/runner.py >> outputs\test-log.txt 2>&1 && echo. >> outputs\test-log.txt && echo === COMMAND 2: python -m unittest discover -s tests -v === >> outputs\test-log.txt && python -m unittest discover -s tests -v >> outputs\test-log.txt 2>&1 && echo. >> outputs\test-log.txt && echo === COMMAND 3: python src/demo.py --save-transcript outputs/demo-transcript.txt === >> outputs\test-log.txt && python src/demo.py --save-transcript outputs/demo-transcript.txt > NUL 2>&1 && echo Demo transcript saved to outputs/demo-transcript.txt (exit 0) >> outputs\test-log.txt"
```

---

## 8. Submission Checklist Mapping (`submission-checklist.pdf`)

| Checklist Item | Status | Evidence / Location |
| --- | --- | --- |
| Agent workflow | ✅ Done | `src/workflow.py`, `src/mock_tools.py`, `outputs/workflow-output.json` |
| Working files open successfully; input and output files identifiable | ✅ Done | `docs/`, `inputs/`, `baseline/`, `src/`, `tests/`, `outputs/` |
| README/report describes tools, steps, assumptions and limitations | ✅ Done | `README.md` (Sections 1–7) |
| Demonstrates local routing workflow with mock tool outputs | ✅ Done | `src/workflow.py` + `src/mock_tools.py` + `outputs/demo-transcript.txt` |
| Required output present: Agent workflow | ✅ Done | `src/workflow.py` + `outputs/workflow-output.json` |
| At least 3 validation cases include expected, observed, and evidence | ✅ Done | 8 template cases in `outputs/validation-results.csv` + all 24 in `outputs/practice-data-results.csv` |
| Inputs, assumptions, setup, and limitations documented for reproduction | ✅ Done | `README.md` (Sections 3–7) |
| No passwords, API keys, real records, or confidential files | ✅ Done | Synthetic data only + `.gitignore` excludes `.env`, `*.key`, `*.pem`, `secrets.*` |
| Repository or shared file links work and contain relevant deliverables | ✅ Done | [Rajsurya-r/SWYNEX-Build-agent-workflow](https://github.com/Rajsurya-r/SWYNEX-Build-agent-workflow) |
| Screenshots or test logs are readable; sample data labeled synthetic | ✅ Done | `outputs/test-log.txt`, `outputs/demo-transcript.txt`, `[SYNTHETIC]` labels |
| No test marked passed without observed evidence | ✅ Done | Every `PASS` status backed directly by observed runner/unittest output |

---

## 9. License

Source code, workflow, runner, demo, and tests are licensed under the **MIT License** — see [LICENSE](LICENSE).

Supplied reference PDFs in `docs/` (`task-brief.pdf`, `learning-guide.pdf`, `submission-checklist.pdf`) remain the property of SWYNEX Technologies; datasets in `inputs/` are fictional synthetic practice data.
