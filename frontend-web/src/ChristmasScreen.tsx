import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { useAuth } from "./auth/AuthProvider";
import { listEnrolledUsers } from "./api/usersApi";
import type { EnrolledUser } from "./api/usersApi";
import { christmasApi, giftStatuses } from "./api/christmasApi";
import type { ChristmasYear, ChildrenComparison, Dashboard, Gift, GiftCreate, GiftStatus, GiverSection, Recipient, Summary } from "./api/christmasApi";
import { budgetPercent, filterGifts, money, safeProductLink, shoppingLabels } from "./christmasPresentation";

type Tab = "dashboard" | "recipients" | "shopping";
type Editor = { kind: "recipient"; recipient?: Recipient } |
  { kind: "section"; recipient: Recipient; section?: GiverSection } |
  { kind: "gift"; recipientId: string; sectionId?: string; gift?: Gift };

const errorText = (error: unknown) => error instanceof Error ? error.message : "The Christmas request failed. Try again.";
const panel = "min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5";
const input = "w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-950 focus:border-emerald-600 focus:outline-none focus:ring-2 focus:ring-emerald-100";
const button = "rounded-lg bg-slate-900 px-4 py-2 text-sm font-bold text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50";
const secondary = "rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50";

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="block min-w-0 text-sm font-semibold text-slate-700">{label}<span className="mt-1 block">{children}</span></label>;
}

function SummaryView({ summary, compact = false }: { summary: Summary; compact?: boolean }) {
  const figures = [
    ["Budget", money(summary.budget)],
    ["Actual spent", money(summary.actual_spending)],
    ["Projected spent", money(summary.projected_spending)],
    ["Remaining now", money(summary.remaining_actual)],
    ["Remaining projected", money(summary.remaining_projected)],
  ];
  return <div className="min-w-0">
    <div className={`grid gap-2 ${compact ? "grid-cols-2 sm:grid-cols-3" : "grid-cols-2 sm:grid-cols-3 lg:grid-cols-5"}`}>
      {figures.map(([label, value]) => <div key={label} className="min-w-0 rounded-lg bg-slate-50 p-3">
        <span className="block text-xs font-semibold uppercase tracking-wide text-slate-600">{label}</span>
        <strong className={`block break-words text-lg tabular-nums ${label === "Remaining projected" && summary.over_budget_projected ? "text-red-700" : "text-slate-900"}`}>{value}</strong>
      </div>)}
    </div>
    <div className="mt-3 h-2 rounded-full bg-slate-100" role="progressbar" aria-label="Projected budget utilization" aria-valuenow={Math.round(budgetPercent(summary))} aria-valuemin={0} aria-valuemax={100}>
      <div className={`h-2 rounded-full ${summary.over_budget_projected ? "bg-red-600" : "bg-emerald-700"}`} style={{ width: `${budgetPercent(summary)}%` }} />
    </div>
    <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
      <span>{summary.gift_count} gifts</span>
      <span>{summary.unpriced_gift_count} without any price</span>
      <span>{summary.missing_actual_count} without actual price</span>
      {summary.over_budget_actual && <strong className="text-red-700">Actual spending over budget</strong>}
      {summary.over_budget_projected && <strong className="text-red-700">Projected spending over budget</strong>}
    </div>
  </div>;
}

function StatusCounts({ summary }: { summary: Summary }) {
  return <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">{giftStatuses.map((status) =>
    <div key={status} className="rounded-lg border border-slate-200 bg-white p-3">
      <strong className="block text-xl tabular-nums text-slate-900">{summary.status_counts[status]}</strong>
      <span className="text-sm text-slate-600">{shoppingLabels[status]}</span>
    </div>
  )}</div>;
}

