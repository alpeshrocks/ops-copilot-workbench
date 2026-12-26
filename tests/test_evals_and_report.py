from __future__ import annotations

import json
from pathlib import Path

from opsworkbench.evals import run_extraction_benchmark, run_saga_chaos_benchmark
from opsworkbench.stats import wilson_ci


def test_wilson_ci_bounds() -> None:
    import math

    lo, hi = wilson_ci(10, 10)
    assert 0.70 < lo < 0.75
    assert math.isclose(hi, 1.0, abs_tol=1e-12)
    assert wilson_ci(0, 0) == (0.0, 0.0)


def test_extraction_and_saga_evals_are_resumable(tmp_path: Path) -> None:
    ext_path = tmp_path / "ext.jsonl"
    assert run_extraction_benchmark(ext_path, models=[]) == 30
    assert run_extraction_benchmark(ext_path, models=[]) == 0

    saga_path = tmp_path / "saga.jsonl"
    assert run_saga_chaos_benchmark(saga_path, workflows=10, seed=7) == 20
    assert run_saga_chaos_benchmark(saga_path, workflows=10, seed=7) == 0

    rows = [json.loads(line) for line in saga_path.read_text().splitlines() if line.strip()]
    saga_rows = [r for r in rows if r["method"] == "plan_saga"]
    assert all(r["orphaned_records"] == 0 for r in saga_rows)
    assert all(r["ledger_balanced"] for r in saga_rows)
