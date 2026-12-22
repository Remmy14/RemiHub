import type { ManualRelease } from "./api/agentApi";

export type StageStatus = "pending" | "active" | "succeeded" | "failed" | "blocked";
export type ReleaseStage = {
  key: string;
  label: string;
  status: StageStatus;
  summary: string;
  duration: string | null;
  findings: string[];
  failure: string | null;
};

const stageDefinitions = [
  { key: "validation", label: "Validation", evidence: "validation_evidence" },
  { key: "qa", label: "QA", evidence: "qa_evidence" },
  { key: "review", label: "Review", evidence: "review_evidence" },
  { key: "authorization", label: "Production Authorization", evidence: null },
  { key: "production", label: "Production", evidence: "production_evidence" },
  { key: "github", label: "GitHub Sync", evidence: "github_sync_evidence" },
] as const;

const stateStage: Record<string, number> = {
  validation_queued: 0, validating: 0, validation_failed: 0,
  qa_queued: 1, qa_deploying: 1, qa_failed: 1, qa_ready: 1,
  review_queued: 2, reviewing: 2, review_failed: 2,
  review_blocked: 2, review_approved: 2,
  awaiting_production_authorization: 3,
  production_queued: 4, production_deploying: 4, production_failed: 4,
  completed: 5,
};

function record(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, unknown> : null;
}

function readable(value: unknown): string | null {
  if (typeof value === "string") return value.trim() || null;
  if (typeof value === "number" && Number.isFinite(value)) return String(value);
  return null;
}

function firstText(source: Record<string, unknown> | null, keys: string[]): string | null {
  for (const key of keys) {
    const value = readable(source?.[key]);
    if (value) return value;
  }
  return null;
}

export function formatReleaseTime(value: unknown): string | null {
  const text = readable(value);
  if (!text) return null;
  const time = Date.parse(text);
  return Number.isFinite(time) ? new Date(time).toLocaleString() : text;
}

function timestamp(value: unknown): number | null {
  const text = readable(value);
  if (!text) return null;
  const time = Date.parse(text);
  return Number.isFinite(time) ? time : null;
}

function evidenceDuration(evidence: Record<string, unknown> | null): string | null {
  const start = timestamp(evidence?.started_at ?? evidence?.start_time);
  const end = timestamp(evidence?.completed_at ?? evidence?.finished_at ?? evidence?.ended_at);
  if (start === null || end === null || end < start) return null;
  const seconds = Math.round((end - start) / 1000);
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}

function evidenceFindings(evidence: Record<string, unknown> | null): string[] {
  const findings = evidence?.findings ?? record(evidence?.review)?.findings;
  if (!Array.isArray(findings)) return [];
  return findings.map((finding) => readable(finding) ??
    firstText(record(finding), ["summary", "message", "description", "title", "detail"]))
    .filter((finding): finding is string => finding !== null);
}

function evidenceFailure(evidence: Record<string, unknown> | null): string | null {
  const failure = evidence?.failure;
  return readable(failure) ??
    firstText(record(failure), ["message", "reason", "detail", "error", "failure_class"]) ??
    firstText(evidence, ["failure_reason", "error_message", "error", "reason"]);
}

export function releaseStages(release: ManualRelease): ReleaseStage[] {
  const position = stateStage[release.state];
  return stageDefinitions.map((stage, index) => {
    const evidence = stage.evidence ? record(release[stage.evidence]) : null;
    const evidenceStatus = firstText(evidence, ["status"]);
    let status: StageStatus = "pending";
    if (stage.key === "authorization") {
      const approved = (release.authorizations ?? []).some((item) =>
        ["approve", "approved", "authorize", "authorized"].includes(String(item.decision).toLowerCase()));
      if (approved || (position !== undefined && position > index)) status = "succeeded";
      else if (position === index) status = "active";
    } else if (position !== undefined && position > index) status = "succeeded";
    else if (position === index && !(release.state === "completed" && stage.key === "github")) {
      status = release.state === "qa_ready" && stage.key === "qa" ? "succeeded"
        : release.state === "review_approved" && stage.key === "review" ? "succeeded"
        : release.state.endsWith("_failed") ? "failed"
        : release.state === "review_blocked" ? "blocked"
        : "active";
    } else if (evidenceStatus === "failed" || evidenceStatus === "error") status = "failed";
    else if (evidenceStatus === "succeeded" || evidenceStatus === "completed") status = "succeeded";
    const failure = status === "failed" || status === "blocked" ? evidenceFailure(evidence) : null;
    const findings = stage.key === "review" ? evidenceFindings(evidence) : [];
    const summary = stage.key === "authorization"
      ? status === "succeeded" ? "Production authorization recorded"
        : status === "active" ? "Awaiting a separate production decision" : "Awaiting review approval"
      : firstText(evidence, ["summary", "message", "description"]) ??
        (stage.key === "github" && release.state === "completed" && !evidence
          ? "No sync evidence recorded" : status === "succeeded" ? "Stage completed" : status === "active" ? "In progress"
          : status === "failed" ? "Stage failed" : status === "blocked" ? "Corrections requested"
            : "Not started");
    return { key: stage.key, label: stage.label, status, summary,
      duration: evidenceDuration(evidence), findings, failure };
  });
}

export function releaseTone(state: string): "success" | "danger" | "warning" | "active" | "neutral" {
  if (state === "completed") return "success";
  if (state.endsWith("_failed")) return "danger";
  if (state === "review_blocked" || state === "awaiting_production_authorization") return "warning";
  if (state === "cancelled") return "neutral";
  return "active";
}

export function chronologicalReleaseEvents(events: Array<Record<string, unknown>>): Array<Record<string, unknown>> {
  return events.map((event, index) => ({ event, index }))
    .sort((a, b) => {
      const left = timestamp(a.event.created_at ?? a.event.occurred_at);
      const right = timestamp(b.event.created_at ?? b.event.occurred_at);
      if (left === null && right === null) return a.index - b.index;
      if (left === null) return 1;
      if (right === null) return -1;
      return left - right || a.index - b.index;
    }).map(({ event }) => event);
}

export function releaseEventSummary(event: Record<string, unknown>): string {
  const payload = record(event.payload);
  return firstText(payload, ["summary", "message", "reason", "description", "status"])
    ?? "Event details recorded";
}

export function releaseEventLabel(event: Record<string, unknown>): string {
  return (firstText(event, ["event_type", "type"]) ?? "Release event")
    .replace(/[._-]+/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}
