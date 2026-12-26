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

export async function fetchCases(): Promise<CaseListItem[]> {
  const res = await fetch("/api/cases");
  if (!res.ok) throw new Error(`Failed to load cases: ${res.status}`);
  return (await res.json()) as CaseListItem[];
}

export async function fetchCaseDetail(caseId: string): Promise<CaseDetailResponse> {
  const res = await fetch(`/api/cases/${encodeURIComponent(caseId)}`);
  if (!res.ok) throw new Error(`Failed to load case ${caseId}: ${res.status}`);
  return (await res.json()) as CaseDetailResponse;
}

export async function createPlan(caseId: string, role: Role): Promise<ResolutionPlan> {
  const res = await fetch(`/api/cases/${encodeURIComponent(caseId)}/plan`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ role }),
  });
  if (!res.ok) throw new Error(`Plan failed: ${res.status}`);
  return (await res.json()) as ResolutionPlan;
}

export async function applyPlan(
  planId: string,
  idempotencyKey: string,
  injectFaultStep: number | null,
): Promise<ApplyResult> {
  const res = await fetch(`/api/plans/${encodeURIComponent(planId)}/apply`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      idempotency_key: idempotencyKey,
      inject_fault_step: injectFaultStep,
    }),
  });
  if (!res.ok) throw new Error(`Apply failed: ${res.status}`);
  return (await res.json()) as ApplyResult;
}

export async function fetchTelemetry(): Promise<TelemetryResponse> {
  const res = await fetch("/api/telemetry");
  if (!res.ok) throw new Error(`Telemetry failed: ${res.status}`);
  return (await res.json()) as TelemetryResponse;
}

export async function fetchSnapshot(): Promise<SystemSnapshot> {
  const res = await fetch("/api/systems/snapshot");
  if (!res.ok) throw new Error(`Snapshot failed: ${res.status}`);
  return (await res.json()) as SystemSnapshot;
}

export async function resetDemo(): Promise<void> {
  const res = await fetch("/api/reset", { method: "POST" });
  if (!res.ok) throw new Error(`Reset failed: ${res.status}`);
}

export function streamCaseTimeline(
  caseId: string,
  role: Role,
  handlers: {
    onEvent: (event: TimelineEvent) => void;
    onPlan: (plan: ResolutionPlan) => void;
    onDone: () => void;
    onError: (err: string) => void;
  },
): () => void {
  const url = `/api/cases/${encodeURIComponent(caseId)}/stream?role=${encodeURIComponent(role)}`;
  const es = new EventSource(url);

  es.addEventListener("stage", (ev) => {
    try {
      const data = JSON.parse((ev as MessageEvent).data) as TimelineEvent;
      handlers.onEvent(data);
    } catch {
      handlers.onError("Malformed stream payload");
    }
  });

  es.addEventListener("plan", (ev) => {
    try {
      const data = JSON.parse((ev as MessageEvent).data) as {
        stage: string;
        status: string;
        message: string;
        plan: ResolutionPlan;
      };
      handlers.onEvent({ stage: data.stage, status: data.status, message: data.message });
      handlers.onPlan(data.plan);
    } catch {
      handlers.onError("Malformed plan payload");
    }
  });

  es.addEventListener("done", () => {
    es.close();
    handlers.onDone();
  });

  es.onerror = () => {
    es.close();
    handlers.onError("Timeline stream disconnected");
  };

  return () => es.close();
}
