"""Deterministic cross-field validators and selective abstention policy."""

from __future__ import annotations

from opsworkbench.fixtures import EXISTING_AP_INVOICES
from opsworkbench.models import (
    ExceptionType,
    ExtractedClaim,
    ResolutionAction,
    ValidationCheck,
)

MONEY_TOLERANCE = 0.05
WEIGHT_REL_TOLERANCE = 0.05


def validate_claim(
    claim: ExtractedClaim,
    existing_invoices: frozenset[str] | set[str] = EXISTING_AP_INVOICES,
) -> list[ValidationCheck]:
    """Run deterministic arithmetic, consistency, evidence, and policy checks."""
    checks: list[ValidationCheck] = []

    # 1. Required identifiers present
    missing_ids = [
        name
        for name, val in (
            ("bol_number", claim.bol_number),
            ("invoice_number", claim.invoice_number),
            ("sku", claim.sku),
            ("claim_amount_usd", claim.claim_amount_usd),
            ("policy_cap_usd", claim.policy_cap_usd),
        )
        if val is None or (isinstance(val, str) and not val.strip())
    ]
    checks.append(
        ValidationCheck(
            name="required_fields_present",
            passed=not missing_ids,
            severity="blocking",
            detail=(
                "All core BOL, invoice, SKU, and claim fields extracted."
                if not missing_ids
                else f"Missing required fields: {', '.join(missing_ids)}."
            ),
            evidence_field="bol_number" if "bol_number" in missing_ids else "claim_amount_usd",
        )
    )

    # 2. Line-item sum matches subtotal
    if claim.line_items and claim.subtotal_usd is not None:
        line_sum = round(sum(item.line_total_usd for item in claim.line_items), 2)
        diff = abs(line_sum - claim.subtotal_usd)
        checks.append(
            ValidationCheck(
                name="line_items_match_subtotal",
                passed=diff <= MONEY_TOLERANCE,
                severity="blocking",
                detail=(
                    f"Line item sum (${line_sum:,.2f}) matches subtotal "
                    f"(${claim.subtotal_usd:,.2f})."
                    if diff <= MONEY_TOLERANCE
                    else (
                        f"Arithmetic mismatch: line items sum to ${line_sum:,.2f} "
                        f"vs subtotal ${claim.subtotal_usd:,.2f}."
                    )
                ),
                evidence_field="subtotal_usd",
            )
        )
    else:
        checks.append(
            ValidationCheck(
                name="line_items_match_subtotal",
                passed=False,
                severity="blocking",
                detail="Insufficient line-item or subtotal evidence to reconcile arithmetic.",
                evidence_field="subtotal_usd",
            )
        )

    # 3. Subtotal + tax matches total
    if claim.subtotal_usd is not None and claim.tax_usd is not None and claim.total_usd is not None:
        expected_total = round(claim.subtotal_usd + claim.tax_usd, 2)
        diff = abs(expected_total - claim.total_usd)
        checks.append(
            ValidationCheck(
                name="subtotal_plus_tax_matches_total",
                passed=diff <= MONEY_TOLERANCE,
                severity="blocking",
                detail=(
                    f"Subtotal (${claim.subtotal_usd:,.2f}) + tax (${claim.tax_usd:,.2f}) "
                    f"matches total (${claim.total_usd:,.2f})."
                    if diff <= MONEY_TOLERANCE
                    else (
                        f"Total mismatch: subtotal + tax = ${expected_total:,.2f} "
                        f"vs stated total ${claim.total_usd:,.2f}."
                    )
                ),
                evidence_field="total_usd",
            )
        )
    else:
        checks.append(
            ValidationCheck(
                name="subtotal_plus_tax_matches_total",
                passed=False,
                severity="blocking",
                detail="Missing subtotal, tax, or total field required to verify invoice total.",
                evidence_field="total_usd",
            )
        )

    # 4. BOL weight matches invoice weight within 5%
    if (
        claim.bol_weight_kg is not None
        and claim.invoice_weight_kg is not None
        and claim.bol_weight_kg > 0
    ):
        rel_diff = abs(claim.bol_weight_kg - claim.invoice_weight_kg) / claim.bol_weight_kg
        checks.append(
            ValidationCheck(
                name="bol_invoice_weight_match",
                passed=rel_diff <= WEIGHT_REL_TOLERANCE,
                severity="blocking",
                detail=(
                    f"BOL weight ({claim.bol_weight_kg:.1f} kg) and invoice weight "
                    f"({claim.invoice_weight_kg:.1f} kg) agree ({rel_diff * 100:.1f}% diff)."
                    if rel_diff <= WEIGHT_REL_TOLERANCE
                    else (
                        f"Weight contradiction: BOL {claim.bol_weight_kg:.1f} kg vs "
                        f"invoice {claim.invoice_weight_kg:.1f} kg "
                        f"({rel_diff * 100:.1f}% diff > 5%)."
                    )
                ),
                evidence_field="bol_weight_kg",
            )
        )
    else:
        checks.append(
            ValidationCheck(
                name="bol_invoice_weight_match",
                passed=False,
                severity="blocking",
                detail="Missing BOL or invoice weight to confirm shipment reconciliation.",
                evidence_field="bol_weight_kg",
            )
        )

    # 5. Quantity consistency
    if (
        claim.qty_shipped is not None
        and claim.qty_received is not None
        and claim.qty_damaged is not None
    ):
        accounted = claim.qty_received + claim.qty_damaged
        ok = accounted <= claim.qty_shipped
        checks.append(
            ValidationCheck(
                name="quantity_reconciliation",
                passed=ok,
                severity="blocking",
                detail=(
                    f"Quantities reconcile: {claim.qty_received} received + "
                    f"{claim.qty_damaged} damaged/short <= {claim.qty_shipped} shipped."
                    if ok
                    else (
                        f"Quantity contradiction: {claim.qty_received} received + "
                        f"{claim.qty_damaged} damaged/short = {accounted} > "
                        f"{claim.qty_shipped} shipped."
                    )
                ),
                evidence_field="qty_received",
            )
        )
    else:
        checks.append(
            ValidationCheck(
                name="quantity_reconciliation",
                passed=False,
                severity="blocking",
                detail="Missing shipped, received, or damaged quantity fields.",
                evidence_field="qty_received",
            )
        )

    # 6. Evidence requirements (signed POD & inspection report for high-value damage claims)
    pod_required = claim.exception_type in (
        ExceptionType.FREIGHT_DAMAGE,
        ExceptionType.SHORT_SHIPMENT,
    )
    pod_ok = claim.has_pod_signature or not pod_required
    checks.append(
        ValidationCheck(
            name="pod_signature_present",
            passed=pod_ok,
            severity="blocking",
            detail=(
                "Signed proof of delivery verified."
                if claim.has_pod_signature
                else (
                    "Missing signed POD required for damage or shortage claims."
                    if pod_required
                    else "POD signature not required for this exception type."
                )
            ),
            evidence_field="has_pod_signature",
        )
    )

    insp_required = (
        claim.exception_type == ExceptionType.FREIGHT_DAMAGE
        and (claim.claim_amount_usd or 0.0) >= 500.0
    )
    insp_ok = claim.has_inspection_report or not insp_required
    checks.append(
        ValidationCheck(
            name="inspection_report_present",
            passed=insp_ok,
            severity="blocking",
            detail=(
                "Carrier inspection report attached."
                if claim.has_inspection_report
                else (
                    "Damage claim >= $500 requires an attached inspection report."
                    if insp_required
                    else "Inspection report not required for this claim."
                )
            ),
            evidence_field="has_inspection_report",
        )
    )

    # 7. Policy coverage cap
    if claim.claim_amount_usd is not None and claim.policy_cap_usd is not None:
        within_cap = claim.claim_amount_usd <= claim.policy_cap_usd + MONEY_TOLERANCE
        checks.append(
            ValidationCheck(
                name="within_policy_coverage_cap",
                passed=within_cap,
                severity="blocking",
                detail=(
                    f"Claim (${claim.claim_amount_usd:,.2f}) is within policy coverage cap "
                    f"(${claim.policy_cap_usd:,.2f})."
                    if within_cap
                    else (
                        f"Claim (${claim.claim_amount_usd:,.2f}) exceeds policy coverage cap "
                        f"(${claim.policy_cap_usd:,.2f})."
                    )
                ),
                evidence_field="claim_amount_usd",
            )
        )
    else:
        checks.append(
            ValidationCheck(
                name="within_policy_coverage_cap",
                passed=False,
                severity="blocking",
                detail="Missing claim amount or policy coverage cap.",
                evidence_field="policy_cap_usd",
            )
        )

    # 8. Duplicate invoice check against settled AP ledger
    is_dup = claim.invoice_number is not None and claim.invoice_number in existing_invoices
    checks.append(
        ValidationCheck(
            name="no_duplicate_invoice",
            passed=not is_dup,
            severity="blocking",
            detail=(
                f"Invoice {claim.invoice_number} is unique in AP ledger."
                if not is_dup and claim.invoice_number
                else (
                    f"Duplicate invoice: {claim.invoice_number} already posted in AP ledger."
                    if is_dup
                    else "Invoice reference missing; cannot verify AP uniqueness."
                )
            ),
            evidence_field="invoice_number",
        )
    )

    return checks


def decide_action(checks: list[ValidationCheck]) -> tuple[ResolutionAction, list[str]]:
    """Apply selective abstention: any blocking failure triggers manual review."""
    failures = [c.detail for c in checks if c.severity == "blocking" and not c.passed]
    if failures:
        return ResolutionAction.ABSTAIN_MANUAL_REVIEW, failures
    return ResolutionAction.APPROVE_CLAIM_AND_CREDIT, []
