import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { humidorApi as api } from './api/humidorApi';
import { useAuth } from './auth/AuthProvider';
import { appendUnique, catalogChoices, clearPending, groupPlacements, readPending, savePending, showLoadFailure } from './humidorState';
import type { PendingSmoke, SmokeRequest } from './humidorState';
import type { Batch, BatchPlacement, Cigar, CigarInput, Dashboard, Event, Location, Match, Photo, Placement, ProviderVariant, Smoke } from './api/humidorApi';

const field = 'mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-950';
const button = 'rounded-lg bg-emerald-800 px-3 py-2 font-semibold text-white disabled:opacity-50';
const light = 'rounded-lg border border-slate-300 px-3 py-2 font-semibold text-slate-800';
const empty = (): CigarInput => ({ brand: '', name: '', line: null, vitola: null, length: null, ring: null, wrapper: null, binder: null, filler: null, origin: null, strength: null, flavors: [], provider: null, source_id: null, source_url: null });
const localParts = (date: Date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}T${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`;
const day = () => localParts(new Date()).slice(0, 10);
const now = () => localParts(new Date());
const stamp = (value: string) => new Date(value).toLocaleDateString();
const errorText = (e: unknown) => e instanceof Error ? e.message : 'Request failed';
const iso = (value: string) => new Date(value).toISOString();
const fold = (value: string) => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/\s+/g, ' ').trim();
const providerLabel = (provider: string | null) => provider === 'cigar_shelf' ? 'The Cigar Shelf' : provider === 'elite' ? 'Elite Cigar Library' : 'Manual';

function PhotoView({ smokeId, photo }: { smokeId: string; photo: Photo }) {
  const [url, setUrl] = useState('');
  useEffect(() => { let alive = true; let object = ''; api.image(smokeId, photo.id, 'thumbnail').then(blob => { object = URL.createObjectURL(blob); if (alive) setUrl(object); else URL.revokeObjectURL(object); }).catch(() => {}); return () => { alive = false; if (object) URL.revokeObjectURL(object); }; }, [smokeId, photo.id]);
  return url ? <img alt="Smoking journal" src={url} className="h-24 w-24 rounded-lg object-cover" /> : <span>Photo unavailable</span>;
}

export default function HumidorScreen() {
  const { user } = useAuth();
  const owner = user?.id ?? '';
  const ownerRef = useRef(owner);
  ownerRef.current = owner;
  const loadedDataOwner = useRef('');
  const loadFailedOwner = useRef('');
  const searchSequence = useRef(0);
  const pageSequence = useRef(0);
  const smokeInFlight = useRef(false);
  const [loadedOwner, setLoadedOwner] = useState('');
  const [pendingSmoke, setPendingSmoke] = useState<PendingSmoke | null>(null);
  const [loadState, setLoadState] = useState<'loading' | 'ready' | 'unavailable'>('loading');
  const [tab, setTab] = useState<'dashboard' | 'inventory' | 'catalog' | 'experiences' | 'history'>('dashboard');
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [locations, setLocations] = useState<Location[]>([]);
  const [cigars, setCigars] = useState<Cigar[]>([]);
  const [inventory, setInventory] = useState<Placement[]>([]);
  const [inventoryTotal, setInventoryTotal] = useState(0);
  const [inventoryOffset, setInventoryOffset] = useState(0);
  const [smokes, setSmokes] = useState<Smoke[]>([]);
  const [smokesTotal, setSmokesTotal] = useState(0);
  const [smokesOffset, setSmokesOffset] = useState(0);
  const [history, setHistory] = useState<Event[]>([]);
  const [historyTotal, setHistoryTotal] = useState(0);
  const [historyOffset, setHistoryOffset] = useState(0);
  const [loadingPage, setLoadingPage] = useState<'inventory' | 'smokes' | 'history' | null>(null);
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [query, setQuery] = useState('');
  const [matches, setMatches] = useState<Match[]>([]);
  const [localMatches, setLocalMatches] = useState<Cigar[]>([]);
  const [searchedQuery, setSearchedQuery] = useState('');
  const [nextLocalOffset, setNextLocalOffset] = useState<number | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [providerErrors, setProviderErrors] = useState<string[]>([]);
  const [providerMore, setProviderMore] = useState<Record<string, { more: boolean; total: number | null; returned: number }>>({});
  const [eliteVariants, setEliteVariants] = useState<ProviderVariant[]>([]);
  const [savedVariant, setSavedVariant] = useState<Cigar | null>(null);
  const [editing, setEditing] = useState<CigarInput | null>(null);
  const [editingId, setEditingId] = useState<string | undefined>();
  const [flavors, setFlavors] = useState('');
  const [sourceEdited, setSourceEdited] = useState(false);
  const [locationName, setLocationName] = useState('');
  const [travel, setTravel] = useState(false);
  const [locationEditing, setLocationEditing] = useState<string | null>(null);
  const [locationDraft, setLocationDraft] = useState('');
  const [travelDraft, setTravelDraft] = useState(false);
  const [cigarId, setCigarId] = useState('');
  const [locationId, setLocationId] = useState('');
  const [quantity, setQuantity] = useState(1);
  const [acquiredOn, setAcquiredOn] = useState(day());
  const [placedAt, setPlacedAt] = useState(now());
  const [selected, setSelected] = useState<Placement | null>(null);
  const [action, setAction] = useState<'smoke' | 'remove' | 'adjust' | 'transfer' | null>(null);
  const [moveQuantity, setMoveQuantity] = useState(1);
  const [destination, setDestination] = useState('');
  const [notes, setNotes] = useState('');
  const [otherNotes, setOtherNotes] = useState('');
  const [rating, setRating] = useState(8);
  const [flavorText, setFlavorText] = useState('');
  const [actionDate, setActionDate] = useState(now());
  const [files, setFiles] = useState<File[]>([]);
  const [batches, setBatches] = useState<Batch[]>([]);
  const [batchPlacements, setBatchPlacements] = useState<BatchPlacement[]>([]);
  const [openCigarId, setOpenCigarId] = useState('');
  const [openBatchId, setOpenBatchId] = useState('');
  const [filterLocation, setFilterLocation] = useState('');
  const [filterCigar, setFilterCigar] = useState('');
  const [filterText, setFilterText] = useState('');
  const [filterAge, setFilterAge] = useState('');
  const [filterRest, setFilterRest] = useState('');
  const [filterWrapper, setFilterWrapper] = useState('');
  const [filterStrength, setFilterStrength] = useState('');
  const [photos, setPhotos] = useState<Record<string, Photo[]>>({});

  useEffect(() => { searchSequence.current += 1; pageSequence.current += 1; setPendingSmoke(owner ? readPending(owner) : null); setLoadedOwner(owner); setLocalMatches([]); setSearchedQuery(''); setNextLocalOffset(null); setMatches([]); setEliteVariants([]); setSavedVariant(null); setSelected(null); setAction(null); setPhotos({}); setCigarId(''); setFilterCigar(''); setFilterLocation(''); setOpenCigarId(''); setOpenBatchId(''); setBatches([]); setBatchPlacements([]); }, [owner]);
  useEffect(() => {
    let active = true;
    pageSequence.current += 1;
    setLoadState(previous => loadedDataOwner.current !== owner || previous === 'unavailable' ? 'loading' : previous);
    Promise.all([api.locations(), api.cigars(), api.inventory({ cigar_id: filterCigar, location_id: filterLocation, q: filterText, min_age_days: filterAge, min_rest_days: filterRest, wrapper: filterWrapper, strength: filterStrength }), api.smokes(filterCigar), api.history(), api.dashboard()])
      .then(([l, c, i, s, h, d]) => {
        if (!active) return;
        setLocations(l); setCigars(c.items);
        setInventory(i.items); setInventoryTotal(i.total); setInventoryOffset(i.items.length);
        setSmokes(s.items); setSmokesTotal(s.total); setSmokesOffset(s.items.length);
        setHistory(h.items); setHistoryTotal(h.total); setHistoryOffset(h.items.length);
        setDashboard(d); loadedDataOwner.current = owner; loadFailedOwner.current = '';
        setLoadState('ready'); setError('');
      })
      .catch(e => { if (active) { loadFailedOwner.current = owner; setLoadState('unavailable'); setError(errorText(e)); } });
    return () => { active = false; pageSequence.current += 1; };
  }, [owner, refresh, filterLocation, filterCigar, filterText, filterAge, filterRest, filterWrapper, filterStrength]);
  useEffect(() => {
    if (!openCigarId) return;
    let active = true;
    api.batches(openCigarId).then(items => { if (active) setBatches(items); }).catch(e => { if (active) setError(errorText(e)); });
    if (openBatchId) api.batchPlacements(openBatchId).then(items => { if (active) setBatchPlacements(items); }).catch(e => { if (active) setError(errorText(e)); });
    return () => { active = false; };
  }, [owner, refresh, openCigarId, openBatchId]);
  useEffect(() => {
    if (!savedVariant) return;
    const requestedOwner = owner;
    let active = true;
    api.cigar(savedVariant.id).then(cigar => { if (active && ownerRef.current === requestedOwner) setSavedVariant(cigar); }).catch(() => {});
    return () => { active = false; };
  }, [owner, refresh, savedVariant?.id]);
  async function loadPage(kind: 'inventory' | 'smokes' | 'history') {
    if (loadingPage || loadState !== 'ready') return;
    const sequence = pageSequence.current;
    const requestedOwner = owner;
    setLoadingPage(kind); setError('');
    try {
      if (kind === 'inventory') {
        const page = await api.inventory({ cigar_id: filterCigar, location_id: filterLocation, q: filterText, min_age_days: filterAge, min_rest_days: filterRest, wrapper: filterWrapper, strength: filterStrength }, inventoryOffset);
        if (sequence !== pageSequence.current || requestedOwner !== ownerRef.current) return;
        setInventory(current => appendUnique(current, page.items)); setInventoryOffset(inventoryOffset + page.items.length); setInventoryTotal(page.total);
      } else if (kind === 'smokes') {
        const page = await api.smokes(filterCigar, smokesOffset);
        if (sequence !== pageSequence.current || requestedOwner !== ownerRef.current) return;
        setSmokes(current => appendUnique(current, page.items)); setSmokesOffset(smokesOffset + page.items.length); setSmokesTotal(page.total);
      } else {
        const page = await api.history(historyOffset);
        if (sequence !== pageSequence.current || requestedOwner !== ownerRef.current) return;
        setHistory(current => appendUnique(current, page.items)); setHistoryOffset(historyOffset + page.items.length); setHistoryTotal(page.total);
      }
    } catch (e) { if (sequence === pageSequence.current && requestedOwner === ownerRef.current) setError(errorText(e)); }
    finally { setLoadingPage(null); }
  }
  async function run(task: () => Promise<unknown>) { setBusy(true); setError(''); try { await task(); setRefresh(x => x + 1); } catch (e) { setError(errorText(e)); } finally { setBusy(false); } }
  async function find(event: FormEvent) { event.preventDefault(); setError(''); const requested = query; const requestedOwner = owner; const sequence = ++searchSequence.current; setLocalMatches([]); setNextLocalOffset(null); setSearchedQuery(requested); setEliteVariants([]); try { const result = await api.search(requested); if (sequence !== searchSequence.current || ownerRef.current !== requestedOwner) return; setLocalMatches(result.local); setNextLocalOffset(result.local.length === 20 ? 20 : null); setMatches(result.matches); setProviderErrors(result.errors); setProviderMore(result.more ?? {}); setTab('catalog'); } catch (e) { if (sequence === searchSequence.current && ownerRef.current === requestedOwner) setError(errorText(e)); } }
  async function moreLocal() { if (nextLocalOffset === null || loadingMore || query !== searchedQuery) return; const offset = nextLocalOffset; const sequence = searchSequence.current; const requestedOwner = owner; setLoadingMore(true); setError(''); try { const page = await api.cigars(searchedQuery, offset); if (sequence !== searchSequence.current || ownerRef.current !== requestedOwner) return; setLocalMatches(previous => catalogChoices(previous, page.items)); setNextLocalOffset(offset + page.items.length < page.total ? offset + page.items.length : null); } catch (e) { if (sequence === searchSequence.current && ownerRef.current === requestedOwner) setError(errorText(e)); } finally { setLoadingMore(false); } }
  function prepareVariant(variant: ProviderVariant) { const { simulated: _simulated, display_label: _label, ...input } = variant; void _simulated; void _label; setEditing(input); setFlavors(input.flavors.join(', ')); setSourceEdited(false); setEditingId(undefined); setEliteVariants([]); }
  async function pick(match: Match) { const requestedOwner = owner; try { const details = await api.details(match); if (ownerRef.current !== requestedOwner) return; if ('variants' in details) { if (details.variants.length === 1) prepareVariant(details.variants[0]); else setEliteVariants(details.variants); } else prepareVariant(details); } catch (e) { if (ownerRef.current === requestedOwner) setError(errorText(e)); } }
  async function saveCigar(event: FormEvent) { event.preventDefault(); if (!editing) return; const requestedOwner = owner; await run(async () => { const { brand, name, line, vitola, length, ring, wrapper, binder, filler, origin, strength, provider, source_id, source_url } = editing; const saved = await api.saveCigar({ brand, name, line, vitola, length, ring, wrapper, binder, filler, origin, strength, provider, source_id, source_url, source_edited: sourceEdited, flavors: flavors.split(',').map(x => x.trim()).filter(Boolean) }, editingId); if (ownerRef.current === requestedOwner) { setSavedVariant({ ...saved, total: saved.total ?? 0 }); setCigarId(saved.id); setQuery(''); setEditing(null); setEditingId(undefined); setTab('inventory'); } }); }
  async function saveLocation(event: FormEvent) { event.preventDefault(); await run(async () => { await api.saveLocation({ name: locationName, travel, notes: null }); setLocationName(''); }); }
  async function add(event: FormEvent) { event.preventDefault(); await run(async () => { await api.add({ cigar_id: cigarId, location_id: locationId, quantity, acquired_on: acquiredOn, placed_at: iso(placedAt), notes: null }); setTab('inventory'); }); }
  function choose(p: Placement, type: typeof action) { if (type === 'smoke' && (loadedOwner !== owner || pendingSmoke?.owner === owner)) { setError('Resolve the pending smoke before starting another.'); return; } setSelected(p); setAction(type); setMoveQuantity(1); setNotes(''); setOtherNotes(''); setActionDate(now()); setFiles([]); setDestination(''); }
  async function submitSmoke(payload: SmokeRequest, attachments: File[] = []) {
    if (!owner || loadedOwner !== owner || smokeInFlight.current) return;
    smokeInFlight.current = true;
    setBusy(true); setError('');
    try {
      // Write before sending: a lost response, navigation or reload must replay these exact bytes.
      savePending(owner, payload);
      if (ownerRef.current === owner) setPendingSmoke({ owner, payload });
      const result = await api.smoke(payload);
      clearPending(owner);
      if (ownerRef.current === owner) { setPendingSmoke(null); setAction(null); setSelected(null); setTab('experiences'); setRefresh(x => x + 1); }
      for (const file of attachments) await api.upload(result.id, file);
    } catch (e) { if (ownerRef.current === owner) setError(errorText(e)); }
    finally { smokeInFlight.current = false; if (ownerRef.current === owner) setBusy(false); }
  }
  function startNewSmoke() { if (!owner || loadedOwner !== owner || smokeInFlight.current) return; try { clearPending(owner); setPendingSmoke(null); setAction(null); setSelected(null); setError(''); } catch (e) { setError(errorText(e)); } }
  async function execute(event: FormEvent) { event.preventDefault(); if (!selected || !action || busy) return;
    if (action === 'smoke') {
      if (pendingSmoke?.owner === owner) { setError('Retry the pending smoke or explicitly start a new one.'); return; }
      await submitSmoke({ idempotency_key: crypto.randomUUID(), placement_id: selected.id, smoked_at: iso(actionDate), rating, tasting_notes: notes || null, flavors: flavorText.split(',').map(x => x.trim()).filter(Boolean), other_notes: otherNotes || null }, files);
      return;
    }
    await run(async () => {
    if (action === 'adjust') await api.move('adjust', { placement_id: selected.id, delta: moveQuantity, occurred_at: iso(actionDate), notes });
    else if (action === 'transfer') await api.move('transfer', { placement_id: selected.id, destination_id: destination, quantity: moveQuantity, occurred_at: iso(actionDate), notes: notes || null });
    else await api.move('remove', { placement_id: selected.id, quantity: moveQuantity, occurred_at: iso(actionDate), notes: notes || null });
    setAction(null); setSelected(null);
  }); }
  async function inspect(c: Cigar) { setFilterCigar(c.id); setOpenCigarId(c.id); setOpenBatchId(''); setBatchPlacements([]); setTab('inventory'); }
  function inspectPlacement(p: Placement) { setFilterCigar(p.cigar_id); setOpenCigarId(p.cigar_id); setOpenBatchId(p.batch_id); setTab('inventory'); }
  const availableCigars = catalogChoices(catalogChoices(cigars, localMatches), savedVariant ? [savedVariant] : []);
  async function loadPhotos(smokeId: string) { try { setPhotos(prev => ({ ...prev, [smokeId]: [] })); const items = await api.photos(smokeId); setPhotos(prev => ({ ...prev, [smokeId]: items })); } catch (e) { setError(errorText(e)); } }

  if (loadState !== 'ready' || loadedDataOwner.current !== owner) return <main className="mx-auto max-w-7xl space-y-4 px-4 py-6 text-slate-900"><h1 className="text-3xl font-black">Humidor</h1>{showLoadFailure(loadState, loadFailedOwner.current, owner) ? <section role="alert" className="rounded-lg border border-red-300 bg-red-50 p-4"><h2 className="font-bold">Humidor unavailable</h2><p>{error || 'Unable to load your Humidor.'}</p><button className={button} onClick={() => setRefresh(x => x + 1)}>Retry</button></section> : <p role="status">Loading Humidor…</p>}</main>;

  return <main className="mx-auto max-w-7xl space-y-5 px-4 py-6 text-slate-900">
    <header><h1 className="text-3xl font-black">Humidor</h1><p className="text-slate-600">Your private cigars, storage, and smoking journal.</p></header>
    <nav aria-label="Humidor" className="flex flex-wrap gap-2">{(['dashboard','inventory','catalog','experiences','history'] as const).map(t => <button key={t} type="button" aria-current={tab === t ? 'page' : undefined} className={tab === t ? button : light} onClick={() => setTab(t)}>{t[0].toUpperCase() + t.slice(1)}</button>)}</nav>
    {pendingSmoke?.owner === owner && loadedOwner === owner && <section role="status" className="rounded-lg border border-amber-400 bg-amber-50 p-4"><h2 className="font-bold">Smoking entry awaiting confirmation</h2><p>Retry the same entry to confirm whether it was saved. Photos can be added from Experiences after confirmation.</p><div className="mt-2 flex gap-2"><button className={button} disabled={busy} onClick={() => submitSmoke(pendingSmoke.payload)}>Retry pending smoke</button><button className={light} disabled={busy} onClick={startNewSmoke}>Start new smoke</button></div></section>}
    {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-red-800">{error}</p>}
    {tab === 'dashboard' && <section className="space-y-4"><div className="grid gap-3 sm:grid-cols-3">{[['In stock', dashboard?.total ?? 0], ['Resting 180+ days', dashboard?.resting_180_days ?? 0], ['Smoked', dashboard?.smoke_count ?? 0]].map(([label, value]) => <div key={label} className="rounded-xl border bg-white p-4"><h2 className="font-semibold">{label}</h2><p className="text-3xl font-black">{value}</p></div>)}</div><p>Personal average rating: {dashboard?.personal_rating ?? 'No ratings yet'}</p><h2 className="text-xl font-bold">By humidor</h2><div className="grid gap-2 sm:grid-cols-2">{dashboard?.locations.map(l => <div className="rounded-lg border p-3" key={l.id}>{l.name}{l.travel ? ' · Travel' : ''}: {l.total}</div>)}</div><h2 className="text-xl font-bold">Highest rated</h2>{dashboard?.highest_rated.map(c => <p key={c.id}>{c.display_label} · {c.rating}/10</p>)}<h2 className="text-xl font-bold">Recent adds and smokes</h2>{dashboard?.recent.map((r, i) => <p key={i}>{r.kind} · {r.display_label} · {stamp(r.occurred_at)}</p>)}</section>}
    {tab === 'catalog' && <section className="space-y-5"><form onSubmit={find} className="flex flex-wrap gap-2"><label className="min-w-56 flex-1">Search catalog and providers<input className={field} value={query} minLength={2} onChange={e => setQuery(e.target.value)} placeholder="Padron 1964" /></label><button className={button}>Search</button></form>{providerErrors.length > 0 && <p className="text-amber-800">Provider unavailable: {providerErrors.join(', ')}. Your saved catalog remains available.</p>}<div className="grid gap-4 md:grid-cols-2"><section><h2 className="text-xl font-bold">Saved variants</h2>{availableCigars.filter(c => fold(`${c.brand} ${c.line ?? ''} ${c.name}`).includes(fold(query))).map(c => <div key={c.id} className="border-b py-2"><button className="font-semibold underline" onClick={() => inspect(c)}>{c.display_label}</button> · {c.total} in stock <button className="ml-2 underline" onClick={() => { setCigarId(c.id); setTab('inventory'); }}>Use for acquisition</button> <button className="ml-2 underline" onClick={() => { setEditing(c); setEditingId(c.id); setFlavors(c.flavors.join(', ')); }}>Edit</button>{c.source_url && <p className="text-xs"><a className="underline" href={c.source_url} target="_blank" rel="noreferrer">Source: {providerLabel(c.provider)}</a> · {c.provider === 'cigar_shelf' ? <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer" className="underline">CC BY 4.0</a> : (c.source_license ?? 'Source attribution')}{c.source_edited && ' · Edited'}</p>}</div>)}{nextLocalOffset !== null && query === searchedQuery && <button className={light} disabled={loadingMore} onClick={moreLocal}>{loadingMore ? "Loading…" : "Load more saved variants"}</button>}</section><section><h2 className="text-xl font-bold">Provider matches</h2>{providerMore.cigar_shelf?.more && <p role="status" className="text-sm text-amber-800">The Cigar Shelf has more than {providerMore.cigar_shelf.returned} matches; refine your search to see others.</p>}{eliteVariants.length > 1 && <div className="rounded-lg border p-3"><h3 className="font-semibold">Choose an exact Elite variant</h3>{eliteVariants.map(v => <button key={v.source_id} className={light} onClick={() => prepareVariant(v)}>{v.display_label ?? `${v.name} · ${v.vitola ?? ""} · ${v.wrapper ?? ""}`}</button>)}</div>}{matches.map(m => <div key={m.provider + m.source_id} className="border-b py-2"><button className="underline" onClick={() => pick(m)}>{m.label}</button><p className="text-xs">{providerLabel(m.provider)}{m.provider === 'cigar_shelf' && <> · <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer" className="underline">CC BY 4.0</a></>}{m.simulated ? ' · QA simulation' : ''}</p></div>)}</section></div><button className={light} onClick={() => { setEditing(empty()); setEditingId(undefined); setFlavors(''); }}>Create manually</button>{editing && <form onSubmit={saveCigar} className="space-y-3 rounded-xl border p-4"><h2 className="text-xl font-bold">{editingId ? 'Correct variant' : 'Save variant'}</h2>{editing.source_url && <p className="text-sm"><a className="underline" href={editing.source_url} target="_blank" rel="noreferrer">Source: {providerLabel(editing.provider)}</a>{editing.provider === 'cigar_shelf' && <> · <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer" className="underline">CC BY 4.0</a></>}{sourceEdited && ' · Edited'}</p>}<div className="grid gap-3 sm:grid-cols-2">{(['brand','line','name','vitola','length','ring','wrapper','binder','filler','origin','strength'] as const).map(key => <label key={key} className="capitalize">{key}<input className={field} value={editing[key] ?? ''} type={key === 'ring' ? 'number' : 'text'} required={key === 'brand' || key === 'name'} onChange={e => { setEditing({ ...editing, [key]: key === 'ring' ? (e.target.value ? Number(e.target.value) : null) : e.target.value || null }); if (editing.provider) setSourceEdited(true); }} /></label>)}</div><label>Flavors, comma separated<input className={field} value={flavors} onChange={e => { setFlavors(e.target.value); if (editing.provider) setSourceEdited(true); }} /></label><button className={button} disabled={busy}>Save</button> <button type="button" className={light} onClick={() => setEditing(null)}>Cancel</button></form>}</section>}
    {tab === 'inventory' && <section className="space-y-3 rounded-xl border p-4"><h2 className="text-xl font-bold">Manage humidors</h2>{locations.map(l => <div className="flex flex-wrap items-center gap-2 border-b py-2" key={l.id}>{locationEditing === l.id ? <><input className={field} aria-label="Humidor name" value={locationDraft} onChange={e => setLocationDraft(e.target.value)} /><label><input type="checkbox" checked={travelDraft} onChange={e => setTravelDraft(e.target.checked)} /> Travel</label><button className={button} disabled={busy || !locationDraft.trim()} onClick={() => run(async () => { await api.saveLocation({ name: locationDraft, travel: travelDraft, notes: l.notes }, l.id); setLocationEditing(null); })}>Save</button></> : <><span>{l.name}{l.travel ? ' · Travel' : ''} · {l.total} cigars</span><button className={light} onClick={() => { setLocationEditing(l.id); setLocationDraft(l.name); setTravelDraft(l.travel); }}>Rename</button><button className={light} disabled={busy || l.total > 0} onClick={() => run(() => api.archiveLocation(l.id))}>Archive</button></>}</div>)}</section>}
    {tab === 'inventory' && <section className="grid gap-3 rounded-xl border p-4 sm:grid-cols-2 lg:grid-cols-3"><h2 className="sm:col-span-2 lg:col-span-3 text-xl font-bold">Browse and filter</h2><label>Search brand, line, name<input className={field} value={filterText} onChange={e => setFilterText(e.target.value)} /></label><label>Minimum age in days<input className={field} type="number" min="0" value={filterAge} onChange={e => setFilterAge(e.target.value)} /></label><label>Minimum rest in days<input className={field} type="number" min="0" value={filterRest} onChange={e => setFilterRest(e.target.value)} /></label><label>Wrapper<input className={field} value={filterWrapper} onChange={e => setFilterWrapper(e.target.value)} /></label><label>Strength<input className={field} value={filterStrength} onChange={e => setFilterStrength(e.target.value)} /></label></section>}
    {tab === 'inventory' && <section className="space-y-5"><div className="grid gap-4 md:grid-cols-2"><form onSubmit={saveLocation} className="space-y-2 rounded-xl border p-4"><h2 className="text-xl font-bold">New humidor</h2><label>Name<input className={field} value={locationName} required onChange={e => setLocationName(e.target.value)} /></label><label className="flex gap-2"><input type="checkbox" checked={travel} onChange={e => setTravel(e.target.checked)} />Travel humidor</label><button className={button} disabled={busy}>Create</button></form><form onSubmit={add} className="space-y-2 rounded-xl border p-4"><h2 className="text-xl font-bold">Add acquisition</h2><label>Variant<select className={field} value={cigarId} required onChange={e => setCigarId(e.target.value)}><option value="">Choose</option>{availableCigars.map(c => <option key={c.id} value={c.id}>{c.display_label}</option>)}</select></label><label>Humidor<select className={field} value={locationId} required onChange={e => setLocationId(e.target.value)}><option value="">Choose</option>{locations.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select></label><div className="grid gap-2 sm:grid-cols-3"><label>Count<input className={field} type="number" min="1" value={quantity} onChange={e => setQuantity(Number(e.target.value))} /></label><label>Acquired<input className={field} type="date" value={acquiredOn} onChange={e => setAcquiredOn(e.target.value)} /></label><label>Placed<input className={field} type="datetime-local" value={placedAt} onChange={e => setPlacedAt(e.target.value)} /></label></div><button className={button} disabled={busy}>Add stock</button></form></div><h2 className="text-xl font-bold">Current placements</h2><div className="flex flex-wrap gap-3"><label>Humidor<select className={field} value={filterLocation} onChange={e => setFilterLocation(e.target.value)}><option value="">All</option>{locations.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select></label><label>Variant<select className={field} value={filterCigar} onChange={e => { setFilterCigar(e.target.value); setBatches([]); }}><option value="">All</option>{availableCigars.map(c => <option key={c.id} value={c.id}>{c.display_label}</option>)}</select></label></div>{groupPlacements(inventory).map(group => { const first = group.placements[0]; return <article key={group.cigarId} className="rounded-xl border p-4"><h3 className="font-bold">{first.display_label}</h3><p>{group.total} in matching humidors · {group.placements.length} loaded placements</p><div className="mt-3 space-y-3">{group.placements.map(p => <div key={p.id} className="border-t pt-3"><p>{p.location_name} · {p.quantity} remaining · acquired {p.acquired_on} · placed {stamp(p.placed_at)}</p><p className="text-sm text-slate-600">Age {p.age_days} days · rest {p.rest_days} days · batch originally {p.original_count}</p><div className="mt-2 flex flex-wrap gap-2">{(['smoke','remove','adjust','transfer'] as const).map(kind => <button className={light} key={kind} onClick={() => choose(p,kind)}>{kind}</button>)}<button className={light} onClick={() => inspectPlacement(p)}>Inspect batch</button></div></div>)}</div></article>; })}{inventoryOffset < inventoryTotal && <button className={light} disabled={loadingPage !== null} onClick={() => loadPage('inventory')}>{loadingPage === 'inventory' ? 'Loading…' : 'Load more placements'}</button>}{batches.length > 0 && <section><h2 className="text-xl font-bold">Acquisition batches</h2>{batches.map(b => <p key={b.id}><button className="underline" onClick={() => setOpenBatchId(b.id)}>Acquired {b.acquired_on} · originally {b.original_count} · remaining {b.remaining_count}</button></p>)}{batchPlacements.map(p => <p className="pl-4 text-sm" key={p.id}>{p.location_name} · placed {stamp(p.placed_at)} · {p.quantity} now{p.closed_at ? ` · closed ${stamp(p.closed_at)}` : ''}</p>)}</section>}{selected && action && !(action === 'smoke' && pendingSmoke?.owner === owner) && <form onSubmit={execute} className="space-y-3 rounded-xl border-2 border-emerald-800 p-4"><h2 className="text-xl font-bold capitalize">{action} · {selected.display_label}</h2><label>Date and time<input className={field} type="datetime-local" value={actionDate} onChange={e => setActionDate(e.target.value)} required /></label>{action !== 'smoke' && <label>{action === 'adjust' ? 'Change in count (signed)' : 'Count'}<input className={field} type="number" min={action === 'adjust' ? undefined : 1} value={moveQuantity} onChange={e => setMoveQuantity(Number(e.target.value))} /></label>}{action === 'transfer' && <label>Destination<select className={field} value={destination} onChange={e => setDestination(e.target.value)} required><option value="">Choose</option>{locations.filter(l => l.id !== selected.location_id).map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select></label>}{action === 'smoke' && <><label>Rating 0–10<input className={field} type="number" min="0" max="10" step="0.1" value={rating} onChange={e => setRating(Number(e.target.value))} /></label><label>Flavors<input className={field} value={flavorText} onChange={e => setFlavorText(e.target.value)} /></label><label>Photos (up to five, optional)<input className={field} type="file" accept="image/jpeg,image/png,image/webp" multiple onChange={e => setFiles(Array.from(e.target.files ?? []).slice(0,5))} /></label></>}{action === 'smoke' && <label>Other notes<textarea className={field} value={otherNotes} onChange={e => setOtherNotes(e.target.value)} /></label>}<label>{action === 'smoke' ? 'Tasting notes' : 'Notes'}<textarea className={field} value={notes} onChange={e => setNotes(e.target.value)} required={action === 'adjust'} /></label><div className="flex gap-2"><button className={button} disabled={busy}>Save {action}</button><button type="button" className={light} onClick={() => setAction(null)}>Cancel</button></div></form>}</section>}
    {tab === 'experiences' && <section className="space-y-3"><h2 className="text-xl font-bold">Smoking experiences</h2><label>Variant<select className={field} value={filterCigar} onChange={e => setFilterCigar(e.target.value)}><option value="">All</option>{availableCigars.map(c => <option key={c.id} value={c.id}>{c.display_label}</option>)}</select></label>{smokes.map(s => <article key={s.id} className="rounded-xl border p-4"><h3 className="font-bold">{s.display_label} · {s.rating}/10</h3><p>{stamp(s.smoked_at)} · aged {s.age_days_at_smoking} days</p><p>{s.tasting_notes}</p><p>{s.flavors.join(', ')}</p><p>{s.other_notes}</p><button className={light} onClick={() => loadPhotos(s.id)}>Show photos</button><label className="block text-sm">Add journal photo<input className={field} type="file" accept="image/jpeg,image/png,image/webp" onChange={e => { const file = e.target.files?.[0]; if (file) run(async () => { await api.upload(s.id, file); await loadPhotos(s.id); }); }} /></label><div className="mt-2 flex flex-wrap gap-2">{photos[s.id]?.map(photo => <div key={photo.id}><PhotoView smokeId={s.id} photo={photo} /><button className="block text-sm underline" onClick={() => run(async () => { await api.deletePhoto(s.id, photo.id); await loadPhotos(s.id); })}>Delete photo</button></div>)}</div></article>)}{smokesOffset < smokesTotal && <button className={light} disabled={loadingPage !== null} onClick={() => loadPage('smokes')}>{loadingPage === 'smokes' ? 'Loading…' : 'Load more experiences'}</button>}</section>}
    {tab === 'history' && <section><h2 className="text-xl font-bold">Inventory history</h2>{history.map(e => <p className="border-b py-2" key={e.id}>{stamp(e.occurred_at)} · {e.kind} {e.quantity} · {e.display_label}{e.from_location ? ` · from ${e.from_location}` : ''}{e.to_location ? ` · to ${e.to_location}` : ''}{e.notes ? ` · ${e.notes}` : ''}</p>)}{historyOffset < historyTotal && <button className={light} disabled={loadingPage !== null} onClick={() => loadPage('history')}>{loadingPage === 'history' ? 'Loading…' : 'Load more history'}</button>}</section>}
  </main>;
}
