import type { CaseListItem, CaseStatus } from "../types";

interface TriageQueueProps {
  cases: CaseListItem[];
  selectedCaseId: string | null;
  onSelect: (caseId: string) => void;
}

function statusBadgeClass(status: CaseStatus): string {
  switch (status) {
    case "applied":
      return "badge badge-green";
    case "rolled_back":
      return "badge badge-yellow";
    case "abstained":
      return "badge badge-red";
    case "plan_ready":
      return "badge badge-blue";
    default:
      return "badge badge-neutral";
  }
}

function statusLabel(status: CaseStatus): string {
  return status.replace("_", " ");
}

export function TriageQueue({ cases, selectedCaseId, onSelect }: TriageQueueProps) {
  return (
    <section className="pane" aria-label="Exception Triage Queue">
      <div className="pane-header">
        <span className="pane-title">Exception Triage Queue</span>
        <span className="muted-note mono">{cases.length} cases</span>
      </div>
      <div className="pane-body queue-body">
        {cases.map((item) => (
          <button
            key={item.case_id}
            type="button"
            className={`queue-item${item.case_id === selectedCaseId ? " selected" : ""}`}
            onClick={() => onSelect(item.case_id)}
          >
            <div className="queue-row-top">
              <span className="queue-id">{item.case_id}</span>
              <span className={statusBadgeClass(item.status)}>{statusLabel(item.status)}</span>
            </div>
            <div className="queue-title">{item.title}</div>
            <div className="queue-meta">
              <span>{item.carrier_name}</span>
              <span className="mono">
                ${item.dollar_exposure_usd.toLocaleString("en-US", { minimumFractionDigits: 2 })}
              </span>
            </div>
          </button>
        ))}
      </div>
    </section>
  );
}
