export type Role = "coordinator" | "ops_manager" | "vp_finance";

export type CaseStatus =
  | "pending_triage"
  | "plan_ready"
  | "abstained"
  | "applied"
  | "rolled_back";

export interface CitedSpan {
  section: string;
  line_start: number;
  line_end: number;
  char_start: number;
  char_end: number;
  quote: string;
  verified: boolean;
}

export interface DocumentSection {
  key: string;
  title: string;
  line_start: number;
  line_end: number;
  text: string;
}

export interface ExtractedClaim {
  case_id: string;
  exception_type: string;
  bol_number: string | null;
  invoice_number: string | null;
  carrier_name: string | null;
  sku: string | null;
  bol_weight_kg: number | null;
  invoice_weight_kg: number | null;
  qty_shipped: number | null;
  qty_received: number | null;
  qty_damaged: number | null;
  subtotal_usd: number | null;
  tax_usd: number | null;
  total_usd: number | null;
  claim_amount_usd: number | null;
  policy_cap_usd: number | null;
  has_pod_signature: boolean;
  has_inspection_report: boolean;
  recommended_action: "approve_claim_and_credit" | "abstain_manual_review";
  citations: Record<string, CitedSpan>;
}

export interface ValidationCheck {
  name: string;
  passed: boolean;
  severity: "info" | "blocking";
  detail: string;
  evidence_field: string | null;
}

export interface DiffEntry {
  system: string;
  table: string;
  record_id: string;
  field: string;
  before: string;
  after: string;
  delta_usd: number;
}

export interface PolicyDecision {
  role: Role;
  role_label: string;
  limit_usd: number;
  blast_radius_usd: number;
  allowed: boolean;
  required_role: Role | null;
  reason: string;
}

export interface SagaStepSpec {
  step_number: number;
  system: string;
  operation: string;
  target_id: string;
  summary: string;
  delta_usd: number;
}

export interface ResolutionPlan {
  plan_id: string;
  case_id: string;
  created_at: string;
  role: Role;
  action: "approve_claim_and_credit" | "abstain_manual_review";
  blast_radius_usd: number;
  policy: PolicyDecision;
  checks: ValidationCheck[];
  diffs: DiffEntry[];
  steps: SagaStepSpec[];
  extracted: ExtractedClaim;
  idempotency_hint: string;
  abstention_reasons: string[];
}

export interface StepExecutionRecord {
  step_number: number;
  system: string;
  operation: string;
  status: "committed" | "failed" | "compensated" | "skipped";
  detail: string;
  elapsed_ms: number;
}

export interface ApplyResult {
  plan_id: string;
  case_id: string;
  idempotency_key: string;
  replayed: boolean;
  outcome: "applied" | "rolled_back" | "blocked" | "abstained";
  fault_injected_step: number | null;
  steps: StepExecutionRecord[];
  orphaned_records: number;
  ledger_balanced: boolean;
  message: string;
}

export interface CaseListItem {
  case_id: string;
  title: string;
  priority: "high" | "medium" | "low";
  exception_type: string;
  customer_name: string;
  carrier_name: string;
  sku: string;
  dollar_exposure_usd: number;
  status: CaseStatus;
  last_plan_id: string | null;
  expected_action: "approve_claim_and_credit" | "abstain_manual_review";
}

export interface CaseDetailResponse {
  case: {
    case_id: string;
    title: string;
    priority: "high" | "medium" | "low";
    exception_type: string;
    customer_name: string;
    carrier_name: string;
    sku: string;
    dollar_exposure_usd: number;
    document_text: string;
    sections: DocumentSection[];
  };
  status: CaseStatus;
  extracted: ExtractedClaim;
  checks: ValidationCheck[];
  latest_plan: ResolutionPlan | null;
}

export interface TimelineEvent {
  stage: string;
  status: string;
  message: string;
}

export interface SystemSnapshot {
  erp_inventory: Record<string, unknown>[];
  carrier_wms: Record<string, unknown>[];
  billing_ap: Record<string, unknown>[];
  customer_comms: Record<string, unknown>[];
  adjustment_ledger: Record<string, unknown>[];
  credit_memos: Record<string, unknown>[];
  integrity_ok: boolean;
  integrity_notes: string[];
}

export interface TelemetryResponse {
  live: {
    cases_total: number;
    cases_triaged: number;
    cases_applied: number;
    cases_rolled_back: number;
    cases_abstained: number;
    dollar_blast_radius_gated_usd: number;
    dollar_value_applied_usd: number;
    rollbacks_verified: number;
    orphaned_records_total: number;
    integrity_ok: boolean;
  };
  benchmarks: {
    extraction: Array<{
      method: string;
      cases: number;
      field_accuracy: number;
      citation_accuracy: number;
      false_action_rate: number;
      coverage: number;
      avg_ms: number;
    }>;
    saga_chaos: Array<{
      method: string;
      workflows: number;
      orphaned_workflows: number;
      double_charge_workflows: number;
      integrity_pass_rate: number;
    }>;
  };
}
