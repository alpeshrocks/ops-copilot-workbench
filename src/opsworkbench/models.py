"""Strict domain schemas for grounded freight claims, validation, and Saga writebacks."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Role(StrEnum):
    COORDINATOR = "coordinator"
    OPS_MANAGER = "ops_manager"
    VP_FINANCE = "vp_finance"


ROLE_LIMITS_USD: dict[Role, float] = {
    Role.COORDINATOR: 1500.0,
    Role.OPS_MANAGER: 10000.0,
    Role.VP_FINANCE: 100000.0,
}

ROLE_LABELS: dict[Role, str] = {
    Role.COORDINATOR: "Coordinator",
    Role.OPS_MANAGER: "Ops Manager",
    Role.VP_FINANCE: "VP Finance",
}


class ExceptionType(StrEnum):
    FREIGHT_DAMAGE = "freight_damage"
    SHORT_SHIPMENT = "short_shipment"
    INVOICE_OVERCHARGE = "invoice_overcharge"
    LATE_DELIVERY_PENALTY = "late_delivery_penalty"


class ResolutionAction(StrEnum):
    APPROVE_CLAIM_AND_CREDIT = "approve_claim_and_credit"
    ABSTAIN_MANUAL_REVIEW = "abstain_manual_review"


class CaseStatus(StrEnum):
    PENDING_TRIAGE = "pending_triage"
    PLAN_READY = "plan_ready"
    ABSTAINED = "abstained"
    APPLIED = "applied"
    ROLLED_BACK = "rolled_back"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CitedSpan(StrictModel):
    section: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    quote: str
    verified: bool = True


class DocumentSection(StrictModel):
    key: str
    title: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    text: str


class LineItem(StrictModel):
    sku: str
    description: str
    qty_invoiced: int = Field(ge=0)
    qty_received: int = Field(ge=0)
    unit_price_usd: float = Field(ge=0.0)
    line_total_usd: float = Field(ge=0.0)


class ExtractedClaim(StrictModel):
    case_id: str
    exception_type: ExceptionType
    bol_number: str | None = None
    invoice_number: str | None = None
    carrier_name: str | None = None
    sku: str | None = None
    bol_weight_kg: float | None = None
    invoice_weight_kg: float | None = None
    qty_shipped: int | None = None
    qty_received: int | None = None
    qty_damaged: int | None = None
    line_items: list[LineItem] = Field(default_factory=list)
    subtotal_usd: float | None = None
    tax_usd: float | None = None
    total_usd: float | None = None
    claim_amount_usd: float | None = None
    policy_cap_usd: float | None = None
    has_pod_signature: bool = False
    has_inspection_report: bool = False
    recommended_action: ResolutionAction = ResolutionAction.ABSTAIN_MANUAL_REVIEW
    citations: dict[str, CitedSpan] = Field(default_factory=dict)


class ValidationCheck(StrictModel):
    name: str
    passed: bool
    severity: Literal["info", "blocking"] = "blocking"
    detail: str
    evidence_field: str | None = None


class GroundTruthCase(StrictModel):
    case_id: str
    exception_type: ExceptionType
    resolvable: bool
    unresolvable_reason: str | None = None
    bol_number: str | None = None
    invoice_number: str | None = None
    carrier_name: str | None = None
    sku: str | None = None
    qty_shipped: int | None = None
    qty_received: int | None = None
    qty_damaged: int | None = None
    bol_weight_kg: float | None = None
    invoice_weight_kg: float | None = None
    subtotal_usd: float | None = None
    tax_usd: float | None = None
    total_usd: float | None = None
    claim_amount_usd: float | None = None
    policy_cap_usd: float | None = None
    expected_action: ResolutionAction
    expected_sections: dict[str, str] = Field(default_factory=dict)


class ExceptionCase(StrictModel):
    case_id: str
    title: str
    priority: Literal["high", "medium", "low"]
    exception_type: ExceptionType
    customer_name: str
    carrier_name: str
    sku: str
    dollar_exposure_usd: float
    document_text: str
    sections: list[DocumentSection]
    in_workbench_queue: bool = True
    ground_truth: GroundTruthCase


class DiffEntry(StrictModel):
    system: Literal["erp_inventory", "carrier_wms", "billing_ap", "customer_comms"]
    table: str
    record_id: str
    field: str
    before: str
    after: str
    delta_usd: float = 0.0


class PolicyDecision(StrictModel):
    role: Role
    role_label: str
    limit_usd: float
    blast_radius_usd: float
    allowed: bool
    required_role: Role | None = None
    reason: str


class SagaStepSpec(StrictModel):
    step_number: int = Field(ge=1, le=4)
    system: Literal["erp_inventory", "carrier_wms", "billing_ap", "customer_comms"]
    operation: str
    target_id: str
    summary: str
    delta_usd: float = 0.0


class ResolutionPlan(StrictModel):
    plan_id: str
    case_id: str
    created_at: str
    role: Role
    action: ResolutionAction
    blast_radius_usd: float
    policy: PolicyDecision
    checks: list[ValidationCheck]
    diffs: list[DiffEntry]
    steps: list[SagaStepSpec]
    extracted: ExtractedClaim
    idempotency_hint: str
    abstention_reasons: list[str] = Field(default_factory=list)


class StepExecutionRecord(StrictModel):
    step_number: int
    system: str
    operation: str
    status: Literal["committed", "failed", "compensated", "skipped"]
    detail: str
    elapsed_ms: float


class ApplyResult(StrictModel):
    plan_id: str
    case_id: str
    idempotency_key: str
    replayed: bool = False
    outcome: Literal["applied", "rolled_back", "blocked", "abstained"]
    fault_injected_step: int | None = None
    steps: list[StepExecutionRecord]
    orphaned_records: int = 0
    ledger_balanced: bool = True
    message: str


class AuditEvent(StrictModel):
    event_id: int
    case_id: str
    plan_id: str | None = None
    actor_role: str
    event_type: str
    detail: str
    created_at: str


class CaseListItem(StrictModel):
    case_id: str
    title: str
    priority: Literal["high", "medium", "low"]
    exception_type: ExceptionType
    customer_name: str
    carrier_name: str
    sku: str
    dollar_exposure_usd: float
    status: CaseStatus
    last_plan_id: str | None = None
    expected_action: ResolutionAction


class CaseDetailResponse(StrictModel):
    case: ExceptionCase
    status: CaseStatus
    extracted: ExtractedClaim
    checks: list[ValidationCheck]
    latest_plan: ResolutionPlan | None = None
    audit_events: list[AuditEvent] = Field(default_factory=list)


class SystemSnapshot(StrictModel):
    erp_inventory: list[dict[str, object]]
    carrier_wms: list[dict[str, object]]
    billing_ap: list[dict[str, object]]
    customer_comms: list[dict[str, object]]
    adjustment_ledger: list[dict[str, object]]
    credit_memos: list[dict[str, object]]
    integrity_ok: bool
    integrity_notes: list[str]


class TelemetrySummary(StrictModel):
    cases_total: int
    cases_triaged: int
    cases_applied: int
    cases_rolled_back: int
    cases_abstained: int
    dollar_blast_radius_gated_usd: float
    dollar_value_applied_usd: float
    rollbacks_verified: int
    orphaned_records_total: int
    integrity_ok: bool
    role_limits_usd: dict[str, float]
