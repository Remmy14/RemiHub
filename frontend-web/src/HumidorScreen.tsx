import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { humidorApi as api } from './api/humidorApi';
import { useAuth } from './auth/AuthProvider';
import { appendUnique, catalogChoices, catalogSaveOutcome, clearPending, concise, groupPlacements, readPending, savePending, shape, showLoadFailure } from './humidorState';
import type { PendingSmoke, SmokeRequest } from './humidorState';
import type { Batch, BatchPlacement, Cigar, CigarInput, Dashboard, Event, Location, Match, Photo, Placement, ProviderVariant, Smoke } from './api/humidorApi';
import { closePlacementMenus, dismissPlacementMenuOnEscape, focusHumidorTarget, focusPlacementOrInventory, restoreHumidorFocus } from './humidorFocus';
import { localSmokeTimestamp } from './humidorDates';
import HumidorSmokeLog from './HumidorSmokeLog';
import { completeRatings, emptyRatings, ratingCategories, scoreText } from './humidorRatings';
import type { RatingDraft } from './humidorRatings';
import './HumidorScreen.css';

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
const blendName = (item: { brand: string; line: string | null; name: string }) => {
  const label = concise(item);
  return fold(label).startsWith(`${fold(item.brand)} `) ? label.slice(item.brand.length).trim() : label;
};
const friendlyDate = (value: string) => new Date(value).toLocaleDateString('en-US');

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
  const variantSaveInFlight = useRef(false);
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
  const [ratings, setRatings] = useState<RatingDraft>(emptyRatings);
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
  const [addOpen, setAddOpen] = useState(false);
  const [manageOpen, setManageOpen] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [editedNotice, setEditedNotice] = useState<Cigar | null>(null);
  const [detailCigar, setDetailCigar] = useState<Record<string, Cigar>>({});
  const [inventoryVersion, setInventoryVersion] = useState(-1);
  const [placementFocus, setPlacementFocus] = useState<{ id: string; afterRefresh: number } | null>(null);
  const actionOrigin = useRef<HTMLElement | null>(null);
  const [focusRequest, setFocusRequest] = useState<{ target: string; sequence: number } | null>(null);
  const focusSequence = useRef(0);
  const taskEpoch = useRef(0);
  const moveTo = (target: string, rememberOrigin = true) => {
    closePlacementMenus(document);
    setPlacementFocus(null);
    if (rememberOrigin) {
      actionOrigin.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      taskEpoch.current += 1;
    }
    setFeedback('');
    setEditedNotice(null);
    setFocusRequest({ target, sequence: ++focusSequence.current });
  };
  const changeTab = (next: typeof tab, rememberOrigin = true) => {
    setTab(next);
    moveTo(next, rememberOrigin);
  };
  const openAcquisition = (id?: string, rememberOrigin = true) => {
    if (id) setCigarId(id);
    setSelected(null); setAction(null);
    setOpenCigarId(''); setOpenBatchId(''); setBatches([]); setBatchPlacements([]);
    changeTab('inventory', rememberOrigin);
    setAddOpen(true);
    moveTo('acquisition', false);
  };
  useLayoutEffect(() => {
    if (!focusRequest || loadState !== 'ready') return;
    if (focusHumidorTarget(document, focusRequest.target))
      setFocusRequest(current => current?.sequence === focusRequest.sequence ? null : current);
  }, [focusRequest, tab, editing, addOpen, action, openBatchId, batches, batchPlacements, loadState]);
  const restoreFocus = () => requestAnimationFrame(() => restoreHumidorFocus(actionOrigin.current, document.querySelector<HTMLElement>('.hum-nav [aria-current="page"]')));
  const closePlacementAction = (id: string) => {
    closePlacementMenus(document);
    setAction(null); setSelected(null); taskEpoch.current += 1;
    setFocusRequest(null); setFeedback('');
    requestAnimationFrame(() => focusPlacementOrInventory(document, id));
  };

  useEffect(() => {
    const onEscape = (event: KeyboardEvent) => {
      dismissPlacementMenuOnEscape(document, event);
    };
    document.addEventListener('keydown', onEscape);
    return () => document.removeEventListener('keydown', onEscape);
  }, []);
  useLayoutEffect(() => {
    if (!placementFocus || inventoryVersion < placementFocus.afterRefresh || tab !== 'inventory') return;
    focusPlacementOrInventory(document, placementFocus.id);
    setPlacementFocus(null);
  }, [placementFocus, inventoryVersion, inventory, tab]);
  useLayoutEffect(() => {
    closePlacementMenus(document);
  }, [action, editing, addOpen, openBatchId, filterText, filterLocation, filterCigar, filterAge, filterRest, filterWrapper, filterStrength]);

  useEffect(() => { searchSequence.current += 1; pageSequence.current += 1; taskEpoch.current += 1; actionOrigin.current = null; setFocusRequest(null); setPlacementFocus(null); setPendingSmoke(owner ? readPending(owner) : null); setLoadedOwner(owner); setLocalMatches([]); setSearchedQuery(''); setNextLocalOffset(null); setMatches([]); setEliteVariants([]); setSavedVariant(null); setSelected(null); setAction(null); setPhotos({}); setDetailCigar({}); setCigarId(''); setFilterCigar(''); setFilterLocation(''); setOpenCigarId(''); setOpenBatchId(''); setBatches([]); setBatchPlacements([]); setAddOpen(false); setManageOpen(false); setFeedback(''); setEditedNotice(null); }, [owner]);
  useEffect(() => {
    let active = true;
    pageSequence.current += 1;
    setLoadState(previous => loadedDataOwner.current !== owner || previous === 'unavailable' ? 'loading' : previous);
    Promise.all([api.locations(), api.cigars(), api.inventory({ cigar_id: filterCigar, location_id: filterLocation, q: filterText, min_age_days: filterAge, min_rest_days: filterRest, wrapper: filterWrapper, strength: filterStrength }), api.smokes(filterCigar), api.history(), api.dashboard()])
      .then(([l, c, i, s, h, d]) => {
        if (!active) return;
        setLocations(l); setCigars(c.items);
        setInventory(i.items); setInventoryTotal(i.total); setInventoryOffset(i.items.length); setInventoryVersion(refresh);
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
  async function run(task: () => Promise<unknown>, message = 'Changes saved.') { const epoch = taskEpoch.current; setBusy(true); setError(''); setFeedback(''); try { await task(); if (taskEpoch.current === epoch) setFeedback(message); setRefresh(x => x + 1); } catch (e) { if (taskEpoch.current === epoch) setError(errorText(e)); } finally { setBusy(false); } }
  async function find(event: FormEvent) { event.preventDefault(); taskEpoch.current += 1; setError(''); setFeedback(''); setEditedNotice(null); const requested = query; const requestedOwner = owner; const sequence = ++searchSequence.current; setLocalMatches([]); setNextLocalOffset(null); setSearchedQuery(requested); setEliteVariants([]); setMatches([]); setProviderErrors([]); setProviderMore({}); try { const result = await api.search(requested); if (sequence !== searchSequence.current || ownerRef.current !== requestedOwner) return; setLocalMatches(result.local); setNextLocalOffset(result.local.length === 20 ? 20 : null); setMatches(result.matches); setProviderErrors(result.errors); setProviderMore(result.more ?? {}); if (tab !== 'catalog') changeTab('catalog'); } catch (e) { if (sequence === searchSequence.current && ownerRef.current === requestedOwner) setError(errorText(e)); } }
  async function moreLocal() { if (nextLocalOffset === null || loadingMore || query !== searchedQuery) return; const offset = nextLocalOffset; const sequence = searchSequence.current; const requestedOwner = owner; setLoadingMore(true); setError(''); try { const page = await api.cigars(searchedQuery, offset); if (sequence !== searchSequence.current || ownerRef.current !== requestedOwner) return; setLocalMatches(previous => catalogChoices(previous, page.items)); setNextLocalOffset(offset + page.items.length < page.total ? offset + page.items.length : null); } catch (e) { if (sequence === searchSequence.current && ownerRef.current === requestedOwner) setError(errorText(e)); } finally { setLoadingMore(false); } }
  function prepareVariant(variant: ProviderVariant) { const { simulated: _simulated, display_label: _label, ...input } = variant; void _simulated; void _label; moveTo('editor'); setEditing(input); setFlavors(input.flavors.join(', ')); setSourceEdited(false); setEditingId(undefined); setEliteVariants([]); }
  async function pick(match: Match) { const requestedOwner = owner; try { const details = await api.details(match); if (ownerRef.current !== requestedOwner) return; if ('variants' in details) { if (details.variants.length === 1) prepareVariant(details.variants[0]); else setEliteVariants(details.variants); } else prepareVariant(details); } catch (e) { if (ownerRef.current === requestedOwner) setError(errorText(e)); } }
  async function saveCigar(event: FormEvent) { event.preventDefault(); if (!editing || busy || variantSaveInFlight.current) return; variantSaveInFlight.current = true; const requestedOwner = owner; const epoch = taskEpoch.current; const requestedId = editingId; try { await run(async () => { const { brand, name, line, vitola, length, ring, wrapper, binder, filler, origin, strength, provider, source_id, source_url } = editing; const saved = await api.saveCigar({ brand, name, line, vitola, length, ring, wrapper, binder, filler, origin, strength, provider, source_id, source_url, source_edited: sourceEdited, flavors: flavors.split(',').map(x => x.trim()).filter(Boolean) }, requestedId); if (ownerRef.current !== requestedOwner) return; const outcome = catalogSaveOutcome(saved, requestedId, query, cigars, localMatches); setSavedVariant({ ...saved, total: saved.total ?? 0 }); setCigars(current => catalogSaveOutcome(saved, requestedId, query, current, []).cigars); setLocalMatches(current => catalogSaveOutcome(saved, requestedId, query, [], current).localMatches); if (taskEpoch.current !== epoch) return; setEditing(null); setEditingId(undefined); if (outcome.isEdit) { setEditedNotice(saved); setFocusRequest({ target: outcome.visible ? `edited-${saved.id}` : 'edited-filter', sequence: ++focusSequence.current }); } else { setQuery(''); openAcquisition(saved.id, false); } }, requestedId ? '' : 'Variant saved. Complete its acquisition.'); } finally { variantSaveInFlight.current = false; } }
  async function saveLocation(event: FormEvent) { event.preventDefault(); await run(async () => { await api.saveLocation({ name: locationName, travel, notes: null }); setLocationName(''); }); }
  async function add(event: FormEvent) { event.preventDefault(); const epoch = taskEpoch.current; await run(async () => { await api.add({ cigar_id: cigarId, location_id: locationId, quantity, acquired_on: acquiredOn, placed_at: iso(placedAt), notes: null }); if (taskEpoch.current === epoch) { changeTab('inventory', false); setAddOpen(false); } }, 'Stock added.'); }
  function choose(p: Placement, type: typeof action) { if (type === 'smoke' && (loadedOwner !== owner || pendingSmoke?.owner === owner)) { setError('Resolve the pending smoke before starting another.'); return; } moveTo(`action-${p.id}`); actionOrigin.current = Array.from(document.querySelectorAll<HTMLElement>('[data-hum-placement-trigger]')).find(element => element.dataset.humPlacementTrigger === p.id) ?? null; setAddOpen(false); setSelected(p); setAction(type); setMoveQuantity(1); setNotes(''); setOtherNotes(''); setRatings(emptyRatings()); setFlavorText(''); setActionDate(now()); setFiles([]); setDestination(''); }
  async function submitSmoke(payload: SmokeRequest, attachments: File[] = []) {
    if (!owner || loadedOwner !== owner || smokeInFlight.current) return;
    const epoch = taskEpoch.current;
    smokeInFlight.current = true;
    setBusy(true); setError('');
    try {
      // Write before sending: a lost response, navigation or reload must replay these exact bytes.
      savePending(owner, payload);
      if (ownerRef.current === owner) setPendingSmoke({ owner, payload });
      const result = await api.smoke(payload);
      clearPending(owner);
      if (ownerRef.current === owner) { setPendingSmoke(null); setAction(null); setSelected(null); if (taskEpoch.current === epoch) { changeTab('experiences', false); setFeedback('Smoke saved to your journal.'); } setRefresh(x => x + 1); }
      for (const file of attachments) await api.upload(result.id, file);
    } catch (e) { if (ownerRef.current === owner) setError(errorText(e)); }
    finally { smokeInFlight.current = false; if (ownerRef.current === owner) setBusy(false); }
  }
  function startNewSmoke() { if (!owner || loadedOwner !== owner || smokeInFlight.current) return; try { clearPending(owner); setPendingSmoke(null); setAction(null); setSelected(null); setError(''); } catch (e) { setError(errorText(e)); } }
  async function execute(event: FormEvent) { event.preventDefault(); if (!selected || !action || busy) return;
    if (action === 'smoke') {
      if (pendingSmoke?.owner === owner) { setError('Retry the pending smoke or explicitly start a new one.'); return; }
      if (!completeRatings(ratings)) { setError('Rate all six categories in 0.5 increments before saving.'); return; }
      let smokedAt: string;
      try { smokedAt = localSmokeTimestamp(actionDate); } catch (e) { setError(errorText(e)); return; }
      await submitSmoke({ idempotency_key: crypto.randomUUID(), placement_id: selected.id, smoked_at: smokedAt, ...ratings, tasting_notes: notes || null, flavors: flavorText.split(',').map(x => x.trim()).filter(Boolean), other_notes: otherNotes || null }, files);
      return;
    }
    const epoch = taskEpoch.current;
    await run(async () => {
    if (action === 'adjust') await api.move('adjust', { placement_id: selected.id, delta: moveQuantity, occurred_at: iso(actionDate), notes });
    else if (action === 'transfer') await api.move('transfer', { placement_id: selected.id, destination_id: destination, quantity: moveQuantity, occurred_at: iso(actionDate), notes: notes || null });
    else await api.move('remove', { placement_id: selected.id, quantity: moveQuantity, occurred_at: iso(actionDate), notes: notes || null });
    if (taskEpoch.current === epoch) { closePlacementMenus(document); setAction(null); setSelected(null); setPlacementFocus({ id: selected.id, afterRefresh: refresh + 1 }); }
  }); }
  async function inspect(c: Cigar) { setFilterCigar(c.id); setOpenCigarId(c.id); setOpenBatchId(''); setBatchPlacements([]); changeTab('inventory'); moveTo('batches', false); }
  function inspectPlacement(p: Placement) { setFilterCigar(p.cigar_id); setOpenCigarId(p.cigar_id); setOpenBatchId(p.batch_id); setBatches([]); setBatchPlacements([]); changeTab('inventory'); moveTo(`batch-${p.batch_id}`, false); }
  const availableCigars = catalogChoices(catalogChoices(cigars, localMatches), savedVariant ? [savedVariant] : []);
  async function loadPhotos(smokeId: string) { try { setPhotos(prev => ({ ...prev, [smokeId]: [] })); const items = await api.photos(smokeId); setPhotos(prev => ({ ...prev, [smokeId]: items })); } catch (e) { setError(errorText(e)); } }
  async function fetchDetail(id: string) { if (detailCigar[id]) return; try { const item = await api.cigar(id); if (ownerRef.current === owner) setDetailCigar(previous => ({ ...previous, [id]: item })); } catch (e) { setError(errorText(e)); } }

  const clearFilters = () => { taskEpoch.current += 1; setFeedback(''); setFilterText(''); setFilterCigar(''); setFilterLocation(''); setFilterAge(''); setFilterRest(''); setFilterWrapper(''); setFilterStrength(''); setOpenCigarId(''); setOpenBatchId(''); setBatches([]); setBatchPlacements([]); setSelected(null); setAction(null); };
  const scope = [filterLocation && locations.find(l => l.id === filterLocation)?.name, filterCigar && (() => { const match = availableCigars.find(c => c.id === filterCigar); return match ? `${concise(match)} · ${shape(match)}` : 'Selected variant'; })(), filterAge && `Age ${filterAge}+ days`, filterRest && `Rest ${filterRest}+ days`, filterWrapper && `Wrapper ${filterWrapper}`, filterStrength && `Strength ${filterStrength}`, filterText && `Search: ${filterText}`].filter(Boolean);
  const filtered = scope.length > 0;
  const cards = availableCigars.filter(c => fold(`${c.brand} ${c.line ?? ''} ${c.name} ${c.vitola ?? ''}`).includes(fold(query)));
  const manual = () => { moveTo('editor'); setEditing(empty()); setEditingId(undefined); setFlavors(''); setSourceEdited(false); };
  const providerResults = <section className="hum-panel hum-providers"><h2>Provider matches</h2>{providerMore.cigar_shelf?.more && <p role="status">The Cigar Shelf has more than {providerMore.cigar_shelf.returned} matches; refine your search to see others.</p>}{eliteVariants.length > 1 && <div className="hum-provider-grid">{eliteVariants.map(v => <button key={v.source_id} className={light} onClick={() => prepareVariant(v)}>{v.display_label ?? `${v.name} · ${v.vitola ?? ''} · ${v.wrapper ?? ''}`}</button>)}</div>}{matches.length ? <div className="hum-provider-grid">{matches.map(m => <article className="hum-provider-card" key={m.provider + m.source_id}><button onClick={() => pick(m)}>{m.label}</button><p>{providerLabel(m.provider)}{m.provider === 'cigar_shelf' && <> · <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a></>}{m.simulated ? ' · QA simulation' : ''}</p></article>)}</div> : <p className="hum-muted">Search to discover exact variants. Your saved collection remains available below.</p>}</section>;
  const actionForm = selected && action && action !== 'smoke' && <div className="hum-form-wrap" data-hum-focus={`action-${selected.id}`} tabIndex={-1}><form className="hum-form" onSubmit={execute}><div className="hum-form-head"><div><span className="hum-kicker">{selected.location_name} · {selected.quantity} remaining</span><h2>{action[0].toUpperCase() + action.slice(1)}</h2><p>{concise(selected)} · {shape(selected)} · acquired {selected.acquired_on}</p></div><button type="button" className="hum-secondary" onClick={() => closePlacementAction(selected.id)}>Close</button></div><details className="hum-details"><summary>Full variant and batch reference</summary><p>{selected.display_label}</p><p>Batch {selected.batch_id} · originally {selected.original_count}</p></details><div className="hum-form-grid"><label>Date and time<input className={field} type="datetime-local" value={actionDate} onChange={e => setActionDate(e.target.value)} required /></label><label>{action === 'adjust' ? 'Change in count (signed)' : 'Count'}<input className={field} type="number" min={action === 'adjust' ? undefined : 1} max={action === 'adjust' ? undefined : selected.quantity} value={moveQuantity} onChange={e => setMoveQuantity(Number(e.target.value))} required /></label>{action === 'transfer' && <label>Destination<select className={field} value={destination} onChange={e => setDestination(e.target.value)} required><option value="">Choose humidor</option>{locations.filter(l => l.id !== selected.location_id).map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select></label>}</div><label>Notes<textarea className={field} value={notes} onChange={e => setNotes(e.target.value)} required={action === 'adjust'} /></label><div className="hum-actions"><button className={button} disabled={busy}>Save {action}</button><button type="button" className={light} onClick={() => closePlacementAction(selected.id)}>Cancel</button></div></form></div>;

  if (loadState !== 'ready' || loadedDataOwner.current !== owner) return <main className="hum-shell"><header className="hum-top"><span className="hum-monogram" aria-hidden="true">H</span><h1>Humidor</h1></header>{showLoadFailure(loadState, loadFailedOwner.current, owner) ? <section role="alert" className="hum-notice hum-error"><h2>Humidor unavailable</h2><p>{error || 'Unable to load your Humidor.'}</p><button className={button} onClick={() => setRefresh(x => x + 1)}>Retry</button></section> : <p role="status" className="hum-notice">Loading Humidor…</p>}</main>;

  if (selected && action === 'smoke' && pendingSmoke?.owner !== owner) return <main className="hum-shell"><HumidorSmokeLog placement={selected} ratings={ratings} setRatings={setRatings} actionDate={actionDate} setActionDate={setActionDate} notes={notes} setNotes={setNotes} flavorText={flavorText} setFlavorText={setFlavorText} otherNotes={otherNotes} setOtherNotes={setOtherNotes} files={files} setFiles={setFiles} busy={busy} error={error} onSubmit={execute} onClose={() => closePlacementAction(selected.id)} /></main>;

  return <main className="hum-shell"><header className="hum-top"><span className="hum-monogram" aria-hidden="true">H</span><div><span className="hum-kicker">Private collection</span><h1>Humidor</h1></div></header><nav aria-label="Humidor" className="hum-nav">{(['dashboard','inventory','catalog','experiences','history'] as const).map(t => <button key={t} type="button" aria-current={tab === t ? 'page' : undefined} onClick={() => { if (t === 'inventory') clearFilters(); changeTab(t); setSelected(null); setAction(null); setFeedback(''); }}>{t[0].toUpperCase() + t.slice(1)}</button>)}</nav>
    {pendingSmoke?.owner === owner && loadedOwner === owner && <section role="status" className="hum-notice hum-pending"><h2>Smoking entry awaiting confirmation</h2><p>Retry the same entry to confirm whether it was saved. Photos can be added from Experiences after confirmation.</p><div className="hum-actions"><button className={button} disabled={busy} onClick={() => submitSmoke(pendingSmoke.payload)}>Retry pending smoke</button><button className={light} disabled={busy} onClick={startNewSmoke}>Start new smoke</button></div></section>}
    {error && <p role="alert" className="hum-notice hum-error">{error}</p>}{feedback && <p role="status" className="hum-notice hum-success">{feedback}</p>}

    {tab === 'dashboard' && <section className="hum-view" data-hum-focus="dashboard"><div className="hum-metrics"><div><h2>In stock</h2><button onClick={() => { clearFilters(); changeTab('inventory'); }}><strong>{dashboard?.total ?? 0}</strong><span>View collection →</span></button></div><div><h2>Resting 180+ days</h2><button onClick={() => { clearFilters(); setFilterRest('180'); changeTab('inventory'); }}><strong>{dashboard?.resting_180_days ?? 0}</strong><span>Explore rested stock →</span></button></div><div><h2>Smoked</h2><button onClick={() => changeTab('experiences')}><strong>{dashboard?.smoke_count ?? 0}</strong><span>Read journal →</span></button></div></div>{dashboard?.total === 0 && <div className="hum-empty"><h3>Begin your collection</h3><p>Add a humidor and your first acquisition to track stock and rest.</p><button className={button} onClick={() => { openAcquisition(); }}>Add to collection</button></div>}<div className="hum-dashboard-grid"><section className="hum-panel"><h2>By humidor</h2>{dashboard?.locations.length ? dashboard.locations.map(l => <button className="hum-location-link" key={l.id} onClick={() => { clearFilters(); setFilterLocation(l.id); changeTab('inventory'); }}><span>{l.name}{l.travel && <small>Travel</small>}</span><strong>{l.total}</strong></button>) : <p className="hum-muted">Locations appear when you add a humidor.</p>}</section><section className="hum-panel"><h2>Highest rated</h2><p className="hum-muted">{dashboard?.personal_rating == null ? 'Your ratings appear after the first smoke.' : `Personal average ${scoreText(dashboard.personal_rating)}/100`}</p><ol className="hum-ranks">{dashboard?.highest_rated.map((c,i) => <li key={c.id}><button onClick={() => { setFilterCigar(c.id); changeTab('experiences'); }}><span>{i+1}.</span><span>{concise(c)}<small>{shape(c)}</small></span><strong>{scoreText(c.score)}/100</strong></button></li>)}</ol></section></div><section className="hum-panel"><div className="hum-heading-row"><h2>Recent adds and smokes</h2><button className="hum-link" onClick={() => changeTab('history')}>History →</button></div>{dashboard?.recent.length ? dashboard.recent.map((r,i) => <button className="hum-recent" key={`${r.occurred_at}-${i}`} onClick={() => changeTab('history')}><span><strong>{r.kind === 'smoke' ? 'Smoked' : 'Added'} · {concise(r)}</strong><small>{shape(r)}</small></span><time>{friendlyDate(r.occurred_at)}</time></button>) : <p className="hum-muted">Recent additions and smokes appear here.</p>}</section></section>}

    {tab === 'inventory' && <section className="hum-view" data-hum-focus="inventory"><div className="hum-heading-row"><h2>Current placements</h2><button className={button} onClick={() => { openAcquisition(); }}>Add to collection</button></div><div className="hum-toolbar"><label>Search stock<input className={field} value={filterText} onChange={e => { setFilterText(e.target.value); setSelected(null); setAction(null); setOpenCigarId(''); }} placeholder="Brand, blend or name" /></label><button className={light} onClick={() => setAdvancedOpen(!advancedOpen)} aria-expanded={advancedOpen}>Filters</button><button className={light} onClick={() => { if (!manageOpen) moveTo('management'); else { taskEpoch.current += 1; setFocusRequest(null); restoreFocus(); } setManageOpen(!manageOpen); }} aria-expanded={manageOpen}>Manage humidors</button></div>{filtered && <div className="hum-scope"><span>Showing: {scope.join(' · ')}</span><button className="hum-link" onClick={clearFilters}>Clear filters</button></div>}
      {advancedOpen && <section className="hum-panel hum-advanced"><h2>Browse and filter</h2><div className="hum-form-grid"><label>Humidor<select className={field} value={filterLocation} onChange={e => { setFilterLocation(e.target.value); setOpenCigarId(''); setSelected(null); setAction(null); }}><option value="">All locations</option>{locations.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select></label><label>Variant<select className={field} value={filterCigar} onChange={e => { setFilterCigar(e.target.value); setBatches([]); setOpenCigarId(''); setSelected(null); setAction(null); }}><option value="">All variants</option>{availableCigars.map(c => <option key={c.id} value={c.id}>{c.display_label}</option>)}</select></label><label>Minimum age in days<input className={field} type="number" min="0" value={filterAge} onChange={e => setFilterAge(e.target.value)} /></label><label>Minimum rest in days<input className={field} type="number" min="0" value={filterRest} onChange={e => setFilterRest(e.target.value)} /></label><label>Wrapper<input className={field} value={filterWrapper} onChange={e => setFilterWrapper(e.target.value)} /></label><label>Strength<input className={field} value={filterStrength} onChange={e => setFilterStrength(e.target.value)} /></label></div></section>}
      {manageOpen && <section className="hum-panel" data-hum-focus="management"><h2>Manage humidors</h2>{locations.map(l => <div className="hum-location-row" key={l.id}>{locationEditing === l.id ? <><input className={field} aria-label="Humidor name" value={locationDraft} onChange={e => setLocationDraft(e.target.value)} /><label><input type="checkbox" checked={travelDraft} onChange={e => setTravelDraft(e.target.checked)} /> Travel</label><button className={button} disabled={busy || !locationDraft.trim()} onClick={() => run(async () => { await api.saveLocation({ name: locationDraft, travel: travelDraft, notes: l.notes }, l.id); setLocationEditing(null); })}>Save</button></> : <><span>{l.name}{l.travel ? ' · Travel' : ''} · {l.total} cigars</span><button className={light} onClick={() => { setLocationEditing(l.id); setLocationDraft(l.name); setTravelDraft(l.travel); }}>Rename</button><button className={light} disabled={busy || l.total > 0} onClick={() => run(() => api.archiveLocation(l.id))}>Archive</button></>}</div>)}<form className="hum-form hum-new-location" onSubmit={saveLocation}><h2>New humidor</h2><label>Name<input className={field} value={locationName} required onChange={e => setLocationName(e.target.value)} /></label><label><input type="checkbox" checked={travel} onChange={e => setTravel(e.target.checked)} /> Travel humidor</label><button className={button} disabled={busy}>Create</button></form></section>}
      {addOpen && <div className="hum-form-wrap" data-hum-focus="acquisition" tabIndex={-1}><form className="hum-form" onSubmit={add}><div className="hum-form-head"><h2>Add acquisition</h2><button className="hum-secondary" type="button" onClick={() => { setAddOpen(false); taskEpoch.current += 1; setFocusRequest(null); setFeedback(''); restoreFocus(); }}>Close</button></div><div className="hum-form-grid"><label>Variant<select className={field} value={cigarId} required onChange={e => setCigarId(e.target.value)}><option value="">Choose exact variant</option>{availableCigars.map(c => <option key={c.id} value={c.id}>{c.display_label}</option>)}</select></label><label>Humidor<select className={field} value={locationId} required onChange={e => setLocationId(e.target.value)}><option value="">Choose location</option>{locations.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}</select></label></div>{cigarId && <p>{availableCigars.find(c => c.id === cigarId)?.display_label}</p>}<div className="hum-form-grid"><label>Count<input className={field} type="number" min="1" value={quantity} onChange={e => setQuantity(Number(e.target.value))} /></label><label>Acquired<input className={field} type="date" value={acquiredOn} onChange={e => setAcquiredOn(e.target.value)} /></label><label>Placed<input className={field} type="datetime-local" value={placedAt} onChange={e => setPlacedAt(e.target.value)} /></label></div><div className="hum-actions"><button className={button} disabled={busy || !locations.length}>Add stock</button><button type="button" className={light} onClick={() => { setAddOpen(false); changeTab('catalog'); }}>Find or create variant</button>{!locations.length && <button type="button" className={light} onClick={() => { moveTo('management'); setManageOpen(true); setAddOpen(false); }}>Create a humidor</button>}</div></form></div>}
      {inventory.length ? <div className="hum-stock-grid">{groupPlacements(inventory).map(group => { const first=group.placements[0]; return <article className="hum-card" key={group.cigarId}><div className="hum-band"><span className="hum-band-mark" aria-hidden="true">H</span><span>{first.brand}</span></div><div className="hum-card-top"><div><h3>{blendName(first)}</h3><p className="hum-shape">{shape(first)}</p></div><strong className="hum-count">{group.total}<small>in stock</small></strong></div><div className="hum-placements">{group.placements.map(p => <div className="hum-placement" key={p.id}><div className="hum-placement-facts"><p><strong>{p.location_name}</strong> · {p.quantity} remaining</p><p>Acquired {p.acquired_on} · Age {p.age_days} days · Rest {p.rest_days} days</p><p className="hum-muted">Placed {stamp(p.placed_at)} · batch originally {p.original_count}</p></div><div className="hum-actions"><button className={button} onClick={() => choose(p,'smoke')}>Log smoke</button><button className={light} onClick={() => inspectPlacement(p)}>Inspect batch</button><details className="hum-more" onToggle={e => { if (e.currentTarget.open) { if (action) e.currentTarget.open = false; else closePlacementMenus(document, e.currentTarget); } }}><summary data-hum-placement-trigger={p.id}>More actions</summary><div>{(['transfer','adjust','remove'] as const).map(kind => <button type="button" key={kind} onClick={() => choose(p,kind)}>{kind}</button>)}</div></details></div>{selected?.id === p.id && actionForm}</div>)}</div><details className="hum-details" onToggle={e => { if (e.currentTarget.open) void fetchDetail(first.cigar_id); }}><summary>Blend and source details</summary><p>{first.display_label}</p><p>{[first.wrapper && `Wrapper ${first.wrapper}`, first.binder && `Binder ${first.binder}`, first.filler && `Filler ${first.filler}`, first.origin && `Origin ${first.origin}`, first.strength && `Strength ${first.strength}`].filter(Boolean).join(' · ')}</p>{detailCigar[first.cigar_id] && <p>{detailCigar[first.cigar_id].source_url ? <><a href={detailCigar[first.cigar_id].source_url!} target="_blank" rel="noreferrer">Source: {providerLabel(detailCigar[first.cigar_id].provider)}</a> · {detailCigar[first.cigar_id].provider === 'cigar_shelf' ? <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a> : detailCigar[first.cigar_id].source_license || 'Source attribution'}{detailCigar[first.cigar_id].source_edited && ' · Edited'}</> : 'Manual entry'}</p>}</details></article>; })}</div> : <div className="hum-empty"><h3>{filtered ? 'No stock matches these filters' : 'Your collection starts here'}</h3><p>{filtered ? 'Try another search or clear all filters in one step.' : 'Add your first cigar to track quantity, age and rest.'}</p><button className={button} onClick={filtered ? clearFilters : () => openAcquisition()}>{filtered ? 'Clear filters' : 'Add to collection'}</button></div>}
      {inventoryOffset < inventoryTotal && <button className={light} disabled={loadingPage !== null} onClick={() => loadPage('inventory')}>{loadingPage === 'inventory' ? 'Loading…' : 'Load more placements'}</button>}{openCigarId && <section className="hum-panel" data-hum-focus="batches"><div className="hum-heading-row"><h2>Acquisition batches</h2><button className="hum-link" onClick={() => { setOpenCigarId(''); setOpenBatchId(''); setBatches([]); setBatchPlacements([]); taskEpoch.current += 1; setFocusRequest(null); restoreFocus(); }}>Close</button></div>{batches.map(b => <div key={b.id} data-hum-focus={`batch-${b.id}`}><button className="hum-link" onClick={() => { moveTo(`batch-${b.id}`); setOpenBatchId(b.id); setBatchPlacements([]); }}>Acquired {b.acquired_on} · originally {b.original_count} · remaining {b.remaining_count}</button>{openBatchId === b.id && batchPlacements.map(p => <p key={p.id}>{p.location_name} · placed {stamp(p.placed_at)} · {p.quantity} now{p.closed_at ? ` · closed ${stamp(p.closed_at)}` : ''}</p>)}</div>)}</section>}</section>}

    {tab === 'catalog' && <section className="hum-view" data-hum-focus="catalog"><div className="hum-heading-row"><h2>Saved variants</h2>{!providerErrors.length && <button className={light} onClick={manual}>Create manually</button>}</div><form className="hum-toolbar" onSubmit={find}><label>Search catalog and providers<input className={field} value={query} minLength={2} onChange={e => { setQuery(e.target.value); setEditedNotice(null); }} placeholder="Padron 1964" /></label><button className={button}>Search</button></form>{editedNotice && !fold(`${editedNotice.brand} ${editedNotice.line ?? ''} ${editedNotice.name} ${editedNotice.vitola ?? ''}`).includes(fold(query)) && <div role="status" className="hum-notice hum-success" data-hum-focus="edited-filter" tabIndex={-1}>Variant saved. It no longer matches this search. <button className="hum-link" onClick={() => { setQuery(''); setSearchedQuery(''); setMatches([]); setProviderErrors([]); setFocusRequest({ target: `edited-${editedNotice.id}`, sequence: ++focusSequence.current }); }}>Show saved variant</button></div>}{providerErrors.length > 0 && <div role="status" className="hum-notice hum-pending">Provider unavailable: {providerErrors.map(providerLabel).join(', ')}. Your saved catalog remains available. <button className="hum-link" onClick={manual}>Create manually</button></div>}{searchedQuery && providerResults}<div className="hum-catalog-grid">{cards.map(c => <article className="hum-card hum-catalog-card" key={c.id}><div className="hum-band"><span className="hum-band-mark" aria-hidden="true">H</span><span>{c.brand}</span></div><h3>{blendName(c)}</h3><p className="hum-shape">{shape(c)}</p><p className="hum-catalog-count"><strong>{c.total}</strong> {c.total ? 'in stock' : 'depleted'}</p>{editedNotice?.id === c.id && <p role="status" className="hum-notice hum-success" data-hum-focus={`edited-${c.id}`} tabIndex={-1}>Variant saved. Stock unchanged.</p>}<div className="hum-actions"><button className={button} onClick={() => { openAcquisition(c.id); }}>Use for acquisition</button><button className={light} onClick={() => inspect(c)}>View stock</button></div><details className="hum-details"><summary>Blend and source details</summary><p>{c.display_label}</p><p>{[c.wrapper,c.binder,c.filler,c.origin,c.strength,c.flavors.join(', ')].filter(Boolean).join(' · ')}</p><p>{c.source_url ? <><a href={c.source_url} target="_blank" rel="noreferrer">Source: {providerLabel(c.provider)}</a> · {c.provider === 'cigar_shelf' ? <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a> : c.source_license || 'Source attribution'}{c.source_edited && ' · Edited'}</> : 'Manual entry'}</p><button className="hum-link" onClick={() => { moveTo('editor'); setEditing(c); setEditingId(c.id); setFlavors(c.flavors.join(', ')); setSourceEdited(c.source_edited); }}>Edit variant</button></details></article>)}</div>{!cards.length && <p className="hum-muted">No saved variants match. Search another name or create one manually.</p>}{nextLocalOffset !== null && query === searchedQuery && <button className={light} disabled={loadingMore} onClick={moreLocal}>{loadingMore ? 'Loading…' : 'Load more saved variants'}</button>}{!searchedQuery && providerResults}
      {editing && <div className="hum-form-wrap" data-hum-focus="editor" tabIndex={-1}><form className="hum-form" onSubmit={saveCigar}><div className="hum-form-head"><h2>{editingId ? 'Correct variant' : 'Save variant'}</h2><button type="button" className="hum-secondary" onClick={() => { setEditing(null); taskEpoch.current += 1; setFocusRequest(null); setFeedback(''); restoreFocus(); }}>Close</button></div>{editing.source_url && <p><a href={editing.source_url} target="_blank" rel="noreferrer">Source: {providerLabel(editing.provider)}</a>{editing.provider === 'cigar_shelf' && <> · <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a></>}{sourceEdited && ' · Edited'}</p>}<div className="hum-form-grid">{(['brand','line','name','vitola','length','ring','wrapper','binder','filler','origin','strength'] as const).map(key => <label key={key} className="capitalize">{key}<input className={field} value={editing[key] ?? ''} type={key === 'ring' ? 'number' : 'text'} required={key === 'brand' || key === 'name'} onChange={e => { setEditing({ ...editing, [key]: key === 'ring' ? (e.target.value ? Number(e.target.value) : null) : e.target.value || null }); if (editing.provider) setSourceEdited(true); }} /></label>)}</div><label>Flavors, comma separated<input className={field} value={flavors} onChange={e => { setFlavors(e.target.value); if (editing.provider) setSourceEdited(true); }} /></label><div className="hum-actions"><button className={button} disabled={busy}>Save</button><button type="button" className={light} onClick={() => { setEditing(null); taskEpoch.current += 1; setFocusRequest(null); setFeedback(''); restoreFocus(); }}>Cancel</button></div></form></div>}</section>}

    {tab === 'experiences' && <section className="hum-view" data-hum-focus="experiences"><div className="hum-heading-row"><h2>Smoking experiences</h2><button className={light} onClick={() => changeTab('inventory')}>Log a smoke</button></div><label className="hum-journal-filter">Variant<select className={field} value={filterCigar} onChange={e => setFilterCigar(e.target.value)}><option value="">All variants</option>{availableCigars.map(c => <option key={c.id} value={c.id}>{c.display_label}</option>)}</select></label>{smokes.length ? <div className="hum-journal-grid">{smokes.map(s => <article className="hum-card" key={s.id}><span className="hum-kicker">{friendlyDate(s.smoked_at)} · aged {s.age_days_at_smoking} days</span><div className="hum-journal-head"><h3>{concise(s.cigar_snapshot)}</h3><strong className="hum-journal-score">{scoreText(s.score)}/100</strong></div><p className="hum-shape">{shape(s.cigar_snapshot)}</p><p className="hum-muted">Batch {s.batch_id} · {s.display_label}</p>{s.appearance !== null ? <details className="hum-journal-breakdown"><summary>See weighted ratings</summary><dl>{ratingCategories.map(category => <div key={category.key}><dt>{category.label} · {s[category.key]}/10</dt><dd>{scoreText(s[category.key]! * category.weight / 10)} / {category.weight}</dd></div>)}</dl></details> : <p className="hum-journal-legacy">Legacy score · category ratings were not recorded.</p>}<p className="hum-tasting">{s.tasting_notes || 'No tasting notes recorded.'}</p>{s.flavors.length > 0 && <p className="hum-muted">Flavors · {s.flavors.join(', ')}</p>}{s.other_notes && <p className="hum-muted">{s.other_notes}</p>}<details className="hum-details"><summary>Private photos and full variant</summary><p>{s.display_label}</p><button className="hum-link" onClick={() => loadPhotos(s.id)}>Show photos</button><label>Add journal photo<input className={field} type="file" accept="image/jpeg,image/png,image/webp" onChange={e => { const file=e.target.files?.[0]; if(file) run(async () => { await api.upload(s.id,file); await loadPhotos(s.id); }, 'Photo added.'); }} /></label><div className="hum-photo-grid">{photos[s.id]?.map(photo => <div key={photo.id}><PhotoView smokeId={s.id} photo={photo} /><button className="hum-link" onClick={() => run(async () => { await api.deletePhoto(s.id,photo.id); await loadPhotos(s.id); }, 'Photo deleted.')}>Delete photo</button></div>)}</div></details></article>)}</div> : <div className="hum-empty"><h3>No experiences yet</h3><p>Choose a stocked placement to log your first tasting.</p><button className={button} onClick={() => changeTab('inventory')}>View inventory</button></div>}{smokesOffset < smokesTotal && <button className={light} disabled={loadingPage !== null} onClick={() => loadPage('smokes')}>{loadingPage === 'smokes' ? 'Loading…' : 'Load more experiences'}</button>}</section>}

    {tab === 'history' && <section className="hum-view hum-history" data-hum-focus="history"><h2>Inventory history</h2>{history.map(e => <p className="hum-history-row" key={e.id}><span className="hum-history-dot" aria-hidden="true" /><span>{friendlyDate(e.occurred_at)} · {e.kind} {e.quantity} · {concise(e)}{shape(e) && ` · ${shape(e)}`}{e.from_location && ` · from ${e.from_location}`}{e.to_location && ` · to ${e.to_location}`}{e.notes && ` · ${e.notes}`}</span></p>)}{!history.length && <div className="hum-empty"><h3>No history yet</h3><p>Add an acquisition to begin the timeline.</p><button className={button} onClick={() => { openAcquisition(); }}>Add to collection</button></div>}{historyOffset < historyTotal && <button className={light} disabled={loadingPage !== null} onClick={() => loadPage('history')}>{loadingPage === 'history' ? 'Loading…' : 'Load more history'}</button>}</section>}
  </main>;
}
