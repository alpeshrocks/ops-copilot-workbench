import type {
  ApplyResult,
  CaseDetailResponse,
  ResolutionPlan,
  Role,
  TimelineEvent,
  ValidationCheck,
} from "../types";

interface AgentTimelineProps {
  detail: CaseDetailResponse | null;
  role: Role;
  timeline: TimelineEvent[];
  streaming: boolean;
  plan: ResolutionPlan | null;
  applyResult: ApplyResult | null;
  applying: boolean;
  faultStep: number | null;
  activeField: string | null;
  onSelectField: (field: string) => void;
  onFaultStepChange: (step: number | null) => void;
  onApply: () => void;
  onRunTimeline: () => void;
}

export function AgentTimeline({
  detail,
  role,
  timeline,
  streaming,
  plan,
  applyResult,
  applying,
  faultStep,
  activeField,
  onSelectField,
  onFaultStepChange,
  onApply,
  onRunTimeline,
}: AgentTimelineProps) {
  if (!detail) {
    return (
      <section className="pane">
        <div className="pane-header">
          <span className="pane-title">Agent Timeline and Plan</span>
        </div>
        <div className="pane-body">
          <p className="muted-note">Select an exception case from the queue to inspect.</p>
        </div>
      </section>
    );
  }

  const citations = Object.entries(detail.extracted.citations);
  const checks: ValidationCheck[] = plan ? plan.checks : detail.checks;
  const passedChecks = checks.filter((c) => c.passed).length;

  return (
    <section className="pane" aria-label="Agent Timeline and Resolution Plan">
      <div className="pane-header">
        <span className="pane-title">Agent Timeline and Plan</span>
        <button type="button" className="btn" onClick={onRunTimeline} disabled={streaming}>
          {streaming ? "Streaming..." : "Re-run Triage Stream"}
        </button>
      </div>
      <div className="pane-body">
        <div className="section-card">
          <div className="section-card-head">
            <span>
              {detail.case.case_id} &mdash; {detail.case.title}
            </span>
            <span className="badge badge-neutral">{detail.case.exception_type.replaceAll("_", " ")}</span>
          </div>
          <div className="section-card-body">
            <ul className="timeline-list">
              {timeline.map((ev, idx) => (
                <li key={`${ev.stage}-${idx}`} className="timeline-item">
                  <span className="timeline-stage">{ev.stage}</span>
                  <span>{ev.message}</span>
                </li>
              ))}
              {timeline.length === 0 && (
                <li className="muted-note">Starting SSE triage stream for {role}...</li>
              )}
            </ul>
          </div>
        </div>

        <div className="section-card">
          <div className="section-card-head">
            <span>Grounded Citations</span>
            <span className="muted-note mono">{citations.length} verified spans</span>
          </div>
          <div className="section-card-body">
            <div className="chips-grid">
              {citations.map(([field, span]) => (
                <button
                  key={field}
                  type="button"
                  className={`cite-chip${activeField === field ? " active" : ""}`}
                  onClick={() => onSelectField(field)}
                >
                  {field} &middot; {span.section} L{span.line_start}
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="section-card">
          <div className="section-card-head">
            <span>Deterministic Cross-Field Checks</span>
            <span
              className={`badge ${passedChecks === checks.length ? "badge-green" : "badge-red"}`}
            >
              {passedChecks}/{checks.length} passed
            </span>
          </div>
          <div className="section-card-body">
            <div className="check-list">
              {checks.map((check) => (
                <div key={check.name} className="check-row">
                  <div>
                    <div className="mono" style={{ fontSize: 11, fontWeight: 600 }}>
                      {check.name}
                    </div>
                    <div className="muted-note">{check.detail}</div>
                  </div>
                  <span className={`badge ${check.passed ? "badge-green" : "badge-red"}`}>
                    {check.passed ? "pass" : "fail"}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>

        {plan && (
          <div className="section-card">
            <div className="section-card-head">
              <span>Plan and Diff &mdash; {plan.plan_id}</span>
              <span className="mono">
                Blast radius: $
                {plan.blast_radius_usd.toLocaleString("en-US", { minimumFractionDigits: 2 })}
              </span>
            </div>
            <div className="section-card-body">
              {plan.action === "abstain_manual_review" ? (
                <div className="policy-box policy-warn">
                  <strong>Selective Abstention Triggered.</strong> Automated writeback is blocked;
                  route to manual review.
                </div>
              ) : (
                <div
                  className={`policy-box ${plan.policy.allowed ? "policy-ok" : "policy-blocked"}`}
                >
                  <strong>{plan.policy.allowed ? "Policy Gate Open." : "Policy Gate Blocked."}</strong>{" "}
                  {plan.policy.reason}
                </div>
              )}

              {plan.diffs.length > 0 && (
                <table className="diff-table">
                  <thead>
                    <tr>
                      <th>System</th>
                      <th>Record / Field</th>
                      <th>Before</th>
                      <th>After</th>
                    </tr>
                  </thead>
                  <tbody>
                    {plan.diffs.map((d) => (
                      <tr key={`${d.system}-${d.record_id}-${d.field}`}>
                        <td className="mono">{d.system}</td>
                        <td>
                          <div className="mono">{d.record_id}</div>
                          <div className="muted-note">{d.field}</div>
                        </td>
                        <td>
                          <span className="diff-before">{d.before}</span>
                        </td>
                        <td>
                          <span className="diff-after">{d.after}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}

              <div className="apply-bar">
                <div className="fault-group">
                  <label htmlFor="fault-step-select">Fault injection:</label>
                  <select
                    id="fault-step-select"
                    className="select-control"
                    value={faultStep ?? ""}
                    onChange={(e) =>
                      onFaultStepChange(e.target.value ? Number(e.target.value) : null)
                    }
                  >
                    <option value="">None (clean apply)</option>
                    <option value="1">Fail Step 1 (ERP Inventory)</option>
                    <option value="2">Fail Step 2 (Carrier/WMS)</option>
                    <option value="3">Fail Step 3 (Billing/AP)</option>
                    <option value="4">Fail Step 4 (Customer Comms)</option>
                  </select>
                </div>
                <button
                  type="button"
                  className={faultStep ? "btn btn-danger" : "btn btn-primary"}
                  disabled={
                    applying ||
                    plan.action === "abstain_manual_review" ||
                    !plan.policy.allowed
                  }
                  onClick={onApply}
                >
                  {applying
                    ? "Executing Saga..."
                    : faultStep
                      ? `Apply & Inject Fault Step ${faultStep}`
                      : "Approve & Apply Saga"}
                </button>
              </div>
            </div>
          </div>
        )}

        {applyResult && (
          <div className="section-card">
            <div className="section-card-head">
              <span>Saga Execution Trace</span>
              <span
                className={`badge ${
                  applyResult.outcome === "applied"
                    ? "badge-green"
                    : applyResult.outcome === "rolled_back"
                      ? "badge-yellow"
                      : "badge-red"
                }`}
              >
                {applyResult.outcome.replace("_", " ")}
              </span>
            </div>
            <div className="section-card-body">
              <div className="muted-note" style={{ marginBottom: 8 }}>
                {applyResult.message} &middot; Orphaned records:{" "}
                <strong className="mono">{applyResult.orphaned_records}</strong> &middot; Ledger
                balanced: <strong className="mono">{String(applyResult.ledger_balanced)}</strong>
                {applyResult.replayed ? " (idempotent replay)" : ""}
              </div>
              <div className="check-list">
                {applyResult.steps.map((s, idx) => (
                  <div key={`${s.step_number}-${s.status}-${idx}`} className="check-row">
                    <div>
                      <div className="mono" style={{ fontSize: 11 }}>
                        Step {s.step_number} &middot; {s.system} &middot; {s.operation}
                      </div>
                      <div className="muted-note">{s.detail}</div>
                    </div>
                    <span
                      className={`badge ${
                        s.status === "committed"
                          ? "badge-green"
                          : s.status === "compensated"
                            ? "badge-yellow"
                            : "badge-red"
                      }`}
                    >
                      {s.status}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
