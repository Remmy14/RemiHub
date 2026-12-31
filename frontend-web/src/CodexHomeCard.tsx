import { useEffect, useState } from "react";
import { getCodexQuota } from "./api/agentApi";
import type { CodexQuota, CodexUsageWindow } from "./api/agentApi";
import { QuotaPanel } from "./CodexUsage";
import { syntheticCodexQuotaState } from "./syntheticCodexQuota";
import type { SyntheticQuotaState } from "./syntheticCodexQuota";
import { usePaceTolerance } from "./usePaceTolerance";
import { formatPacePoints, quotaPaceReliable, remainingDeviationText, weeklyUsagePace } from "./usageMetrics";

const syntheticMode = import.meta.env.MODE === "qa" || import.meta.env.MODE === "qa-emulator";
const states: SyntheticQuotaState[] = ["populated", "over", "unavailable", "stale", "failed", "expired", "loading"];

function initialState(): SyntheticQuotaState {
  const value = new URLSearchParams(window.location.search).get("quota_state");
  return states.includes(value as SyntheticQuotaState) ? value as SyntheticQuotaState : "populated";
}

function useQuota() {
  const [now, setNow] = useState(Date.now());
  const [state, setState] = useState<SyntheticQuotaState>(initialState);
  const [quota, setQuota] = useState<CodexQuota | null>(null);
  const [loading, setLoading] = useState(!syntheticMode);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  useEffect(() => {
    if (syntheticMode) return;
    let active = true;
    void getCodexQuota().then((data) => { if (active) setQuota(data); })
      .catch((caught: unknown) => { if (active) setError(caught instanceof Error ? caught.message : "Quota request failed"); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);
  const displayed = syntheticMode ? state === "loading" ? null : syntheticCodexQuotaState(now, state) : quota;
  function selectState(next: SyntheticQuotaState) {
    setState(next);
    const url = new URL(window.location.href);
    url.searchParams.set("quota_state", next);
    window.history.replaceState(null, "", url);
  }
  return { now, quota: displayed, loading: loading || syntheticMode && state === "loading", error, state, selectState };
}

function localTime(value: string | null): string {
  if (!value) return "Reset time unavailable";
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date.toLocaleString() : "Reset time unavailable";
}

function resetCountdown(value: string | null, now: number): string {
  const remaining = value ? Date.parse(value) - now : NaN;
  if (!Number.isFinite(remaining)) return "Reset time unavailable";
  if (remaining <= 0) return "Awaiting refreshed quota";
  const minutes = Math.ceil(remaining / 60_000);
  return `Resets in ${Math.floor(minutes / 1440)}d ${Math.floor(minutes % 1440 / 60)}h ${minutes % 60}m`;
}

export function CodexHomeCard() {
  const { now, quota, loading, error, state, selectState } = useQuota();
  const { tolerance, ready, error: preferenceError } = usePaceTolerance();
  const weekly = quota?.buckets.flatMap((bucket) => bucket.windows.filter((window) => window.duration_minutes === 10_080)) ?? [];
  const window: CodexUsageWindow | null = weekly.length === 1 ? weekly[0] : null;
  const actual = window?.used_percent != null && window.used_percent >= 0 && window.used_percent <= 100 && window.status === "available"
    ? 100 - window.used_percent : null;
  const reliable = ready && quotaPaceReliable(quota?.status, quota?.collected_at, error, now);
  const pace = window && weeklyUsagePace(window.used_percent, window.status, window.duration_minutes,
    window.reset_at, now, tolerance, reliable);
  const stale = !!quota && (quota.status !== "available" ||
    !quotaPaceReliable(quota.status, quota.collected_at, error, now));
  const link = `/agent?tab=usage${syntheticMode ? `&quota_state=${state}` : ""}`;
  return <section aria-labelledby="codex-home-title" className="min-w-0 rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
    <div className="flex items-start justify-between gap-3">
      <div className="min-w-0"><p className="text-xs font-bold uppercase tracking-wide text-blue-700">Agent</p>
        <h2 id="codex-home-title" className="text-lg font-black text-slate-950">Codex Usage</h2></div>
      <span className="rounded-full bg-slate-100 px-2 py-1 text-xs font-bold text-slate-600">Private</span>
    </div>
    {syntheticMode && <label className="mt-3 block text-xs font-semibold text-blue-800">Synthetic QA state
      <select className="mt-1 block w-full rounded-md border border-blue-200 bg-blue-50 px-2 py-2 text-sm" value={state}
        onChange={(event) => selectState(event.target.value as SyntheticQuotaState)}>
        {states.map((item) => <option key={item} value={item}>{item}</option>)}
      </select></label>}
    {loading && <p role="status" className="mt-4 text-sm text-slate-600">Loading weekly allowance…</p>}
    {!loading && <>
      <p className="mt-4 text-3xl font-black tabular-nums text-slate-950">{actual === null ? "Unavailable" : `${actual}%`}</p>
      <p className="text-sm font-medium text-slate-600">weekly remaining</p>
      {pace && actual !== null && <>
        <div className="relative mt-5 h-3 rounded-full bg-slate-200" role="img"
          aria-label={`${actual}% remaining; target ${formatPacePoints(pace.targetRemaining)}%`}>
          <div className="h-full rounded-full bg-blue-600" style={{ width: `${actual}%` }} />
          <span className="absolute -top-1 h-5 w-0.5 bg-slate-950" style={{ left: `${pace.targetRemaining}%` }} />
        </div>
        <p className="mt-2 text-xs text-slate-600">Target marker: {formatPacePoints(pace.targetRemaining)}% remaining</p>
        <p className="mt-3 text-sm font-bold text-slate-900">{pace.status === "over" ? "Over pace · faster use" : pace.status === "under" ? "Under pace · slower use" : "On pace"}</p>
        <p className="text-sm text-slate-600">Remaining is {remainingDeviationText(pace.deviationPoints)} · ±{tolerance} points on pace</p>
      </>}
      {weekly.length > 1 && <p className="mt-3 text-sm text-slate-600">Multiple weekly limits reported. Open details to view each one.</p>}
      {weekly.length === 0 && !loading && <p className="mt-3 text-sm text-slate-600">No supported weekly reading is available yet.</p>}
      {window && <p className="mt-3 text-sm text-slate-700">{resetCountdown(window.reset_at, now)} · {localTime(window.reset_at)}</p>}
      {quota?.collected_at && <p className="mt-2 text-xs text-slate-500">Last collected {localTime(quota.collected_at)}</p>}
      {stale && <p role="status" className="mt-2 text-xs font-semibold text-amber-800">{window?.reset_at && Date.parse(window.reset_at) <= now ? "Awaiting refresh after reset" : "Reading is stale or unavailable; pace is paused."}</p>}
      {error && <p role="alert" className="mt-2 text-xs text-amber-800">Quota refresh failed: {error}</p>}
      {preferenceError && <p role="status" className="mt-2 text-xs text-amber-800">Pace preference unavailable.</p>}
    </>}
    <a href={link} className="mt-5 inline-flex min-h-11 items-center text-sm font-bold text-blue-700 underline-offset-2 hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-700">View Codex Usage →</a>
  </section>;
}

export function SyntheticCodexDetail() {
  const { now, quota, loading, state, selectState } = useQuota();
  return <main className="mx-auto max-w-7xl space-y-4 px-4 py-8">
    <div><p className="text-xs font-bold uppercase tracking-wide text-blue-700">Synthetic QA · no live quota</p>
      <h1 className="text-2xl font-black text-slate-950">Codex Usage</h1></div>
    <label className="block text-sm font-semibold">Example state
      <select className="ml-2 rounded-md border border-slate-300 bg-white px-3 py-2" value={state}
        onChange={(event) => selectState(event.target.value as SyntheticQuotaState)}>
        {states.map((item) => <option key={item} value={item}>{item}</option>)}
      </select></label>
    <QuotaPanel quota={quota} error={null} loading={loading} now={now} synthetic />
    <a href="/portal/settings" className="inline-flex min-h-11 items-center text-sm font-semibold text-blue-700 hover:underline">Set on-pace tolerance in Settings →</a>
  </main>;
}
