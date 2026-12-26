# Ops Copilot Workbench

Supply-chain and freight claims workbench that extracts grounded line and character span citations, runs deterministic cross-field checks with selective abstention, and executes two-phase Plan/Apply Saga writebacks across four simulated SQLite enterprise systems.

![Ops Copilot Workbench showing FRT-102 triage, Plan/Diff, and highlighted citation span](docs/workbench.png)

## What I found

All numbers below are produced directly by `uv run python scripts/report.py` from `results/extraction_eval.jsonl` and `results/saga_chaos.jsonl`.

### 1. Grounded extraction and selective abstention

On the frozen 30-case synthetic corpus (22 resolvable, 8 unresolvable across arithmetic mismatches, weight/quantity contradictions, missing POD/inspection reports, policy cap overrun, and duplicate invoice):

| Method | Cases | Field Accuracy (95% CI) | Citation Section Accuracy (95% CI) | False-Action Rate on Unresolvable (95% CI) | Auto-Action Coverage | Errors | Avg ms |
|---|---:|---|---|---|---:|---:|---:|
| `ollama_direct:llama3.2:latest` | 30 | 94.6% (369/390, 95% CI 91.9-96.5%) | 83.3% (150/180, 95% CI 77.2-88.1%) | 100.0% (8/8, 95% CI 67.6-100.0%) | 100.0% (30/30) | 0 | 18528.8 |
| `ollama_direct:qwen2.5-coder:latest` | 21 | 97.1% (265/273, 95% CI 94.3-98.5%) | 100.0% (126/126, 95% CI 97.0-100.0%) | 75.0% (6/8, 95% CI 40.9-92.9%) | 90.5% (19/21) | 0 | 44439.1 |
| `ollama_verified:llama3.2:latest` | 30 | 94.6% (369/390, 95% CI 91.9-96.5%) | 83.3% (150/180, 95% CI 77.2-88.1%) | 0.0% (0/8, 95% CI 0.0-32.4%) | 56.7% (17/30) | 0 | 18528.8 |
| `ollama_verified:qwen2.5-coder:latest` | 21 | 97.1% (265/273, 95% CI 94.3-98.5%) | 100.0% (126/126, 95% CI 97.0-100.0%) | 0.0% (0/8, 95% CI 0.0-32.4%) | 38.1% (8/21) | 0 | 44439.1 |
| `regex_baseline` | 30 | 73.3% (286/390, 95% CI 68.7-77.5%) | 73.3% (132/180, 95% CI 66.4-79.3%) | 0.0% (0/8, 95% CI 0.0-32.4%) | 46.7% (14/30) | 0 | 1.6 |

Breakdown by document layout:

| Method | Layout | Cases | Field Accuracy | Action Accuracy |
|---|---|---:|---|---|
| `ollama_direct:llama3.2:latest` | standard | 22 | 96.2% (275/286, 95% CI 93.2-97.8%) | 63.6% (14/22, 95% CI 43.0-80.3%) |
| `ollama_direct:llama3.2:latest` | prose | 8 | 90.4% (94/104, 95% CI 83.2-94.7%) | 100.0% (8/8, 95% CI 67.6-100.0%) |
| `ollama_direct:qwen2.5-coder:latest` | standard | 16 | 100.0% (208/208, 95% CI 98.2-100.0%) | 62.5% (10/16, 95% CI 38.6-81.5%) |
| `ollama_direct:qwen2.5-coder:latest` | prose | 5 | 87.7% (57/65, 95% CI 77.5-93.6%) | 100.0% (5/5, 95% CI 56.6-100.0%) |
| `ollama_verified:llama3.2:latest` | standard | 22 | 96.2% (275/286, 95% CI 93.2-97.8%) | 86.4% (19/22, 95% CI 66.7-95.3%) |
| `ollama_verified:llama3.2:latest` | prose | 8 | 90.4% (94/104, 95% CI 83.2-94.7%) | 75.0% (6/8, 95% CI 40.9-92.9%) |
| `ollama_verified:qwen2.5-coder:latest` | standard | 16 | 100.0% (208/208, 95% CI 98.2-100.0%) | 100.0% (16/16, 95% CI 80.6-100.0%) |
| `ollama_verified:qwen2.5-coder:latest` | prose | 5 | 87.7% (57/65, 95% CI 77.5-93.6%) | 0.0% (0/5, 95% CI 0.0-43.4%) |
| `regex_baseline` | standard | 22 | 100.0% (286/286, 95% CI 98.7-100.0%) | 100.0% (22/22, 95% CI 85.1-100.0%) |
| `regex_baseline` | prose | 8 | 0.0% (0/104, 95% CI 0.0-3.6%) | 0.0% (0/8, 95% CI 0.0-32.4%) |

