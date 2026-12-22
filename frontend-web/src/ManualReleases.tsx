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

type RefreshOptions = {
  force?: boolean;
  failureMessage?: string;
};

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

export default function ManualReleases() {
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
    if (busyRef.current) return;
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
    if (!target || !detailFresh || busyRef.current) return;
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
    if (!target || !detailFresh || busyRef.current || authorizedIds.current.has(target.id)) return;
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
  const canRetry = detailFresh && !!current && current.allowed_actions?.includes("retry") &&
    retryFailure?.failure_class !== "candidate_failure";
  const canAuthorize = detailFresh && !!current &&
    current.allowed_actions?.includes("authorize-production") &&
    !authorizedIds.current.has(current.id);
  const canCancel = detailFresh && !!current && current.allowed_actions?.includes("cancel");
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

      <form onSubmit={submit} className="grid gap-3 rounded border bg-white p-4 md:grid-cols-2">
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

      <div className="grid gap-4 lg:grid-cols-[minmax(16rem,20rem)_minmax(0,1fr)]">
        <section className="rounded border bg-white p-3">
          <div className="mb-2 flex justify-between">
            <h3 className="font-bold">Release history</h3>
            <button disabled={busy} type="button" onClick={() => void refresh({ force: true })} className="text-sm text-blue-700 disabled:opacity-50">Refresh</button>
          </div>
          {items.length === 0
            ? <p className="text-sm text-slate-500">No manual releases submitted.</p>
            : items.map((item) => (
              <button key={item.id} disabled={busy} type="button" onClick={() => void selectRelease(item.id)} className={`mb-2 block w-full rounded border p-3 text-left ${item.id === selected ? "border-blue-500 bg-blue-50" : "border-slate-200"} disabled:opacity-50`}>
                <span className="block font-semibold">{item.description}</span>
                <span className="block font-mono text-xs">{item.candidate_commit.slice(0, 12)}</span>
                <span className="text-xs">{manualReleaseStateLabel(item.state)}</span>
              </button>
            ))}
        </section>

        {current
          ? <section className="space-y-3 rounded border bg-white p-4">
            <div className="flex flex-wrap justify-between gap-3">
              <div>
                <h3 className="font-bold">{current.description}</h3>
                <p className="text-sm">{current.components.replace(/_/g, " ")} / {manualReleaseStateLabel(current.state)}</p>
              </div>
              {candidateAtQa && <a href={qaPortalUrl} target="_blank" rel="noopener noreferrer" className="rounded bg-blue-700 px-3 py-2 text-sm font-bold text-white">Open QA Portal</a>}
              {canRetry && <button disabled={busy} type="button" onClick={() => void retry()} className="rounded bg-amber-700 px-3 py-2 text-sm font-bold text-white disabled:opacity-50">Retry stage</button>}
              {canCancel && <button disabled={busy} type="button" onClick={() => void cancel()} className="rounded bg-rose-700 px-3 py-2 text-sm font-bold text-white disabled:opacity-50">Withdraw release</button>}
              {canAuthorize && <button disabled={busy} type="button" onClick={() => void authorize()} className="rounded bg-emerald-700 px-3 py-2 text-sm font-bold text-white disabled:opacity-50">Authorize production</button>}
            </div>
            <dl className="grid gap-2 break-all font-mono text-xs sm:grid-cols-2">
              <div><dt>Release ID</dt><dd>{current.id}</dd></div>
              <div><dt>Candidate deployed to QA for this release</dt><dd>{current.qa_evidence?.status === "succeeded" ? current.candidate_commit : "No qualified candidate"}</dd></div>
              {candidateAtQa && <div><dt>Human acceptance</dt><dd>Optional desktop or phone review is available before production authorization.</dd></div>}
              <div><dt>Baseline</dt><dd>{current.expected_baseline}</dd></div>
              <div><dt>Tree</dt><dd>{current.candidate_tree}</dd></div>
              <div><dt>Digest</dt><dd>{current.candidate_digest}</dd></div>
              <div><dt>Source ref</dt><dd>{current.candidate_ref}</dd></div>
            </dl>
            <div className="grid gap-2 md:grid-cols-2">
              {(["validation_evidence", "review_evidence", "qa_evidence", "production_evidence", "github_sync_evidence", "rollback_evidence"] as const).map((key) => (
                <section key={key} className="rounded bg-slate-50 p-3">
                  <h4 className="font-bold capitalize">{key.replace("_evidence", "").replace(/_/g, " ")}</h4>
                  <pre className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap break-words text-xs">{current[key] ? JSON.stringify(current[key], null, 2) : "Not available"}</pre>
                </section>
              ))}
            </div>
            <section>
              <h4 className="font-bold">Production authorization</h4>
              {(current.authorizations ?? []).length === 0
                ? <p className="text-xs text-slate-500">Not authorized.</p>
                : <ul className="mt-2 space-y-1 text-xs">{(current.authorizations ?? []).map((item, index) => (
                  <li key={String(item.id ?? index)} className="rounded bg-slate-50 p-2">
                    {String(item.decision)} by {String(item.decided_by)} at {String(item.created_at)}{item.notes ? ` — ${String(item.notes)}` : ""}
                  </li>
                ))}</ul>}
            </section>
            <section>
              <h4 className="font-bold">Release events</h4>
              <ol className="mt-2 space-y-2">{(current.events ?? []).map((event, index) => (
                <li key={String(event.id ?? index)} className="rounded bg-slate-50 p-2 text-xs">
                  <strong>{String(event.event_type ?? "event").replace(/\./g, " ")}</strong>
                  <pre className="whitespace-pre-wrap">{JSON.stringify(event.payload ?? {}, null, 2)}</pre>
                </li>
              ))}</ol>
            </section>
          </section>
          : <p role="status" className="rounded border bg-white p-5 text-sm text-slate-500">
            {selected ? "Loading details for the selected release. Actions stay unavailable until its matching details load." : "Submitted releases show their stage and evidence here."}
          </p>}
      </div>
    </section>
  );
}
