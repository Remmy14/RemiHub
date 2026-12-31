import { reviewRunStatus } from "./api/agentReview";
import { agentStatusName } from "./agentStatusName";
import AgentReviewerScreen from "./AgentReviewerScreen";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent, ReactNode } from "react";
import { CardUsage, CodexUsageDashboard } from "./CodexUsage";
import AgentStatistics from "./AgentStatistics";
import ManualReleases from "./ManualReleases";
import AgentBacklog from "./AgentBacklog";
import { AgentImagePicker, AgentSavedImages } from "./AgentImages";
import { canChangeImageContext } from "./agentImageFlow";
import { isCurrentAgentCard, selectedAgentCardView } from "./agentCardSelection";
import { confirmBacklogDiscard } from "./backlogFlow";

import {
  addAgentFollowUp,
  agentActionSupportsImages,
  AgentActions,
  createAgentCard,
  getAgentCard,
  listAgentCards,
  performAgentAction,
  reviewRevisionForCard,
} from "./api/agentApi";
import type {
  AgentAction,
  AgentApproval,
  AgentCardDetail,
  AgentCardSummary,
  AgentDeploymentRecovery,
  AgentEvent,
  AgentLatestRun,
  AgentMessage,
  AgentRun,
  CodexSummary,
  ReviewRevision,
} from "./api/agentApi";

const POLL_INTERVAL_MILLIS = 5000;
const CLOSE_CARD_WARNING = "Closing this card will permanently discard its implementation and deployment workspaces, including any uncommitted changes. Card history will be retained.";

const activeStatuses = new Set([
  "planning_queued",
  "planning",
  "implementation_queued",
  "review_queued",
  "reviewing",
  "implementing",
  "deployment_queued",
  "deploying",
]);

const terminalStatuses = new Set([
  "completed",
  "failed",
  "cancelled",
  "closed",
]);

function humanize(value: string | null | undefined): string {
  if (!value?.trim()) {
    return "Unknown";
  }

  return value
    .trim()
    .split(/[_\s-]+/)
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(" ");
}

function scopeLabel(value: string): string {
  switch (value) {
    case "backend":
      return "Backend";
    case "android":
      return "Android";
    case "backend_and_android":
      return "Backend + Android";
    case "auto":
      return "Automatic";
    default:
      return humanize(value);
  }
}

function actionLabel(action: AgentAction): string {
  switch (action) {
    case AgentActions.ADD_FOLLOW_UP:
      return "Send Follow-up";
    case AgentActions.APPROVE_IMPLEMENTATION:
      return "Approve Implementation";
    case AgentActions.APPROVE_DEPLOYMENT:
      return "Approve Deployment";
    case AgentActions.CONTINUE_CORRECTIONS:
      return "Continue Corrections";
    case AgentActions.RETRY:
      return "Retry Failed Run";
    case AgentActions.RETURN_TO_IMPLEMENTATION:
      return "Return to Implementation";
    case AgentActions.RETRY_GITHUB_SYNC:
      return "Retry GitHub Sync";
    case AgentActions.RETRY_REVIEW:
      return "Retry Review";
    case AgentActions.CANCEL:
      return "Cancel Card";
    case AgentActions.CLOSE:
      return "Close Card";
    default:
      return humanize(action);
  }
}

function authorLabel(value: string): string {
  switch (value.toLowerCase()) {
    case "user":
      return "You";
    case "agent":
    case "assistant":
      return "Codex";
    case "worker":
      return "Worker";
    case "system":
      return "RemiHub";
    default:
      return humanize(value);
  }
}

function isDestructiveAction(action: AgentAction): boolean {
  return action === AgentActions.CANCEL || action === AgentActions.CLOSE;
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return "-";
  }

  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }

  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function formatShortId(value: string | null | undefined): string | null {
  if (!value) {
    return null;
  }

  return value.length > 12 ? value.slice(0, 12) : value;
}

function metadataValue(
  metadata: Record<string, unknown>,
  key: string,
): string | null {
  const value = metadata[key];
  if (typeof value === "string" && value.trim()) {
    return value;
  }
  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  return null;
}

function metadataSummary(metadata: Record<string, unknown>): string | null {
  const fields: Array<[string, string]> = [
    ["candidate_commit", "Candidate"],
    ["model", "Model"],
    ["executor", "Executor"],
    ["deployment_manifest", "Manifest"],
    ["signed_apk_sha256", "APK"],
  ];

  const summary = fields
    .map(([key, label]) => {
      const value = metadataValue(metadata, key);
      return value ? `${label}: ${value}` : null;
    })
    .filter(Boolean);

  return summary.length > 0 ? summary.join(" | ") : null;
}

function statusClasses(status: string): string {
  if (status === "failed" || status === "cancelled") {
    return "border-red-200 bg-red-50 text-red-700";
  }
  if (status === "blocked") {
    return "border-amber-200 bg-amber-50 text-amber-800";
  }
  if (status === "completed" || status === "closed" || status === "succeeded" || status === "review_approved") {
    return "border-emerald-200 bg-emerald-50 text-emerald-700";
  }
  if (activeStatuses.has(status) || status === "running" || status === "queued" || status === "claimed") {
    return "border-blue-200 bg-blue-50 text-blue-700";
  }
  if (status === "awaiting_implementation_approval" || status === "review_ready" || status === "awaiting_feedback") {
    return "border-violet-200 bg-violet-50 text-violet-700";
  }
  return "border-slate-200 bg-slate-100 text-slate-700";
}

function StatusChip({ status, phase }: { status: string; phase?: string | null }) {
  return (
    <span
      aria-label={agentStatusName(phase, status)}
      className={`inline-flex max-w-full items-center rounded-full border px-2.5 py-1 text-xs font-bold ${statusClasses(status)}`}
    >
      {humanize(status)}
    </span>
  );
}

function InfoPill({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex max-w-full items-center rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-600">
      {children}
    </span>
  );
}

function ErrorBanner({
  message,
  onDismiss,
}: {
  message: string;
  onDismiss: () => void;
}) {
  return (
    <div className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="font-semibold">{message}</div>
        <button
          className="rounded-md border border-red-200 bg-white px-3 py-1 text-xs font-bold text-red-700 hover:bg-red-50"
          onClick={onDismiss}
          type="button"
        >
          Dismiss
        </button>
      </div>
    </div>
  );
}

function EmptyPanel({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-md border border-dashed border-slate-300 bg-slate-50 px-4 py-6 text-center text-sm font-medium text-slate-500">
      {children}
    </div>
  );
}

