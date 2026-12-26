"""SQLite store simulating four enterprise systems with integrity verification."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from opsworkbench.fixtures import EXISTING_AP_INVOICES, load_cases
from opsworkbench.models import (
    ApplyResult,
    AuditEvent,
    CaseStatus,
    ExceptionCase,
    ResolutionPlan,
    SystemSnapshot,
    TelemetrySummary,
)


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS erp_inventory (
    sku TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    on_hand_qty INTEGER NOT NULL,
    damaged_qty INTEGER NOT NULL,
    unit_cost_usd REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS adjustment_ledger (
    adj_id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    sku TEXT NOT NULL,
    qty_delta INTEGER NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS carrier_wms (
    bol_number TEXT PRIMARY KEY,
    carrier_name TEXT NOT NULL,
    shipment_status TEXT NOT NULL,
    claim_status TEXT NOT NULL,
    debit_memo_usd REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS billing_ap (
    invoice_number TEXT PRIMARY KEY,
    bol_number TEXT NOT NULL,
    billed_total_usd REAL NOT NULL,
    payable_amount_usd REAL NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS credit_memos (
    memo_id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    invoice_number TEXT NOT NULL,
    amount_usd REAL NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customer_comms (
    comm_id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    customer_name TEXT NOT NULL,
    channel TEXT NOT NULL,
    message TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plans (
    plan_id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    idempotency_key TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS case_states (
    case_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    last_plan_id TEXT,
    applied_amount_usd REAL NOT NULL DEFAULT 0.0,
    rollback_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    plan_id TEXT,
    actor_role TEXT NOT NULL,
    event_type TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


class WorkbenchStore:
    """Thread-friendly SQLite wrapper for the 4 simulated enterprise systems."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        self.lock = threading.RLock()
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.init_schema()
        if self._is_empty():
            self.seed()

    def close(self) -> None:
        self.conn.close()

    def init_schema(self) -> None:
        self.conn.executescript(_SCHEMA_SQL)
        self.conn.commit()

    def _is_empty(self) -> bool:
        row = self.conn.execute("SELECT COUNT(*) AS cnt FROM case_states").fetchone()
        return int(row["cnt"]) == 0 if row else True

    def reset_and_seed(self) -> None:
        tables = (
            "erp_inventory",
            "adjustment_ledger",
            "carrier_wms",
            "billing_ap",
            "credit_memos",
            "customer_comms",
            "plans",
            "idempotency_keys",
            "case_states",
            "audit_events",
        )
        for table in tables:
            self.conn.execute(f"DELETE FROM {table}")  # noqa: S608
        self.conn.commit()
        self.seed()

    def seed(self, cases: list[ExceptionCase] | None = None) -> None:
        seed_cases = cases if cases is not None else load_cases()
        for case in seed_cases:
            gt = case.ground_truth
            sku = gt.sku or case.sku
            unit_cost = round((gt.subtotal_usd or 0.0) / max(gt.qty_shipped or 1, 1), 2)
            self.conn.execute(
                """
                INSERT OR IGNORE INTO erp_inventory
                    (sku, description, on_hand_qty, damaged_qty, unit_cost_usd)
                VALUES (?, ?, ?, ?, ?)
                """,
                (sku, case.title, 200 + (gt.qty_received or 0), 0, unit_cost),
            )
            if gt.bol_number:
                self.conn.execute(
                    """
                    INSERT OR IGNORE INTO carrier_wms
                        (bol_number, carrier_name, shipment_status, claim_status, debit_memo_usd)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (gt.bol_number, case.carrier_name, "delivered_exception", "open", 0.0),
                )
            if gt.invoice_number and gt.total_usd is not None:
                is_settled = gt.invoice_number in EXISTING_AP_INVOICES
                self.conn.execute(
                    """
                    INSERT OR IGNORE INTO billing_ap
                        (invoice_number, bol_number, billed_total_usd, payable_amount_usd, status)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        gt.invoice_number,
                        gt.bol_number or "",
                        gt.total_usd,
                        0.0 if is_settled else gt.total_usd,
                        "paid_settled" if is_settled else "open_disputed",
                    ),
                )
            self.conn.execute(
                """
                INSERT OR IGNORE INTO case_states
                    (case_id, status, last_plan_id, applied_amount_usd, rollback_count)
                VALUES (?, ?, NULL, 0.0, 0)
                """,
                (case.case_id, CaseStatus.PENDING_TRIAGE.value),
            )
        self.conn.commit()

    def get_existing_invoices(self) -> set[str]:
        rows = self.conn.execute(
            "SELECT invoice_number FROM billing_ap WHERE status = 'paid_settled'"
        ).fetchall()
        found = {str(r["invoice_number"]) for r in rows}
        return found | set(EXISTING_AP_INVOICES)

    def get_erp_row(self, sku: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM erp_inventory WHERE sku = ?", (sku,)).fetchone()
        return dict(row) if row else None

    def get_wms_row(self, bol_number: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM carrier_wms WHERE bol_number = ?", (bol_number,)
        ).fetchone()
        return dict(row) if row else None

    def get_ap_row(self, invoice_number: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM billing_ap WHERE invoice_number = ?", (invoice_number,)
        ).fetchone()
        return dict(row) if row else None

    def get_case_state(self, case_id: str) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT * FROM case_states WHERE case_id = ?", (case_id,)
        ).fetchone()
        if not row:
            return {
                "case_id": case_id,
                "status": CaseStatus.PENDING_TRIAGE.value,
                "last_plan_id": None,
                "applied_amount_usd": 0.0,
                "rollback_count": 0,
            }
        return dict(row)

    def set_case_state(
        self,
        case_id: str,
        status: CaseStatus,
        last_plan_id: str | None = None,
        applied_amount_usd: float | None = None,
        inc_rollback: bool = False,
    ) -> None:
        cur = self.get_case_state(case_id)
        plan_id = last_plan_id if last_plan_id is not None else cur["last_plan_id"]
        amt = applied_amount_usd if applied_amount_usd is not None else cur["applied_amount_usd"]
        rollbacks = int(cur["rollback_count"]) + (1 if inc_rollback else 0)
        self.conn.execute(
            """
            INSERT INTO case_states
                (case_id, status, last_plan_id, applied_amount_usd, rollback_count)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(case_id) DO UPDATE SET
                status = excluded.status,
                last_plan_id = excluded.last_plan_id,
                applied_amount_usd = excluded.applied_amount_usd,
                rollback_count = excluded.rollback_count
            """,
            (case_id, status.value, plan_id, amt, rollbacks),
        )
        self.conn.commit()

    def save_plan(self, plan: ResolutionPlan) -> None:
        self.conn.execute(
            """
            INSERT OR REPLACE INTO plans (plan_id, case_id, payload_json, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (plan.plan_id, plan.case_id, plan.model_dump_json(), plan.created_at),
        )
        self.conn.commit()

    def get_plan(self, plan_id: str) -> ResolutionPlan | None:
        row = self.conn.execute(
            "SELECT payload_json FROM plans WHERE plan_id = ?", (plan_id,)
        ).fetchone()
        if not row:
            return None
        return ResolutionPlan.model_validate_json(str(row["payload_json"]))

    def get_latest_plan_for_case(self, case_id: str) -> ResolutionPlan | None:
        row = self.conn.execute(
            """
            SELECT payload_json FROM plans
            WHERE case_id = ?
            ORDER BY created_at DESC, rowid DESC
            LIMIT 1
            """,
            (case_id,),
        ).fetchone()
        if not row:
            return None
        return ResolutionPlan.model_validate_json(str(row["payload_json"]))

    def get_idempotent_result(self, key: str) -> ApplyResult | None:
        row = self.conn.execute(
            "SELECT result_json FROM idempotency_keys WHERE idempotency_key = ?", (key,)
        ).fetchone()
        if not row:
            return None
        return ApplyResult.model_validate_json(str(row["result_json"]))

    def save_idempotent_result(self, key: str, plan_id: str, result: ApplyResult) -> None:
        self.conn.execute(
            """
            INSERT OR REPLACE INTO idempotency_keys
                (idempotency_key, plan_id, result_json, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (key, plan_id, result.model_dump_json(), utc_now()),
        )
        self.conn.commit()

    def record_audit(
        self,
        case_id: str,
        actor_role: str,
        event_type: str,
        detail: str,
        plan_id: str | None = None,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO audit_events (case_id, plan_id, actor_role, event_type, detail, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (case_id, plan_id, actor_role, event_type, detail, utc_now()),
        )
        self.conn.commit()

    def get_audit_events(self, case_id: str) -> list[AuditEvent]:
        rows = self.conn.execute(
            "SELECT * FROM audit_events WHERE case_id = ? ORDER BY event_id ASC", (case_id,)
        ).fetchall()
        return [
            AuditEvent(
                event_id=int(r["event_id"]),
                case_id=str(r["case_id"]),
                plan_id=str(r["plan_id"]) if r["plan_id"] else None,
                actor_role=str(r["actor_role"]),
                event_type=str(r["event_type"]),
                detail=str(r["detail"]),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]

    def count_orphaned_records_for_case(self, case_id: str) -> int:
        state = self.get_case_state(case_id)
        if state["status"] == CaseStatus.APPLIED.value:
            return 0
        adj = int(
            self.conn.execute(
                "SELECT COUNT(*) AS cnt FROM adjustment_ledger WHERE case_id = ?", (case_id,)
            ).fetchone()["cnt"]
        )
        memos = int(
            self.conn.execute(
                "SELECT COUNT(*) AS cnt FROM credit_memos WHERE case_id = ? AND status = 'posted'",
                (case_id,),
            ).fetchone()["cnt"]
        )
        comms = int(
            self.conn.execute(
                "SELECT COUNT(*) AS cnt FROM customer_comms WHERE case_id = ? AND status = 'sent'",
                (case_id,),
            ).fetchone()["cnt"]
        )
        return adj + memos + comms

    def check_integrity(self) -> tuple[bool, list[str], int]:
        """Inspect all 4 enterprise tables for orphaned state, double credits, or imbalance."""
        with self.lock:
            notes: list[str] = []
            orphans = 0

            # Check orphaned adjustments
            rows_adj = self.conn.execute(
                """
                SELECT a.case_id, COUNT(*) AS cnt
                FROM adjustment_ledger a
                LEFT JOIN case_states c ON a.case_id = c.case_id
                WHERE COALESCE(c.status, '') != 'applied'
                GROUP BY a.case_id
                """
            ).fetchall()
            for r in rows_adj:
                cnt = int(r["cnt"])
                orphans += cnt
                notes.append(f"Orphaned ERP adjustment(s) for {r['case_id']}: {cnt}")

            # Check orphaned credit memos
            rows_memos = self.conn.execute(
                """
                SELECT m.case_id, COUNT(*) AS cnt
                FROM credit_memos m
                LEFT JOIN case_states c ON m.case_id = c.case_id
                WHERE m.status = 'posted' AND COALESCE(c.status, '') != 'applied'
                GROUP BY m.case_id
                """
            ).fetchall()
            for r in rows_memos:
                cnt = int(r["cnt"])
                orphans += cnt
                notes.append(f"Orphaned AP credit memo(s) for {r['case_id']}: {cnt}")

            # Check duplicate posted credit memos
            rows_dup = self.conn.execute(
                """
                SELECT case_id, COUNT(*) AS cnt
                FROM credit_memos
                WHERE status = 'posted'
                GROUP BY case_id
                HAVING COUNT(*) > 1
                """
            ).fetchall()
            for r in rows_dup:
                cnt = int(r["cnt"]) - 1
                orphans += cnt
                notes.append(
                    f"Double-charge credit memo detected for {r['case_id']}: {r['cnt']} memos"
                )

            # Check orphaned carrier debit memos
            rows_wms = self.conn.execute(
                """
                SELECT w.bol_number, w.debit_memo_usd
                FROM carrier_wms w
                WHERE w.debit_memo_usd > 0
                  AND w.claim_status != 'approved_debited'
                """
            ).fetchall()
            for r in rows_wms:
                orphans += 1
                notes.append(
                    f"Unreconciled carrier debit on {r['bol_number']}: ${r['debit_memo_usd']}"
                )

            # Check orphaned comms
            rows_comms = self.conn.execute(
                """
                SELECT cm.case_id, COUNT(*) AS cnt
                FROM customer_comms cm
                LEFT JOIN case_states c ON cm.case_id = c.case_id
                WHERE cm.status = 'sent' AND COALESCE(c.status, '') != 'applied'
                GROUP BY cm.case_id
                """
            ).fetchall()
            for r in rows_comms:
                cnt = int(r["cnt"])
                orphans += cnt
                notes.append(f"Orphaned customer notification(s) for {r['case_id']}: {cnt}")

            # Verify AP ledger balance: payable == max(0, billed - sum(posted credit memos))
            rows_ap = self.conn.execute("SELECT * FROM billing_ap").fetchall()
            for ap in rows_ap:
                if ap["status"] == "paid_settled":
                    continue
                inv = str(ap["invoice_number"])
                credit_sum = float(
                    self.conn.execute(
                        "SELECT COALESCE(SUM(amount_usd), 0.0) AS s "
                        "FROM credit_memos WHERE invoice_number = ? AND status = 'posted'",
                        (inv,),
                    ).fetchone()["s"]
                )
                expected = round(max(0.0, float(ap["billed_total_usd"]) - credit_sum), 2)
                actual = round(float(ap["payable_amount_usd"]), 2)
                if abs(expected - actual) > 0.05:
                    notes.append(
                        f"AP ledger imbalance on {inv}: "
                        f"payable=${actual:.2f}, expected=${expected:.2f}"
                    )

            ok = len(notes) == 0
            if ok:
                notes.append(
                    "All 4 enterprise systems reconciled: 0 orphaned rows, AP ledger balanced."
                )
            return ok, notes, orphans

    def snapshot(self) -> SystemSnapshot:
        with self.lock:

            def fetch(sql: str) -> list[dict[str, object]]:
                return [dict(r) for r in self.conn.execute(sql).fetchall()]

            ok, notes, _ = self.check_integrity()
            return SystemSnapshot(
                erp_inventory=fetch("SELECT * FROM erp_inventory ORDER BY sku LIMIT 20"),
                carrier_wms=fetch("SELECT * FROM carrier_wms ORDER BY bol_number LIMIT 20"),
                billing_ap=fetch("SELECT * FROM billing_ap ORDER BY invoice_number LIMIT 20"),
                customer_comms=fetch("SELECT * FROM customer_comms ORDER BY comm_id DESC LIMIT 20"),
                adjustment_ledger=fetch(
                    "SELECT * FROM adjustment_ledger ORDER BY adj_id DESC LIMIT 20"
                ),
                credit_memos=fetch("SELECT * FROM credit_memos ORDER BY memo_id DESC LIMIT 20"),
                integrity_ok=ok,
                integrity_notes=notes,
            )

    def telemetry(self, queue_case_ids: list[str] | None = None) -> TelemetrySummary:
        with self.lock:
            if queue_case_ids:
                placeholders = ",".join("?" for _ in queue_case_ids)
                rows = self.conn.execute(
                    f"SELECT * FROM case_states WHERE case_id IN ({placeholders})",  # noqa: S608
                    queue_case_ids,
                ).fetchall()
            else:
                rows = self.conn.execute("SELECT * FROM case_states").fetchall()

            total = len(rows)
            triaged = sum(1 for r in rows if r["status"] != CaseStatus.PENDING_TRIAGE.value)
            applied = sum(1 for r in rows if r["status"] == CaseStatus.APPLIED.value)
            rolled_back = sum(1 for r in rows if r["status"] == CaseStatus.ROLLED_BACK.value)
            abstained = sum(1 for r in rows if r["status"] == CaseStatus.ABSTAINED.value)
            applied_usd = round(sum(float(r["applied_amount_usd"]) for r in rows), 2)
            rollbacks_total = sum(int(r["rollback_count"]) for r in rows)

            # Sum blast radius gated across saved plans (latest per case)
            plan_rows = self.conn.execute("SELECT payload_json FROM plans").fetchall()
            gated_usd = 0.0
            seen_plans: set[str] = set()
            for pr in plan_rows:
                payload = json.loads(str(pr["payload_json"]))
                if queue_case_ids and payload["case_id"] not in queue_case_ids:
                    continue
                key = str(payload["plan_id"])
                if key not in seen_plans:
                    seen_plans.add(key)
                    gated_usd += float(payload.get("blast_radius_usd", 0.0))

            ok, _, orphans = self.check_integrity()
            from opsworkbench.models import ROLE_LIMITS_USD

            return TelemetrySummary(
                cases_total=total,
                cases_triaged=triaged,
                cases_applied=applied,
                cases_rolled_back=rolled_back,
                cases_abstained=abstained,
                dollar_blast_radius_gated_usd=round(gated_usd, 2),
                dollar_value_applied_usd=applied_usd,
                rollbacks_verified=rollbacks_total,
                orphaned_records_total=orphans,
                integrity_ok=ok,
                role_limits_usd={k.value: v for k, v in ROLE_LIMITS_USD.items()},
            )