Key findings:

- `llama3.2:latest` (30/30 complete) extracted 94.6% of fields accurately overall (90.4% on paraphrased prose where the template regex baseline scored 0.0%), but approved **8/8 (100.0%)** unresolvable cases when allowed to decide on its own.
- `qwen2.5-coder:latest` (21/30 completed across two 8-minute heavy-lane chunks, including all 8 unresolvable cases) reached **100.0% (208/208)** field accuracy on standard layout and **100.0% (126/126)** citation section accuracy, yet still approved **6/8 (75.0%)** unresolvable cases directly.
- Adding the deterministic cross-field verifier and abstention gate cut the false-action rate on unresolvable cases to **0.0% (0/8)** for both models (`56.7%` coverage on `llama3.2:latest`, `38.1%` coverage on `qwen2.5-coder:latest`).
- Honest trade-off: `qwen2.5-coder:latest` reached `100.0%` (16/16) verified action accuracy on standard layouts but `0.0%` (0/5) on verified prose cases because minor extraction slips triggered abstention rather than unsafe posting. Average local latency under shared-host contention was **18.5s/case** (3B) and **44.4s/case** (7B) versus **1.6 ms** for regex.

### 2. Saga writeback chaos benchmark (100 workflows)

Each workflow updates four simulated SQLite systems (`erp_inventory`, `carrier_wms`, `billing_ap`, `customer_comms`). Twenty workflows run cleanly; eighty inject faults across steps 1 through 4 (20 per step), with client retry simulated on half of faulted runs.

| Method | Workflows | Workflows with Orphaned Records (95% CI) | Double-Charge Workflows | Ledger Integrity Pass Rate (95% CI) | Avg ms |
|---|---:|---|---:|---|---:|
| `naive_sequential` | 100 | 38.0% (38/100, 95% CI 29.1-47.8%) | 12/100 (12.0%) | 62.0% (62/100, 95% CI 52.2-70.9%) | 0.76 |
| `plan_saga` | 100 | 0.0% (0/100, 95% CI 0.0-3.7%) | 0/100 (0.0%) | 100.0% (100/100, 95% CI 96.3-100.0%) | 0.88 |

Plan + Saga with idempotency keys and LIFO compensating rollbacks eliminated orphaned records (38/100 to 0/100) and double-charges (12/100 to 0/100) with 0.12 ms average overhead per workflow on local SQLite.

## Quick start

```bash
uv sync
cd web && npm install && npm run build && cd ..
uv run opsworkbench demo
uv run opsworkbench serve --host 127.0.0.1 --port 8812
```

Open `http://127.0.0.1:8812` to use the 3-pane workbench:

- Left pane: 10-case exception triage queue with status badges and dollar exposure.
- Center pane: SSE streaming agent timeline (`parse -> cite -> validate -> plan`), clickable citation chips, deterministic check list, Terraform-style before/after diff table, role-gated approval card, and fault-injection selector (Steps 1-4).
- Right pane: multi-section BOL/Invoice/Claim viewer with clickable inline citation highlights synced to the center pane.
- Top bar: role switcher (`Coordinator` $1,500, `Ops Manager` $10,000, `VP Finance` $100,000), `Workbench` / `Telemetry / ROI` tab switcher, ledger integrity badge, and `Reset Demo`.

One-command container boot:

```bash
docker compose up --build
```

## How it works

```mermaid
flowchart LR
    Doc["Source Packet (BOL / Invoice / Claim)"] --> Ext["Extractor (regex / grounded / Ollama)"]
    Ext --> Cite["Span Citation Index (line + char offsets)"]
    Cite --> Val["Deterministic Validator (9 blocking checks)"]
    Val -->|Any blocking failure| Abs["Selective Abstention (Manual Review)"]
    Val -->|All checks pass| Plan["Phase 1: Plan & Diff + RBAC Gate"]
    Plan -->|Human approval| Saga["Phase 2: Saga Apply + Idempotency Key"]
    Saga -->|Fault at step 1..4| Roll["LIFO Compensating Rollback"]
    Saga -->|All 4 steps ok| Done["Balanced Ledger (ERP / WMS / AP / Comms)"]
```

## How it was tested