function GiftRow({ gift, busy, onStatus, onEdit, onDelete }: {
  gift: Gift; busy: boolean; onStatus: (gift: Gift, status: GiftStatus) => void;
  onEdit: (gift: Gift) => void; onDelete: (gift: Gift) => void;
}) {
  const link = safeProductLink(gift.product_link);
  return <article className="min-w-0 rounded-lg border border-slate-200 bg-white p-3">
    <div className="flex min-w-0 flex-wrap items-start justify-between gap-3">
      <div className="min-w-0 flex-1">
        <h4 className="break-words font-bold text-slate-900">{gift.name}</h4>
        <p className="break-words text-xs text-slate-600">{gift.recipient_name}{gift.giver_name ? ` · ${gift.giver_name}` : ""}{gift.retailer ? ` · ${gift.retailer}` : ""}</p>
        <p className="mt-1 text-sm text-slate-700">Actual: {money(gift.actual_cost)} · Projected: {money(gift.actual_cost ?? gift.estimated_cost)}</p>
        {link && <a className="mt-1 inline-block break-all text-sm font-semibold text-emerald-800 underline" href={link} target="_blank" rel="noopener noreferrer">Open product link ↗</a>}
        {gift.product_link && !link && <span className="mt-1 block text-xs text-amber-800">Saved link is not an HTTP(S) address.</span>}
      </div>
      <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
        <select className={`${input} w-auto max-w-full text-sm`} value={gift.status} disabled={busy} aria-label={`Status for ${gift.name}`} onChange={(event) => onStatus(gift, event.target.value as GiftStatus)}>
          {giftStatuses.map((status) => <option key={status} value={status}>{shoppingLabels[status]}</option>)}
        </select>
        <button className={secondary} type="button" disabled={busy} onClick={() => onEdit(gift)}>Edit</button>
        <button className={secondary} type="button" disabled={busy} onClick={() => onDelete(gift)}>Delete</button>
      </div>
    </div>
  </article>;
}

function RecipientForm({ recipient, saving, onCancel, onSave }: {
  recipient?: Recipient; saving: boolean; onCancel: () => void;
  onSave: (values: { name: string; is_child: boolean; sort_order: number }) => void;
}) {
  const [name, setName] = useState(recipient?.name ?? "");
  const [isChild, setIsChild] = useState(recipient?.is_child ?? false);
  const [sortOrder, setSortOrder] = useState(recipient?.sort_order ?? 0);
  return <form onSubmit={(event) => { event.preventDefault(); onSave({ name: name.trim(), is_child: isChild, sort_order: sortOrder }); }} className="space-y-4">
    <Field label="Recipient name"><input className={input} value={name} onChange={(event) => setName(event.target.value)} required maxLength={200} /></Field>
    <label className="flex items-center gap-2 text-sm font-semibold"><input type="checkbox" checked={isChild} onChange={(event) => setIsChild(event.target.checked)} /> Child</label>
    <Field label="Display order"><input className={input} type="number" value={sortOrder} onChange={(event) => setSortOrder(Number(event.target.value))} /></Field>
    {!recipient && <p className="text-sm text-slate-600">New children start with Big Guy and Mom/Dad giver sections. Other recipients start with Gifts.</p>}
    <div className="flex flex-wrap gap-2"><button className={button} disabled={saving || !name.trim()}>Save recipient</button><button className={secondary} type="button" onClick={onCancel}>Cancel</button></div>
  </form>;
}

function SectionForm({ section, saving, onCancel, onSave }: {
  section?: GiverSection; saving: boolean; onCancel: () => void;
  onSave: (values: { name: string; budget: string; sort_order: number }) => void;
}) {
  const [name, setName] = useState(section?.name ?? "");
  const [budget, setBudget] = useState(section?.budget ?? "0.00");
  const [sortOrder, setSortOrder] = useState(section?.sort_order ?? 0);
  return <form onSubmit={(event) => { event.preventDefault(); onSave({ name: name.trim(), budget, sort_order: sortOrder }); }} className="space-y-4">
    <Field label="Giver section"><input className={input} value={name} onChange={(event) => setName(event.target.value)} required maxLength={120} /></Field>
    <Field label="Budget"><input className={input} type="number" min="0" step="0.01" value={budget} onChange={(event) => setBudget(event.target.value)} required /></Field>
    <Field label="Display order"><input className={input} type="number" value={sortOrder} onChange={(event) => setSortOrder(Number(event.target.value))} /></Field>
    <div className="flex flex-wrap gap-2"><button className={button} disabled={saving || !name.trim()}>Save section</button><button className={secondary} type="button" onClick={onCancel}>Cancel</button></div>
  </form>;
}

