"""Two-phase Plan/Apply Saga engine with RBAC policy gates and compensating rollbacks."""

from __future__ import annotations

import hashlib
import time
import uuid
from collections.abc import Callable

from opsworkbench.models import (
    ROLE_LABELS,
    ROLE_LIMITS_USD,
    ApplyResult,
    CaseStatus,
    DiffEntry,
    ExceptionCase,
    ExtractedClaim,
    PolicyDecision,
    ResolutionAction,
    ResolutionPlan,
    Role,
    SagaStepSpec,
    StepExecutionRecord,
)
from opsworkbench.store import WorkbenchStore, utc_now
from opsworkbench.validator import decide_action, validate_claim


def required_role_for_amount(amount_usd: float) -> Role:
    for role in (Role.COORDINATOR, Role.OPS_MANAGER, Role.VP_FINANCE):
        if amount_usd <= ROLE_LIMITS_USD[role]:
            return role
    return Role.VP_FINANCE


def evaluate_policy(role: Role, blast_radius_usd: float) -> PolicyDecision:
    limit = ROLE_LIMITS_USD[role]
    needed = required_role_for_amount(blast_radius_usd)
    allowed = blast_radius_usd <= limit
    if allowed:
        reason = (
            f"{ROLE_LABELS[role]} limit (${limit:,.0f}) covers blast radius "
            f"(${blast_radius_usd:,.2f}). Approval enabled."
        )
    else:
        reason = (
            f"Blocked by RBAC: blast radius ${blast_radius_usd:,.2f} exceeds "
            f"{ROLE_LABELS[role]} limit (${limit:,.0f}). Requires {ROLE_LABELS[needed]}."
        )
    return PolicyDecision(
        role=role,
        role_label=ROLE_LABELS[role],
        limit_usd=limit,
        blast_radius_usd=round(blast_radius_usd, 2),
        allowed=allowed,
        required_role=needed if not allowed else role,
        reason=reason,
    )


