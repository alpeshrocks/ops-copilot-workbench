from __future__ import annotations

import pytest

from opsworkbench.extractor import extract_workbench_grounded
from opsworkbench.fixtures import get_case_map
from opsworkbench.models import Role
from opsworkbench.saga import apply_plan_saga, naive_sequential_apply, plan_resolution
from opsworkbench.store import WorkbenchStore


def test_rbac_role_gates() -> None:
    store = WorkbenchStore(":memory:")
    cases = get_case_map()

    # $1,280 -> allowed for Coordinator
    c1 = cases["FRT-101"]
    e1, _ = extract_workbench_grounded(c1)
    assert plan_resolution(store, c1, e1, Role.COORDINATOR).policy.allowed

    # $7,350 -> blocked for Coordinator, allowed for Ops Manager
    c2 = cases["FRT-102"]
    e2, _ = extract_workbench_grounded(c2)
    p2_coord = plan_resolution(store, c2, e2, Role.COORDINATOR)
    assert not p2_coord.policy.allowed
    assert p2_coord.policy.required_role == Role.OPS_MANAGER
    blocked = apply_plan_saga(store, p2_coord, c2.customer_name, idempotency_key="blk-1")
    assert blocked.outcome == "blocked"
    assert plan_resolution(store, c2, e2, Role.OPS_MANAGER).policy.allowed

    # $19,200 -> blocked for Ops Manager, allowed for VP Finance
    c3 = cases["FRT-103"]
    e3, _ = extract_workbench_grounded(c3)
    p3_mgr = plan_resolution(store, c3, e3, Role.OPS_MANAGER)
    assert not p3_mgr.policy.allowed
    assert p3_mgr.policy.required_role == Role.VP_FINANCE
    assert plan_resolution(store, c3, e3, Role.VP_FINANCE).policy.allowed
    store.close()


@pytest.mark.parametrize("fault_step", [1, 2, 3, 4])
def test_saga_rollback_leaves_zero_orphans_at_every_step(fault_step: int) -> None:
    store = WorkbenchStore(":memory:")
    case = get_case_map()["FRT-102"]
    extracted, _ = extract_workbench_grounded(case)
    erp_before = store.get_erp_row(case.sku)
    wms_before = store.get_wms_row(case.ground_truth.bol_number or "")
    ap_before = store.get_ap_row(case.ground_truth.invoice_number or "")

    plan = plan_resolution(store, case, extracted, Role.OPS_MANAGER)
    result = apply_plan_saga(
        store,
        plan,
        case.customer_name,
        idempotency_key=f"fault-{fault_step}",
        inject_fault_step=fault_step,
    )
    assert result.outcome == "rolled_back"
    assert result.orphaned_records == 0
    assert result.ledger_balanced
    assert store.get_erp_row(case.sku) == erp_before
    assert store.get_wms_row(case.ground_truth.bol_number or "") == wms_before
    assert store.get_ap_row(case.ground_truth.invoice_number or "") == ap_before
    ok, _, orphans = store.check_integrity()
    assert ok
    assert orphans == 0
    store.close()


def test_idempotency_prevents_double_apply() -> None:
    store = WorkbenchStore(":memory:")
    case = get_case_map()["FRT-101"]
    extracted, _ = extract_workbench_grounded(case)
    plan = plan_resolution(store, case, extracted, Role.COORDINATOR)

    first = apply_plan_saga(store, plan, case.customer_name, idempotency_key="idem-once")
    second = apply_plan_saga(store, plan, case.customer_name, idempotency_key="idem-once")
    assert first.outcome == "applied"
    assert not first.replayed
    assert second.replayed
    memo_count = int(
        store.conn.execute("SELECT COUNT(*) AS cnt FROM credit_memos").fetchone()["cnt"]
    )
    assert memo_count == 1
    store.close()


def test_naive_sequential_leaves_orphans_on_step3_fault() -> None:
    store = WorkbenchStore(":memory:")
    case = get_case_map()["FRT-101"]
    extracted, _ = extract_workbench_grounded(case)
    plan = plan_resolution(store, case, extracted, Role.COORDINATOR)
    result = naive_sequential_apply(store, plan, case.customer_name, inject_fault_step=3)
    assert result.orphaned_records > 0
    ok, _, orphans = store.check_integrity()
    assert not ok
    assert orphans > 0
    store.close()
