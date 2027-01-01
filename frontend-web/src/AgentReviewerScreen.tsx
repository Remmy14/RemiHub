import { useEffect, useState } from "react";
import type { KeyboardEvent } from "react";
import { getAgentCard, getManualRelease, listAgentCards, listManualReleases } from "./api/agentApi";
import type { AgentCardDetail, AgentCardSummary, ManualRelease } from "./api/agentApi";
import { agentStatusName } from "./agentStatusName";
import { QuotaPanel } from "./CodexUsage";
import { syntheticCodexQuotaState } from "./syntheticCodexQuota";
import type { SyntheticQuotaState } from "./syntheticCodexQuota";

type ReviewerTab = "cards" | "releases" | "synthetic-usage";
type QuotaExample = SyntheticQuotaState | "error" | "empty";
const reviewerTabs: ReviewerTab[] = ["cards", "releases", "synthetic-usage"];
const tabClass = (selected: boolean) => `rounded-md border px-3 py-2 text-sm font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-700 ${
  selected ? "border-blue-700 bg-blue-50 text-blue-900" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"}`;

function StatusBadge({ status, phase }: { status: string; phase?: string | null }) {
  return <span aria-label={agentStatusName(phase, status)} className="rounded-full border border-slate-300 bg-slate-50 px-2 py-1 text-xs font-bold">
    {status.replace(/_/g, " ").replace(/\b\w/g, (letter: string) => letter.toUpperCase())}
  </span>;
}

