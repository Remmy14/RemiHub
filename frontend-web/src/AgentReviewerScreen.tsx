import { useEffect, useState } from "react";
import type { KeyboardEvent } from "react";
import { getAgentCard, getManualRelease, listAgentCards, listManualReleases } from "./api/agentApi";
import type { AgentCardDetail, AgentCardSummary, ManualRelease } from "./api/agentApi";
import { agentStatusName } from "./agentStatusName";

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
  const [tab, setTab] = useState<"cards" | "releases">("cards");
  const [error, setError] = useState<string | null>(null);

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

  const onTabKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    const next = event.key === "ArrowRight" || event.key === "ArrowLeft"
      ? (tab === "cards" ? "releases" : "cards")
      : event.key === "Home" ? "cards" : event.key === "End" ? "releases" : null;
    if (!next) return;
    event.preventDefault();
    if (next === "releases") void openReleases();
    else setTab("cards");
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
    <nav role="tablist" aria-label="Agent sections" className="flex gap-3">
      <button id="agent-reviewer-tab-cards" type="button" role="tab" aria-selected={tab === "cards"}
        aria-controls="agent-reviewer-panel-cards" tabIndex={tab === "cards" ? 0 : -1}
        onClick={() => setTab("cards")} onKeyDown={onTabKeyDown}>Cards</button>
      <button id="agent-reviewer-tab-releases" type="button" role="tab" aria-selected={tab === "releases"}
        aria-controls="agent-reviewer-panel-releases" tabIndex={tab === "releases" ? 0 : -1}
        onClick={() => void openReleases()} onKeyDown={onTabKeyDown}>Releases</button>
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
  </main>;
}