function CopyableBlock({
  label,
  text,
  tone = "default",
}: {
  label: string;
  text: string;
  tone?: "default" | "error";
}) {
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };

  return (
    <div
      className={`rounded-md border ${
        tone === "error"
          ? "border-red-200 bg-red-50"
          : "border-slate-200 bg-slate-50"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-inherit px-3 py-2">
        <div className="text-xs font-bold uppercase text-slate-500">{label}</div>
        <button
          className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-bold text-slate-700 hover:bg-slate-100"
          onClick={copy}
          type="button"
        >
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <pre className="max-h-[34rem] overflow-auto whitespace-pre-wrap break-words p-3 text-sm leading-6 text-slate-800">
        {text}
      </pre>
    </div>
  );
}

function CardSummaryRow({
  card,
  usage,
  usageLoaded,
  usageCurrent,
  selected,
  statusFirst = false,
  onSelect,
}: {
  card: AgentCardSummary;
  usage: number | null;
  usageLoaded: boolean;
  usageCurrent: boolean;
  selected: boolean;
  statusFirst?: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      className={`w-full rounded-md border bg-white p-4 text-left shadow-sm transition hover:border-blue-300 ${
        selected ? "border-blue-400 ring-2 ring-blue-100" : "border-slate-200"
      }`}
      onClick={onSelect}
      type="button"
    >
      {statusFirst && (
        <div className="mb-2 whitespace-nowrap">
          <StatusChip status={card.status} phase={card.latest_run?.phase} />
        </div>
      )}
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="break-words text-base font-black text-slate-950">
            {card.title}
          </h2>
          <p className="mt-2 line-clamp-3 text-sm leading-6 text-slate-600">
            {card.description}
          </p>
        </div>
        {!statusFirst && <StatusChip status={card.status} phase={card.latest_run?.phase} />}
      </div>

      <div className="mt-3 flex flex-wrap gap-2">
        <InfoPill>{scopeLabel(card.repository_scope)}</InfoPill>
        <InfoPill>Revision {card.revision}</InfoPill>
        <InfoPill>Updated {formatDateTime(card.updated_at)}</InfoPill>
      </div>
      <div className="mt-2 text-xs font-semibold text-slate-600">
        Codex tokens ({usageCurrent ? "shown summary period" : "last loaded summary"}): {usageLoaded ? usage == null ? "Unavailable" : new Intl.NumberFormat().format(usage) : "Loading…"}
      </div>

      {card.latest_run && (
        <div className="mt-3 rounded-md bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-600">
          {humanize(card.latest_run.phase)} / {humanize(card.latest_run.status)} / attempt{" "}
          {card.latest_run.attempt_count}
        </div>
      )}

      {card.blocked_reason && (
        <div className="mt-2 text-sm font-semibold text-amber-800">
          Blocked: {card.blocked_reason}
        </div>
      )}

      {card.latest_run?.error_message && (
        <div className="mt-2 line-clamp-2 text-sm font-semibold text-red-700">
          {card.latest_run.error_message}
        </div>
      )}
    </button>
  );
}

function CardList({
  cards,
  usageSummary,
  usageCurrent,
  selectedId,
  onSelect,
}: {
  cards: AgentCardSummary[];
  usageSummary: CodexSummary | null;
  usageCurrent: boolean;
  selectedId: string | null;
  onSelect: (cardId: string) => void;
}) {
  const activeCards = cards.filter((card) => !terminalStatuses.has(card.status));
  const historicalCards = cards.filter((card) => terminalStatuses.has(card.status));

  if (cards.length === 0) {
    return <EmptyPanel>No Agent cards are visible for this filter.</EmptyPanel>;
  }

  return (
    <div className="space-y-5">
      <section>
        <div className="mb-2 flex items-center justify-between">
          <h2 className="text-sm font-black uppercase text-slate-500">
            Active Work
          </h2>
          <span className="text-xs font-bold text-slate-500">
            {activeCards.length}
          </span>
        </div>
        <div className="space-y-3">
          {activeCards.length === 0 ? (
            <EmptyPanel>No active Agent cards.</EmptyPanel>
          ) : (
            activeCards.map((card) => (
              <CardSummaryRow
                card={card}
                statusFirst
                usage={usageSummary?.token_accounting.by_card.find((item) => item.card_id === card.id)?.total_tokens ?? null}
                usageLoaded={usageSummary !== null}
                usageCurrent={usageCurrent}
                key={card.id}
                onSelect={() => onSelect(card.id)}
                selected={selectedId === card.id}
              />
            ))
          )}
        </div>
      </section>

      {historicalCards.length > 0 && (
        <section>
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-sm font-black uppercase text-slate-500">
              History
            </h2>
            <span className="text-xs font-bold text-slate-500">
              {historicalCards.length}
            </span>
          </div>
          <div className="space-y-3">
            {historicalCards.map((card) => (
              <CardSummaryRow
                card={card}
                statusFirst
                usage={usageSummary?.token_accounting.by_card.find((item) => item.card_id === card.id)?.total_tokens ?? null}
                usageLoaded={usageSummary !== null}
                usageCurrent={usageCurrent}
                key={card.id}
                onSelect={() => onSelect(card.id)}
                selected={selectedId === card.id}
              />
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

function CreateCardForm({
  disabled,
  onCreate,
  onCancel,
}: {
  disabled: boolean;
  onCreate: (title: string, description: string, images: File[]) => Promise<boolean>;
  onCancel: () => void;
}) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [images, setImages] = useState<File[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [checkingImages, setCheckingImages] = useState(false);
  const [submitError, setSubmitError] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const cleanTitle = title.trim();
    const cleanDescription = description.trim();
    if (!cleanTitle || !cleanDescription) {
      return;
    }
    if (disabled || submitting || checkingImages) return;
    setSubmitting(true); setSubmitError(false);
    const success = await onCreate(cleanTitle, cleanDescription, images);
    setSubmitting(false);
    if (success) { setTitle(""); setDescription(""); setImages([]); onCancel(); }
    else setSubmitError(true);
  };

  return (
    <form
      className="w-full rounded-md border border-slate-200 bg-white p-4 shadow-sm"
      onSubmit={(event) => { void submit(event); }}
    >
      <div className="mb-3 flex items-center justify-between gap-3">
        <h2 className="text-sm font-black uppercase text-slate-500">
          New Agent Card
        </h2>
        <button
          className="text-sm font-bold text-slate-500 hover:text-slate-900"
          onClick={onCancel}
          type="button"
        >
          Cancel
        </button>
      </div>
      <label className="block">
        <span className="text-sm font-semibold text-slate-700">Title</span>
        <input
          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-base outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
          maxLength={160}
          onChange={(event) => setTitle(event.target.value)}
          required
          type="text"
          value={title}
        />
      </label>
      <label className="mt-3 block">
        <span className="text-sm font-semibold text-slate-700">
          Request
        </span>
        <textarea
          className="mt-1 min-h-40 w-full rounded-md border border-slate-300 px-3 py-2 text-base outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
          maxLength={20000}
          onChange={(event) => setDescription(event.target.value)}
          required
          value={description}
        />
      </label>
      <AgentImagePicker files={images} onChange={setImages} onCheckingChange={setCheckingImages} disabled={disabled || submitting} />
      {submitError && <p role="alert" className="mt-2 text-sm text-red-700">Card upload failed. Your request and images are still here; review the error and retry.</p>}
      <button
        className="mt-3 w-full rounded-md bg-blue-600 px-4 py-2 text-sm font-bold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-400"
        disabled={disabled || submitting || checkingImages || !title.trim() || !description.trim()}
        type="submit"
      >
        {submitting ? "Creating card…" : "Create Card"}
      </button>
    </form>
  );
}

function ActionPanel({
  card,
  actionInProgress,
  onAction,
}: {
  card: AgentCardDetail;
  actionInProgress: AgentAction | "create" | null;
  onAction: (action: AgentAction, notes?: string | null, revision?: ReviewRevision, images?: File[]) => Promise<boolean>;
}) {
  const actions = card.allowed_actions.filter(
    (action) => action !== AgentActions.ADD_FOLLOW_UP,
  );
  const [pendingAction, setPendingAction] = useState<AgentAction | null>(null);
  const [notes, setNotes] = useState("");
  const [images, setImages] = useState<File[]>([]);
  const [checkingImages, setCheckingImages] = useState(false);
  const [submitError, setSubmitError] = useState(false);
  const [decisions, setDecisions] = useState<Record<number, boolean>>({});
  const latestReview = card.runs.find((run) => run.id === card.latest_run?.id);
  const evidence = latestReview?.independent_review;
  const findings = Array.isArray(evidence?.findings) ? evidence.findings : [];
  const requestingRevision = pendingAction === AgentActions.CONTINUE_CORRECTIONS;
  const humanAcceptanceCorrection = requestingRevision && card.status === "review_ready" &&
    (evidence?.decision ?? evidence?.verdict) === "approve";
  const revisionRequest = reviewRevisionForCard(card, decisions, notes);
  const revisionReady = revisionRequest !== null;

  if (actions.length === 0) {
    return null;
  }

  const confirm = async () => {
    if (!pendingAction) {
      return;
    }

    if (
      pendingAction === AgentActions.RETURN_TO_IMPLEMENTATION &&
      !notes.trim()
    ) {
      return;
    }

    if (requestingRevision && !revisionReady) return;
    if (checkingImages || (images.length && !notes.trim())) return;
    setSubmitError(false);
    const success = await onAction(pendingAction, notes, requestingRevision ? revisionRequest! : undefined, images);
    if (success) { setNotes(""); setImages([]); setPendingAction(null); }
    else setSubmitError(true);
  };

  return (
    <section className="rounded-md border border-slate-200 bg-white p-4 shadow-sm">
      <h2 className="text-sm font-black uppercase text-slate-500">
        Available Actions
      </h2>
      <div className="mt-3 flex flex-wrap gap-2">
        {actions.map((action) => (
          <button
            className={`rounded-md px-3 py-2 text-sm font-bold disabled:cursor-not-allowed disabled:bg-slate-300 disabled:text-slate-500 ${
              isDestructiveAction(action)
                ? "border border-red-200 bg-white text-red-700 hover:bg-red-50"
                : "bg-blue-600 text-white hover:bg-blue-700"
            }`}
            disabled={!canChangeImageContext(checkingImages, actionInProgress !== null)}
            key={action}
            onClick={() => {
              if (!canChangeImageContext(checkingImages, actionInProgress !== null)) return;
              setPendingAction(action); setDecisions({}); setNotes(""); setImages([]); setSubmitError(false);
            }}
            type="button"
          >
            {actionInProgress === action ? "Submitting..." : action === AgentActions.CONTINUE_CORRECTIONS && card.status === "review_ready"
              ? "Request Implementation Corrections"
              : action === AgentActions.APPROVE_DEPLOYMENT && card.qa_candidate_owned
                ? "Authorize Production Deployment" : actionLabel(action)}
          </button>
        ))}
      </div>

      {pendingAction && (
        <div className="mt-4 rounded-md border border-slate-200 bg-slate-50 p-3">
          <div className="text-sm font-bold text-slate-900">
            {humanAcceptanceCorrection ? "Request Implementation Corrections" : actionLabel(pendingAction)}
          </div>
          <p className="mt-1 text-sm text-slate-600">
            {pendingAction === AgentActions.CLOSE
              ? CLOSE_CARD_WARNING
              : pendingAction === AgentActions.RETURN_TO_IMPLEMENTATION
              ? "Explain what failed and how to correct it. A new implementation revision will require fresh deployment approval."
              : pendingAction === AgentActions.RETRY_REVIEW
              ? "Retry the same frozen candidate. This does not consume a correction cycle. Previous execution errors remain in history; deployment still requires an independent approval and separate human approval."
              : humanAcceptanceCorrection
              ? "Describe what you want changed after testing the QA candidate. This sends the same card back through implementation, trusted validation, QA deployment and independent review. Previous approval evidence is invalidated."
              : "Review the current card state before confirming this lifecycle action."}
          </p>
          {requestingRevision && <div className="mt-3 space-y-3">
            <p>Continue implementation corrections for blocking findings. Non-blocking observations remain in review history. Explain any excluded blockers in the notes.</p>
            {findings.map((raw, index) => {
              const finding = raw as Record<string, unknown>;
              if (finding.blocking === false || finding.kind === "advisory") return null;
              return <label className="block" key={`${latestReview?.id}-${index}`}>
                <input type="checkbox" checked={decisions[index] !== false}
                  onChange={(event) => setDecisions({ ...decisions, [index]: event.target.checked })} />
                <span className="whitespace-pre-wrap"> {String(finding.file ?? finding.path ?? "")} — {String(finding.issue ?? finding.description ?? "")}<br />{String(finding.required_change ?? finding.correction ?? "")}</span>
              </label>;
            })}
          </div>}
          <textarea
            className="mt-3 min-h-24 w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
            maxLength={
              pendingAction === AgentActions.RETURN_TO_IMPLEMENTATION
                ? 20000
                : 2000
            }
            onChange={(event) => setNotes(event.target.value)}
            placeholder={
              pendingAction === AgentActions.RETURN_TO_IMPLEMENTATION
                ? "Required: describe the fix the implementer should make"
                : humanAcceptanceCorrection ? "Required: describe the changes you want made"
                : requestingRevision ? "Explain excluded findings, if any" : "Notes (optional)"
            }
            value={notes}
          />
          {agentActionSupportsImages(pendingAction) &&
            <AgentImagePicker files={images} onChange={setImages} onCheckingChange={setCheckingImages} disabled={actionInProgress !== null} />}
          {images.length > 0 && !notes.trim() && <p role="alert" className="mt-2 text-sm text-red-700">Add written instructions or notes with the images.</p>}
          {submitError && <p role="alert" className="mt-2 text-sm text-red-700">Action failed. Your notes and images are still here; review the error and retry.</p>}
          <div className="mt-3 flex flex-wrap justify-end gap-2">
            <button
              className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-bold text-slate-700 hover:bg-slate-100"
              disabled={!canChangeImageContext(checkingImages, actionInProgress !== null)}
              onClick={() => { if (canChangeImageContext(checkingImages, actionInProgress !== null)) setPendingAction(null); }}
              type="button"
            >
              Back
            </button>
            <button
              className="rounded-md bg-slate-950 px-3 py-2 text-sm font-bold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-400"
              disabled={
                actionInProgress !== null || checkingImages ||
                (requestingRevision && !revisionReady) ||
                (
                  pendingAction === AgentActions.RETURN_TO_IMPLEMENTATION &&
                  !notes.trim()
                ) || (images.length > 0 && !notes.trim())
              }
              onClick={() => { void confirm(); }}
              type="button"
            >
              Confirm
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

function FollowUpComposer({
  disabled,
  onSend,
}: {
  disabled: boolean;
  onSend: (content: string, images: File[]) => Promise<boolean>;
}) {
  const [content, setContent] = useState("");
  const [images, setImages] = useState<File[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [checkingImages, setCheckingImages] = useState(false);
  const [submitError, setSubmitError] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const cleanContent = content.trim();
    if (!cleanContent) {
      return;
    }
    if (disabled || submitting || checkingImages) return;
    setSubmitting(true); setSubmitError(false);
    const success = await onSend(cleanContent, images);
    setSubmitting(false);
    if (success) { setContent(""); setImages([]); }
    else setSubmitError(true);
  };

  return (
    <form
      className="rounded-md border border-slate-200 bg-white p-4 shadow-sm"
      onSubmit={(event) => { void submit(event); }}
    >
      <h2 className="text-sm font-black uppercase text-slate-500">
        Send Follow-up
      </h2>
      <textarea
        className="mt-3 min-h-32 w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
        disabled={disabled}
        maxLength={20000}
        onChange={(event) => setContent(event.target.value)}
        value={content}
      />
      <AgentImagePicker files={images} onChange={setImages} onCheckingChange={setCheckingImages} disabled={disabled || submitting} />
      {submitError && <p role="alert" className="mt-2 text-sm text-red-700">Follow-up failed. Your message and images are still here; review the error and retry.</p>}
      <button
        className="mt-3 rounded-md bg-blue-600 px-4 py-2 text-sm font-bold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-400"
        disabled={disabled || submitting || checkingImages || !content.trim()}
        type="submit"
      >
        {submitting ? "Sending…" : "Send"}
      </button>
    </form>
  );
}

function CardToolbar({
  card,
  actionInProgress,
  isLoadingCard,
  isCreateFormOpen,
  onClose,
  onNewCard,
  onRefresh,
}: {
  card: AgentCardDetail | null;
  actionInProgress: AgentAction | "create" | null;
  isLoadingCard: boolean;
  isCreateFormOpen: boolean;
  onClose: (notes: string) => void;
  onNewCard: () => void;
  onRefresh: () => void;
}) {
  const [confirmingClose, setConfirmingClose] = useState(false);
  const [notes, setNotes] = useState("");
  const canClose = card?.allowed_actions.includes(AgentActions.CLOSE) === true;
  const closeDisabled = !canClose || isLoadingCard || actionInProgress !== null;

  return (
    <div className="mb-4">
      <div className="flex items-center gap-2 overflow-x-auto whitespace-nowrap">
        <div className="ml-auto flex shrink-0 items-center gap-2">
          {canClose && (
            <button
              className="shrink-0 rounded-md border border-red-200 bg-white px-3 py-2 text-sm font-bold text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:border-slate-300 disabled:bg-slate-100 disabled:text-slate-500"
              disabled={closeDisabled}
              onClick={() => { setNotes(""); setConfirmingClose(true); }}
              type="button"
            >
              {actionInProgress === AgentActions.CLOSE ? "Submitting..." : "Close Card"}
            </button>
          )}
          <button
            className="rounded-md bg-slate-950 px-4 py-2 text-sm font-bold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-400"
            disabled={isCreateFormOpen || actionInProgress !== null}
            onClick={onNewCard}
            type="button"
          >
            New Card
          </button>
          <button
            className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-bold text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:bg-slate-100 disabled:text-slate-400"
            disabled={!card || isLoadingCard || actionInProgress !== null}
            onClick={onRefresh}
            type="button"
          >
            Refresh Card
          </button>
        </div>
      </div>

      {confirmingClose && (
        <div className="mt-4 rounded-md border border-slate-200 bg-slate-50 p-3">
          <div className="text-sm font-bold text-slate-900">Close Card</div>
          <p className="mt-1 text-sm text-slate-600">{CLOSE_CARD_WARNING}</p>
          <textarea
            aria-label="Close Card notes"
            className="mt-3 min-h-24 w-full rounded-md border border-slate-300 px-3 py-2 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
            maxLength={2000}
            onChange={(event) => setNotes(event.target.value)}
            placeholder="Notes (optional)"
            value={notes}
          />
          <div className="mt-3 flex flex-wrap justify-end gap-2">
            <button
              className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-bold text-slate-700 hover:bg-slate-100"
              disabled={actionInProgress !== null}
              onClick={() => setConfirmingClose(false)}
              type="button"
            >
              Back
            </button>
            <button
              className="rounded-md bg-slate-950 px-3 py-2 text-sm font-bold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-400"
              disabled={closeDisabled}
              onClick={() => {
                if (!canClose || isLoadingCard || actionInProgress !== null) return;
                onClose(notes);
                setConfirmingClose(false);
              }}
              type="button"
            >
              Confirm
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function DetailHeader({ card }: { card: AgentCardDetail }) {
  return (
    <section className="rounded-md border border-blue-100 bg-blue-50 p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="break-words text-2xl font-black text-slate-950">
            {card.title}
          </h1>
          <div className="mt-3 flex flex-wrap gap-2">
            <StatusChip status={card.status} phase={card.latest_run?.phase} />
            <InfoPill>{scopeLabel(card.repository_scope)}</InfoPill>
            <InfoPill>Revision {card.revision}</InfoPill>
            {card.feature_branch && (
              <InfoPill>{formatShortId(card.feature_branch)}</InfoPill>
            )}
          </div>
        </div>
        <div className="text-right text-xs font-semibold text-slate-600">
          <div>Created {formatDateTime(card.created_at)}</div>
          <div>Updated {formatDateTime(card.updated_at)}</div>
        </div>
      </div>

      {card.qa_candidate_owned && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-md border border-emerald-200 bg-white p-3">
          <div className="text-sm text-slate-700">
            <div className="font-bold text-emerald-900">Current QA candidate</div>
            <div className="font-mono text-xs">{card.qa_candidate_commit ?? "QA deployment in progress"}</div>
            {card.status === "review_ready" && <div className="mt-1">You can test this candidate before authorizing production. This optional check does not add an approval step.</div>}
          </div>
          {card.qa_portal_url && <a href={card.qa_portal_url} target="_blank" rel="noopener noreferrer" className="rounded bg-emerald-700 px-3 py-2 text-sm font-bold text-white">Open QA Portal</a>}
        </div>
      )}
      {card.blocked_reason && (
        <div className="mt-4 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm font-semibold text-amber-900">
          Blocked: {card.blocked_reason}
        </div>
      )}
    </section>
  );
}

function LatestRunCard({ run }: { run: AgentLatestRun }) {
  return (
    <section className="rounded-md border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-black uppercase text-slate-500">
          Latest Run
        </h2>
        <StatusChip status={reviewRunStatus(run)} />
      </div>
      <div className="mt-3 grid gap-3 text-sm md:grid-cols-4">
        <Metric label="Phase" value={humanize(run.phase)} />
        <Metric label="Revision" value={run.card_revision} />
        <Metric label="Attempt" value={run.attempt_count} />
        <Metric label="Updated" value={formatDateTime(run.updated_at)} />
      </div>
      {run.blocked_reason && (
        <div className="mt-3 text-sm font-semibold text-amber-800">
          Blocked: {run.blocked_reason}
        </div>
      )}
      {run.error_message && (
        <div className="mt-3">
          <CopyableBlock label="Run Error" text={run.error_message} tone="error" />
        </div>
      )}
    </section>
  );
}

function DeploymentRecoveryCard({
  recovery,
}: {
  recovery: AgentDeploymentRecovery;
}) {
  return (
    <section className="rounded-md border border-amber-200 bg-amber-50 p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-black uppercase text-amber-900">
          Deployment Recovery
        </h2>
        <StatusChip status={recovery.github_sync_status} />
      </div>
      <div className="mt-3 grid gap-3 text-sm md:grid-cols-3">
        <Metric label="Retryable" value={recovery.retryable ? "Yes" : "No"} />
        <Metric
          label="Production Deployed"
          value={recovery.production_deployed ? "Yes" : "No"}
        />
        <Metric
          label="Deployment Run"
          value={formatShortId(recovery.deployment_run_id) ?? "-"}
        />
      </div>
      {recovery.candidate_commit && (
        <div className="mt-3 text-sm font-semibold text-amber-900">
          Candidate: {recovery.candidate_commit}
        </div>
      )}
      {recovery.blocker_code && (
        <div className="mt-2 text-sm font-semibold text-amber-900">
          Blocker: {humanize(recovery.blocker_code)}
        </div>
      )}
      {recovery.last_error && (
        <div className="mt-3">
          <CopyableBlock label="Recovery Error" text={recovery.last_error} tone="error" />
        </div>
      )}
    </section>
  );
}

function Metric({
  label,
  value,
}: {
  label: string;
  value: ReactNode;
}) {
  return (
    <div className="rounded-md bg-slate-50 px-3 py-2">
      <div className="text-xs font-bold uppercase text-slate-500">{label}</div>
      <div className="mt-1 break-words text-sm font-semibold text-slate-900">
        {value}
      </div>
    </div>
  );
}

function MessageCard({ message }: { message: AgentMessage }) {
  return (
    <article className="rounded-md border border-slate-200 bg-white p-4 shadow-sm">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="font-bold text-slate-900">
          {authorLabel(message.author_type)}
        </div>
        <div className="text-xs font-semibold text-slate-500">
          {formatDateTime(message.created_at)}
        </div>
      </div>
      <CopyableBlock label="Message" text={message.content} />
      <AgentSavedImages attachments={message.attachments} />
    </article>
  );
}

function IndependentReviewProgress({ run }: { run: AgentRun }) {
  const review = run.independent_review;
  const failures = run.result_metadata.review_executions;
  const findings = Array.isArray(review?.findings) ? review.findings : [];
  return (
    <div className="mt-3 space-y-3 rounded-md border border-blue-100 bg-blue-50 p-3">
      <h4 className="font-bold">{humanize(reviewRunStatus(run))}</h4>
      {review && <>
        <p className="text-sm">Review {String(review.review_attempt ?? "-")}{typeof review.correction_allowance === "number" && <> · Automatic corrections remaining: {Math.max(0, review.correction_allowance - Number(review.review_attempt ?? 1) + 1)}</>}</p>
        <p className="text-xs">Model: {String(review.actual_model ?? review.configured_model ?? "Not reported")} · Reasoning: {String(review.reasoning_effort ?? "Default / not reported")}</p>
        {typeof review.summary === "string" && <p className="whitespace-pre-wrap text-sm">{review.summary}</p>}
        {findings.map((value, index) => {
          if (!value || typeof value !== "object") return null;
          const finding = value as Record<string, unknown>;
          const blocking = finding.blocking === true || (finding.blocking !== false && finding.kind !== "advisory");
          const issue = String(finding.issue ?? finding.description ?? "");
          const change = finding.required_change ?? finding.correction;
          return <CopyableBlock key={index} label={(blocking ? "Blocking" : "Observation") + ": " + String(finding.file ?? finding.path ?? "")}
            text={issue + (change ? "\nRequired change: " + String(change) : "")} />;
        })}
        {reviewRunStatus(run) === "review_approved" && <p className="text-sm">Worker finished successfully; reviewer approved the implementation. Human deployment approval is still required.</p>}
        {["changes_requested", "automatic_corrections_paused"].includes(reviewRunStatus(run)) && <p className="text-sm">Worker finished successfully; the implementation requires corrections.</p>}
        {reviewRunStatus(run) === "operator_decision_required" && <p className="text-sm">The reviewer found a blocker that requires an operator scope decision. No implementation correction was queued.</p>}
      </>}
      {run.error_message && <p className="whitespace-pre-wrap text-sm">Execution error: {run.error_message}</p>}
      {Array.isArray(failures) && failures.map((raw, index) => {
        const failure = raw as Record<string, unknown>;
        return <p className="text-sm" key={index}>Execution {String(failure.attempt_count)} failed: {String(failure.error)}. The frozen candidate was preserved for retry.</p>;
      })}
    </div>
  );
}

function RunCard({ run }: { run: AgentRun }) {
  const metadata = metadataSummary(run.result_metadata);

  return (
    <article className="rounded-md border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="font-bold text-slate-900">{humanize(run.phase)}</h3>
          <div className="mt-1 text-xs font-semibold text-slate-500">
            Revision {run.card_revision} / attempt {run.attempt_count}
          </div>
        </div>
        <StatusChip status={reviewRunStatus(run)} />
      </div>

      <div className="mt-3 grid gap-3 text-sm md:grid-cols-4">
        <Metric label="Worker" value={run.worker_id || "-"} />
        <Metric label="Started" value={formatDateTime(run.started_at)} />
        <Metric label="Finished" value={formatDateTime(run.finished_at)} />
        <Metric label="Updated" value={formatDateTime(run.updated_at)} />
      </div>

      {run.blocked_reason && (
        <div className="mt-3 text-sm font-semibold text-amber-800">
          Blocked: {run.blocked_reason}
        </div>
      )}
      {run.error_message && (
        <div className="mt-3">
          <CopyableBlock label="Run Error" text={run.error_message} tone="error" />
        </div>
      )}
      {run.phase === "review" && <IndependentReviewProgress run={run} />}
      {metadata && (
        <div className="mt-3 rounded-md bg-slate-50 px-3 py-2 text-sm font-semibold text-slate-600">
          {metadata}
        </div>
      )}
    </article>
  );
}

function ApprovalCard({ approval }: { approval: AgentApproval }) {
  return (
    <article className="rounded-md border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="font-bold text-slate-900">
          {humanize(approval.approval_type)}: {humanize(approval.decision)}
        </div>
        <div className="text-xs font-semibold text-slate-500">
          {formatDateTime(approval.created_at)}
        </div>
      </div>
      <div className="mt-1 text-xs font-semibold text-slate-500">
        Revision {approval.card_revision}
      </div>
      {approval.notes && (
        <div className="mt-3">
          <CopyableBlock label="Approval Notes" text={approval.notes} />
        </div>
      )}
    </article>
  );
}

function EventRow({ event }: { event: AgentEvent }) {
  return (
    <div className="rounded-md border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="font-semibold text-slate-900">
          {humanize(event.event_type)}
        </div>
        <div className="text-xs font-semibold text-slate-500">
          {authorLabel(event.actor_type)} / {formatDateTime(event.created_at)}
        </div>
      </div>
    </div>
  );
}

function Section({
  count,
  title,
  children,
}: {
  count?: number;
  title: string;
  children: ReactNode;
}) {
  return (
    <section>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-black text-slate-950">{title}</h2>
        {typeof count === "number" && <InfoPill>{count}</InfoPill>}
      </div>
      {children}
    </section>
  );
}

function CardDetail({
  actionInProgress,
  card,
  usageSummary,
  usageCurrent,
  isLoading,
  onAction,
  onBack,
  onUsageRefresh,
  onSendFollowUp,
}: {
  actionInProgress: AgentAction | "create" | null;
  card: AgentCardDetail;
  usageSummary: CodexSummary | null;
  usageCurrent: boolean;
  isLoading: boolean;
  onAction: (action: AgentAction, notes?: string | null, revision?: ReviewRevision, images?: File[]) => Promise<boolean>;
  onBack: () => void;
  onUsageRefresh: () => void;
  onSendFollowUp: (content: string, images: File[]) => Promise<boolean>;
}) {
  return (
    <div className="space-y-5">
      <button
        className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-bold text-slate-700 hover:bg-slate-100 lg:hidden"
        onClick={onBack}
        type="button"
      >
        Back to cards
      </button>

      {(isLoading || actionInProgress !== null) && (
        <div className="h-1 overflow-hidden rounded-full bg-slate-200">
          <div className="h-full w-1/2 animate-pulse rounded-full bg-blue-500" />
        </div>
      )}

      <DetailHeader card={card} />
      <CardUsage key={card.id} cardId={card.id} summary={usageSummary} summaryCurrent={usageCurrent} onRefresh={onUsageRefresh} />

      <Section count={card.messages.length} title="Conversation">
        <div className="space-y-3">
          {card.messages.length === 0 ? (
            <EmptyPanel>No messages have been recorded yet.</EmptyPanel>
          ) : (
            card.messages.map((message) => (
              <MessageCard key={message.id} message={message} />
            ))
          )}
        </div>
      </Section>

      <ActionPanel
        key={`${card.id}-${card.revision}-${card.latest_run?.id}`}
        actionInProgress={actionInProgress}
        card={card}
        onAction={onAction}
      />

      {card.allowed_actions.includes(AgentActions.ADD_FOLLOW_UP) && (
        <FollowUpComposer
          disabled={actionInProgress !== null}
          onSend={onSendFollowUp}
        />
      )}

      {card.latest_run && <LatestRunCard run={card.latest_run} />}
      {card.deployment_recovery && (
        <DeploymentRecoveryCard recovery={card.deployment_recovery} />
      )}

      <Section count={card.runs.length} title="Run History">
        <div className="space-y-3">
          {card.runs.length === 0 ? (
            <EmptyPanel>No worker runs have been recorded yet.</EmptyPanel>
          ) : (
            [...card.runs]
              .reverse()
              .map((run) => <RunCard key={run.id} run={run} />)
          )}
        </div>
      </Section>

      {card.approvals.length > 0 && (
        <Section count={card.approvals.length} title="Approvals">
          <div className="space-y-3">
            {[...card.approvals]
              .reverse()
              .map((approval) => (
                <ApprovalCard approval={approval} key={approval.id} />
              ))}
          </div>
        </Section>
      )}

      {card.events.length > 0 && (
        <Section count={card.events.length} title="Recent Events">
          <div className="space-y-3">
            {[...card.events]
              .slice(-20)
              .reverse()
              .map((event) => <EventRow event={event} key={event.id} />)}
          </div>
        </Section>
      )}
    </div>
  );
}

function AdminAgentScreen() {
  const [activeTab, setActiveTab] = useState<"cards" | "backlog" | "usage" | "statistics" | "releases">(
    new URLSearchParams(window.location.search).get("tab") === "usage" ? "usage" : "cards",
  );
  const tablistRef = useRef<HTMLDivElement>(null);
  const [scrollToPromotedCard, setScrollToPromotedCard] = useState(false);
  const [backlogDirty, setBacklogDirty] = useState(false);
  const [cards, setCards] = useState<AgentCardSummary[]>([]);
  const [selectedCardId, setSelectedCardId] = useState<string | null>(null);
  const [selectedCard, setSelectedCard] = useState<AgentCardDetail | null>(null);
  // Ignore older card fetches after a selection change, including polling responses.
  const selectedCardIdRef = useRef<string | null>(null);
  const chooseCard = (id: string | null) => {
    selectedCardIdRef.current = id;
    setSelectedCardId(id);
    setSelectedCard(null);
  };
  const [includeClosed, setIncludeClosed] = useState(false);
  const [isLoadingCards, setIsLoadingCards] = useState(true);
  const [isLoadingCard, setIsLoadingCard] = useState(false);
  const [isCreateFormOpen, setIsCreateFormOpen] = useState(false);
  const [actionInProgress, setActionInProgress] = useState<AgentAction | "create" | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [usageSummary, setUsageSummary] = useState<CodexSummary | null>(null);
  const [usageSummaryVersion, setUsageSummaryVersion] = useState(-1);
  const [usageSummaryRefresh, setUsageSummaryRefresh] = useState(0);
  const lastUsageSignature = useRef<string | null>(null);
  const receiveUsageSummary = useCallback((summary: CodexSummary, refreshVersion: number) => {
    setUsageSummary(summary);
    setUsageSummaryVersion(refreshVersion);
  }, []);
  const refreshUsageSummary = useCallback(() => setUsageSummaryRefresh((value) => value + 1), []);

  useLayoutEffect(() => {
    const tablist = tablistRef.current;
    const tab = tablist?.querySelector<HTMLElement>(`#agent-tab-${activeTab}`);
    if (!tablist || !tab) return;
    const listBounds = tablist.getBoundingClientRect();
    const tabBounds = tab.getBoundingClientRect();
    if (tabBounds.left < listBounds.left) tablist.scrollLeft += tabBounds.left - listBounds.left;
    else if (tabBounds.right > listBounds.right) tablist.scrollLeft += tabBounds.right - listBounds.right;
  }, [activeTab]);

  useLayoutEffect(() => {
    if (activeTab === "cards" && scrollToPromotedCard) {
      window.scrollTo(0, 0);
      setScrollToPromotedCard(false);
    }
  }, [activeTab, scrollToPromotedCard]);

  useEffect(() => {
    if (!selectedCard) {
      lastUsageSignature.current = null;
      return;
    }
    const signature = [selectedCard.id, selectedCard.revision, selectedCard.latest_run?.id,
      selectedCard.latest_run?.status, selectedCard.latest_run?.attempt_count].join(":");
    if (lastUsageSignature.current !== signature) {
      lastUsageSignature.current = signature;
      refreshUsageSummary();
    }
  }, [selectedCard, refreshUsageSummary]);

  const selectedSummary = useMemo(
    () => cards.find((card) => card.id === selectedCardId) ?? null,
    [cards, selectedCardId],
  );
  const cardView = selectedAgentCardView(selectedCardId, selectedCard);

  const loadCards = useCallback(
    async (silent = false) => {
      if (!silent) {
        setIsLoadingCards(true);
        setErrorMessage(null);
      }
      try {
        const nextCards = await listAgentCards(includeClosed);
        setCards(nextCards);
      } catch (caught) {
        if (!silent) {
          setErrorMessage(
            caught instanceof Error ? caught.message : "Unable to load Agent cards.",
          );
        }
      } finally {
        if (!silent) {
          setIsLoadingCards(false);
        }
      }
    },
    [includeClosed],
  );

  const loadCard = useCallback(
    async (cardId: string, silent = false) => {
      if (!silent) {
        setIsLoadingCard(true);
        setErrorMessage(null);
      }
      try {
        const nextCard = await getAgentCard(cardId);
        if (isCurrentAgentCard(selectedCardIdRef.current, nextCard.id)) setSelectedCard(nextCard);
      } catch (caught) {
        if (!silent && isCurrentAgentCard(selectedCardIdRef.current, cardId)) {
          setErrorMessage(
            caught instanceof Error ? caught.message : "Unable to load Agent card.",
          );
        }
      } finally {
        if (!silent && isCurrentAgentCard(selectedCardIdRef.current, cardId)) {
          setIsLoadingCard(false);
        }
      }
    },
    [],
  );

  useEffect(() => {
    void loadCards(false);
  }, [loadCards]);

  useEffect(() => {
    const interval = window.setInterval(() => {
      if (actionInProgress === null) {
        void loadCards(true);
        if (selectedCardId) {
          void loadCard(selectedCardId, true);
        }
      }
    }, POLL_INTERVAL_MILLIS);

    return () => window.clearInterval(interval);
  }, [actionInProgress, loadCard, loadCards, selectedCardId]);

  const selectCard = (cardId: string) => {
    if (selectedCardIdRef.current === cardId) return;
    chooseCard(cardId);
    void loadCard(cardId, false);
  };

  const createCard = async (title: string, description: string, images: File[]): Promise<boolean> => {
    setActionInProgress("create");
    setErrorMessage(null);
    try {
      const card = await createAgentCard(title, description, images);
      selectedCardIdRef.current = card.id;
      setSelectedCard(card);
      setSelectedCardId(card.id);
      await loadCards(true);
      return true;
    } catch (caught) {
      setErrorMessage(
        caught instanceof Error ? caught.message : "Unable to create Agent card.",
      );
      return false;
    } finally {
      setActionInProgress(null);
    }
  };

  const sendFollowUp = async (content: string, images: File[]): Promise<boolean> => {
    if (!selectedCard || !isCurrentAgentCard(selectedCardIdRef.current, selectedCard.id)) {
      return false;
    }
    if (!selectedCard.allowed_actions.includes(AgentActions.ADD_FOLLOW_UP)) {
      setErrorMessage("This card is not accepting follow-up messages right now.");
      return false;
    }

    setActionInProgress(AgentActions.ADD_FOLLOW_UP);
    setErrorMessage(null);
    try {
      const card = await addAgentFollowUp(selectedCard.id, content, images);
      if (isCurrentAgentCard(selectedCardIdRef.current, card.id)) setSelectedCard(card);
      await loadCards(true);
      return true;
    } catch (caught) {
      setErrorMessage(
        caught instanceof Error ? caught.message : "Unable to send follow-up.",
      );
      return false;
    } finally {
      setActionInProgress(null);
    }
  };

  const runAction = async (action: AgentAction, notes?: string | null, revision?: ReviewRevision, images: File[] = []): Promise<boolean> => {
    if (!selectedCard || !isCurrentAgentCard(selectedCardIdRef.current, selectedCard.id)) {
      return false;
    }
    if (!selectedCard.allowed_actions.includes(action)) {
      setErrorMessage("That action is no longer available. Refresh the card and try again.");
      return false;
    }

    setActionInProgress(action);
    setErrorMessage(null);
    try {
      const card = await performAgentAction(selectedCard, action, notes, revision, images);
      if (isCurrentAgentCard(selectedCardIdRef.current, card.id)) setSelectedCard(card);
      await loadCards(true);
      return true;
    } catch (caught) {
      setErrorMessage(
        caught instanceof Error ? caught.message : "Agent action failed.",
      );
      return false;
    } finally {
      setActionInProgress(null);
    }
  };

  const onTabKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    const tabs = ["cards", "backlog", "usage", "statistics", "releases"] as const;
    const current = tabs.indexOf(activeTab);
    const next = event.key === "ArrowRight" ? (current + 1) % tabs.length :
      event.key === "ArrowLeft" ? (current + tabs.length - 1) % tabs.length :
        event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 : null;
    if (next === null) return;
    event.preventDefault();
    if (changeTab(tabs[next])) document.getElementById(`agent-tab-${tabs[next]}`)?.focus();
  };

  const changeTab = (tab: "cards" | "backlog" | "usage" | "statistics" | "releases") => {
    if (tab !== "backlog" && activeTab === "backlog" &&
        !confirmBacklogDiscard(backlogDirty, window.confirm)) return false;
    setActiveTab(tab);
    return true;
  };

  const openPromotedCard = (id: string) => {
    setActiveTab("cards");
    setScrollToPromotedCard(true);
    chooseCard(id);
    void loadCard(id);
    void loadCards(true);
  };

  return (
    <main className="mx-auto max-w-7xl min-w-0 px-4 py-6 [overflow-wrap:anywhere]">
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-3xl font-black text-slate-950">Agent</h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">
            Monitor RemiHub Agent cards, review output, and perform approved lifecycle actions.
          </p>
        </div>
      </div>

      <div ref={tablistRef} role="tablist" aria-label="Agent sections" className="mb-5 flex min-w-0 flex-nowrap gap-2 overflow-x-auto whitespace-nowrap border-b border-slate-300">
        {(["cards", "backlog", "usage", "statistics", "releases"] as const).map((tab) => <button key={tab} id={`agent-tab-${tab}`}
          type="button" role="tab" aria-controls={`agent-panel-${tab}`} aria-selected={activeTab === tab}
          tabIndex={activeTab === tab ? 0 : -1} onClick={() => changeTab(tab)} onKeyDown={onTabKeyDown}
          className={`shrink-0 rounded-t-md px-4 py-2 text-sm font-bold focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600 ${activeTab === tab ? "border-b-2 border-blue-600 bg-white text-blue-800" : "text-slate-600 hover:bg-slate-200"}`}>
          {tab === "cards" ? "Cards" : tab === "backlog" ? "Backlog" : tab === "usage" ? "Codex Usage" : tab === "statistics" ? "Statistics" : "Releases"}
        </button>)}
      </div>

      {errorMessage && (
        <div className="mb-5">
          <ErrorBanner
            message={errorMessage}
            onDismiss={() => setErrorMessage(null)}
          />
        </div>
      )}

      <div id="agent-panel-releases" role="tabpanel" aria-labelledby="agent-tab-releases" hidden={activeTab !== "releases"} tabIndex={0}>
        {activeTab === "releases" && <ManualReleases />}
      </div>

      <div id="agent-panel-usage" role="tabpanel" aria-labelledby="agent-tab-usage" hidden={activeTab !== "usage"} tabIndex={0}>
        <CodexUsageDashboard onSummary={receiveUsageSummary} summaryRefresh={usageSummaryRefresh} />
      </div>

      <div id="agent-panel-statistics" role="tabpanel" aria-labelledby="agent-tab-statistics" hidden={activeTab !== "statistics"} tabIndex={0}>
        {activeTab === "statistics" && <AgentStatistics />}
      </div>

      <div id="agent-panel-backlog" role="tabpanel" aria-labelledby="agent-tab-backlog" hidden={activeTab !== "backlog"} tabIndex={0}>
        <AgentBacklog onOpenCard={openPromotedCard} onDirtyChange={setBacklogDirty} />
      </div>

      <div id="agent-panel-cards" role="tabpanel" aria-labelledby="agent-tab-cards" hidden={activeTab !== "cards"} tabIndex={0}>
      <CardToolbar
        key={selectedCardId ?? "no-card"}
        card={cardView?.card ?? null}
        actionInProgress={actionInProgress}
        isLoadingCard={isLoadingCard}
        isCreateFormOpen={isCreateFormOpen}
        onClose={(notes) => { void runAction(AgentActions.CLOSE, notes); }}
        onNewCard={() => setIsCreateFormOpen(true)}
        onRefresh={() => {
          if (!selectedCard || selectedCard.id !== selectedCardId) return;
          void loadCard(selectedCard.id, false);
          refreshUsageSummary();
        }}
      />
      <div className="grid min-w-0 gap-5 lg:grid-cols-[minmax(20rem,24rem)_minmax(0,1fr)]">
        <aside className={isCreateFormOpen ? "order-2 min-w-0 space-y-4 lg:order-none" : "min-w-0 space-y-4"}>
          <section className="rounded-md border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <label className="flex items-center gap-2 text-sm font-semibold text-slate-700">
                <input
                  checked={includeClosed}
                  className="h-4 w-4"
                  onChange={(event) => setIncludeClosed(event.target.checked)}
                  type="checkbox"
                />
                Include closed
              </label>
              <button
                className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-bold text-slate-700 hover:bg-slate-100 disabled:cursor-not-allowed disabled:bg-slate-100 disabled:text-slate-400"
                disabled={isLoadingCards || actionInProgress !== null}
                onClick={() => void loadCards(false)}
                type="button"
              >
                Refresh
              </button>
            </div>
          </section>

          {isLoadingCards ? (
            <div className="rounded-md border border-slate-200 bg-white p-6 text-center text-sm font-semibold text-slate-500 shadow-sm">
              Loading Agent cards...
            </div>
          ) : (
            <CardList
              cards={cards}
              usageSummary={usageSummary}
              usageCurrent={usageSummary !== null && usageSummaryVersion === usageSummaryRefresh}
              onSelect={selectCard}
              selectedId={selectedCardId}
            />
          )}
        </aside>

        <section className={isCreateFormOpen ? "order-1 min-w-0 space-y-5 lg:order-none" : "min-w-0 space-y-5"}>
          {isCreateFormOpen && (
            <CreateCardForm
              disabled={actionInProgress !== null}
              onCancel={() => setIsCreateFormOpen(false)}
              onCreate={createCard}
            />
          )}
          {cardView ? (
            <CardDetail
              key={cardView.key}
              actionInProgress={actionInProgress}
              card={cardView.card}
              usageSummary={usageSummary}
              usageCurrent={usageSummary !== null && usageSummaryVersion === usageSummaryRefresh}
              isLoading={isLoadingCard}
              onAction={runAction}
              onBack={() => {
                chooseCard(null);
              }}
              onUsageRefresh={refreshUsageSummary}
              onSendFollowUp={sendFollowUp}
            />
          ) : selectedSummary ? (
            <div className="rounded-md border border-slate-200 bg-white p-6 text-sm font-semibold text-slate-500 shadow-sm">
              Loading {selectedSummary.title}...
            </div>
          ) : !isCreateFormOpen ? (
            <EmptyPanel>Select an Agent card to inspect its details.</EmptyPanel>
          ) : null}
        </section>
      </div>
      </div>
    </main>
  );
}

export default function AgentScreen({ readOnly = false }: { readOnly?: boolean }) {
  return readOnly ? <AgentReviewerScreen /> : <AdminAgentScreen />;
}
