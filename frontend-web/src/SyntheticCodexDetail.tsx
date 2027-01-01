import { useEffect, useState } from "react";
import { QuotaPanel } from "./CodexUsage";
import { syntheticCodexQuotaState } from "./syntheticCodexQuota";
import type { SyntheticQuotaState } from "./syntheticCodexQuota";

const states: SyntheticQuotaState[] = ["populated", "over", "repeated", "unavailable", "stale", "failed", "expired", "loading"];

function initialState(): SyntheticQuotaState {
  const value = new URLSearchParams(window.location.search).get("quota_state");
  return states.includes(value as SyntheticQuotaState) ? value as SyntheticQuotaState : "populated";
}

export function SyntheticCodexDetail() {
  const [now, setNow] = useState(Date.now());
  const [state, setState] = useState<SyntheticQuotaState>(initialState);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  const quota = state === "loading" ? null : syntheticCodexQuotaState(now, state);
  function selectState(next: SyntheticQuotaState) {
    setState(next);
    const url = new URL(window.location.href);
    url.searchParams.set("quota_state", next);
    window.history.replaceState(null, "", url);
  }
  return <main className="mx-auto max-w-7xl space-y-4 px-4 py-8">
    <div><p className="text-xs font-bold uppercase tracking-wide text-blue-700">Synthetic QA · no live quota</p>
      <h1 className="text-2xl font-black text-slate-950">Codex Usage</h1></div>
    <label className="block text-sm font-semibold">Example state
      <select className="ml-2 rounded-md border border-slate-300 bg-white px-3 py-2" value={state}
        onChange={(event) => selectState(event.target.value as SyntheticQuotaState)}>
        {states.map((item) => <option key={item} value={item}>{item}</option>)}
      </select></label>
    <QuotaPanel quota={quota} error={null} loading={state === "loading"} now={now} synthetic />
    <a href="/portal/settings" className="inline-flex min-h-11 items-center text-sm font-semibold text-blue-700 hover:underline">Set on-pace tolerance in Settings →</a>
  </main>;
}
