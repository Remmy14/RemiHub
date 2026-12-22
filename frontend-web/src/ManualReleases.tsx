import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  authorizeManualReleaseProduction,
  cancelManualRelease,
  getManualRelease,
  listManualReleases,
  retryManualRelease,
  submitManualRelease,
} from "./api/agentApi";
import type { ManualRelease } from "./api/agentApi";
import {
  isLatestManualReleaseRequest,
  manualReleaseStateLabel,
  nextManualReleaseRequest,
  prependManualRelease,
  replaceManualRelease,
  selectedManualRelease,
} from "./manualReleaseState";
import {
  chronologicalReleaseEvents,
  formatReleaseTime,
  releaseEventLabel,
  releaseEventSummary,
  releaseStages,
  releaseTone,
} from "./manualReleasePresentation";

const toneClasses = {
  success: "border-emerald-200 bg-emerald-50 text-emerald-800",
  danger: "border-rose-200 bg-rose-50 text-rose-800",
  warning: "border-amber-200 bg-amber-50 text-amber-900",
  active: "border-blue-200 bg-blue-50 text-blue-800",
  neutral: "border-slate-200 bg-slate-100 text-slate-700",
};

const stageClasses = {
  succeeded: "border-emerald-500 bg-emerald-500 text-white",
  failed: "border-rose-500 bg-rose-500 text-white",
  blocked: "border-amber-500 bg-amber-500 text-white",
  active: "border-blue-500 bg-blue-500 text-white",
  pending: "border-slate-300 bg-white text-slate-400",
};

type RefreshOptions = {
  force?: boolean;
  failureMessage?: string;
};

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

