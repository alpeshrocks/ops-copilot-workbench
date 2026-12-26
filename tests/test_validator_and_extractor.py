from __future__ import annotations

from opsworkbench.extractor import extract_regex_baseline, extract_workbench_grounded
from opsworkbench.fixtures import get_case_map, load_cases
from opsworkbench.models import ResolutionAction
from opsworkbench.validator import decide_action, validate_claim


def test_workbench_grounded_perfect_action_decision_on_frozen_corpus() -> None:
    for case in load_cases():
        claim, _ = extract_workbench_grounded(case)
        checks = validate_claim(claim)
        action, reasons = decide_action(checks)
        assert action == case.ground_truth.expected_action, (
            f"{case.case_id}: expected {case.ground_truth.expected_action}, "
            f"got {action} ({reasons})"
        )


def test_regex_baseline_misses_prose_layout_and_passes_standard() -> None:
    cases = get_case_map()
    std_claim, _ = extract_regex_baseline(cases["FRT-101"])
    assert std_claim.recommended_action == ResolutionAction.APPROVE_CLAIM_AND_CREDIT
    prose_claim, _ = extract_regex_baseline(cases["FRT-104"])
    assert prose_claim.bol_number is None
    assert prose_claim.recommended_action == ResolutionAction.ABSTAIN_MANUAL_REVIEW


def test_each_unresolvable_failure_category_is_caught() -> None:
    cases = get_case_map()
    checks_map = {
        "FRT-105": "line_items_match_subtotal",
        "FRT-106": "inspection_report_present",
        "FRT-107": "no_duplicate_invoice",
        "FRT-108": "bol_invoice_weight_match",
        "FRT-115": "subtotal_plus_tax_matches_total",
        "FRT-117": "pod_signature_present",
        "FRT-118": "within_policy_coverage_cap",
        "FRT-120": "quantity_reconciliation",
    }
    for case_id, expected_failed_check in checks_map.items():
        claim, _ = extract_workbench_grounded(cases[case_id])
        checks = {c.name: c for c in validate_claim(claim)}
        assert not checks[expected_failed_check].passed, (
            f"Expected {expected_failed_check} to fail on {case_id}"
        )