function GiftForm({ gift, initialRecipientId, initialSectionId, recipients, users, currentUserId, saving, onCancel, onSave }: {
  gift?: Gift; initialRecipientId: string; initialSectionId?: string; recipients: Recipient[]; users: EnrolledUser[];
  currentUserId: string | undefined; saving: boolean; onCancel: () => void;
  onSave: (recipientId: string, values: GiftCreate) => void;
}) {
  const [recipientId, setRecipientId] = useState(gift?.recipient_id ?? initialRecipientId);
  const recipient = recipients.find((item) => item.id === recipientId);
  const [sectionId, setSectionId] = useState(gift?.section_id ?? initialSectionId ?? recipient?.sections[0]?.id ?? "");
  const [name, setName] = useState(gift?.name ?? "");
  const [status, setStatus] = useState<GiftStatus>(gift?.status ?? "Idea");
  const [estimate, setEstimate] = useState(gift?.estimated_cost ?? "");
  const [actual, setActual] = useState(gift?.actual_cost ?? "");
  const [link, setLink] = useState(gift?.product_link ?? "");
  const [retailer, setRetailer] = useState(gift?.retailer ?? "");
  const [notes, setNotes] = useState(gift?.notes ?? "");
  const [location, setLocation] = useState(gift?.hiding_location ?? "");
  const [purchaserId, setPurchaserId] = useState(gift?.purchased_by_user_id ?? "");
  const knownPurchaser = users.some((user) => user.id === purchaserId);
  const purchaserOptions = users.length > 0;
  const values: GiftCreate = {
    section_id: sectionId, name: name.trim(), status,
    estimated_cost: estimate === "" ? null : estimate,
    actual_cost: actual === "" ? null : actual,
    product_link: link.trim() || null, retailer: retailer.trim() || null,
    notes: notes.trim() || null, hiding_location: location.trim() || null,
    purchased_by_user_id: purchaserId.trim() || null,
  };
  return <form className="space-y-4" onSubmit={(event: FormEvent) => { event.preventDefault(); onSave(recipientId, values); }}>
    <div className="grid gap-4 sm:grid-cols-2">
      <Field label="Recipient"><select className={input} value={recipientId} onChange={(event) => { const next = recipients.find((item) => item.id === event.target.value); setRecipientId(event.target.value); setSectionId(next?.sections[0]?.id ?? ""); }} required>
        {recipients.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></Field>
      <Field label="Giver section"><select className={input} value={sectionId} onChange={(event) => setSectionId(event.target.value)} required>
        {(recipient?.sections ?? []).map((section) => <option key={section.id} value={section.id}>{section.name}</option>)}
      </select></Field>
    </div>
    {!recipient?.sections.length && <p className="text-sm text-amber-800">Add a giver section before saving a gift.</p>}
    <Field label="Gift name"><input className={input} value={name} onChange={(event) => setName(event.target.value)} required maxLength={300} /></Field>
    <div className="grid gap-4 sm:grid-cols-3">
      <Field label="Status"><select className={input} value={status} onChange={(event) => setStatus(event.target.value as GiftStatus)}>{giftStatuses.map((item) => <option key={item} value={item}>{shoppingLabels[item]}</option>)}</select></Field>
      <Field label="Estimated cost"><input className={input} type="number" min="0" step="0.01" value={estimate} onChange={(event) => setEstimate(event.target.value)} placeholder="Unknown" /></Field>
      <Field label="Actual cost"><input className={input} type="number" min="0" step="0.01" value={actual} onChange={(event) => setActual(event.target.value)} placeholder="Unknown" /></Field>
    </div>
    <div className="grid gap-4 sm:grid-cols-2">
      <Field label="Product link"><input className={input} type="url" value={link} onChange={(event) => setLink(event.target.value)} maxLength={2048} placeholder="https://" /></Field>
      <Field label="Retailer"><input className={input} value={retailer} onChange={(event) => setRetailer(event.target.value)} maxLength={200} /></Field>
    </div>
    <Field label="Hiding location"><input className={input} value={location} onChange={(event) => setLocation(event.target.value)} maxLength={500} /></Field>
    <Field label="Notes"><textarea className={input} value={notes} onChange={(event) => setNotes(event.target.value)} rows={3} maxLength={20000} /></Field>
    {purchaserOptions ? <Field label="Purchased by"><select className={input} value={purchaserId} onChange={(event) => setPurchaserId(event.target.value)}>
      <option value="">Unassigned</option>
      {purchaserId && !knownPurchaser && <option value={purchaserId}>Saved purchaser ({purchaserId})</option>}
      {users.map((user) => <option key={user.id} value={user.id}>{user.display_name || user.email}</option>)}
    </select></Field> : <Field label="Purchased by"><div className="space-y-2">
      <div className="flex flex-wrap gap-2"><button className={secondary} type="button" onClick={() => setPurchaserId(currentUserId ?? "")}>Me</button>
        <button className={secondary} type="button" onClick={() => setPurchaserId("")}>Unassigned</button></div>
      <input className={input} value={purchaserId} onChange={(event) => setPurchaserId(event.target.value)} placeholder="Another member UUID, if known" aria-label="Purchased by member ID" />
    </div></Field>}
    <div className="flex flex-wrap gap-2"><button className={button} disabled={saving || !name.trim() || !sectionId}>Save gift</button><button className={secondary} type="button" onClick={onCancel}>Cancel</button></div>
  </form>;
}

export default function ChristmasScreen() {
  const { user } = useAuth();
  const [years, setYears] = useState<ChristmasYear[]>([]);
  const [year, setYear] = useState<number | null>(null);
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [comparison, setComparison] = useState<ChildrenComparison | null>(null);
  const [gifts, setGifts] = useState<Gift[]>([]);
  const [shopping, setShopping] = useState<Gift[]>([]);
  const [tab, setTab] = useState<Tab>("dashboard");
  const [editor, setEditor] = useState<Editor | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [users, setUsers] = useState<EnrolledUser[]>([]);
  const [newYear, setNewYear] = useState(String(new Date().getFullYear()));
  const [copyFrom, setCopyFrom] = useState("");
  const [showNewYear, setShowNewYear] = useState(false);
  const [search, setSearch] = useState("");
  const [filterRecipient, setFilterRecipient] = useState("");
  const [filterGiver, setFilterGiver] = useState("");
  const [filterStatus, setFilterStatus] = useState("");
  const requestSequence = useRef(0);

  useEffect(() => {
    let active = true;
    christmasApi.years().then((items) => {
      if (!active) return;
      setYears(items);
      const current = new Date().getFullYear();
      setYear(items.find((item) => item.year === current)?.year ?? items[0]?.year ?? null);
      setCopyFrom(items[0] ? String(items[0].year) : "");
      if (items.length === 0) setShowNewYear(true);
    }).catch((caught) => { if (active) setError(errorText(caught)); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (user?.role !== "admin") return;
    let active = true;
    listEnrolledUsers().then((items) => { if (active) setUsers(items); }).catch(() => {});
    return () => { active = false; };
  }, [user?.role]);

  const refresh = useCallback(async (selectedYear: number) => {
    const sequence = ++requestSequence.current;
    setLoading(true);
    try {
      const [nextDashboard, nextComparison, nextGifts, nextShopping] = await Promise.all([
        christmasApi.dashboard(selectedYear), christmasApi.childrenComparison(selectedYear),
        christmasApi.gifts(selectedYear), christmasApi.shoppingList(selectedYear),
      ]);
      if (sequence !== requestSequence.current) return;
      setDashboard(nextDashboard);
      setComparison(nextComparison);
      setGifts(nextGifts);
      setShopping(nextShopping);
      setError(null);
    } catch (caught) {
      if (sequence === requestSequence.current) setError(errorText(caught));
    } finally {
      if (sequence === requestSequence.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    // Recipients and giver sections may differ across years.
    setFilterRecipient("");
    setFilterGiver("");
    if (year === null) { requestSequence.current += 1; setDashboard(null); setComparison(null); setGifts([]); setShopping([]); return; }
    setDashboard(null);
    setComparison(null);
    setGifts([]);
    setShopping([]);
    void refresh(year);
  }, [year, refresh]);

  useEffect(() => {
    if (year === null) return;
    const onFocus = () => { if (!document.hidden) void refresh(year); };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onFocus);
    return () => { window.removeEventListener("focus", onFocus); document.removeEventListener("visibilitychange", onFocus); };
  }, [year, refresh]);

  const mutate = async (action: () => Promise<unknown>) => {
    if (year === null) return;
    setBusy(true);
    setError(null);
    try {
      await action();
      setEditor(null);
      await refresh(year);
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusy(false);
    }
  };

  const createYear = async (event: FormEvent) => {
    event.preventDefault();
    const target = Number(newYear);
    if (!Number.isInteger(target) || target < 1900 || target > 9999) { setError("Enter a year from 1900 to 9999."); return; }
    setBusy(true);
    setError(null);
    try {
      const created = await christmasApi.createYear(target, copyFrom ? Number(copyFrom) : null);
      setYears(await christmasApi.years());
      setYear(created.year);
      setShowNewYear(false);
      setTab("dashboard");
    } catch (caught) { setError(errorText(caught)); }
    finally { setBusy(false); }
  };

  const deleteRecipient = (recipient: Recipient) => {
    if (year === null || !window.confirm(`Remove ${recipient.name}? Gifts must be deleted or moved first.`)) return;
    void mutate(() => christmasApi.deleteRecipient(year, recipient.id));
  };
  const deleteSection = (recipient: Recipient, section: GiverSection) => {
    if (year === null || !window.confirm(`Remove ${section.name} for ${recipient.name}? Move or delete its gifts first.`)) return;
    void mutate(() => christmasApi.deleteSection(year, recipient.id, section.id));
  };
  const deleteGift = (gift: Gift) => {
    if (year === null || !window.confirm(`Delete “${gift.name}”?`)) return;
    void mutate(() => christmasApi.deleteGift(year, gift.id));
  };
  const changeStatus = (gift: Gift, status: GiftStatus) => {
    if (year === null || gift.status === status) return;
    void mutate(() => christmasApi.updateGift(year, gift.id, { status }));
  };
  const giftRow = (gift: Gift) => <GiftRow key={gift.id} gift={gift} busy={busy} onStatus={changeStatus}
    onEdit={(item) => setEditor({ kind: "gift", recipientId: item.recipient_id, gift: item })} onDelete={deleteGift} />;
  const recipients = dashboard?.recipients ?? [];
  const giverNames = [...new Set(recipients.flatMap((recipient) => recipient.sections.map((section) => section.name)))].sort();
  const shoppingItems = filterGifts(shopping, search, filterRecipient, filterGiver, filterStatus);

  return <main className="mx-auto w-full min-w-0 max-w-7xl px-3 py-6 text-slate-900 sm:px-5 sm:py-8">
    <div className="mb-6 flex min-w-0 flex-wrap items-end justify-between gap-3">
      <div className="min-w-0"><span className="text-xs font-bold uppercase tracking-widest text-emerald-800">Family plans · Christmas</span>
        <h1 className="mt-1 break-words text-3xl font-black tracking-tight">Christmas Planner</h1>
        <p className="mt-1 text-sm text-slate-600">Gifts, budgets, and shopping for everyone sharing this planner.</p>
      </div>
      <div className="flex w-full flex-wrap items-end gap-2 sm:w-auto">
        {years.length > 0 && <Field label="Christmas year"><select className={`${input} min-w-32`} value={year ?? ""} disabled={busy} onChange={(event) => { setEditor(null); setYear(Number(event.target.value)); }}>
          {years.map((item) => <option key={item.year} value={item.year}>{item.year}</option>)}
        </select></Field>}
        <button className={secondary} type="button" onClick={() => setShowNewYear((value) => !value)}>New year</button>
      </div>
    </div>

    {error && <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</div>}
    {showNewYear && <form className={`${panel} mb-5 space-y-3`} onSubmit={createYear}>
      <h2 className="text-lg font-bold">Initialize a Christmas year</h2>
      <p className="text-sm text-slate-600">Carry forward recipients, giver sections, and budgets from another year. Gifts and shopping completion are not copied.</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="New year"><input className={input} type="number" min="1900" max="9999" required value={newYear} onChange={(event) => setNewYear(event.target.value)} /></Field>
        <Field label="Copy from"><select className={input} value={copyFrom} onChange={(event) => setCopyFrom(event.target.value)}><option value="">Start empty</option>
          {years.map((item) => <option key={item.year} value={item.year}>{item.year}</option>)}
        </select></Field>
      </div>
      <button className={button} disabled={busy}>Create year</button>
    </form>}

    {year === null && !showNewYear && <div className={panel}>No Christmas years yet. Create one to begin planning.</div>}
    {year !== null && <>
      <nav aria-label="Christmas Planner sections" className="mb-5 flex flex-wrap gap-2">
        {(["dashboard", "recipients", "shopping"] as const).map((item) => <button key={item} type="button" onClick={() => setTab(item)}
          aria-current={tab === item ? "page" : undefined} className={tab === item ? button : secondary}>
          {item === "dashboard" ? "Dashboard" : item === "recipients" ? "Recipients & gifts" : "Shopping list"}
        </button>)}
      </nav>
      {loading && <p role="status" className="mb-4 text-sm text-slate-600">Refreshing Christmas plans…</p>}
      {!dashboard && !loading && !error && <div className={panel}>No data available for this year.</div>}
      {dashboard && tab === "dashboard" && <div className="space-y-5">
        <section className={panel}><h2 className="mb-4 text-xl font-bold">{year} budget and spending</h2><SummaryView summary={dashboard.summary} /></section>
        <section><h2 className="mb-3 text-xl font-bold">Shopping progress</h2><StatusCounts summary={dashboard.summary} /></section>
        <section><div className="mb-3 flex flex-wrap items-center justify-between gap-2"><h2 className="text-xl font-bold">Recipients</h2><button className={secondary} onClick={() => setTab("recipients")}>Manage recipients</button></div>
          <div className="grid gap-3 md:grid-cols-2">{recipients.map((recipient) => <article className={panel} key={recipient.id}>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2"><h3 className="text-lg font-bold">{recipient.name}</h3><span className={`rounded-full px-2 py-1 text-xs font-bold ${recipient.is_complete ? "bg-emerald-100 text-emerald-900" : "bg-amber-100 text-amber-900"}`}>{recipient.is_complete ? "Shopping complete" : "Shopping in progress"}</span></div>
            <SummaryView summary={recipient.summary} compact />
            <p className="mt-3 text-sm text-slate-600">{recipient.summary.status_counts.Wrapped} wrapped · {recipient.summary.status_counts.Idea} to purchase</p>
            <button className="mt-3 text-sm font-bold text-emerald-800 underline" onClick={() => setTab("recipients")}>View giver sections and gifts</button>
          </article>)}</div>
          {!recipients.length && <p className="text-sm text-slate-600">No recipients yet. Add one under Recipients & gifts.</p>}
        </section>
        <section className={panel}><h2 className="mb-3 text-xl font-bold">Children by giver</h2>
          {comparison?.children.length ? <div className="space-y-4">{comparison.children.map((child) => <article key={child.id} className="rounded-lg border border-slate-200 p-3">
            <h3 className="mb-3 text-lg font-bold">{child.name}</h3><div className="grid gap-3 lg:grid-cols-2">
              {child.sections.map((section) => <div key={section.id} className="min-w-0 rounded-lg bg-slate-50 p-3"><h4 className="mb-2 font-semibold">{section.name}</h4><SummaryView summary={section.summary} compact /></div>)}
            </div>
          </article>)}<div><h3 className="mb-2 font-semibold">All children by giver</h3><div className="grid gap-3 lg:grid-cols-2">{comparison.giver_totals.map((giver) => <div key={giver.name} className="min-w-0 rounded-lg bg-slate-50 p-3"><h4 className="mb-2 font-semibold">{giver.name}</h4><SummaryView summary={giver.summary} compact /></div>)}</div></div></div> : <p className="text-sm text-slate-600">Mark recipients as children to compare their giver budgets and gifts.</p>}
        </section>
      </div>}
      {dashboard && tab === "recipients" && <div className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-xl font-bold">Recipients and gifts</h2><button className={button} onClick={() => setEditor({ kind: "recipient" })}>Add recipient</button></div>
        {!recipients.length && <div className={panel}>Add a recipient to start planning gifts.</div>}
        {recipients.map((recipient) => <section key={recipient.id} className={`${panel} space-y-4`}>
          <div className="flex min-w-0 flex-wrap items-start justify-between gap-3">
            <div className="min-w-0"><h3 className="break-words text-xl font-bold">{recipient.name} {recipient.is_child && <span className="text-sm font-normal text-slate-600">· Child</span>}</h3>
              <p className="text-sm text-slate-600">{recipient.is_complete ? "Shopping complete" : "Shopping in progress"} · {recipient.summary.gift_count} gifts</p></div>
            <div className="flex flex-wrap gap-2">
              <button className={secondary} disabled={busy} onClick={() => { if (year !== null) void mutate(() => christmasApi.updateRecipient(year, recipient.id, { is_complete: !recipient.is_complete })); }}>
                {recipient.is_complete ? "Reopen shopping" : "Mark shopping complete"}</button>
              <button className={secondary} disabled={busy} onClick={() => setEditor({ kind: "recipient", recipient })}>Edit</button>
              <button className={secondary} disabled={busy} onClick={() => deleteRecipient(recipient)}>Remove</button>
            </div>
          </div>
          <SummaryView summary={recipient.summary} compact />
          <div className="flex flex-wrap justify-between gap-2 border-t border-slate-200 pt-4"><h4 className="text-lg font-bold">Giver sections</h4><button className={secondary} onClick={() => setEditor({ kind: "section", recipient })}>Add giver section</button></div>
          <div className="grid gap-4 xl:grid-cols-2">
            {recipient.sections.map((section) => <div key={section.id} className="min-w-0 space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-3 sm:p-4">
              <div className="flex min-w-0 flex-wrap items-start justify-between gap-2"><h5 className="break-words text-lg font-bold">{section.name}</h5>
                <div className="flex flex-wrap gap-2"><button className={secondary} onClick={() => setEditor({ kind: "section", recipient, section })}>Edit section</button>
                  <button className={secondary} disabled={busy} onClick={() => deleteSection(recipient, section)}>Remove</button></div></div>
              <SummaryView summary={section.summary} compact />
              <div className="flex flex-wrap items-center justify-between gap-2"><h6 className="font-bold">Gifts</h6><button className={secondary} onClick={() => setEditor({ kind: "gift", recipientId: recipient.id, sectionId: section.id })}>Add gift</button></div>
              <div className="space-y-2">{gifts.filter((gift) => gift.section_id === section.id).map(giftRow)}</div>
              {!gifts.some((gift) => gift.section_id === section.id) && <p className="text-sm text-slate-600">No gifts in this section.</p>}
            </div>)}
          </div>
          {!recipient.sections.length && <p className="text-sm text-slate-600">Add a giver section to set a budget and create gifts.</p>}
        </section>)}
      </div>}
      {dashboard && tab === "shopping" && <section className="space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-2"><div><h2 className="text-xl font-bold">Consolidated shopping list</h2><p className="text-sm text-slate-600">Search gifts across every recipient and giver section.</p></div>
          {recipients.length > 0 && <button className={button} onClick={() => setEditor({ kind: "gift", recipientId: recipients[0].id })}>Add gift</button>}</div>
        <div className={`${panel} grid gap-3 sm:grid-cols-2 lg:grid-cols-4`}>
          <Field label="Search"><input className={input} value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Gift, recipient, or retailer" /></Field>
          <Field label="Recipient"><select className={input} value={filterRecipient} onChange={(event) => setFilterRecipient(event.target.value)}><option value="">All recipients</option>{recipients.map((recipient) => <option key={recipient.id} value={recipient.id}>{recipient.name}</option>)}</select></Field>
          <Field label="Giver"><select className={input} value={filterGiver} onChange={(event) => setFilterGiver(event.target.value)}><option value="">All givers</option>{giverNames.map((giver) => <option key={giver} value={giver}>{giver}</option>)}</select></Field>
          <Field label="Status"><select className={input} value={filterStatus} onChange={(event) => setFilterStatus(event.target.value)}><option value="">All statuses</option>{giftStatuses.map((status) => <option key={status} value={status}>{shoppingLabels[status]}</option>)}</select></Field>
        </div>
        <StatusCounts summary={dashboard.summary} />
        <p className="text-sm text-slate-600">Showing {shoppingItems.length} of {shopping.length} gifts</p>
        <div className="grid gap-3 lg:grid-cols-2">{shoppingItems.map(giftRow)}</div>
        {!shoppingItems.length && <div className={panel}>No gifts match these filters.</div>}
      </section>}
    </>}

    {editor && dashboard && year !== null && <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-slate-950/60 p-2 sm:p-6" onMouseDown={(event) => { if (event.target === event.currentTarget && !busy) setEditor(null); }}>
      <div role="dialog" aria-modal="true" aria-label={editor.kind === "gift" ? "Gift editor" : editor.kind === "section" ? "Giver section editor" : "Recipient editor"} className="my-auto w-full min-w-0 max-w-2xl rounded-xl bg-white p-4 shadow-xl sm:p-6">
        <div className="mb-4 flex items-start justify-between gap-3"><h2 className="text-xl font-bold">{editor.kind === "gift" ? editor.gift ? "Edit gift" : "Add gift" : editor.kind === "section" ? editor.section ? "Edit giver section" : "Add giver section" : editor.recipient ? "Edit recipient" : "Add recipient"}</h2>
          <button type="button" className={secondary} onClick={() => setEditor(null)} disabled={busy} aria-label="Close editor">Close</button></div>
        {error && <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900">{error}</div>}
        {editor.kind === "recipient" && <RecipientForm key={editor.recipient?.id ?? "new-recipient"} recipient={editor.recipient} saving={busy} onCancel={() => setEditor(null)} onSave={(values) => {
          if (editor.recipient) void mutate(() => christmasApi.updateRecipient(year, editor.recipient!.id, values));
          else void mutate(() => christmasApi.createRecipient(year, values));
        }} />}
        {editor.kind === "section" && <SectionForm key={editor.section?.id ?? `new-${editor.recipient.id}`} section={editor.section} saving={busy} onCancel={() => setEditor(null)} onSave={(values) => {
          if (editor.section) void mutate(() => christmasApi.updateSection(year, editor.recipient.id, editor.section!.id, values));
          else void mutate(() => christmasApi.createSection(year, editor.recipient.id, values));
        }} />}
        {editor.kind === "gift" && <GiftForm key={editor.gift?.id ?? `new-${editor.recipientId}-${editor.sectionId}`} gift={editor.gift} initialRecipientId={editor.recipientId} initialSectionId={editor.sectionId} recipients={recipients} users={users} currentUserId={user?.id} saving={busy} onCancel={() => setEditor(null)} onSave={(recipientId, values) => {
          if (editor.gift) void mutate(() => christmasApi.updateGift(year, editor.gift!.id, { ...values, recipient_id: recipientId }));
          else void mutate(() => christmasApi.createGift(year, recipientId, values));
        }} />}
      </div>
    </div>}
  </main>;
}
