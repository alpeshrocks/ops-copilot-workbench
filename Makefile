.PHONY: setup lint typecheck test web check results demo serve eval-saga eval-extraction

setup:  ## install Python and web dependencies
	uv sync
	cd web && npm install

lint:  ## run ruff lint and format checks
	uv run ruff check .
	uv run ruff format --check .

typecheck:  ## run mypy strict over src/
	uv run mypy

test:  ## run pytest suite
	uv run pytest

web:  ## type-check and build the React workbench
	cd web && npm run build

check: lint typecheck test web  ## run all quality gates

results:  ## regenerate results/RESULTS.md from results/*.jsonl
	uv run python scripts/report.py --write

demo:  ## run offline CLI demo
	uv run opsworkbench demo

serve: web  ## serve API and built frontend on 127.0.0.1:8812
	uv run opsworkbench serve --host 127.0.0.1 --port 8812

eval-saga:  ## run 100-workflow Saga chaos benchmark
	uv run opsworkbench eval-saga --output results/saga_chaos.jsonl

eval-extraction:  ## run extraction benchmark (uses Ollama when --model is passed)
	uv run opsworkbench eval-extraction --output results/extraction_eval.jsonl