- Frozen test set: 30 synthetic multi-section freight cases in `src/opsworkbench/fixtures.py` (14 standard resolvable, 8 prose resolvable, 8 unresolvable).
- Simple baseline: template-bound key-value regex parser plus deterministic math validator (`regex_baseline`), and non-transactional sequential writes without rollback (`naive_sequential`).
- Verification gates:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest -m "not ollama"
cd web && npm run build
uv run opsworkbench demo
uv run python scripts/report.py --write
```

- Exact benchmark commands used (resumable JSONL append):

```bash
python3 "../build-queue/heavy.py" --lane medium --name ops-copilot-workbench --max-minutes 5 -- \
  uv run opsworkbench eval-saga --output results/saga_chaos.jsonl --workflows 100 --seed 42
python3 "../build-queue/heavy.py" --lane medium --name ops-copilot-workbench --max-minutes 5 -- \
  uv run opsworkbench eval-extraction --output results/extraction_eval.jsonl
python3 "../build-queue/heavy.py" --lane heavy --name ops-copilot-workbench --max-minutes 8 -- \
  uv run opsworkbench eval-extraction --output results/extraction_eval.jsonl --model llama3.2:latest --timeout 60
```

- Hardware and load average during timing: Apple M3 (8 cores, 16 GB RAM). Load average was `10.85 14.39 9.54` at build start and `41.81 30.29 18.13` before the benchmark run while sibling builds shared the machine, so Ollama latency (`21.8s/case`) should be read as heavily contended local timing, not isolated throughput.

## Limits and failures seen

- All 30 freight cases, labels, and enterprise seed tables are synthetic fixtures generated by the coding assistant and have **not** been human-reviewed.
- Real failures discovered during this build:
  1. **Regex trailing-period capture bug:** the initial prose parser in `src/opsworkbench/extractor.py` matched dollar values with `[\d.,]+`, which swallowed the trailing sentence period on lines such as `with tax of $570.00.` and caused `float("570.00.")` to raise `ValueError` and silently return `None`. Caught by `test_workbench_grounded_perfect_action_decision_on_frozen_corpus` on `FRT-104` and fixed by tightening patterns to `[\d,]+(?:\.\d+)?` and stripping trailing periods.
  2. **3B LLM rubber-stamping and numeric slips:** `llama3.2:latest` returned `approve_claim_and_credit` on 8/8 unresolvable cases even after extracting the contradictory fields, and produced 4 numeric errors caught by the verifier (`FRT-101` `$13,824` -> `$13,224`, `FRT-103` `$48,000` -> `$48,220`, `FRT-104` `$10,070` -> `$10,700`, `FRT-111` unit price `$3,100` returned as line total `$24,800`), plus 25/132 unverified quote substrings.
  3. **SQLite thread-safety race caught in live browser testing:** concurrent `GET /api/telemetry` and `GET /api/systems/snapshot` requests from the React workbench shared one `sqlite3.Connection` (`check_same_thread=False`), triggering `TypeError: 'NoneType' object is not subscriptable` inside `check_integrity()`. Fixed with `threading.RLock()` in `src/opsworkbench/store.py` and route locking in `src/opsworkbench/api.py`, covered by `test_concurrent_telemetry_and_snapshot_thread_safe`, and re-verified in the browser (`21/21` `/api/` calls returning `200 OK`, zero console errors).
  4. **Partial 7B Ollama eval:** `llama3.2:latest` completed `30/30` cases; `qwen2.5-coder:latest` completed `21/30` cases before hitting two 8-minute heavy-lane caps on the shared Mac.
- The simulated enterprise systems share one SQLite file with independent commits per step rather than separate networked services. Real distributed systems add network partitions, partial ack timeouts, and non-reversible external emails (Step 4 here deletes the simulated `customer_comms` row; in production, email needs an outbox delay or retraction notice).

## Credits and not yet run on larger models

Built with Python 3.12, FastAPI, Pydantic v2, httpx, Uvicorn, stdlib sqlite3, React 19, TypeScript, and Vite. Statistical intervals use two-sided Wilson score 95% confidence bounds.

Not yet run on larger models (>7B) or the final 9 `qwen2.5-coder:latest` cases. A ready-to-run Google Colab GPU notebook is provided at `notebooks/colab_eval.ipynb` (not yet executed on Colab):

https://colab.research.google.com/github/alpeshrocks/ops-copilot-workbench/blob/main/notebooks/colab_eval.ipynb

Exact commands to resume the local 7B run and regenerate reports:

```bash
# Finish remaining 9 qwen2.5-coder:latest cases
python3 "../build-queue/heavy.py" --lane heavy --name ops-copilot-workbench --max-minutes 8 -- \
  uv run opsworkbench eval-extraction --output results/extraction_eval.jsonl --model qwen2.5-coder:latest --timeout 90

# Regenerate results/RESULTS.md
uv run python scripts/report.py --write
```
