# Design Notes: Ops Copilot Workbench

## Goals

This repository demonstrates three production patterns for operations agents that touch systems of record:

1. Grounded extraction with exact section, line, and character spans so an operator can verify every value against the source packet.
2. Deterministic cross-field verification and selective abstention so arithmetic mismatches, contradictions, missing evidence, duplicate invoices, and policy violations route to manual review rather than triggering writebacks.
3. Two-phase Plan/Apply Saga execution with RBAC dollar limits, idempotency keys, and LIFO compensating rollbacks across four simulated enterprise systems in SQLite.

## Architecture

- `src/opsworkbench/models.py`: Strict Pydantic v2 domain models (`extra="forbid"`).
- `src/opsworkbench/fixtures.py`: Frozen 30-case synthetic freight/BOL/invoice/claim corpus (22 resolvable, 8 unresolvable). Fourteen resolvable cases and all eight unresolvable cases use structured key-value lines; eight resolvable cases use prose paraphrases to test generalization beyond rigid templates. Ten cases populate the interactive workbench queue.
- `src/opsworkbench/citations.py`: Builds a line-offset index over each document and verifies exact substring slices (`document_text[char_start:char_end] == quote`).
- `src/opsworkbench/extractor.py`: Implements (a) a template key-value regex baseline, (b) an offline grounded parser handling both layouts for the interactive demo, and (c) a local Ollama structured JSON extractor (`httpx` to `127.0.0.1:11434`).
- `src/opsworkbench/validator.py`: Nine deterministic blocking checks: required fields present, line-item sum matches subtotal, subtotal plus tax matches total, BOL/invoice weight within 5%, shipped/received/damaged quantity consistency, signed POD present (damage/shortage), carrier inspection report attached (damage >= $500), claim within policy coverage cap, and no duplicate invoice in AP ledger.
- `src/opsworkbench/store.py`: SQLite simulation of four systems: `erp_inventory` (+ `adjustment_ledger`), `carrier_wms`, `billing_ap` (+ `credit_memos`), and `customer_comms`, plus `plans`, `idempotency_keys`, `case_states`, and `audit_events`. Includes `check_integrity()` to detect orphaned rows, double-posted credits, and AP balance drift.
- `src/opsworkbench/saga.py`: RBAC limits (`Coordinator` $1,500, `Ops Manager` $10,000, `VP Finance` $100,000), deterministic `plan_resolution()`, transactional `apply_plan_saga()` with idempotency and compensating rollbacks, and `naive_sequential_apply()` as the chaos benchmark baseline.
- `src/opsworkbench/api.py`: FastAPI REST + Server-Sent Events (`/api/cases/{id}/stream`) + static serving for `web/dist`.
- `web/`: Lean React + TypeScript + Vite 3-pane operator workbench with warm monochrome editorial styling, no external font fetches, and zero UI framework bloat.

## Why Saga instead of a single SQLite transaction

In real enterprise operations, ERP, WMS, billing/AP, and customer communications live behind separate APIs and cannot share a two-phase commit lock. Using SQLite only as the local storage engine while keeping each step committed independently with explicit LIFO compensating closures models the real failure mode: partial state left behind when step 2, 3, or 4 fails mid-flight, or double-posting when a client retries after timeout.

## Key trade-offs

- **Strict abstention lowers coverage on imperfect extractors.** When an LLM drops or misparses a numeric field, the deterministic verifier treats the missing value as a blocking failure and routes the case to manual review. That cuts false actions on unresolvable cases while shifting some resolvable cases to human review.
- **No external model APIs or vector DBs.** Everything runs locally with pure Python 3.12 and optional local Ollama models.