export default function ManualReleases({ readOnly = false }: { readOnly?: boolean }) {
  const [items, setItems] = useState<ManualRelease[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<ManualRelease | null>(null);
  const [detailFresh, setDetailFresh] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [components, setComponents] = useState<"backend" | "web_portal" | "backend_and_web">("backend");
  const [ref, setRef] = useState("");
  const [commit, setCommit] = useState("");
  const [base, setBase] = useState("");
  const [description, setDescription] = useState("");
  const [source, setSource] = useState("Codex");

  const selectedRef = useRef<string | null>(null);
  const requestSequence = useRef(0);
  const activeRead = useRef<number | null>(null);
  const busyRef = useRef(false);
  const authorizedIds = useRef(new Set<string>());
  const current = selectedManualRelease(selected, detail);

  const invalidateReads = useCallback(() => {
    nextManualReleaseRequest(requestSequence);
    activeRead.current = null;
  }, []);

  const refresh = useCallback(async (options: RefreshOptions = {}): Promise<boolean> => {
    if (!options.force && (activeRead.current !== null || busyRef.current)) return false;
    if (options.force) activeRead.current = null;

    const requestId = nextManualReleaseRequest(requestSequence);
    activeRead.current = requestId;
    const selectedAtStart = selectedRef.current;

    try {
      const rows = await listManualReleases();
      if (!isLatestManualReleaseRequest(requestSequence, requestId)) return false;
      setItems((previous) => {
        if (selectedAtStart && !rows.some((row) => row.id === selectedAtStart)) {
          const known = previous.find((row) => row.id === selectedAtStart);
          return known ? [known, ...rows] : rows;
        }
        return rows;
      });

      let releaseId = selectedAtStart;
      if (releaseId === null) {
        const first = rows[0];
        releaseId = first?.id ?? null;
        if (releaseId !== null) {
          selectedRef.current = releaseId;
          setSelected(releaseId);
        }
      }
      if (releaseId === null) {
        setDetail(null);
        setDetailFresh(false);
        setError(null);
        return true;
      }
      if (selectedRef.current !== releaseId) return false;

      const row = await getManualRelease(releaseId);
      if (!isLatestManualReleaseRequest(requestSequence, requestId) ||
          selectedRef.current !== releaseId) return false;
      if (row.id !== releaseId) throw new Error("Release detail did not match the selected release.");
      setDetail(row);
      setDetailFresh(true);
      setError(null);
      return true;
    } catch (caught) {
      if (isLatestManualReleaseRequest(requestSequence, requestId)) {
        setError(options.failureMessage
          ? `${options.failureMessage}: ${errorMessage(caught, "Unable to load release details.")}`
          : errorMessage(caught, "Unable to load releases."));
      }
      return false;
    } finally {
      if (activeRead.current === requestId) activeRead.current = null;
    }
  }, []);

  const selectRelease = useCallback(async (id: string) => {
    invalidateReads();
    const requestId = nextManualReleaseRequest(requestSequence);
    activeRead.current = requestId;
    selectedRef.current = id;
    setSelected(id);
    setDetail(null);
    setDetailFresh(false);
    setError(null);
    setNotice(null);
    try {
      const row = await getManualRelease(id);
      if (!isLatestManualReleaseRequest(requestSequence, requestId) ||
          selectedRef.current !== id) return;
      if (row.id !== id) throw new Error("Release detail did not match the selected release.");
      setDetail(row);
      setDetailFresh(true);
    } catch (caught) {
      if (isLatestManualReleaseRequest(requestSequence, requestId) &&
          selectedRef.current === id) {
        setError(errorMessage(caught, "Unable to load release details."));
      }
    } finally {
      if (activeRead.current === requestId) activeRead.current = null;
    }
  }, [invalidateReads]);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => {
      window.clearInterval(timer);
      invalidateReads();
    };
  }, [invalidateReads, refresh]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (readOnly || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    invalidateReads();
    setError(null);
    setNotice(null);
    try {
      let created: ManualRelease;
      try {
        created = await submitManualRelease({
          components,
          candidate_ref: ref.trim(),
          candidate_commit: commit.trim(),
          expected_baseline: base.trim(),
          description: description.trim(),
          provenance: { source_tool: source },
        });
      } catch (caught) {
        setError(errorMessage(caught, "Unable to submit release."));
        return;
      }

      selectedRef.current = created.id;
      setSelected(created.id);
      setItems((previous) => prependManualRelease(previous, created));
      setDetail(created);
      setDetailFresh(true);
      setRef("");
      setCommit("");
      setBase("");
      setDescription("");
      setNotice(`Release ${created.id} was submitted successfully.`);

      await refresh({
        force: true,
        failureMessage: "Release was submitted, but its status could not be refreshed",
      });
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  const retry = async () => {
    const target = current;
    if (readOnly || !target || !detailFresh || busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    invalidateReads();
    setDetailFresh(false);
    setError(null);
    setNotice(null);
    try {
      let updated: ManualRelease;
      try {
        updated = await retryManualRelease(target.id);
      } catch (caught) {
        setError(errorMessage(caught, "Retry failed."));
        return;
      }
      setItems((previous) => replaceManualRelease(previous, updated));
      if (selectedRef.current === updated.id) {
        setDetail(updated);
        setDetailFresh(true);
      }
      setNotice(`Retry was accepted for release ${updated.id}.`);
      await refresh({
        force: true,
        failureMessage: "Retry was accepted, but its status could not be refreshed",
      });
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  const cancel = async () => {
    const target = current;
    if (!target || !detailFresh || busyRef.current ||
        !target.allowed_actions?.includes("cancel")) return;
    const reason = window.prompt(
      `Explain why this release should be withdrawn before production starts.
Candidate: ${target.candidate_commit}
Digest: ${target.candidate_digest}`,
    );
    if (reason === null) return;
    if (!reason.trim()) {
      setError("A cancellation reason is required.");
      return;
    }
    if (!window.confirm(`Withdraw release ${target.id} after protected QA reconciliation?`)) return;

    busyRef.current = true;
    setBusy(true);
    invalidateReads();
    setDetailFresh(false);
    setError(null);
    setNotice(null);
    try {
      try {
        const result = await cancelManualRelease(target.id, target.candidate_digest, reason.trim());
        if (result.id !== target.id || result.cancellation_requested !== true) {
          throw new Error("Cancellation request did not match the selected release.");
        }
      } catch (caught) {
        setError(errorMessage(caught, "Cancellation request failed."));
        return;
      }
      setNotice(`Withdrawal was requested for release ${target.id}. QA will be reconciled before its reservation is released.`);
      await refresh({
        force: true,
        failureMessage: "Withdrawal was requested, but its status could not be refreshed",
      });
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  const authorize = async () => {
    const target = current;
    if (readOnly || !target || !detailFresh || busyRef.current || authorizedIds.current.has(target.id)) return;
    const confirmation = `Authorize production for ${target.description}?\nRelease: ${target.id}\nCommit: ${target.candidate_commit}\nDigest: ${target.candidate_digest}`;
    if (!window.confirm(confirmation)) return;

    busyRef.current = true;
    setBusy(true);
    invalidateReads();
    setDetailFresh(false);
    setError(null);
    setNotice(null);
    try {
      try {
        await authorizeManualReleaseProduction(target);
      } catch (caught) {
        setError(errorMessage(caught, "Authorization failed."));
        return;
      }
      authorizedIds.current.add(target.id);
      setNotice(`Production authorization was recorded for release ${target.id}.`);
      await refresh({
        force: true,
        failureMessage: "Production authorization was recorded, but its status could not be refreshed",
      });
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  const retryEvidence = current?.state === "validation_failed" ? current.validation_evidence
    : current?.state === "review_failed" ? current.review_evidence
      : current?.state === "qa_failed" ? current.qa_evidence
        : current?.state === "production_failed" ? current.production_evidence : null;
  const retryFailure = retryEvidence && typeof retryEvidence.failure === "object"
    ? retryEvidence.failure as Record<string, unknown> : null;
  const canRetry = !readOnly && detailFresh && !!current && current.allowed_actions?.includes("retry") &&
    retryFailure?.failure_class !== "candidate_failure";
  const canAuthorize = !readOnly && detailFresh && !!current &&
    current.allowed_actions?.includes("authorize-production") &&
    !authorizedIds.current.has(current.id);
    !authorizedIds.current.has(current.id);
  const canCancel = !readOnly && detailFresh && !!current && current.allowed_actions?.includes("cancel");
  const qaPortalUrl = "https://qa.remillard.xyz";
  const candidateAtQa = detailFresh && !!current &&
    ["web_portal", "backend_and_web"].includes(current.components) &&
    current.qa_evidence?.status === "succeeded" &&
    ["qa_ready", "review_queued", "reviewing", "review_blocked", "review_failed", "review_approved", "awaiting_production_authorization"].includes(current.state);

  return (
    <section className="space-y-4" aria-label="Manual releases">
      <header>
        <h2 className="text-xl font-bold">Manual releases</h2>
        <p className="text-sm text-slate-600">Submit an exact RemiHub commit for trusted validation, independent review, QA, and separately authorized production deployment.</p>
      </header>
      {notice && <div role="status" className="rounded border border-emerald-300 bg-emerald-50 p-3 text-sm text-emerald-900">{notice}</div>}
      {error && <div role="alert" className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-800">{error}</div>}

      {!readOnly && <details className="rounded-xl border border-slate-200 bg-white shadow-sm">
        <summary className="cursor-pointer px-4 py-3 text-sm font-bold text-blue-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600">Submit a release candidate</summary>
      <form onSubmit={submit} className="grid gap-3 border-t border-slate-200 p-4 md:grid-cols-2">
        <label className="text-sm font-semibold">Scope
          <select disabled={busy} value={components} onChange={(event) => setComponents(event.target.value as typeof components)} className="mt-1 block w-full rounded border p-2">
            <option value="backend">Backend</option><option value="web_portal">Web portal</option><option value="backend_and_web">Backend + web portal</option>
          </select>
        </label>
        <label className="text-sm font-semibold">Imported candidate ref
          <input disabled={busy} required value={ref} onChange={(event) => setRef(event.target.value)} placeholder="refs/heads/manual-import/<import-uuid>" className="mt-1 block w-full rounded border p-2 font-mono text-xs" />
        </label>
        <label className="text-sm font-semibold">Candidate commit
          <input disabled={busy} required pattern="[0-9a-f]{40}" value={commit} onChange={(event) => setCommit(event.target.value)} className="mt-1 block w-full rounded border p-2 font-mono text-xs" />
        </label>
        <label className="text-sm font-semibold">Expected production baseline
          <input disabled={busy} required pattern="[0-9a-f]{40}" value={base} onChange={(event) => setBase(event.target.value)} className="mt-1 block w-full rounded border p-2 font-mono text-xs" />
        </label>
        <label className="text-sm font-semibold md:col-span-2">Description
          <textarea disabled={busy} required maxLength={4000} value={description} onChange={(event) => setDescription(event.target.value)} rows={3} className="mt-1 block w-full rounded border p-2" />
        </label>
        <label className="text-sm font-semibold">Source tool
          <input disabled={busy} value={source} onChange={(event) => setSource(event.target.value)} maxLength={500} className="mt-1 block w-full rounded border p-2" />
        </label>
        <div className="md:col-span-2">
          <button disabled={busy} className="rounded bg-blue-700 px-4 py-2 text-sm font-bold text-white disabled:opacity-50">
            {busy ? "Working..." : "Submit release candidate"}
          </button>
        </div>
      </form>
      </details>}

      <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(16rem,19rem)_minmax(0,1fr)] lg:items-start">
        <section className="min-w-0 rounded-xl border border-slate-200 bg-white p-3 shadow-sm" aria-label="Release history">
          <div className="mb-3 flex items-center justify-between gap-2 px-1">
            <h3 className="font-bold text-slate-900">Release history</h3>
            <button disabled={busy} type="button" onClick={() => void refresh({ force: true })} className="rounded px-2 py-1 text-sm font-semibold text-blue-700 hover:bg-blue-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600 disabled:opacity-50">Refresh</button>
          </div>
          {items.length === 0
            ? <p className="px-1 pb-2 text-sm text-slate-500">No manual releases submitted.</p>
            : <div className="space-y-2">{items.map((item) => (
              <button key={item.id} disabled={busy} type="button" onClick={() => void selectRelease(item.id)} aria-current={item.id === selected ? "true" : undefined}
                className={`block w-full min-w-0 rounded-lg border p-3 text-left transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600 disabled:opacity-50 ${item.id === selected ? "border-blue-500 bg-blue-50 ring-1 ring-blue-200" : "border-slate-200 hover:border-slate-400 hover:bg-slate-50"}`}>
                <span className="block truncate text-sm font-semibold text-slate-900" title={item.description}>{item.description}</span>
                <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-500">
                  <span>{item.components.replace(/_/g, " ")}</span><span aria-hidden="true">·</span>
                  <span className="font-mono">{item.candidate_commit.slice(0, 12)}</span>
                </span>
                <span className="mt-2 flex flex-wrap items-center justify-between gap-2">
                  <span className={`rounded-full border px-2 py-0.5 text-xs font-semibold ${toneClasses[releaseTone(item.state)]}`}>{manualReleaseStateLabel(item.state)}</span>
                  <span className="text-xs text-slate-500">{formatReleaseTime(item.created_at) ?? "Time unavailable"}</span>
                </span>
              </button>
            ))}</div>}
        </section>

        {current
          ? <section className="min-w-0 space-y-5 rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:p-6" aria-label="Selected release details">
            <header className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 pb-4">
              <div className="min-w-0 flex-1">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{current.components.replace(/_/g, " ")} release</p>
                <h3 className="mt-1 break-words text-lg font-bold text-slate-950">{current.description}</h3>
                <p className="mt-2 text-sm text-slate-600">Candidate <span className="font-mono">{current.candidate_commit.slice(0, 12)}</span> · Submitted {formatReleaseTime(current.created_at) ?? "at an unknown time"}</p>
                <span className={`mt-3 inline-block rounded-full border px-2.5 py-1 text-xs font-bold ${toneClasses[releaseTone(current.state)]}`}>{manualReleaseStateLabel(current.state)}</span>
              </div>
              <div className="flex flex-wrap gap-2">
                {candidateAtQa && <a href={qaPortalUrl} target="_blank" rel="noopener noreferrer" className="rounded-lg bg-blue-700 px-3 py-2 text-sm font-bold text-white hover:bg-blue-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600">Open QA Portal</a>}
                {canRetry && <button disabled={busy} type="button" onClick={() => void retry()} className="rounded-lg bg-amber-700 px-3 py-2 text-sm font-bold text-white hover:bg-amber-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-amber-600 disabled:opacity-50">Retry stage</button>}
                {canCancel && <button disabled={busy} type="button" onClick={() => void cancel()} className="rounded-lg bg-rose-700 px-3 py-2 text-sm font-bold text-white hover:bg-rose-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-rose-600 disabled:opacity-50">Withdraw release</button>}
                {canAuthorize && <button disabled={busy} type="button" onClick={() => void authorize()} className="rounded-lg bg-emerald-700 px-3 py-2 text-sm font-bold text-white hover:bg-emerald-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-emerald-600 disabled:opacity-50">Authorize production</button>}
              </div>
            </header>
            {candidateAtQa && <p className="rounded-lg border border-blue-100 bg-blue-50 p-3 text-sm text-blue-900">This candidate is deployed to QA. Desktop or phone acceptance is optional before separate production authorization.</p>}
            <section aria-labelledby="release-lifecycle-heading">
              <h4 id="release-lifecycle-heading" className="font-bold text-slate-900">Release lifecycle</h4>
              <ol className="mt-4 grid gap-0 sm:grid-cols-2 xl:grid-cols-3">
                {releaseStages(current).map((stage, index) => (
                  <li key={stage.key} className="relative min-w-0 border-l-2 border-slate-200 pb-5 pl-5 last:border-transparent sm:mb-3 sm:mr-3 sm:rounded-lg sm:border sm:border-slate-200 sm:bg-slate-50 sm:p-3">
                    <span aria-hidden="true" className={`absolute -left-[11px] top-0 flex h-5 w-5 items-center justify-center rounded-full border-2 text-xs font-bold sm:-left-2 sm:-top-2 ${stageClasses[stage.status]}`}>{stage.status === "succeeded" ? "✓" : index + 1}</span>
                    <div className="flex flex-wrap items-start justify-between gap-1">
                      <h5 className="font-semibold text-slate-900">{stage.label}</h5>
                      <span className="text-xs font-semibold capitalize text-slate-600">{stage.status}</span>
                    </div>
                    <p className="mt-1 break-words text-sm text-slate-600">{stage.summary}</p>
                    {stage.duration && <p className="mt-1 text-xs text-slate-500">Duration: {stage.duration}</p>}
                    {stage.failure && <p className="mt-2 break-words text-sm font-medium text-rose-800">Reason: {stage.failure}</p>}
                    {stage.findings.length > 0 && <div className="mt-2 text-sm text-slate-700"><p className="font-semibold">Findings</p><ul className="list-disc space-y-1 pl-5">{stage.findings.map((finding, findingIndex) => <li key={findingIndex} className="break-words">{finding}</li>)}</ul></div>}
                  </li>
                ))}
              </ol>
            </section>
            <section aria-labelledby="release-activity-heading">
              <h4 id="release-activity-heading" className="font-bold text-slate-900">Activity</h4>
              {(current.events ?? []).length === 0
                ? <p className="mt-2 text-sm text-slate-500">No release events recorded.</p>
                : <ol className="mt-3 space-y-0">{chronologicalReleaseEvents(current.events ?? []).map((event, index) => (
                  <li key={String(event.id ?? index)} className="relative border-l-2 border-slate-200 pb-4 pl-5 last:border-transparent">
                    <span aria-hidden="true" className="absolute -left-[5px] top-1 h-2 w-2 rounded-full bg-blue-600" />
                    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                      <strong className="text-sm text-slate-900">{releaseEventLabel(event)}</strong>
                      <time className="text-xs text-slate-500" dateTime={typeof (event.created_at ?? event.occurred_at) === "string" ? String(event.created_at ?? event.occurred_at) : undefined}>{formatReleaseTime(event.created_at ?? event.occurred_at) ?? "Time unavailable"}</time>
                    </div>
                    <p className="mt-1 break-words text-sm text-slate-600">{releaseEventSummary(event)}</p>
                  </li>
                ))}</ol>}
            </section>
            <details className="rounded-lg border border-slate-200 bg-slate-50">
              <summary className="cursor-pointer p-3 text-sm font-bold text-slate-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600">Technical details and full evidence</summary>
              <div className="space-y-4 border-t border-slate-200 p-3">
                <dl className="grid gap-3 text-xs sm:grid-cols-2">
                  {([ ["Release ID", current.id], ["Candidate commit", current.candidate_commit], ["Candidate tree", current.candidate_tree], ["Candidate digest", current.candidate_digest], ["Source ref", current.candidate_ref], ["Expected baseline", current.expected_baseline], ["Candidate deployed to QA", current.qa_evidence?.status === "succeeded" ? current.candidate_commit : "No qualified candidate"] ] as const).map(([label, value]) => (
                    <div key={label} className="min-w-0"><dt className="font-semibold text-slate-600">{label}</dt><dd className="mt-1 break-all font-mono text-slate-900">{value}</dd></div>
                  ))}
                </dl>
                <section><h5 className="text-sm font-bold">Production authorizations</h5>
                  {(current.authorizations ?? []).length === 0 ? <p className="text-xs text-slate-500">None recorded.</p>
                    : <ul className="mt-2 space-y-2 text-xs">{(current.authorizations ?? []).map((item, index) => <li key={String(item.id ?? index)} className="break-words rounded bg-white p-2">{String(item.decision ?? "Decision")} by {String(item.decided_by ?? "unknown")} at {formatReleaseTime(item.created_at) ?? "unknown time"}{item.notes ? ` — ${String(item.notes)}` : ""}</li>)}</ul>}
                </section>
                <div className="grid gap-2 sm:grid-cols-2">
                  {(["validation_evidence", "qa_evidence", "review_evidence", "production_evidence", "github_sync_evidence", "rollback_evidence"] as const).map((key) => (
                    <details key={key} className="min-w-0 rounded border border-slate-200 bg-white p-2"><summary className="cursor-pointer text-xs font-semibold capitalize">{key.replace("_evidence", "").replace(/_/g, " ")} evidence</summary>
                      <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap break-all text-xs">{JSON.stringify(current[key], null, 2) ?? "Not available"}</pre></details>
                  ))}
                </div>
                <details className="rounded border border-slate-200 bg-white p-2"><summary className="cursor-pointer text-xs font-semibold">Full release record, including events</summary>
                  <pre className="mt-2 max-h-96 overflow-auto whitespace-pre-wrap break-all text-xs">{JSON.stringify(current, null, 2)}</pre></details>
              </div>
            </details>
          </section>
          : <p role="status" className="rounded-xl border border-slate-200 bg-white p-5 text-sm text-slate-500 shadow-sm">
            {selected ? "Loading details for the selected release. Actions stay unavailable until its matching details load." : "Submitted releases show their stage and evidence here."}
          </p>}
      </div>
    </section>
  );
}
