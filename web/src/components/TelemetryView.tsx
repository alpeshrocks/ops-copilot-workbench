import type { SystemSnapshot, TelemetryResponse } from "../types";

interface TelemetryViewProps {
  telemetry: TelemetryResponse | null;
  snapshot: SystemSnapshot | null;
}

export function TelemetryView({ telemetry, snapshot }: TelemetryViewProps) {
  if (!telemetry) {
    return (
      <div className="telemetry-wrap">
        <p className="muted-note">Loading telemetry...</p>
      </div>
    );
  }

  const live = telemetry.live;

  return (
    <div className="telemetry-wrap">
      <h2 style={{ fontFamily: "var(--font-serif)", fontWeight: 600, marginTop: 0 }}>
        Operational Telemetry and Benchmark Results
      </h2>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Cases Triaged</div>
          <div className="kpi-value">
            {live.cases_triaged}/{live.cases_total}
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Dollar Blast Radius Gated</div>
          <div className="kpi-value">
            ${live.dollar_blast_radius_gated_usd.toLocaleString("en-US", { maximumFractionDigits: 0 })}
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Rollbacks Verified</div>
          <div className="kpi-value">{live.rollbacks_verified}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Orphaned Records</div>
          <div className="kpi-value">{live.orphaned_records_total}</div>
        </div>
      </div>

      <div className="section-card">
        <div className="section-card-head">
          <span>Benchmark 1: Grounded Extraction and Selective Abstention</span>
          <span className="muted-note">30 frozen synthetic cases (22 resolvable, 8 unresolvable)</span>
        </div>
        <div className="section-card-body">
          {telemetry.benchmarks.extraction.length === 0 ? (
            <p className="muted-note">No extraction benchmark file found yet.</p>
          ) : (
            <table className="diff-table">
              <thead>
                <tr>
                  <th>Method</th>
                  <th>Cases</th>
                  <th>Field Accuracy</th>
                  <th>Citation Accuracy</th>
                  <th>False-Action Rate</th>
                  <th>Auto-Action Coverage</th>
                  <th>Avg ms</th>
                </tr>
              </thead>
              <tbody>
                {telemetry.benchmarks.extraction.map((row) => (
                  <tr key={row.method}>
                    <td className="mono">{row.method}</td>
                    <td className="mono">{row.cases}</td>
                    <td className="mono">{(row.field_accuracy * 100).toFixed(1)}%</td>
                    <td className="mono">{(row.citation_accuracy * 100).toFixed(1)}%</td>
                    <td className="mono">{(row.false_action_rate * 100).toFixed(1)}%</td>
                    <td className="mono">{(row.coverage * 100).toFixed(1)}%</td>
                    <td className="mono">{row.avg_ms.toFixed(1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      <div className="section-card">
        <div className="section-card-head">
          <span>Benchmark 2: Saga Writeback Chaos (100 Workflows)</span>
          <span className="muted-note">Injected faults across Steps 1 to 4</span>
        </div>
        <div className="section-card-body">
          {telemetry.benchmarks.saga_chaos.length === 0 ? (
            <p className="muted-note">No Saga chaos benchmark file found yet.</p>
          ) : (
            <table className="diff-table">
              <thead>
                <tr>
                  <th>Method</th>
                  <th>Workflows</th>
                  <th>Orphaned Workflows</th>
                  <th>Double-Charge Workflows</th>
                  <th>Integrity Pass Rate</th>
                </tr>
              </thead>
              <tbody>
                {telemetry.benchmarks.saga_chaos.map((row) => (
                  <tr key={row.method}>
                    <td className="mono">{row.method}</td>
                    <td className="mono">{row.workflows}</td>
                    <td className="mono">{row.orphaned_workflows}</td>
                    <td className="mono">{row.double_charge_workflows}</td>
                    <td className="mono">{(row.integrity_pass_rate * 100).toFixed(1)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {snapshot && (
        <div className="section-card">
          <div className="section-card-head">
            <span>SQLite Enterprise Ledger Integrity</span>
            <span className={`badge ${snapshot.integrity_ok ? "badge-green" : "badge-red"}`}>
              {snapshot.integrity_ok ? "balanced" : "violation"}
            </span>
          </div>
          <div className="section-card-body">
            {snapshot.integrity_notes.map((note) => (
              <div key={note} className="muted-note mono">
                {note}
              </div>
            ))}
            <div style={{ marginTop: 10 }} className="muted-note">
              Credit memos posted: <strong className="mono">{snapshot.credit_memos.length}</strong>{" "}
              &middot; ERP adjustments:{" "}
              <strong className="mono">{snapshot.adjustment_ledger.length}</strong> &middot;
              Customer notices: <strong className="mono">{snapshot.customer_comms.length}</strong>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