def plan_resolution(
    store: WorkbenchStore,
    case: ExceptionCase,
    extracted: ExtractedClaim,
    role: Role,
) -> ResolutionPlan:
    """Phase 1: compute deterministic before/after diffs, blast radius, and policy gates."""
    existing_invoices = store.get_existing_invoices()
    checks = validate_claim(extracted, existing_invoices=existing_invoices)
    action, reasons = decide_action(checks)
    extracted = extracted.model_copy(update={"recommended_action": action})

    blast_radius = round(float(extracted.claim_amount_usd or case.dollar_exposure_usd), 2)
    policy = evaluate_policy(role, blast_radius)

    sku = extracted.sku or case.sku
    bol = extracted.bol_number or case.ground_truth.bol_number or "BOL-UNKNOWN"
    inv = extracted.invoice_number or case.ground_truth.invoice_number or "INV-UNKNOWN"
    qty_adj = int(extracted.qty_damaged or 0)

    diffs: list[DiffEntry] = []
    steps: list[SagaStepSpec] = []

    if action == ResolutionAction.APPROVE_CLAIM_AND_CREDIT:
        erp = store.get_erp_row(sku)
        wms = store.get_wms_row(bol)
        ap = store.get_ap_row(inv)

        on_hand_before = int(erp["on_hand_qty"]) if erp else 0
        damaged_before = int(erp["damaged_qty"]) if erp else 0
        diffs.append(
            DiffEntry(
                system="erp_inventory",
                table="erp_inventory",
                record_id=sku,
                field="on_hand_qty / damaged_qty",
                before=f"{on_hand_before} / {damaged_before}",
                after=f"{on_hand_before - qty_adj} / {damaged_before + qty_adj}",
                delta_usd=0.0,
            )
        )
        wms_status_before = str(wms["claim_status"]) if wms else "open"
        wms_debit_before = float(wms["debit_memo_usd"]) if wms else 0.0
        diffs.append(
            DiffEntry(
                system="carrier_wms",
                table="carrier_wms",
                record_id=bol,
                field="claim_status / debit_memo_usd",
                before=f"{wms_status_before} / ${wms_debit_before:,.2f}",
                after=f"approved_debited / ${wms_debit_before + blast_radius:,.2f}",
                delta_usd=blast_radius,
            )
        )
        payable_before = float(ap["payable_amount_usd"]) if ap else 0.0
        payable_after = round(max(0.0, payable_before - blast_radius), 2)
        diffs.append(
            DiffEntry(
                system="billing_ap",
                table="billing_ap",
                record_id=inv,
                field="payable_amount_usd / status",
                before=f"${payable_before:,.2f} / open_disputed",
                after=f"${payable_after:,.2f} / credited_settled",
                delta_usd=-blast_radius,
            )
        )
        diffs.append(
            DiffEntry(
                system="customer_comms",
                table="customer_comms",
                record_id=case.case_id,
                field="notification.status",
                before="none",
                after=f"sent (credit ${blast_radius:,.2f} confirmation)",
                delta_usd=0.0,
            )
        )

        steps = [
            SagaStepSpec(
                step_number=1,
                system="erp_inventory",
                operation="adjust_damaged_stock",
                target_id=sku,
                summary=(
                    f"Move {qty_adj} units from on_hand to damaged_qty and append adjustment ledger"
                ),
                delta_usd=0.0,
            ),
            SagaStepSpec(
                step_number=2,
                system="carrier_wms",
                operation="post_carrier_debit_memo",
                target_id=bol,
                summary=f"Set claim_status=approved_debited and debit carrier ${blast_radius:,.2f}",
                delta_usd=blast_radius,
            ),
            SagaStepSpec(
                step_number=3,
                system="billing_ap",
                operation="issue_ap_credit_memo",
                target_id=inv,
                summary=(
                    f"Post credit memo ${blast_radius:,.2f} "
                    f"and reduce AP payable to ${payable_after:,.2f}"
                ),
                delta_usd=-blast_radius,
            ),
            SagaStepSpec(
                step_number=4,
                system="customer_comms",
                operation="dispatch_resolution_notice",
                target_id=case.customer_name,
                summary=f"Send settlement notice to {case.customer_name} for {case.case_id}",
                delta_usd=0.0,
            ),
        ]

    digest = hashlib.sha256(f"{case.case_id}:{inv}:{blast_radius:.2f}".encode()).hexdigest()[:10]
    plan_id = f"PLN-{case.case_id}-{uuid.uuid4().hex[:6].upper()}"
    plan = ResolutionPlan(
        plan_id=plan_id,
        case_id=case.case_id,
        created_at=utc_now(),
        role=role,
        action=action,
        blast_radius_usd=blast_radius,
        policy=policy,
        checks=checks,
        diffs=diffs,
        steps=steps,
        extracted=extracted,
        idempotency_hint=f"idem-{case.case_id}-{digest}",
        abstention_reasons=reasons,
    )
    store.save_plan(plan)
    next_status = (
        CaseStatus.ABSTAINED
        if action == ResolutionAction.ABSTAIN_MANUAL_REVIEW
        else CaseStatus.PLAN_READY
    )
    store.set_case_state(case.case_id, next_status, last_plan_id=plan.plan_id)
    store.record_audit(
        case_id=case.case_id,
        plan_id=plan.plan_id,
        actor_role=role.value,
        event_type="plan_created",
        detail=f"action={action.value}, radius=${blast_radius:,.2f}, allowed={policy.allowed}",
    )
    return plan


