"""FastAPI server for the Ops Copilot Workbench (REST + SSE + static React build)."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from opsworkbench.extractor import extract_workbench_grounded
from opsworkbench.fixtures import get_case_map, get_workbench_cases
from opsworkbench.models import (
    ROLE_LIMITS_USD,
    ApplyResult,
    CaseDetailResponse,
    CaseListItem,
    CaseStatus,
    ResolutionPlan,
    Role,
    SystemSnapshot,
    TelemetrySummary,
)
from opsworkbench.saga import apply_plan_saga, plan_resolution
from opsworkbench.store import WorkbenchStore
from opsworkbench.validator import validate_claim


class PlanRequest(BaseModel):
    role: Role = Role.COORDINATOR


class ApplyRequest(BaseModel):
    idempotency_key: str | None = None
    inject_fault_step: int | None = Field(default=None, ge=1, le=4)


def _sse_event(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _load_eval_summary(results_dir: Path) -> dict[str, Any]:
    summary: dict[str, Any] = {"extraction": [], "saga_chaos": []}
    ext_path = results_dir / "extraction_eval.jsonl"
    if ext_path.exists():
        by_method: dict[str, list[dict[str, Any]]] = {}
        for line in ext_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            by_method.setdefault(str(row["method"]), []).append(row)
        for method, rows in sorted(by_method.items()):
            n = len(rows)
            unres = [r for r in rows if not r["resolvable"]]
            fields_ok = sum(int(r["fields_correct"]) for r in rows)
            fields_tot = sum(int(r["fields_total"]) for r in rows)
            cites_ok = sum(int(r["citations_correct"]) for r in rows)
            cites_tot = sum(int(r["citations_total"]) for r in rows)
            false_act = sum(1 for r in unres if r["false_action"])
            acted = sum(1 for r in rows if r["auto_acted"])
            summary["extraction"].append(
                {
                    "method": method,
                    "cases": n,
                    "field_accuracy": round(fields_ok / max(fields_tot, 1), 4),
                    "citation_accuracy": round(cites_ok / max(cites_tot, 1), 4),
                    "false_action_rate": round(false_act / max(len(unres), 1), 4),
                    "coverage": round(acted / max(n, 1), 4),
                    "avg_ms": round(sum(float(r["elapsed_ms"]) for r in rows) / max(n, 1), 1),
                }
            )

    saga_path = results_dir / "saga_chaos.jsonl"
    if saga_path.exists():
        by_method = {}
        for line in saga_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            by_method.setdefault(str(row["method"]), []).append(row)
        for method, rows in sorted(by_method.items()):
            n = len(rows)
            orphans = sum(1 for r in rows if int(r["orphaned_records"]) > 0)
            doubles = sum(1 for r in rows if int(r["double_charges"]) > 0)
            balanced = sum(1 for r in rows if bool(r["ledger_balanced"]))
            summary["saga_chaos"].append(
                {
                    "method": method,
                    "workflows": n,
                    "orphaned_workflows": orphans,
                    "double_charge_workflows": doubles,
                    "integrity_pass_rate": round(balanced / max(n, 1), 4),
                }
            )
    return summary


def create_app(
    db_path: str | Path | None = None,
    results_dir: str | Path | None = None,
) -> FastAPI:
    resolved_db = db_path or os.environ.get("OPSWORKBENCH_DB_PATH", "data/workbench.db")
    resolved_results = Path(results_dir or "results")
    store = WorkbenchStore(resolved_db)
    case_map = get_case_map()
    queue_cases = get_workbench_cases()
    queue_ids = [c.case_id for c in queue_cases]

    app = FastAPI(title="Ops Copilot Workbench", version="0.1.0")
    app.state.store = store
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    def health() -> dict[str, object]:
        ok, _, orphans = store.check_integrity()
        return {
            "status": "ok",
            "integrity_ok": ok,
            "orphaned_records": orphans,
            "role_limits_usd": {k.value: v for k, v in ROLE_LIMITS_USD.items()},
        }

    @app.get("/api/cases", response_model=list[CaseListItem])
    def list_cases() -> list[CaseListItem]:
        items: list[CaseListItem] = []
        with store.lock:
            for case in queue_cases:
                st = store.get_case_state(case.case_id)
                items.append(
                    CaseListItem(
                        case_id=case.case_id,
                        title=case.title,
                        priority=case.priority,
                        exception_type=case.exception_type,
                        customer_name=case.customer_name,
                        carrier_name=case.carrier_name,
                        sku=case.sku,
                        dollar_exposure_usd=case.dollar_exposure_usd,
                        status=CaseStatus(str(st["status"])),
                        last_plan_id=str(st["last_plan_id"]) if st["last_plan_id"] else None,
                        expected_action=case.ground_truth.expected_action,
                    )
                )
        return items

    @app.get("/api/cases/{case_id}", response_model=CaseDetailResponse)
    def get_case(case_id: str) -> CaseDetailResponse:
        case = case_map.get(case_id)
        if not case:
            raise HTTPException(status_code=404, detail=f"Case {case_id} not found")
        extracted, _ = extract_workbench_grounded(case)
        with store.lock:
            checks = validate_claim(extracted, existing_invoices=store.get_existing_invoices())
            st = store.get_case_state(case_id)
            latest_plan = store.get_latest_plan_for_case(case_id)
            audit = store.get_audit_events(case_id)
        return CaseDetailResponse(
            case=case,
            status=CaseStatus(str(st["status"])),
            extracted=extracted,
            checks=checks,
            latest_plan=latest_plan,
            audit_events=audit,
        )

    @app.get("/api/cases/{case_id}/stream")
    async def stream_case_timeline(
        case_id: str,
        role: Role = Query(default=Role.COORDINATOR),
    ) -> StreamingResponse:
        case = case_map.get(case_id)
        if not case:
            raise HTTPException(status_code=404, detail=f"Case {case_id} not found")

        async def generator() -> AsyncIterator[str]:
            yield _sse_event(
                "stage",
                {
                    "stage": "parse",
                    "status": "done",
                    "message": (
                        f"Loaded {len(case.sections)} sections from {case.case_id} "
                        f"({len(case.document_text)} chars)."
                    ),
                },
            )
            await asyncio.sleep(0.08)

            extracted, _ = extract_workbench_grounded(case)
            yield _sse_event(
                "stage",
                {
                    "stage": "cite",
                    "status": "done",
                    "message": (
                        f"Grounded {len(extracted.citations)} field spans "
                        "with exact line/character offsets."
                    ),
                    "extracted": extracted.model_dump(mode="json"),
                },
            )
            await asyncio.sleep(0.08)

            with store.lock:
                checks = validate_claim(extracted, existing_invoices=store.get_existing_invoices())
            passed = sum(1 for c in checks if c.passed)
            yield _sse_event(
                "stage",
                {
                    "stage": "validate",
                    "status": "done",
                    "message": f"Cross-field verifier: {passed}/{len(checks)} checks passed.",
                    "checks": [c.model_dump(mode="json") for c in checks],
                },
            )
            await asyncio.sleep(0.08)

            with store.lock:
                plan = plan_resolution(store, case, extracted, role)
            yield _sse_event(
                "plan",
                {
                    "stage": "plan",
                    "status": "done",
                    "message": (
                        f"Plan {plan.plan_id} ready: {len(plan.diffs)} diffs, "
                        f"blast radius ${plan.blast_radius_usd:,.2f}."
                    ),
                    "plan": plan.model_dump(mode="json"),
                },
            )
            yield _sse_event("done", {"case_id": case_id, "plan_id": plan.plan_id})

        return StreamingResponse(generator(), media_type="text/event-stream")

    @app.post("/api/cases/{case_id}/plan", response_model=ResolutionPlan)
    def create_plan(case_id: str, body: PlanRequest) -> ResolutionPlan:
        case = case_map.get(case_id)
        if not case:
            raise HTTPException(status_code=404, detail=f"Case {case_id} not found")
        extracted, _ = extract_workbench_grounded(case)
        with store.lock:
            return plan_resolution(store, case, extracted, body.role)

    @app.post("/api/plans/{plan_id}/apply", response_model=ApplyResult)
    def apply_plan(plan_id: str, body: ApplyRequest) -> ApplyResult:
        with store.lock:
            plan = store.get_plan(plan_id)
            if not plan:
                raise HTTPException(status_code=404, detail=f"Plan {plan_id} not found")
            case = case_map.get(plan.case_id)
            if not case:
                raise HTTPException(status_code=404, detail=f"Case {plan.case_id} not found")
            key = body.idempotency_key or plan.idempotency_hint
            return apply_plan_saga(
                store,
                plan,
                customer_name=case.customer_name,
                idempotency_key=key,
                inject_fault_step=body.inject_fault_step,
            )

    @app.get("/api/systems/snapshot", response_model=SystemSnapshot)
    def systems_snapshot() -> SystemSnapshot:
        return store.snapshot()

    @app.post("/api/reset")
    def reset_demo() -> dict[str, str]:
        with store.lock:
            store.reset_and_seed()
        return {"status": "reset"}

    @app.get("/api/telemetry")
    def get_telemetry() -> dict[str, Any]:
        summary: TelemetrySummary = store.telemetry(queue_case_ids=queue_ids)
        return {
            "live": summary.model_dump(mode="json"),
            "benchmarks": _load_eval_summary(resolved_results),
        }

    # Serve built Vite SPA if present
    web_dist = Path("web/dist")
    if web_dist.exists():
        assets_dir = web_dist / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API endpoint not found")
            target = web_dist / full_path
            if full_path and target.is_file():
                return FileResponse(target)
            return FileResponse(web_dist / "index.html")

    return app
