"""Resumable benchmarks for grounded extraction/abstention and Saga chaos recovery."""

from __future__ import annotations

import json
import random
import time
from pathlib import Path
from typing import Any

from opsworkbench.citations import verify_span
from opsworkbench.extractor import extract_regex_baseline, extract_with_ollama
from opsworkbench.fixtures import load_cases
from opsworkbench.models import (
    ExceptionCase,
    ExtractedClaim,
    ResolutionAction,
    Role,
)
from opsworkbench.saga import apply_plan_saga, naive_sequential_apply, plan_resolution
from opsworkbench.store import WorkbenchStore
from opsworkbench.validator import decide_action, validate_claim

CORE_FIELDS: tuple[str, ...] = (
    "bol_number",
    "invoice_number",
    "sku",
    "qty_shipped",
    "qty_received",
    "qty_damaged",
    "bol_weight_kg",
    "invoice_weight_kg",
    "subtotal_usd",
    "tax_usd",
    "total_usd",
    "claim_amount_usd",
    "policy_cap_usd",
)

CITATION_FIELDS: tuple[str, ...] = (
    "bol_number",
    "bol_weight_kg",
    "invoice_number",
    "total_usd",
    "claim_amount_usd",
    "policy_cap_usd",
)


def _load_completed_keys(path: Path) -> set[tuple[str, str]]:
    done: set[tuple[str, str]] = set()
    if not path.exists():
        return done
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
            done.add((str(row["method"]), str(row["case_id"])))
        except (json.JSONDecodeError, KeyError):
            continue
    return done


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")
        fh.flush()


def _field_matches(expected: Any, actual: Any) -> bool:
    if expected is None:
        return actual is None
    if actual is None:
        return False
    if isinstance(expected, (int, float)):
        if not isinstance(actual, (int, float)):
            return False
        return abs(float(expected) - float(actual)) <= 0.05
    return str(expected).strip().lower() == str(actual).strip().lower()


