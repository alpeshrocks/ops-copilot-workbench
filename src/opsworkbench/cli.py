"""Command-line entry point for Ops Copilot Workbench."""

from __future__ import annotations

import argparse
from pathlib import Path

import uvicorn

from opsworkbench.evals import run_extraction_benchmark, run_saga_chaos_benchmark
from opsworkbench.extractor import extract_workbench_grounded
from opsworkbench.fixtures import get_case_map
from opsworkbench.models import Role
from opsworkbench.saga import apply_plan_saga, plan_resolution
from opsworkbench.store import WorkbenchStore


def _cmd_demo() -> int:
    store = WorkbenchStore(":memory:")
    cases = get_case_map()

    print("=== Ops Copilot Workbench Offline Demo ===")
    print()

    # 1. Resolvable claim under Coordinator -> allowed & applied
    c1 = cases["FRT-101"]
    ext1, _ = extract_workbench_grounded(c1)
    plan1 = plan_resolution(store, c1, ext1, Role.COORDINATOR)
    print(f"[1] {c1.case_id} ({c1.title})")
    verified_count = sum(1 for s in ext1.citations.values() if s.verified)
    print(f"    Citations verified: {verified_count}/{len(ext1.citations)}")
    print(
        f"    Role: Coordinator | Blast radius: ${plan1.blast_radius_usd:,.2f} "
        f"| Policy allowed: {plan1.policy.allowed}"
    )
    res1 = apply_plan_saga(store, plan1, c1.customer_name, idempotency_key="demo-frt-101")
    print(
        f"    Apply outcome: {res1.outcome} | Orphans: {res1.orphaned_records} "
        f"| Ledger balanced: {res1.ledger_balanced}"
    )
    print()

    # 2. High-value claim: Coordinator blocked, then Ops Manager fault at step 3 rolls back.
    c2 = cases["FRT-102"]
    ext2, _ = extract_workbench_grounded(c2)
    plan2_blocked = plan_resolution(store, c2, ext2, Role.COORDINATOR)
    print(f"[2] {c2.case_id} ({c2.title})")
    print(f"    Role: Coordinator | Policy allowed: {plan2_blocked.policy.allowed}")
    print(f"    Gate reason: {plan2_blocked.policy.reason}")
    plan2_ok = plan_resolution(store, c2, ext2, Role.OPS_MANAGER)
    res2 = apply_plan_saga(
        store,
        plan2_ok,
        c2.customer_name,
        idempotency_key="demo-frt-102-fault",
        inject_fault_step=3,
    )
    print(f"    Role: Ops Manager | Fault injected at step 3 | Outcome: {res2.outcome}")
    step_summary = ", ".join(f"{s.step_number}:{s.status}" for s in res2.steps)
    print(f"    Steps: {step_summary} | Orphans: {res2.orphaned_records}")
    print()

    # 3. Arithmetic mismatch case -> selective abstention
    c3 = cases["FRT-105"]
    ext3, _ = extract_workbench_grounded(c3)
    plan3 = plan_resolution(store, c3, ext3, Role.VP_FINANCE)
    print(f"[3] {c3.case_id} ({c3.title})")
    print(f"    Action: {plan3.action.value}")
    for reason in plan3.abstention_reasons:
        print(f"    Blocking failure: {reason}")
    print()

    ok, notes, orphans = store.check_integrity()
    print(f"[4] Final enterprise integrity: ok={ok} | orphans={orphans} | note={notes[0]}")
    store.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="opsworkbench")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="Run the FastAPI server and built web UI")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8812)
    p_serve.add_argument("--db-path", default="data/workbench.db")

    sub.add_parser("demo", help="Run offline deterministic CLI demo")

    p_ext = sub.add_parser("eval-extraction", help="Run resumable extraction benchmark")
    p_ext.add_argument("--output", default="results/extraction_eval.jsonl")
    p_ext.add_argument("--model", action="append", default=[])
    p_ext.add_argument("--ollama-host", default="http://127.0.0.1:11434")
    p_ext.add_argument("--timeout", type=float, default=60.0)

    p_saga = sub.add_parser("eval-saga", help="Run 100-workflow Saga chaos benchmark")
    p_saga.add_argument("--output", default="results/saga_chaos.jsonl")
    p_saga.add_argument("--workflows", type=int, default=100)
    p_saga.add_argument("--seed", type=int, default=42)

    args = parser.parse_args()
    if args.command == "demo":
        return _cmd_demo()
    if args.command == "serve":
        from opsworkbench.api import create_app

        app = create_app(db_path=args.db_path)
        uvicorn.run(app, host=args.host, port=args.port)
        return 0
    if args.command == "eval-extraction":
        written = run_extraction_benchmark(
            Path(args.output),
            models=args.model,
            host=args.ollama_host,
            timeout=args.timeout,
        )
        print(f"Wrote {written} new extraction row(s) to {args.output}")
        return 0
    if args.command == "eval-saga":
        written = run_saga_chaos_benchmark(
            Path(args.output),
            workflows=args.workflows,
            seed=args.seed,
        )
        print(f"Wrote {written} new saga chaos row(s) to {args.output}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