export default function AgentReviewerScreen() {
  const [cards, setCards] = useState<AgentCardSummary[]>([]);
  const [card, setCard] = useState<AgentCardDetail | null>(null);
  const [releases, setReleases] = useState<ManualRelease[]>([]);
  const [release, setRelease] = useState<ManualRelease | null>(null);
  const [tab, setTab] = useState<ReviewerTab>("cards");
  const [fixtureNow] = useState(() => Date.now());
  const [quotaExample, setQuotaExample] = useState<QuotaExample>("populated");
  const [error, setError] = useState<string | null>(null);
  const fixtureQuota = syntheticCodexQuotaState(fixtureNow, quotaExample === "error" || quotaExample === "empty" ? "populated" : quotaExample);
  const displayedQuota = quotaExample === "loading" ? null :
    quotaExample === "empty" ? { ...fixtureQuota, buckets: [] } : fixtureQuota;

  useEffect(() => {
    let current = true;
    void listAgentCards(false).then((rows) => {
      if (current) setCards(rows);
    }).catch((caught) => {
      if (current) setError(caught instanceof Error ? caught.message : "Unable to load Agent cards.");
    });
    return () => { current = false; };
  }, []);

  const selectCard = async (id: string) => {
    setCard(null);
    setError(null);
    try {
      const detail = await getAgentCard(id);
      if (detail.id === id) setCard(detail);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Unable to load Agent card.");
    }
  };

  const openReleases = async () => {
    setTab("releases");
    setError(null);
    try {
      setReleases(await listManualReleases());
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Unable to load releases.");
    }
  };

  const openSyntheticUsage = () => {
    setError(null);
    setTab("synthetic-usage");
  };

  const onTabKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    const index = reviewerTabs.indexOf(tab);
    const next = event.key === "ArrowRight" ? reviewerTabs[(index + 1) % reviewerTabs.length]
      : event.key === "ArrowLeft" ? reviewerTabs[(index + reviewerTabs.length - 1) % reviewerTabs.length]
      : event.key === "Home" ? reviewerTabs[0] : event.key === "End" ? reviewerTabs[reviewerTabs.length - 1] : null;
    if (!next) return;
    event.preventDefault();
    if (next === "releases") void openReleases();
    else if (next === "synthetic-usage") openSyntheticUsage();
    else setTab(next);
    document.getElementById(`agent-reviewer-tab-${next}`)?.focus();
  };

  const selectRelease = async (id: string) => {
    setRelease(null);
    setError(null);
    try {
      const detail = await getManualRelease(id);
      if (detail.id === id) setRelease(detail);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Unable to load release.");
    }
  };

  return <main className="mx-auto max-w-7xl space-y-5 px-4 py-6">
    <h1 className="text-3xl font-black">Agent</h1>
    <p className="text-sm text-slate-600">QA read-only review</p>
    <nav role="tablist" aria-label="Agent sections" className="flex flex-wrap gap-2">
      <button id="agent-reviewer-tab-cards" type="button" role="tab" aria-selected={tab === "cards"}
        aria-controls="agent-reviewer-panel-cards" tabIndex={tab === "cards" ? 0 : -1}
        className={tabClass(tab === "cards")}
        onClick={() => setTab("cards")} onKeyDown={onTabKeyDown}>Cards</button>
      <button id="agent-reviewer-tab-releases" type="button" role="tab" aria-selected={tab === "releases"}
        aria-controls="agent-reviewer-panel-releases" tabIndex={tab === "releases" ? 0 : -1}
        className={tabClass(tab === "releases")}
        onClick={() => void openReleases()} onKeyDown={onTabKeyDown}>Releases</button>
      <button id="agent-reviewer-tab-synthetic-usage" type="button" role="tab" aria-selected={tab === "synthetic-usage"}
        aria-controls="agent-reviewer-panel-synthetic-usage" tabIndex={tab === "synthetic-usage" ? 0 : -1}
        className={tabClass(tab === "synthetic-usage")}
        onClick={openSyntheticUsage} onKeyDown={onTabKeyDown}>Synthetic Codex Usage</button>
    </nav>
    {error && <p role="alert" className="text-red-700">{error}</p>}
    <div id="agent-reviewer-panel-cards" role="tabpanel" aria-labelledby="agent-reviewer-tab-cards"
      hidden={tab !== "cards"} className={tab === "cards" ? "grid gap-5 lg:grid-cols-2" : "hidden"}>
      <section aria-label="Agent cards" className="space-y-3">
        {cards.map((item) => <button key={item.id} type="button" onClick={() => void selectCard(item.id)}
          className="block w-full rounded border bg-white p-3 text-left">
          <span className="mr-2 font-bold">{item.title}</span>
          <StatusBadge status={item.status} phase={item.latest_run?.phase} />
        </button>)}
      </section>
      <section aria-label="Agent card detail" className="space-y-4">
        {card && <>
          <h2 className="text-xl font-bold">{card.title}</h2>
          <StatusBadge status={card.status} phase={card.latest_run?.phase} />
          <p>{card.description}</p>
          {card.messages.map((message) => <article key={message.id} className="rounded border p-3">
            <p className="font-semibold">{message.author_type}</p><p className="whitespace-pre-wrap">{message.content}</p>
          </article>)}
          <section aria-label="Run history" className="space-y-2">
            <h3 className="font-bold">Run history</h3>
            {card.runs.map((run) => <article key={run.id} className="rounded border p-3">
              <p>{run.phase} / {run.status} / attempt {run.attempt_count}</p>
              {run.error_message && <p className="whitespace-pre-wrap text-red-700">{run.error_message}</p>}
            </article>)}
          </section>
          <section aria-label="Approval history" className="space-y-2">
            <h3 className="font-bold">Approval history</h3>
            {card.approvals.map((approval) => <article key={approval.id} className="rounded border p-3">
              <p>{approval.approval_type}: {approval.decision}</p>
              {approval.notes && <p className="whitespace-pre-wrap">{approval.notes}</p>}
            </article>)}
          </section>
        </>}
      </section>
    </div>
    <div id="agent-reviewer-panel-releases" role="tabpanel" aria-labelledby="agent-reviewer-tab-releases"
      hidden={tab !== "releases"} className={tab === "releases" ? "grid gap-5 lg:grid-cols-2" : "hidden"}>
      <section aria-label="Agent releases" className="space-y-3">
        <h2 className="text-xl font-bold">Manual releases</h2>
        <h3 className="font-bold">Release history</h3>
        {releases.map((item) => <button key={item.id} type="button" onClick={() => void selectRelease(item.id)}
          className="block w-full rounded border bg-white p-3 text-left">
          {item.description} — {item.state}
        </button>)}
      </section>
      <section aria-label="Agent release detail">
        {release && <><h2 className="text-xl font-bold">{release.description}</h2><p>State: {release.state}</p>
          <p>Candidate: {release.candidate_ref}</p></>}
      </section>
    </div>
    <div id="agent-reviewer-panel-synthetic-usage" role="tabpanel" aria-labelledby="agent-reviewer-tab-synthetic-usage"
      hidden={tab !== "synthetic-usage"} className={tab === "synthetic-usage" ? "space-y-3" : "hidden"}>
      <div className="rounded-md border border-blue-200 bg-blue-50 p-3 text-sm text-blue-900">
        <h2 className="font-bold">Synthetic Codex Usage</h2>
        <p>Local examples for reviewing pace. These values are not your account quota.</p>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <label htmlFor="synthetic-quota-example" className="font-semibold text-slate-800">Example state</label>
        <select id="synthetic-quota-example" value={quotaExample}
          onChange={(event) => setQuotaExample(event.target.value as QuotaExample)}
          className="rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-700">
          <option value="populated">Current windows</option>
          <option value="over">Over pace</option>
          <option value="repeated">Two reported limits</option>
          <option value="unavailable">Unavailable</option>
          <option value="stale">Stale reading</option>
          <option value="failed">Collection failed</option>
          <option value="expired">Expired weekly window</option>
          <option value="loading">Loading</option>
          <option value="error">Refresh error</option>
          <option value="empty">No windows</option>
        </select>
      </div>
      <QuotaPanel quota={displayedQuota} error={quotaExample === "error" ? "Synthetic refresh error" : null}
        loading={quotaExample === "loading"} now={fixtureNow} synthetic />
    </div>
  </main>;
}