def _execute_step(
    store: WorkbenchStore,
    plan: ResolutionPlan,
    step: SagaStepSpec,
    customer_name: str,
) -> tuple[Callable[[], None], str]:
    """Execute one forward writeback step and return its compensating rollback closure."""
    conn = store.conn
    qty_adj = int(plan.extracted.qty_damaged or 0)
    amount = plan.blast_radius_usd
    sku = step.target_id

    if step.step_number == 1:
        row = conn.execute(
            "SELECT on_hand_qty, damaged_qty FROM erp_inventory WHERE sku = ?", (sku,)
        ).fetchone()
        if not row:
            raise RuntimeError(f"ERP SKU {sku} not found")
        prev_on_hand = int(row["on_hand_qty"])
        prev_damaged = int(row["damaged_qty"])
        conn.execute(
            "UPDATE erp_inventory SET on_hand_qty = ?, damaged_qty = ? WHERE sku = ?",
            (prev_on_hand - qty_adj, prev_damaged + qty_adj, sku),
        )
        cur = conn.execute(
            """
            INSERT INTO adjustment_ledger (case_id, plan_id, sku, qty_delta, reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                plan.case_id,
                plan.plan_id,
                sku,
                -qty_adj,
                plan.extracted.exception_type.value,
                utc_now(),
            ),
        )
        adj_id = cur.lastrowid
        conn.commit()

        def undo_erp() -> None:
            conn.execute(
                "UPDATE erp_inventory SET on_hand_qty = ?, damaged_qty = ? WHERE sku = ?",
                (prev_on_hand, prev_damaged, sku),
            )
            conn.execute("DELETE FROM adjustment_ledger WHERE adj_id = ?", (adj_id,))
            conn.commit()

        return (
            undo_erp,
            f"Adjusted {sku}: on_hand {prev_on_hand}->{prev_on_hand - qty_adj}, adj_id={adj_id}",
        )

    if step.step_number == 2:
        bol = step.target_id
        row = conn.execute(
            "SELECT claim_status, debit_memo_usd FROM carrier_wms WHERE bol_number = ?", (bol,)
        ).fetchone()
        if not row:
            raise RuntimeError(f"WMS BOL {bol} not found")
        prev_status = str(row["claim_status"])
        prev_debit = float(row["debit_memo_usd"])
        conn.execute(
            """
            UPDATE carrier_wms
            SET claim_status = 'approved_debited', debit_memo_usd = ?
            WHERE bol_number = ?
            """,
            (round(prev_debit + amount, 2), bol),
        )
        conn.commit()

        def undo_wms() -> None:
            conn.execute(
                "UPDATE carrier_wms SET claim_status = ?, debit_memo_usd = ? WHERE bol_number = ?",
                (prev_status, prev_debit, bol),
            )
            conn.commit()

        return undo_wms, f"Carrier WMS {bol}: debit ${prev_debit:,.2f}->${prev_debit + amount:,.2f}"

    if step.step_number == 3:
        inv = step.target_id
        row = conn.execute(
            "SELECT payable_amount_usd, status FROM billing_ap WHERE invoice_number = ?", (inv,)
        ).fetchone()
        if not row:
            raise RuntimeError(f"AP invoice {inv} not found")
        prev_payable = float(row["payable_amount_usd"])
        prev_status = str(row["status"])
        new_payable = round(max(0.0, prev_payable - amount), 2)
        conn.execute(
            """
            UPDATE billing_ap
            SET payable_amount_usd = ?, status = 'credited_settled'
            WHERE invoice_number = ?
            """,
            (new_payable, inv),
        )
        cur = conn.execute(
            """
            INSERT INTO credit_memos
                (case_id, plan_id, invoice_number, amount_usd, status, created_at)
            VALUES (?, ?, ?, ?, 'posted', ?)
            """,
            (plan.case_id, plan.plan_id, inv, amount, utc_now()),
        )
        memo_id = cur.lastrowid
        conn.commit()

        def undo_ap() -> None:
            conn.execute(
                "UPDATE billing_ap SET payable_amount_usd = ?, status = ? WHERE invoice_number = ?",
                (prev_payable, prev_status, inv),
            )
            conn.execute("DELETE FROM credit_memos WHERE memo_id = ?", (memo_id,))
            conn.commit()

        return (
            undo_ap,
            f"AP {inv}: memo #{memo_id} (${amount:,.2f}), "
            f"payable ${prev_payable:,.2f}->${new_payable:,.2f}",
        )

    # Step 4: customer communications
    cur = conn.execute(
        """
        INSERT INTO customer_comms
            (case_id, plan_id, customer_name, channel, message, status, created_at)
        VALUES (?, ?, ?, 'email', ?, 'sent', ?)
        """,
        (
            plan.case_id,
            plan.plan_id,
            customer_name,
            f"Settlement confirmed for {plan.case_id}: credit ${amount:,.2f} issued.",
            utc_now(),
        ),
    )
    comm_id = cur.lastrowid
    conn.commit()

    def undo_comms() -> None:
        conn.execute("DELETE FROM customer_comms WHERE comm_id = ?", (comm_id,))
        conn.commit()

    return undo_comms, f"Customer notice #{comm_id} dispatched to {customer_name}"


def apply_plan_saga(
    store: WorkbenchStore,
    plan: ResolutionPlan,
    customer_name: str,
    idempotency_key: str,
    inject_fault_step: int | None = None,
) -> ApplyResult:
    """Phase 2: execute plan with idempotency keys and LIFO compensating rollbacks."""
    cached = store.get_idempotent_result(idempotency_key)
    if cached is not None:
        return cached.model_copy(update={"replayed": True})

    if plan.action == ResolutionAction.ABSTAIN_MANUAL_REVIEW:
        result = ApplyResult(
            plan_id=plan.plan_id,
            case_id=plan.case_id,
            idempotency_key=idempotency_key,
            outcome="abstained",
            steps=[],
            orphaned_records=0,
            ledger_balanced=True,
            message="Case abstained from automated writeback due to failed validation checks.",
        )
        store.save_idempotent_result(idempotency_key, plan.plan_id, result)
        return result

    if not plan.policy.allowed:
        result = ApplyResult(
            plan_id=plan.plan_id,
            case_id=plan.case_id,
            idempotency_key=idempotency_key,
            outcome="blocked",
            steps=[],
            orphaned_records=0,
            ledger_balanced=True,
            message=plan.policy.reason,
        )
        store.save_idempotent_result(idempotency_key, plan.plan_id, result)
        store.record_audit(
            case_id=plan.case_id,
            plan_id=plan.plan_id,
            actor_role=plan.role.value,
            event_type="apply_blocked_rbac",
            detail=plan.policy.reason,
        )
        return result

    records: list[StepExecutionRecord] = []
    compensations: list[tuple[SagaStepSpec, Callable[[], None]]] = []

    for step in plan.steps:
        t0 = time.perf_counter()
        if inject_fault_step == step.step_number:
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            records.append(
                StepExecutionRecord(
                    step_number=step.step_number,
                    system=step.system,
                    operation=step.operation,
                    status="failed",
                    detail=f"Injected mid-flight fault at step {step.step_number} ({step.system}).",
                    elapsed_ms=elapsed,
                )
            )
            # Trigger LIFO compensating rollbacks
            for prev_step, undo in reversed(compensations):
                rt0 = time.perf_counter()
                undo()
                records.append(
                    StepExecutionRecord(
                        step_number=prev_step.step_number,
                        system=prev_step.system,
                        operation=f"compensate_{prev_step.operation}",
                        status="compensated",
                        detail=(
                            f"Rolled back step {prev_step.step_number} ({prev_step.system}); "
                            "state restored."
                        ),
                        elapsed_ms=round((time.perf_counter() - rt0) * 1000.0, 2),
                    )
                )
            store.set_case_state(
                plan.case_id, CaseStatus.ROLLED_BACK, last_plan_id=plan.plan_id, inc_rollback=True
            )
            ok, _, _ = store.check_integrity()
            orphans = store.count_orphaned_records_for_case(plan.case_id)
            result = ApplyResult(
                plan_id=plan.plan_id,
                case_id=plan.case_id,
                idempotency_key=idempotency_key,
                outcome="rolled_back",
                fault_injected_step=inject_fault_step,
                steps=records,
                orphaned_records=orphans,
                ledger_balanced=ok,
                message=(
                    f"Step {step.step_number} ({step.system}) failed mid-flight. "
                    f"Executed {len(compensations)} compensating rollback(s); "
                    f"orphaned records: {orphans}."
                ),
            )
            store.save_idempotent_result(idempotency_key, plan.plan_id, result)
            store.record_audit(
                case_id=plan.case_id,
                plan_id=plan.plan_id,
                actor_role=plan.role.value,
                event_type="saga_rolled_back",
                detail=result.message,
            )
            return result

        undo_fn, detail = _execute_step(store, plan, step, customer_name)
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        compensations.append((step, undo_fn))
        records.append(
            StepExecutionRecord(
                step_number=step.step_number,
                system=step.system,
                operation=step.operation,
                status="committed",
                detail=detail,
                elapsed_ms=elapsed,
            )
        )

    store.set_case_state(
        plan.case_id,
        CaseStatus.APPLIED,
        last_plan_id=plan.plan_id,
        applied_amount_usd=plan.blast_radius_usd,
    )
    ok, _, _ = store.check_integrity()
    orphans = store.count_orphaned_records_for_case(plan.case_id)
    result = ApplyResult(
        plan_id=plan.plan_id,
        case_id=plan.case_id,
        idempotency_key=idempotency_key,
        outcome="applied",
        steps=records,
        orphaned_records=orphans,
        ledger_balanced=ok,
        message=(
            f"All 4 enterprise writebacks committed for {plan.case_id} "
            f"(${plan.blast_radius_usd:,.2f})."
        ),
    )
    store.save_idempotent_result(idempotency_key, plan.plan_id, result)
    store.record_audit(
        case_id=plan.case_id,
        plan_id=plan.plan_id,
        actor_role=plan.role.value,
        event_type="saga_applied",
        detail=result.message,
    )
    return result


def naive_sequential_apply(
    store: WorkbenchStore,
    plan: ResolutionPlan,
    customer_name: str,
    inject_fault_step: int | None = None,
    simulate_retry_on_fault: bool = False,
) -> ApplyResult:
    """Naive non-transactional sequential executor used as the chaos benchmark baseline.

    No compensating rollbacks and no idempotency protection.
    """
    records: list[StepExecutionRecord] = []
    attempts = 2 if (simulate_retry_on_fault and inject_fault_step is not None) else 1

    for _attempt in range(attempts):
        for step in plan.steps:
            t0 = time.perf_counter()
            if inject_fault_step == step.step_number and _attempt == 0:
                records.append(
                    StepExecutionRecord(
                        step_number=step.step_number,
                        system=step.system,
                        operation=step.operation,
                        status="failed",
                        detail=(
                            f"Naive executor failed at step {step.step_number} with no rollback."
                        ),
                        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    )
                )
                break
            _, detail = _execute_step(store, plan, step, customer_name)
            records.append(
                StepExecutionRecord(
                    step_number=step.step_number,
                    system=step.system,
                    operation=step.operation,
                    status="committed",
                    detail=detail,
                    elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                )
            )
        else:
            store.set_case_state(
                plan.case_id,
                CaseStatus.APPLIED,
                last_plan_id=plan.plan_id,
                applied_amount_usd=plan.blast_radius_usd,
            )
            ok, _, _ = store.check_integrity()
            return ApplyResult(
                plan_id=plan.plan_id,
                case_id=plan.case_id,
                idempotency_key="none",
                outcome="applied",
                fault_injected_step=inject_fault_step,
                steps=records,
                orphaned_records=0,
                ledger_balanced=ok,
                message=(
                    "Naive sequential run finished (check ledger integrity for duplicate writes)."
                ),
            )

    ok, _, _ = store.check_integrity()
    orphans = store.count_orphaned_records_for_case(plan.case_id)
    return ApplyResult(
        plan_id=plan.plan_id,
        case_id=plan.case_id,
        idempotency_key="none",
        outcome="rolled_back",
        fault_injected_step=inject_fault_step,
        steps=records,
        orphaned_records=orphans,
        ledger_balanced=ok,
        message=f"Naive executor left {orphans} orphaned write(s) across enterprise systems.",
    )
