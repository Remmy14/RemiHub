import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { drinkTrackerApi as api, type Consumption, type ConsumptionInput, type Drink, type DrinkInput, type Photo, type Reaction, type ReactionInput, type Summary, type Symptom } from './api/drinkTrackerApi';

const field = 'w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-950';
const primary = 'rounded-lg bg-emerald-800 px-4 py-2 font-semibold text-white disabled:opacity-50';
const secondary = 'rounded-lg border border-slate-300 bg-white px-3 py-2 font-semibold text-slate-800';
const card = 'rounded-xl border border-slate-200 bg-white p-4 shadow-sm';
const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
const day = (date: Date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
const local = (value: string | Date) => { const d = new Date(value); return `${day(d)}T${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
const stamp = (value: string) => new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
const csv = (value: string[]) => value.join(', ');
const split = (value: string) => value.split(',').map(x => x.trim()).filter(Boolean);
const errorText = (e: unknown) => e instanceof Error ? e.message : 'Request failed';
const initialDrink = (): DrinkInput => ({ name: '', brand: null, drink_type: null, abv: null, ingredients: [], mixers: [], notes: null });
async function allPages<T>(fetch: (offset: number) => Promise<{ items: T[]; total: number }>): Promise<T[]> {
  const items: T[] = [];
  while (true) { const page = await fetch(items.length); items.push(...page.items); if (items.length >= page.total || !page.items.length) return items; }
}
function PhotoImage({ photo }: { photo: Photo }) {
  const [url, setUrl] = useState('');
  const [full, setFull] = useState('');
  useEffect(() => { let active = true; let object = ''; api.image(photo.thumbnail_url).then(blob => { object = URL.createObjectURL(blob); if (active) setUrl(object); else URL.revokeObjectURL(object); }).catch(() => {}); return () => { active = false; if (object) URL.revokeObjectURL(object); }; }, [photo.thumbnail_url]);
  useEffect(() => () => { if (full) URL.revokeObjectURL(full); }, [full]);
  async function openOriginal() { if (full) { setFull(''); return; } const blob = await api.image(photo.original_url); setFull(URL.createObjectURL(blob)); }
  return url ? <div><button type="button" onClick={openOriginal} aria-label={`Open ${photo.original_filename}`}><img className="h-24 w-24 rounded-lg object-cover" src={url} alt={photo.original_filename} /></button>{full && <img className="mt-2 max-h-96 max-w-full rounded-lg object-contain" src={full} alt={photo.original_filename} />}</div> : <span className="text-sm">Photo unavailable</span>;
}
function DrinkDefinitionForm({ current, onDone, onCancel }: { current?: Drink; onDone: (drink: Drink) => void; onCancel: () => void }) {
  const [form, setForm] = useState<DrinkInput>(current ? { name: current.name, brand: current.brand, drink_type: current.drink_type, abv: current.abv, ingredients: current.ingredients, mixers: current.mixers, notes: current.notes } : initialDrink());
  const [ingredients, setIngredients] = useState(csv(form.ingredients));
  const [mixers, setMixers] = useState(csv(form.mixers));
  const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  const set = (key: keyof DrinkInput, value: DrinkInput[keyof DrinkInput]) => setForm(f => ({ ...f, [key]: value }));
  async function save(event: FormEvent) { event.preventDefault(); setBusy(true); setError(''); try { const values = { ...form, ingredients: split(ingredients), mixers: split(mixers) }; onDone(current ? await api.updateDrink(current.id, values) : await api.createDrink(values)); } catch (e) { setError(errorText(e)); } finally { setBusy(false); } }
  return <form onSubmit={save} className="space-y-3">
    <label className="block text-sm font-semibold">Name<input className={field} value={form.name} maxLength={200} required onChange={e => set('name', e.target.value)} /></label>
    <div className="grid gap-3 sm:grid-cols-2"><label className="text-sm">Brand<input className={field} value={form.brand ?? ''} onChange={e => set('brand', e.target.value || null)} /></label><label className="text-sm">Type<input className={field} value={form.drink_type ?? ''} onChange={e => set('drink_type', e.target.value || null)} /></label></div>
    <label className="block text-sm">ABV %<input className={field} type="number" min="0" max="100" step="0.01" value={form.abv ?? ''} onChange={e => set('abv', e.target.value || null)} /></label>
    <label className="block text-sm">Ingredients<input className={field} value={ingredients} onChange={e => setIngredients(e.target.value)} placeholder="Comma separated" /></label>
    <label className="block text-sm">Mixers<input className={field} value={mixers} onChange={e => setMixers(e.target.value)} placeholder="Comma separated" /></label>
    <label className="block text-sm">Notes<textarea className={field} value={form.notes ?? ''} onChange={e => set('notes', e.target.value || null)} /></label>
    {error && <p role="alert" className="text-red-700">{error}</p>}<div className="flex gap-2"><button className={primary} disabled={busy}>Save drink</button><button type="button" className={secondary} onClick={onCancel}>Cancel</button></div>
  </form>;
}
function ConsumptionForm({ current, initialDrinkId, drinks, onDone, onCancel }: { current?: Consumption; initialDrinkId?: string; drinks: Drink[]; onDone: () => void; onCancel: () => void }) {
  const [selected, setSelected] = useState(initialDrinkId ?? current?.drink_id ?? '');
  const [when, setWhen] = useState(local(current?.consumed_at ?? new Date()));
  const [quantity, setQuantity] = useState(current?.quantity ?? '1');
  const [unit, setUnit] = useState<ConsumptionInput['quantity_unit']>(current?.quantity_unit ?? 'serving');
  const [notes, setNotes] = useState(current?.notes ?? '');
  const [creating, setCreating] = useState(false); const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  const [options, setOptions] = useState(drinks);
  useEffect(() => setOptions(drinks), [drinks]);
  async function save(event: FormEvent) { event.preventDefault(); setBusy(true); setError(''); try { const values = { drink_id: selected, consumed_at: new Date(when).toISOString(), quantity, quantity_unit: unit, notes: notes || null }; if (current) await api.updateConsumption(current.id, { consumed_at: values.consumed_at, quantity, quantity_unit: unit, notes: values.notes }); else await api.createConsumption(values); onDone(); } catch (e) { setError(errorText(e)); } finally { setBusy(false); } }
  if (creating) return <DrinkDefinitionForm onDone={d => { setOptions(items => [...items, d].sort((a,b) => a.name.localeCompare(b.name))); setSelected(d.id); setCreating(false); }} onCancel={() => setCreating(false)} />;
  return <form onSubmit={save} className="space-y-3">
    {current ? <p className="font-semibold">{current.drink_snapshot.name}</p> : <label className="block text-sm font-semibold">Saved drink<select className={field} value={selected} onChange={e => setSelected(e.target.value)} required><option value="">Choose a drink</option>{options.map(d => <option key={d.id} value={d.id}>{d.name}{d.brand ? ` · ${d.brand}` : ''}</option>)}</select></label>}
    {!current && <button type="button" className="text-sm font-semibold text-emerald-800 underline" onClick={() => setCreating(true)}>+ New drink</button>}
    <div className="grid gap-3 sm:grid-cols-2"><label className="text-sm">When<input className={field} type="datetime-local" value={when} required onChange={e => setWhen(e.target.value)} /></label><label className="text-sm">Quantity<input className={field} type="number" min="0.01" step="0.01" value={quantity} required onChange={e => setQuantity(e.target.value)} /></label></div>
    <label className="block text-sm">Unit<select className={field} value={unit} onChange={e => setUnit(e.target.value as ConsumptionInput['quantity_unit'])}><option value="serving">Serving</option><option value="ml">ml</option><option value="oz">oz</option></select></label>
    <label className="block text-sm">Notes (optional)<textarea className={field} value={notes} onChange={e => setNotes(e.target.value)} /></label>
    {error && <p role="alert" className="text-red-700">{error}</p>}<div className="flex gap-2"><button className={primary} disabled={busy}>Save</button><button type="button" className={secondary} onClick={onCancel}>Cancel</button></div>
  </form>;
}
function ReactionForm({ current, date, dayConsumptions, symptoms, onDone, onCancel }: { current?: Reaction; date?: string; dayConsumptions: Consumption[]; symptoms: Symptom[]; onDone: () => void; onCancel: () => void }) {
  const [when, setWhen] = useState(current ? local(current.occurred_at) : date ? `${date}T${local(new Date()).slice(11)}` : local(new Date()));
  const [severity, setSeverity] = useState(current?.severity ?? 0);
  const [selectedSymptoms, setSelectedSymptoms] = useState(current?.symptom_ids ?? [] as string[]);
  const [selectedConsumptions, setSelectedConsumptions] = useState(current?.consumption_ids ?? [] as string[]);
  const [options, setOptions] = useState(symptoms); const [newSymptom, setNewSymptom] = useState('');
  const [linkedDetails, setLinkedDetails] = useState<Consumption[]>([]);
  const [older, setOlder] = useState<Consumption[]>([]); const [showOlder, setShowOlder] = useState(false);
  const [olderDate, setOlderDate] = useState(current ? day(new Date(current.occurred_at)) : date ?? day(new Date()));
  const [nextOffset, setNextOffset] = useState(0); const [olderTotal, setOlderTotal] = useState(0);
  const [loadingOlder, setLoadingOlder] = useState(false); const [searchedOlder, setSearchedOlder] = useState(false);
  const [onset, setOnset] = useState(current?.onset_at ? local(current.onset_at) : '');
  const [duration, setDuration] = useState(current?.duration_minutes?.toString() ?? '');
  const [areas, setAreas] = useState(csv(current?.body_areas ?? []));
  const [treatment, setTreatment] = useState(current?.treatment ?? ''); const [notes, setNotes] = useState(current?.notes ?? '');
  const [files, setFiles] = useState<File[]>([]); const [savedId, setSavedId] = useState<string>(); const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  useEffect(() => setOptions(symptoms), [symptoms]);
  useEffect(() => { if (!current?.consumption_ids.length) return; let active = true; Promise.all(current.consumption_ids.map(id => api.consumption(id))).then(items => { if (active) setLinkedDetails(items); }).catch(() => {}); return () => { active = false; }; }, [current]);
  const toggle = (items: string[], id: string) => items.includes(id) ? items.filter(x => x !== id) : [...items, id];
  async function addSymptom() { if (!newSymptom.trim()) return; try { const item = await api.createSymptom(newSymptom.trim()); setOptions(x => [...x, item].sort((a,b) => a.name.localeCompare(b.name))); setSelectedSymptoms(x => [...x, item.id]); setNewSymptom(''); } catch (e) { setError(errorText(e)); } }
  async function loadOlder(offset = 0) {
    if (!olderDate) return;
    setLoadingOlder(true); setError('');
    try {
      const page = await api.consumptions(olderDate, olderDate, timezone, offset, 50);
      setOlder(items => offset ? [...items, ...page.items] : page.items);
      setNextOffset(offset + page.items.length);
      setOlderTotal(page.total);
      setSearchedOlder(true);
    } catch (e) { setError(errorText(e)); }
    finally { setLoadingOlder(false); }
  }
  async function save(event: FormEvent) { event.preventDefault(); setBusy(true); setError(''); const values: ReactionInput = { occurred_at: new Date(when).toISOString(), severity, onset_at: onset ? new Date(onset).toISOString() : null, duration_minutes: duration ? Number(duration) : null, body_areas: split(areas), treatment: treatment || null, notes: notes || null, symptom_ids: selectedSymptoms, consumption_ids: selectedConsumptions }; try { const result = current || savedId ? await api.updateReaction(current?.id ?? savedId!, values) : await api.createReaction(values); setSavedId(result.id); for (let i = 0; i < files.length; i++) { await api.uploadPhoto(result.id, files[i]); setFiles(files.slice(i + 1)); } onDone(); } catch (e) { setError(errorText(e)); } finally { setBusy(false); } }
  const linkedOptions = [...new Map([...dayConsumptions, ...linkedDetails, ...older].map(c => [c.id, c])).values()];
  return <form onSubmit={save} className="space-y-4">
    <div className="grid gap-3 sm:grid-cols-2"><label className="text-sm">Reaction time<input className={field} type="datetime-local" value={when} required onChange={e => setWhen(e.target.value)} /></label><label className="text-sm">Severity: {severity}/10<input className="w-full" type="range" min="0" max="10" value={severity} onChange={e => setSeverity(Number(e.target.value))} /></label></div>
    <fieldset><legend className="font-semibold">Symptoms</legend><div className="mt-2 flex flex-wrap gap-2">{options.map(s => <button key={s.id} type="button" aria-pressed={selectedSymptoms.includes(s.id)} className={selectedSymptoms.includes(s.id) ? primary : secondary} onClick={() => setSelectedSymptoms(toggle(selectedSymptoms,s.id))}>{s.name}</button>)}</div><div className="mt-2 flex gap-2"><input className={field} value={newSymptom} maxLength={200} placeholder="New symptom" onChange={e => setNewSymptom(e.target.value)} /><button type="button" className={secondary} onClick={addSymptom}>Add</button></div></fieldset>
    <fieldset><legend className="font-semibold">Related drinks (optional)</legend><div className="mt-2 space-y-2">{linkedOptions.map(c => <label key={c.id} className="flex items-center gap-2 text-sm"><input type="checkbox" checked={selectedConsumptions.includes(c.id)} onChange={() => { setSelectedConsumptions(toggle(selectedConsumptions,c.id)); if (!selectedConsumptions.includes(c.id)) setLinkedDetails(items => items.some(item => item.id === c.id) ? items : [...items,c]); }} />{c.drink_snapshot.name} · {stamp(c.consumed_at)}</label>)}</div><button type="button" className="mt-2 text-sm font-semibold text-emerald-800 underline" aria-expanded={showOlder} onClick={() => setShowOlder(value => !value)}>Find earlier drinks</button>
      {showOlder && <div className="mt-3 flex flex-wrap items-end gap-2 rounded-lg bg-slate-50 p-3"><label className="text-sm">Consumption date<input className={field} type="date" value={olderDate} max={day(new Date(when))} disabled={loadingOlder} onChange={e => { setOlderDate(e.target.value); setOlder([]); setNextOffset(0); setOlderTotal(0); setSearchedOlder(false); }} /></label><button type="button" className={secondary} disabled={loadingOlder || !olderDate} onClick={() => loadOlder(0)}>Search date</button>{olderTotal > 0 && <span className="text-sm text-slate-600">Showing {Math.min(nextOffset,olderTotal)} of {olderTotal}</span>}{older.length > 0 && nextOffset < olderTotal && <button type="button" className={secondary} disabled={loadingOlder} onClick={() => loadOlder(nextOffset)}>Load more</button>}{!loadingOlder && older.length === 0 && <span className="text-sm text-slate-600">{searchedOlder ? 'No drinks on this date.' : 'Choose a date to find a drink.'}</span>}</div>}
    </fieldset>
    <details><summary className="cursor-pointer font-semibold">More details</summary><div className="mt-3 space-y-3"><label className="block text-sm">Onset<input className={field} type="datetime-local" value={onset} onChange={e => setOnset(e.target.value)} /></label><label className="block text-sm">Duration (minutes)<input className={field} type="number" min="0" value={duration} onChange={e => setDuration(e.target.value)} /></label><label className="block text-sm">Affected body areas<input className={field} value={areas} onChange={e => setAreas(e.target.value)} placeholder="Comma separated" /></label><label className="block text-sm">Treatment<input className={field} value={treatment} onChange={e => setTreatment(e.target.value)} /></label><label className="block text-sm">Notes<textarea className={field} value={notes} onChange={e => setNotes(e.target.value)} /></label><label className="block text-sm">Photos<input className={field} type="file" accept="image/jpeg,image/png,image/webp" multiple onChange={e => setFiles(Array.from(e.target.files ?? []))} /></label></div></details>
    {error && <p role="alert" className="text-red-700">{error}</p>}<div className="flex gap-2"><button className={primary} disabled={busy}>Save reaction</button><button type="button" className={secondary} onClick={savedId ? onDone : onCancel}>Cancel</button></div>
  </form>;
}
function ReactionPhotos({ id, refresh }: { id: string; refresh: number }) {
  const [photos, setPhotos] = useState<Photo[]>([]);
  useEffect(() => { let active = true; api.photos(id).then(p => { if (active) setPhotos(p); }).catch(() => {}); return () => { active = false; }; }, [id, refresh]);
  return photos.length ? <div className="mt-2 flex flex-wrap gap-3">{photos.map(p => <div key={p.id}><PhotoImage photo={p} /><button className="block text-xs text-red-700 underline" onClick={async () => { if (window.confirm('Delete photo?')) { await api.deletePhoto(id,p.id); setPhotos(x => x.filter(a => a.id !== p.id)); } }}>Delete photo</button></div>)}</div> : null;
}
export default function DrinkTrackerScreen() {
  const [tab, setTab] = useState<'journal'|'drinks'|'statistics'>('journal');
  const [mode, setMode] = useState<'drink'|'reaction'|null>(null);
  const [editingDrink, setEditingDrink] = useState<Drink|null>(null); const [editingConsumption, setEditingConsumption] = useState<Consumption|null>(null); const [editingReaction, setEditingReaction] = useState<Reaction|null>(null);
  const [contextDay, setContextDay] = useState<string|null>(null); const [quickDrink, setQuickDrink] = useState<string|undefined>();
  const [filterOpen, setFilterOpen] = useState(false); const [start, setStart] = useState(day(new Date(Date.now()-29*86400000))); const [end, setEnd] = useState(day(new Date()));
  const [search, setSearch] = useState(''); const [drinks, setDrinks] = useState<Drink[]>([]); const [consumptions, setConsumptions] = useState<Consumption[]>([]); const [reactions, setReactions] = useState<Reaction[]>([]); const [symptoms, setSymptoms] = useState<Symptom[]>([]); const [summary, setSummary] = useState<Summary|null>(null); const [refresh, setRefresh] = useState(0); const [error, setError] = useState('');
  useEffect(() => { let active = true; Promise.all([allPages(o => api.drinks('',o)), allPages(o => api.consumptions(start,end,timezone,o)), allPages(o => api.reactions(start,end,timezone,o)), api.symptoms(), api.summary(start,end,timezone)]).then(([d,c,r,s,stats]) => { if (active) { setDrinks(d); setConsumptions(c); setReactions(r); setSymptoms(s); setSummary(stats); setError(''); } }).catch(e => { if (active) setError(errorText(e)); }); return () => { active = false; }; }, [start,end,refresh]);
  const groups = useMemo(() => { const rows = new Map<string,{ drinks: Consumption[]; reactions: Reaction[] }>(); for (const c of consumptions) { const key=day(new Date(c.consumed_at)); if (!rows.has(key)) rows.set(key,{drinks:[],reactions:[]}); rows.get(key)!.drinks.push(c); } for (const r of reactions) { const key=day(new Date(r.occurred_at)); if (!rows.has(key)) rows.set(key,{drinks:[],reactions:[]}); rows.get(key)!.reactions.push(r); } return [...rows.entries()].sort((a,b) => b[0].localeCompare(a[0])); }, [consumptions,reactions]);
  const done = () => { setRefresh(x => x+1); setMode(null); setContextDay(null); setEditingDrink(null); setEditingConsumption(null); setEditingReaction(null); setQuickDrink(undefined); };
  const close = () => { setMode(null); setContextDay(null); setEditingDrink(null); setEditingConsumption(null); setEditingReaction(null); setQuickDrink(undefined); };
  const run = async (task: () => Promise<unknown>) => { try { await task(); done(); } catch (e) { setError(errorText(e)); } };
  const journalForm = mode === 'drink' ? <ConsumptionForm key={editingConsumption?.id ?? quickDrink ?? 'new'} current={editingConsumption ?? undefined} initialDrinkId={quickDrink} drinks={drinks} onDone={done} onCancel={close} /> : mode === 'reaction' && !contextDay ? <ReactionForm key={editingReaction?.id ?? 'new'} current={editingReaction ?? undefined} dayConsumptions={consumptions.filter(c => day(new Date(c.consumed_at))===day(new Date()))} symptoms={symptoms} onDone={done} onCancel={close} /> : null;
  return <main className="mx-auto max-w-5xl space-y-5 px-3 py-5 sm:px-6"><header><h1 className="text-2xl font-bold text-slate-950">Drink Tracker</h1><p className="text-sm text-slate-600">Your shared drink and reaction journal</p></header>
    <nav aria-label="Drink Tracker tabs" className="flex gap-2 border-b border-slate-200">{(['journal','drinks','statistics'] as const).map(t => <button key={t} className={`px-3 py-2 font-semibold capitalize ${tab===t?'border-b-2 border-emerald-800 text-emerald-900':'text-slate-600'}`} aria-current={tab===t?'page':undefined} onClick={() => { setTab(t); close(); }}>{t}</button>)}</nav>
    {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">{error}</p>}
    {tab==='journal' && <section className="space-y-4"><div className="flex flex-wrap gap-2"><button className={primary} onClick={() => { close(); setMode('drink'); }}>Log Drink</button><button className={primary} onClick={() => { close(); setMode('reaction'); }}>Log Reaction</button></div>
      {journalForm && <div className={card}>{journalForm}</div>}
      <div><button className="text-sm font-semibold text-emerald-800 underline" onClick={() => setFilterOpen(x => !x)} aria-expanded={filterOpen}>History filter</button>{filterOpen && <div className="mt-2 flex flex-wrap items-end gap-2"><label className="text-sm">From<input className={field} type="date" value={start} onChange={e => setStart(e.target.value)} /></label><label className="text-sm">To<input className={field} type="date" value={end} onChange={e => setEnd(e.target.value)} /></label><button className={secondary} onClick={() => setStart(day(new Date(new Date(start).getTime()-30*86400000)))}>Older 30 days</button></div>}</div>
      {groups.length===0 && <p className="rounded-lg bg-slate-50 p-5 text-slate-600">No entries in this period. Use Log Drink or Log Reaction to begin.</p>}
      {groups.map(([date,entries]) => <details key={date} className={card}><summary className="cursor-pointer font-semibold">{new Date(`${date}T12:00:00`).toLocaleDateString(undefined,{dateStyle:'full'})}<span className="ml-2 text-sm font-normal text-slate-600">{entries.drinks.length} drinks · {entries.reactions.length} reactions{entries.reactions.length ? ` · Max severity ${Math.max(...entries.reactions.map(r => r.severity))}/10` : ''}</span></summary><div className="mt-4 space-y-3"><button className={secondary} onClick={() => { close(); setMode('reaction'); setContextDay(date); }}>Log reaction for this day</button>{mode==='reaction' && contextDay===date && <div className="rounded-lg bg-emerald-50 p-3"><ReactionForm date={date} dayConsumptions={entries.drinks} symptoms={symptoms} onDone={done} onCancel={close} /></div>}
        {entries.drinks.map(c => <div key={c.id} className="border-t border-slate-200 pt-3"><p className="font-semibold">{c.drink_snapshot.name} <span className="text-sm font-normal text-slate-600">{stamp(c.consumed_at)} · {c.quantity} {c.quantity_unit}</span></p><p className="text-sm text-slate-600">{c.reaction_state==='no_reaction'?'Explicit no reaction':c.reaction_state==='reaction'?'Reaction recorded':'Reaction not recorded'}</p>{c.notes && <p className="text-sm">{c.notes}</p>}<div className="mt-2 flex flex-wrap gap-2"><button className={secondary} onClick={() => { close(); setEditingConsumption(c); setMode('drink'); }}>Edit</button>{c.reaction_state!=='reaction' && <button className={secondary} onClick={() => run(() => api.assess(c.id,c.reaction_state!=='no_reaction'))}>{c.reaction_state==='no_reaction'?'Clear assessment':'Mark no reaction'}</button>}<button className={secondary} onClick={() => { if (window.confirm('Delete consumption?')) run(() => api.deleteConsumption(c.id)); }}>Delete</button></div></div>)}
        {entries.reactions.map(r => <div key={r.id} className="border-t border-slate-200 pt-3"><p className="font-semibold">Reaction · {r.severity}/10 <span className="text-sm font-normal text-slate-600">{stamp(r.occurred_at)}</span></p>{r.symptom_ids.length>0 && <p className="text-sm">{r.symptom_ids.map(id => symptoms.find(s => s.id===id)?.name).filter(Boolean).join(', ')}</p>}{r.notes && <p className="text-sm">{r.notes}</p>}<ReactionPhotos id={r.id} refresh={refresh} /><div className="mt-2 flex gap-2"><button className={secondary} onClick={() => { close(); setEditingReaction(r); setMode('reaction'); }}>Edit</button><button className={secondary} onClick={() => { if (window.confirm('Delete reaction?')) run(() => api.deleteReaction(r.id)); }}>Delete</button></div></div>)}</div></details>)}
    </section>}
    {tab==='drinks' && <section className="space-y-4"><div className="flex gap-2"><input className={field} aria-label="Search drinks" placeholder="Search saved drinks" value={search} onChange={e => setSearch(e.target.value)} /><button className={primary} onClick={() => setEditingDrink({ id:'', ...initialDrink(), archived_at:null } as Drink)}>New drink</button></div>{editingDrink && <div className={card}><DrinkDefinitionForm key={editingDrink.id || 'new'} current={editingDrink.id?editingDrink:undefined} onDone={done} onCancel={() => setEditingDrink(null)} /></div>}{drinks.filter(d => `${d.name} ${d.brand ?? ''} ${d.drink_type ?? ''}`.toLowerCase().includes(search.toLowerCase())).map(d => <div className={card} key={d.id}><h2 className="font-semibold">{d.name}{d.brand ? ` · ${d.brand}` : ''}</h2><p className="text-sm text-slate-600">{[d.drink_type,d.abv ? `${d.abv}% ABV` : null].filter(Boolean).join(' · ')}</p><div className="mt-3 flex gap-2"><button className={primary} onClick={() => { setTab('journal'); close(); setQuickDrink(d.id); setMode('drink'); }}>Log drink</button><button className={secondary} onClick={() => setEditingDrink(d)}>Edit</button><button className={secondary} onClick={() => { if (window.confirm('Archive drink? Historical entries will remain.')) run(() => api.deleteDrink(d.id)); }}>Archive</button></div></div>)}</section>}
    {tab==='statistics' && <section className={card}><h2 className="text-lg font-bold">Statistics</h2><p className="mb-3 text-sm text-slate-600">{start} to {end}</p>{summary && <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">{([['Drinks',summary.drink_count],['Drinking days',summary.drinking_days],['Reactions',summary.reaction_count],['Drinks with reactions',summary.drinks_with_reaction],['Explicit no reaction',summary.explicit_no_reaction_count],['Not recorded',summary.not_recorded_count],['Average severity',summary.average_recorded_severity?.toFixed(1) ?? '—'],['Max severity',summary.maximum_recorded_severity ?? '—']] as [string,string|number][]).map(([label,value]) => <div key={label} className="rounded-lg bg-slate-50 p-3"><strong className="block text-2xl">{value}</strong><span className="text-sm text-slate-600">{label}</span></div>)}</div>}</section>}
  </main>;
}
