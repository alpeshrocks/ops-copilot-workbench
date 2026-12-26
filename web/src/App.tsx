import { useCallback, useEffect, useRef, useState } from "react";
import {
  applyPlan,
  createPlan,
  fetchCaseDetail,
  fetchCases,
  fetchSnapshot,
  fetchTelemetry,
  resetDemo,
  streamCaseTimeline,
} from "./api";
import { AgentTimeline } from "./components/AgentTimeline";
import { DocumentViewer } from "./components/DocumentViewer";
import { TelemetryView } from "./components/TelemetryView";
import { TriageQueue } from "./components/TriageQueue";
import type {
  ApplyResult,
  CaseDetailResponse,
  CaseListItem,
  ResolutionPlan,
  Role,
  SystemSnapshot,
  TelemetryResponse,
  TimelineEvent,
} from "./types";

const ROLE_OPTIONS: Array<{ value: Role; label: string }> = [
  { value: "coordinator", label: "Coordinator ($1.5k)" },
  { value: "ops_manager", label: "Ops Manager ($10k)" },
  { value: "vp_finance", label: "VP Finance ($100k)" },
];

export function App() {
  const [tab, setTab] = useState<"workbench" | "telemetry">("workbench");
  const [role, setRole] = useState<Role>("coordinator");
  const [cases, setCases] = useState<CaseListItem[]>([]);
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);
  const [detail, setDetail] = useState<CaseDetailResponse | null>(null);
  const [timeline, setTimeline] = useState<TimelineEvent[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [plan, setPlan] = useState<ResolutionPlan | null>(null);
  const [applyResult, setApplyResult] = useState<ApplyResult | null>(null);
  const [applying, setApplying] = useState(false);
  const [faultStep, setFaultStep] = useState<number | null>(null);
  const [activeField, setActiveField] = useState<string | null>(null);
  const [telemetry, setTelemetry] = useState<TelemetryResponse | null>(null);
  const [snapshot, setSnapshot] = useState<SystemSnapshot | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const stopStreamRef = useRef<(() => void) | null>(null);

  const loadQueueAndTelemetry = useCallback(async () => {
    const [caseList, tel, snap] = await Promise.all([
      fetchCases(),
      fetchTelemetry(),
      fetchSnapshot(),
    ]);
    setCases(caseList);
    setTelemetry(tel);
    setSnapshot(snap);
    return caseList;
  }, []);

  const startStreamForCase = useCallback((caseId: string, activeRole: Role) => {
    if (stopStreamRef.current) {
      stopStreamRef.current();
    }
    setTimeline([]);
    setStreaming(true);
    setApplyResult(null);
    stopStreamRef.current = streamCaseTimeline(caseId, activeRole, {
      onEvent: (ev) => setTimeline((prev) => [...prev, ev]),
      onPlan: (newPlan) => setPlan(newPlan),
      onDone: () => {
        setStreaming(false);
        void loadQueueAndTelemetry();
      },
      onError: (err) => {
        setStreaming(false);
        setErrorMsg(err);
      },
    });
  }, [loadQueueAndTelemetry]);

  const selectCase = useCallback(
    async (caseId: string, activeRole: Role) => {
      setErrorMsg(null);
      setSelectedCaseId(caseId);
      setActiveField(null);
      setApplyResult(null);
      const data = await fetchCaseDetail(caseId);
      setDetail(data);
      setPlan(data.latest_plan);
      startStreamForCase(caseId, activeRole);
    },
    [startStreamForCase],
  );

  useEffect(() => {
    void (async () => {
      try {
        const list = await loadQueueAndTelemetry();
        if (list.length > 0) {
          await selectCase(list[0].case_id, "coordinator");
        }
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : "Failed to initialize workbench");
      }
    })();
    return () => {
      if (stopStreamRef.current) stopStreamRef.current();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleRoleChange = async (nextRole: Role) => {
    setRole(nextRole);
    if (!selectedCaseId) return;
    try {
      const updatedPlan = await createPlan(selectedCaseId, nextRole);
      setPlan(updatedPlan);
      setApplyResult(null);
      await loadQueueAndTelemetry();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to recompute plan");
    }
  };

  const handleApply = async () => {
    if (!plan) return;
    setApplying(true);
    setErrorMsg(null);
    try {
      const suffix = faultStep ? `-fault-${faultStep}-${Date.now()}` : `-apply`;
      const result = await applyPlan(
        plan.plan_id,
        `${plan.idempotency_hint}${suffix}`,
        faultStep,
      );
      setApplyResult(result);
      await loadQueueAndTelemetry();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Saga apply failed");
    } finally {
      setApplying(false);
    }
  };

  const handleReset = async () => {
    await resetDemo();
    const list = await loadQueueAndTelemetry();
    if (list.length > 0) {
      await selectCase(list[0].case_id, role);
    }
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <h1>Ops Copilot Workbench</h1>
          <span className="brand-sub">Freight Claims &middot; Grounded Citations &middot; Saga Writeback</span>
        </div>
        <div className="topbar-controls">
          <div className="segmented" role="tablist" aria-label="Workspace view">
            <button
              type="button"
              role="tab"
              aria-selected={tab === "workbench"}
              className={tab === "workbench" ? "active" : ""}
              onClick={() => setTab("workbench")}
            >
              Workbench
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "telemetry"}
              className={tab === "telemetry" ? "active" : ""}
              onClick={() => {
                setTab("telemetry");
                void loadQueueAndTelemetry();
              }}
            >
              Telemetry / ROI
            </button>
          </div>
          <select
            aria-label="Operator Role"
            className="select-control"
            value={role}
            onChange={(e) => void handleRoleChange(e.target.value as Role)}
          >
            {ROLE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
          <span className={`badge ${snapshot?.integrity_ok !== false ? "badge-green" : "badge-red"}`}>
            {snapshot?.integrity_ok !== false ? "ledger ok" : "drift"}
          </span>
          <button type="button" className="btn" onClick={() => void handleReset()}>
            Reset Demo
          </button>
        </div>
      </header>

      {errorMsg && (
        <div
          style={{
            padding: "6px 18px",
            background: "var(--red-bg)",
            color: "var(--red-fg)",
            borderBottom: "1px solid var(--border)",
            fontSize: 12,
          }}
        >
          {errorMsg}
        </div>
      )}

      {tab === "workbench" ? (
        <main className="workbench-grid">
          <TriageQueue
            cases={cases}
            selectedCaseId={selectedCaseId}
            onSelect={(id) => void selectCase(id, role)}
          />
          <AgentTimeline
            detail={detail}
            role={role}
            timeline={timeline}
            streaming={streaming}
            plan={plan}
            applyResult={applyResult}
            applying={applying}
            faultStep={faultStep}
            activeField={activeField}
            onSelectField={setActiveField}
            onFaultStepChange={setFaultStep}
            onApply={() => void handleApply()}
            onRunTimeline={() => {
              if (selectedCaseId) startStreamForCase(selectedCaseId, role);
            }}
          />
          <DocumentViewer
            caseId={detail?.case.case_id ?? null}
            documentText={detail?.case.document_text ?? ""}
            citations={detail?.extracted.citations ?? {}}
            activeField={activeField}
            onSelectField={setActiveField}
          />
        </main>
      ) : (
        <TelemetryView telemetry={telemetry} snapshot={snapshot} />
      )}
    </div>
  );
}

export default App;
