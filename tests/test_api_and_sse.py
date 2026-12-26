from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from opsworkbench.api import create_app


def test_api_flow_sse_rbac_and_rollback(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "test.db", results_dir=tmp_path / "results")
    client = TestClient(app)

    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json()["integrity_ok"] is True

    cases = client.get("/api/cases").json()
    assert len(cases) == 10

    detail = client.get("/api/cases/FRT-101")
    assert detail.status_code == 200
    assert detail.json()["case"]["case_id"] == "FRT-101"
    assert detail.json()["extracted"]["citations"]["bol_number"]["verified"] is True

    # SSE stream emits parse -> cite -> validate -> plan -> done
    with client.stream("GET", "/api/cases/FRT-102/stream?role=coordinator") as resp:
        assert resp.status_code == 200
        body = resp.read().decode("utf-8")
    assert "event: stage" in body
    assert "event: plan" in body
    assert "event: done" in body

    # Create Ops Manager plan and apply with fault at step 3
    p_resp = client.post("/api/cases/FRT-102/plan", json={"role": "ops_manager"})
    assert p_resp.status_code == 200
    plan_id = p_resp.json()["plan_id"]
    a_resp = client.post(
        f"/api/plans/{plan_id}/apply",
        json={"idempotency_key": "api-fault-3", "inject_fault_step": 3},
    )
    assert a_resp.status_code == 200
    assert a_resp.json()["outcome"] == "rolled_back"
    assert a_resp.json()["orphaned_records"] == 0

    # Telemetry reflects rollback and intact integrity
    tel = client.get("/api/telemetry")
    assert tel.status_code == 200
    assert tel.json()["live"]["rollbacks_verified"] == 1
    assert tel.json()["live"]["integrity_ok"] is True

    # Reset works cleanly
    r = client.post("/api/reset")
    assert r.status_code == 200
    assert client.get("/api/telemetry").json()["live"]["rollbacks_verified"] == 0


def test_concurrent_telemetry_and_snapshot_thread_safe(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    app = create_app(db_path=tmp_path / "concurrent.db", results_dir=tmp_path / "results")
    client = TestClient(app)

    def hit(endpoint: str) -> int:
        return client.get(endpoint).status_code

    endpoints = ["/api/telemetry", "/api/systems/snapshot", "/api/health"] * 20
    with ThreadPoolExecutor(max_workers=8) as pool:
        codes = list(pool.map(hit, endpoints))
    assert all(c == 200 for c in codes)
