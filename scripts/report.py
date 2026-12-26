"""Generate summary tables with Wilson 95% CIs directly from raw JSONL files in results/."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from opsworkbench.stats import wilson_ci


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                rows.append(obj)
        except json.JSONDecodeError:
            continue
    return rows


def _fmt_pct_ci(num: int, den: int) -> str:
    if den <= 0:
        return "n/a (0/0)"
    pct = 100.0 * num / den
    lo, hi = wilson_ci(num, den)
    return f"{pct:.1f}% ({num}/{den}, 95% CI {lo * 100:.1f}-{hi * 100:.1f}%)"


def render_report(results_dir: Path) -> str:
    lines: list[str] = ["# Measured Results", ""]

    ext_rows = _read_jsonl(results_dir / "extraction_eval.jsonl")
    lines.append("## 1. Grounded Extraction and Selective Abstention")
    lines.append("")
    if not ext_rows:
        lines.append("No rows found in `results/extraction_eval.jsonl`.")
    else:
        by_method: dict[str, list[dict[str, Any]]] = {}
        for r in ext_rows:
            by_method.setdefault(str(r["method"]), []).append(r)
        lines.append(
            "| Method | Cases | Field Accuracy (95% CI) | Citation Section Accuracy (95% CI) | "
            "False-Action Rate on Unresolvable (95% CI) | Auto-Action Coverage | Errors | Avg ms |"
        )
        lines.append("|---|---:|---|---|---|---:|---:|---:|")
        for method in sorted(by_method):
            rows = by_method[method]
            n = len(rows)
            fields_ok = sum(int(r["fields_correct"]) for r in rows)
            fields_tot = sum(int(r["fields_total"]) for r in rows)
            cites_ok = sum(int(r["citations_correct"]) for r in rows)
            cites_tot = sum(int(r["citations_total"]) for r in rows)
            unres = [r for r in rows if not r["resolvable"]]
            false_act = sum(1 for r in unres if r["false_action"])
            acted = sum(1 for r in rows if r["auto_acted"])
            errs = sum(1 for r in rows if r.get("error"))
            avg_ms = sum(float(r["elapsed_ms"]) for r in rows) / max(n, 1)
            lines.append(
                f"| `{method}` | {n} | {_fmt_pct_ci(fields_ok, fields_tot)} | "
                f"{_fmt_pct_ci(cites_ok, cites_tot)} | "
                f"{_fmt_pct_ci(false_act, len(unres))} | "
                f"{100.0 * acted / max(n, 1):.1f}% ({acted}/{n}) | {errs} | {avg_ms:.1f} |"
            )

        # Layout breakdown (standard vs prose)
        lines.extend(["", "### Breakdown by document layout", ""])
        lines.append("| Method | Layout | Cases | Field Accuracy | Action Accuracy |")
        lines.append("|---|---|---:|---|---|")
        for method in sorted(by_method):
            for layout in ("standard", "prose"):
                sub = [r for r in by_method[method] if r.get("layout") == layout]
                if not sub:
                    continue
                f_ok = sum(int(r["fields_correct"]) for r in sub)
                f_tot = sum(int(r["fields_total"]) for r in sub)
                a_ok = sum(1 for r in sub if r["action_correct"])
                lines.append(
                    f"| `{method}` | {layout} | {len(sub)} | "
                    f"{_fmt_pct_ci(f_ok, f_tot)} | {_fmt_pct_ci(a_ok, len(sub))} |"
                )

    lines.extend(["", "## 2. Saga Writeback Chaos Benchmark", ""])
    saga_rows = _read_jsonl(results_dir / "saga_chaos.jsonl")
    if not saga_rows:
        lines.append("No rows found in `results/saga_chaos.jsonl`.")
    else:
        by_method_s: dict[str, list[dict[str, Any]]] = {}
        for r in saga_rows:
            by_method_s.setdefault(str(r["method"]), []).append(r)
        lines.append(
            "| Method | Workflows | Workflows with Orphaned Records (95% CI) | "
            "Double-Charge Workflows | Ledger Integrity Pass Rate (95% CI) | Avg ms |"
        )
        lines.append("|---|---:|---|---:|---|---:|")
        for method in sorted(by_method_s):
            rows = by_method_s[method]
            n = len(rows)
            orphans = sum(1 for r in rows if int(r["orphaned_records"]) > 0)
            doubles = sum(1 for r in rows if int(r["double_charges"]) > 0)
            balanced = sum(1 for r in rows if bool(r["ledger_balanced"]))
            avg_ms = sum(float(r["elapsed_ms"]) for r in rows) / max(n, 1)
            lines.append(
                f"| `{method}` | {n} | {_fmt_pct_ci(orphans, n)} | "
                f"{doubles}/{n} ({100.0 * doubles / max(n, 1):.1f}%) | "
                f"{_fmt_pct_ci(balanced, n)} | {avg_ms:.2f} |"
            )

    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Summarize raw results/*.jsonl with Wilson 95% CIs")
    ap.add_argument("--results-dir", default="results")
    ap.add_argument("--write", action="store_true", help="Write summary to results/RESULTS.md")
    args = ap.parse_args()
    results_dir = Path(args.results_dir)
    text = render_report(results_dir)
    if args.write:
        out = results_dir / "RESULTS.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