def _score_case(
    method: str,
    case: ExceptionCase,
    claim: ExtractedClaim,
    predicted_action: ResolutionAction,
    elapsed_ms: float,
    error: str | None = None,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    gt = case.ground_truth
    fields_correct = 0
    for f_name in CORE_FIELDS:
        if _field_matches(getattr(gt, f_name), getattr(claim, f_name)):
            fields_correct += 1

    citations_correct = 0
    citations_verified = 0
    for f_name in CITATION_FIELDS:
        span = claim.citations.get(f_name)
        if span is not None and span.verified and verify_span(case.document_text, span):
            citations_verified += 1
            if span.section == gt.expected_sections.get(f_name):
                citations_correct += 1

    action_correct = predicted_action == gt.expected_action
    false_action = (not gt.resolvable) and (
        predicted_action == ResolutionAction.APPROVE_CLAIM_AND_CREDIT
    )
    false_abstain = gt.resolvable and (predicted_action == ResolutionAction.ABSTAIN_MANUAL_REVIEW)
    auto_acted = predicted_action == ResolutionAction.APPROVE_CLAIM_AND_CREDIT

    return {
        "benchmark": "extraction",
        "method": method,
        "case_id": case.case_id,
        "layout": "prose" if "Waybill ref" in case.document_text else "standard",
        "resolvable": gt.resolvable,
        "unresolvable_reason": gt.unresolvable_reason,
        "expected_action": gt.expected_action.value,
        "predicted_action": predicted_action.value,
        "action_correct": action_correct,
        "false_action": false_action,
        "false_abstain": false_abstain,
        "auto_acted": auto_acted,
        "fields_correct": fields_correct,
        "fields_total": len(CORE_FIELDS),
        "citations_verified": citations_verified,
        "citations_correct": citations_correct,
        "citations_total": len(CITATION_FIELDS),
        "elapsed_ms": round(elapsed_ms, 2),
        "error": error,
        "notes": notes or [],
    }


def run_extraction_benchmark(
    output_path: Path,
    models: list[str] | None = None,
    host: str = "http://127.0.0.1:11434",
    timeout: float = 60.0,
) -> int:
    """Run extraction & selective abstention benchmark resumably, writing JSONL rows."""
    cases = load_cases()
    done = _load_completed_keys(output_path)
    written = 0

    # Method (a): deterministic regex/table parser baseline + math validator
    for case in cases:
        key = ("regex_baseline", case.case_id)
        if key in done:
            continue
        t0 = time.perf_counter()
        claim, reasons = extract_regex_baseline(case)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        row = _score_case(
            "regex_baseline",
            case,
            claim,
            claim.recommended_action,
            elapsed_ms,
            notes=reasons[:3],
        )
        _append_jsonl(output_path, row)
        done.add(key)
        written += 1

    # Methods (b) & (c): local Ollama direct vs Ollama + deterministic verifier + abstention gate
    for model in models or []:
        direct_name = f"ollama_direct:{model}"
        verified_name = f"ollama_verified:{model}"
        for case in cases:
            if (direct_name, case.case_id) in done and (verified_name, case.case_id) in done:
                continue
            try:
                claim, elapsed_ms, _raw = extract_with_ollama(
                    case, model=model, host=host, timeout=timeout
                )
                error_msg: str | None = None
            except Exception as exc:
                claim = ExtractedClaim(case_id=case.case_id, exception_type=case.exception_type)
                elapsed_ms = 0.0
                error_msg = f"{type(exc).__name__}: {exc}"

            if (direct_name, case.case_id) not in done:
                row_d = _score_case(
                    direct_name,
                    case,
                    claim,
                    claim.recommended_action,
                    elapsed_ms,
                    error=error_msg,
                )
                _append_jsonl(output_path, row_d)
                done.add((direct_name, case.case_id))
                written += 1

            if (verified_name, case.case_id) not in done:
                checks = validate_claim(claim)
                verified_action, reasons = decide_action(checks)
                if error_msg:
                    verified_action = ResolutionAction.ABSTAIN_MANUAL_REVIEW
                    reasons = [error_msg]
                row_v = _score_case(
                    verified_name,
                    case,
                    claim,
                    verified_action,
                    elapsed_ms,
                    error=error_msg,
                    notes=reasons[:3],
                )
                _append_jsonl(output_path, row_v)
                done.add((verified_name, case.case_id))
                written += 1

    return written


def run_saga_chaos_benchmark(
    output_path: Path,
    workflows: int = 100,
    seed: int = 42,
) -> int:
    """Compare naive sequential execution vs Plan + Saga across 100 fault-injected workflows."""
    rng = random.Random(seed)  # noqa: S311
    resolvable_cases = [c for c in load_cases() if c.ground_truth.resolvable]
    done = _load_completed_keys(output_path)
    written = 0

    for idx in range(workflows):
        wf_id = f"WF-{idx + 1:03d}"
        case = resolvable_cases[idx % len(resolvable_cases)]
        # Fault distribution: 20 clean, 80 injected across steps 1..4 (20 per step)
        if idx < 20:
            fault_step: int | None = None
            retry_on_fault = False
        else:
            fault_step = ((idx - 20) % 4) + 1
            # Simulate realistic client retry after timeout/error on half of faulted runs
            retry_on_fault = rng.random() < 0.5

        for method in ("naive_sequential", "plan_saga"):
            if (method, wf_id) in done:
                continue
            store = WorkbenchStore(":memory:")
            from opsworkbench.extractor import extract_workbench_grounded

            extracted, _ = extract_workbench_grounded(case)
            plan = plan_resolution(store, case, extracted, Role.VP_FINANCE)
            t0 = time.perf_counter()
            if method == "naive_sequential":
                naive_sequential_apply(
                    store,
                    plan,
                    case.customer_name,
                    inject_fault_step=fault_step,
                    simulate_retry_on_fault=retry_on_fault,
                )
            else:
                idem_key = f"chaos-{wf_id}"
                apply_plan_saga(
                    store,
                    plan,
                    case.customer_name,
                    idempotency_key=idem_key,
                    inject_fault_step=fault_step,
                )
                if retry_on_fault and fault_step is not None:
                    # Replay same idempotency key to prove zero double-charge
                    apply_plan_saga(
                        store,
                        plan,
                        case.customer_name,
                        idempotency_key=idem_key,
                        inject_fault_step=None,
                    )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            integrity_ok, notes, orphans = store.check_integrity()
            double_charges = int(
                store.conn.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM (
                        SELECT case_id FROM credit_memos
                        WHERE status = 'posted'
                        GROUP BY case_id HAVING COUNT(*) > 1
                    )
                    """
                ).fetchone()["cnt"]
            )
            store.close()

            row = {
                "benchmark": "saga_chaos",
                "method": method,
                "case_id": wf_id,
                "source_case": case.case_id,
                "fault_step": fault_step,
                "retry_on_fault": retry_on_fault,
                "orphaned_records": orphans,
                "double_charges": double_charges,
                "ledger_balanced": integrity_ok,
                "integrity_notes": notes,
                "elapsed_ms": round(elapsed_ms, 2),
            }
            _append_jsonl(output_path, row)
            done.add((method, wf_id))
            written += 1

    return written
