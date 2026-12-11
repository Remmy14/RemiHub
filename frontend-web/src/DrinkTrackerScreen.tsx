import { useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import { drinkTrackerApi as api } from "./api/drinkTrackerApi";
import type { Drink, DrinkInput, Page, Photo, Reaction, ReactionInput, Summary } from "./api/drinkTrackerApi";

const field = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-950 focus:border-emerald-600 focus:outline-none focus:ring-2 focus:ring-emerald-100";
const primary = "rounded-lg bg-emerald-800 px-4 py-2 text-sm font-bold text-white hover:bg-emerald-700 disabled:opacity-50";
const secondary = "rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50";
const card = "rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5";
const errorText = (error: unknown) => error instanceof Error ? error.message : "Request failed. Please try again.";
const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

function dateKey(value: Date): string {
  const parts = new Intl.DateTimeFormat("en-US", { timeZone: timezone, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(value);
  const get = (kind: string) => parts.find((part) => part.type === kind)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}`;
}
function localInput(value: string | Date): string {
  const date = typeof value === "string" ? new Date(value) : value;
  const pad = (number: number) => String(number).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}
const stamp = (value: string) => new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
const csv = (values: string[]) => values.join(", ");
const split = (value: string) => value.split(",").map((item) => item.trim()).filter(Boolean);

async function allPages<T>(load: (offset: number) => Promise<Page<T>>): Promise<T[]> {
  const rows: T[] = [];
  for (;;) {
    const page = await load(rows.length);
    rows.push(...page.items);
    if (!page.items.length || rows.length >= page.total) return rows;
  }
}

function PhotoImage({ path, alt, large = false }: { path: string; alt: string; large?: boolean }) {
  const [url, setUrl] = useState<string>();
  useEffect(() => {
    let active = true;
    let objectUrl: string | undefined;
    api.image(path).then((blob) => {
      objectUrl = URL.createObjectURL(blob);
      if (active) setUrl(objectUrl);
      else URL.revokeObjectURL(objectUrl);
    }).catch(() => { if (active) setUrl(undefined); });
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [path]);
  return url ? <img src={url} alt={alt} className={large ? "max-h-[75vh] max-w-full object-contain" : "h-20 w-20 rounded-lg object-cover"} />
    : <span className="flex h-20 w-20 items-center justify-center rounded-lg bg-slate-100 text-xs text-slate-600">Photo</span>;
}

function ReactionPhotos({ reactionId, refresh }: { reactionId: string; refresh: number }) {
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [open, setOpen] = useState<Photo | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { let active = true; api.photos(reactionId).then((items) => { if (active) setPhotos(items); })
    .catch((reason) => { if (active) setError(errorText(reason)); }); return () => { active = false; }; }, [reactionId, refresh]);
  async function remove(photo: Photo) {
    if (!window.confirm("Delete this photo?")) return;
    try { await api.deletePhoto(reactionId, photo.id); setPhotos((items) => items.filter((item) => item.id !== photo.id)); }
    catch (reason) { setError(errorText(reason)); }
  }
  return <div className="mt-3">
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    <div className="flex flex-wrap gap-3">{photos.map((photo) => <div key={photo.id} className="space-y-1">
      <button type="button" onClick={() => setOpen(photo)} aria-label={`View ${photo.original_filename}`}><PhotoImage path={photo.thumbnail_url} alt={photo.original_filename} /></button>
      <button type="button" onClick={() => remove(photo)} className="block text-xs text-red-700 underline">Delete photo</button>
    </div>)}</div>
    {open && <div role="dialog" aria-modal="true" aria-label="Reaction photo" className="fixed inset-0 z-50 flex flex-col items-center justify-center gap-4 bg-slate-950/95 p-4 text-white">
      <button type="button" onClick={() => setOpen(null)} className="self-end rounded bg-white px-3 py-2 text-slate-950">Close</button>
      <PhotoImage path={open.original_url} alt={open.original_filename} large />
      <p className="break-all text-sm">{open.original_filename}</p>
    </div>}
  </div>;
}

function LinkedReactions({ drink, refresh, onEdit, onDelete }: {
  drink: Drink; refresh: number; onEdit: (reaction: Reaction) => void; onDelete: (reaction: Reaction) => void;
}) {
  const [items, setItems] = useState<Reaction[] | null>(null);
  const [error, setError] = useState("");
  function load(open: boolean) {
    if (!open || items) return;
    allPages((offset) => api.reactionsForDrink(drink.id, offset)).then(setItems).catch((reason) => setError(errorText(reason)));
  }
  return <details className="mt-2 rounded-lg bg-slate-50 p-2" onToggle={(event) => load(event.currentTarget.open)}>
    <summary className="cursor-pointer text-sm font-semibold text-emerald-900">View linked reactions, including later dates</summary>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {!items && !error && <p className="mt-2 text-sm text-slate-600">Loading…</p>}
    {items?.map((reaction) => <div key={reaction.id} className="mt-2 rounded-lg border border-slate-200 bg-white p-3 text-sm">
      <p className="font-bold">{stamp(reaction.onset_at ?? reaction.created_at)} · Severity {reaction.severity}/10</p>
      <p>{reaction.symptoms.length ? csv(reaction.symptoms) : "Symptoms not specified"}</p>
      {reaction.notes && <p className="whitespace-pre-wrap">{reaction.notes}</p>}
      <div className="mt-2 flex gap-2"><button type="button" className={secondary} onClick={() => onEdit(reaction)}>Edit</button><button type="button" className={secondary} onClick={() => onDelete(reaction)}>Delete</button></div>
      <ReactionPhotos reactionId={reaction.id} refresh={refresh} />
    </div>)}
  </details>;
}

function DrinkForm({ current, onDone }: { current?: Drink; onDone: () => void }) {
  const [name, setName] = useState(current?.name ?? "");
  const [suggestions, setSuggestions] = useState<Drink[]>([]);
  const [showSuggestions, setShowSuggestions] = useState(false);
  const [when, setWhen] = useState(localInput(current?.consumed_at ?? new Date()));
  const [type, setType] = useState(current?.drink_type ?? "");
  const [brand, setBrand] = useState(current?.brand ?? "");
  const [quantity, setQuantity] = useState(current?.quantity ?? "1");
  const [unit, setUnit] = useState<DrinkInput["quantity_unit"]>(current?.quantity_unit ?? "serving");
  const [abv, setAbv] = useState(current?.abv ?? "");
  const [ingredients, setIngredients] = useState(csv(current?.ingredients ?? []));
  const [notes, setNotes] = useState(current?.notes ?? "");
  const [detailed, setDetailed] = useState(Boolean(current));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (current || !showSuggestions) return;
    let active = true;
    const timer = window.setTimeout(() => {
      api.rememberedDrinks(name).then((items) => { if (active) setSuggestions(items); })
        .catch((reason) => { if (active) setError(errorText(reason)); });
    }, 200);
    return () => { active = false; window.clearTimeout(timer); };
  }, [current, name, showSuggestions]);
  function choose(drink: Drink) {
    setName(drink.name); setType(drink.drink_type ?? ""); setBrand(drink.brand ?? "");
    setAbv(drink.abv ?? ""); setIngredients(csv(drink.ingredients));
    setDetailed(true); setShowSuggestions(false);
  }
  async function save(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const data: DrinkInput = { name: name.trim(), consumed_at: new Date(when).toISOString(), drink_type: type.trim() || null,
        brand: brand.trim() || null, quantity, quantity_unit: unit, abv: abv || null,
        ingredients: split(ingredients), notes: notes.trim() || null };
      if (current) await api.updateDrink(current.id, data); else await api.createDrink(data);
      onDone();
    } catch (reason) { setError(errorText(reason)); } finally { setBusy(false); }
  }
  return <form onSubmit={save} className={`${card} space-y-3`}>
    <h2 className="text-lg font-bold text-slate-900">{current ? "Edit drink" : "Log a drink"}</h2>
    <div className="grid gap-3 sm:grid-cols-2">
      <div className="relative" onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setShowSuggestions(false); }}><label className="text-sm font-semibold">Drink name<input className={field} value={name} onChange={(event) => { setName(event.target.value); setShowSuggestions(true); }} onFocus={() => setShowSuggestions(true)} onKeyDown={(event) => { if (event.key === "Escape") setShowSuggestions(false); }} role={current ? undefined : "combobox"} aria-autocomplete={current ? undefined : "list"} aria-expanded={current ? undefined : showSuggestions} aria-controls={current ? undefined : "remembered-drinks"} required maxLength={200} placeholder="Beer, wine, cocktail…" /></label>
        {!current && showSuggestions && suggestions.length > 0 && <div id="remembered-drinks" role="listbox" className="absolute z-20 mt-1 max-h-56 w-full overflow-y-auto rounded-lg border border-slate-300 bg-white shadow-lg">{suggestions.map((drink) => <button key={drink.id} type="button" role="option" aria-selected={false} className="block w-full px-3 py-2 text-left text-sm hover:bg-emerald-50" onMouseDown={(event) => event.preventDefault()} onClick={() => choose(drink)}>{drink.name}{drink.brand ? ` · ${drink.brand}` : ""}{drink.drink_type ? ` · ${drink.drink_type}` : ""}{drink.abv !== null ? ` · ${drink.abv}%` : ""}</button>)}</div>}
      </div>
      <label className="text-sm font-semibold">Consumed at<input className={field} type="datetime-local" value={when} onChange={(event) => setWhen(event.target.value)} required /></label>
    </div>
    <button className="text-sm font-semibold text-emerald-800 underline" type="button" onClick={() => setDetailed(!detailed)} aria-expanded={detailed}>{detailed ? "Hide details" : "Add details"}</button>
    {detailed && <div className="grid gap-3 sm:grid-cols-2">
      <label className="text-sm font-semibold">Type<input className={field} value={type} onChange={(event) => setType(event.target.value)} maxLength={100} /></label>
      <label className="text-sm font-semibold">Brand<input className={field} value={brand} onChange={(event) => setBrand(event.target.value)} maxLength={200} /></label>
      <label className="text-sm font-semibold">Quantity<input className={field} type="number" min="0.01" max="10000" step="0.01" value={quantity} onChange={(event) => setQuantity(event.target.value)} required /></label>
      <label className="text-sm font-semibold">Unit<select className={field} value={unit} onChange={(event) => setUnit(event.target.value as DrinkInput["quantity_unit"])}><option value="serving">Serving</option><option value="ml">mL</option><option value="oz">oz</option></select></label>
      <label className="text-sm font-semibold">ABV %<input className={field} type="number" min="0" max="100" step="0.01" value={abv} onChange={(event) => setAbv(event.target.value)} /></label>
      <label className="text-sm font-semibold">Mixers or ingredients, separated by commas<input className={field} value={ingredients} onChange={(event) => setIngredients(event.target.value)} /></label>
      <label className="text-sm font-semibold sm:col-span-2">Notes<textarea className={field} rows={2} maxLength={10000} value={notes} onChange={(event) => setNotes(event.target.value)} /></label>
    </div>}
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    <div className="flex flex-wrap gap-2"><button className={primary} disabled={busy}>{busy ? "Saving…" : "Save drink"}</button>{current && <button className={secondary} type="button" onClick={onDone}>Cancel</button>}</div>
  </form>;
}

function ReactionForm({ current, day, drinks, onDone }: { current?: Reaction; day: string; drinks: Drink[]; onDone: () => void }) {
  const [severity, setSeverity] = useState(current?.severity ?? 0);
  const [onset, setOnset] = useState(current ? (current.onset_at ? localInput(current.onset_at) : "") : `${day}T${localInput(new Date()).slice(11)}`);
  const [symptoms, setSymptoms] = useState(csv(current?.symptoms ?? []));
  const [areas, setAreas] = useState(csv(current?.body_areas ?? []));
  const [duration, setDuration] = useState(current?.duration_minutes?.toString() ?? "");
  const [relative, setRelative] = useState(current?.timing_relative_minutes?.toString() ?? "");
  const [treatments, setTreatments] = useState(csv(current?.treatments ?? []));
  const [notes, setNotes] = useState(current?.notes ?? "");
  const [linked, setLinked] = useState<string[]>(current?.drink_ids ?? []);
  const [otherDate, setOtherDate] = useState("");
  const [otherDrinks, setOtherDrinks] = useState<Drink[]>([]);
  const [linkedDetails, setLinkedDetails] = useState<Drink[]>([]);
  const [files, setFiles] = useState<File[]>([]);
  const [detailed, setDetailed] = useState(Boolean(current));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!otherDate) { setOtherDrinks([]); return; }
    let active = true;
    allPages((offset) => api.drinks(otherDate, otherDate, timezone, offset))
      .then((items) => { if (active) setOtherDrinks(items); })
      .catch((reason) => { if (active) setError(errorText(reason)); });
    return () => { active = false; };
  }, [otherDate]);
  useEffect(() => {
    const missing = linked.filter((id) => ![...drinks, ...otherDrinks, ...linkedDetails].some((drink) => drink.id === id));
    if (!missing.length) return;
    let active = true;
    Promise.all(missing.map((id) => api.drink(id)))
      .then((items) => { if (active) setLinkedDetails((previous) => [...previous, ...items]); })
      .catch((reason) => { if (active) setError(errorText(reason)); });
    return () => { active = false; };
  }, [linked, drinks, otherDrinks, linkedDetails]);
  const choices = [...drinks, ...otherDrinks, ...linkedDetails.filter((drink) => linked.includes(drink.id))]
    .filter((drink, index, items) => items.findIndex((item) => item.id === drink.id) === index);
  async function save(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      if (files.some((file) => file.size > 15 * 1024 * 1024 || !["image/jpeg", "image/png", "image/webp"].includes(file.type))) {
        throw new Error("Choose JPEG, PNG, or WebP photos up to 15 MB each.");
      }
      const data: ReactionInput = { severity, onset_at: onset ? new Date(onset).toISOString() : null,
        symptoms: split(symptoms), body_areas: split(areas), duration_minutes: duration ? Number(duration) : null,
        timing_relative_minutes: relative ? Number(relative) : null, treatments: split(treatments),
        notes: notes.trim() || null, drink_ids: linked };
      const result = current ? await api.updateReaction(current.id, data) : await api.createReaction(data);
      for (const file of files) await api.uploadPhoto(result.id, file);
      onDone();
    } catch (reason) { setError(errorText(reason)); } finally { setBusy(false); }
  }
  return <form onSubmit={save} className={`${card} space-y-3`}>
    <h2 className="text-lg font-bold text-slate-900">{current ? "Edit reaction" : "Log a reaction"}</h2>
    <div className="grid gap-3 sm:grid-cols-2">
      <label className="text-sm font-semibold">Severity: {severity}/10<input className="mt-2 w-full accent-emerald-800" type="range" min="0" max="10" value={severity} onChange={(event) => setSeverity(Number(event.target.value))} aria-label="Reaction severity" /></label>
      <label className="text-sm font-semibold">Onset<input className={field} type="datetime-local" value={onset} onChange={(event) => setOnset(event.target.value)} /></label>
      <label className="text-sm font-semibold sm:col-span-2">Symptoms, separated by commas<input className={field} value={symptoms} onChange={(event) => setSymptoms(event.target.value)} placeholder="Headache, flushing…" /></label>
    </div>
    <fieldset className="space-y-2"><legend className="text-sm font-semibold">Related drinks (optional)</legend><p className="text-xs text-slate-600">Leave all unchecked to log without a specific drink.</p><div className="max-h-40 space-y-1 overflow-y-auto rounded-lg border border-slate-200 p-2">
      {choices.map((drink) => <label key={drink.id} className="flex gap-2 text-sm"><input type="checkbox" checked={linked.includes(drink.id)} onChange={(event) => setLinked(event.target.checked ? [...linked, drink.id] : linked.filter((id) => id !== drink.id))} />{drink.name} · {stamp(drink.consumed_at)}</label>)}
      {!choices.length && <p className="text-sm text-slate-600">No drinks on this day. You can still log this reaction.</p>}
    </div><label className="block text-sm font-semibold">Find drinks from another date<input className={field} type="date" value={otherDate} onChange={(event) => setOtherDate(event.target.value)} /></label></fieldset>
    <button className="text-sm font-semibold text-emerald-800 underline" type="button" onClick={() => setDetailed(!detailed)} aria-expanded={detailed}>{detailed ? "Hide details" : "Add details"}</button>
    {detailed && <div className="grid gap-3 sm:grid-cols-2">
      <label className="text-sm font-semibold">Affected body areas, separated by commas<input className={field} value={areas} onChange={(event) => setAreas(event.target.value)} /></label>
      <label className="text-sm font-semibold">Duration (minutes)<input className={field} type="number" min="0" max="525600" value={duration} onChange={(event) => setDuration(event.target.value)} /></label>
      <label className="text-sm font-semibold">Minutes relative to consumption<input className={field} type="number" min="-525600" max="525600" value={relative} onChange={(event) => setRelative(event.target.value)} /></label>
      <label className="text-sm font-semibold">Treatments, separated by commas<input className={field} value={treatments} onChange={(event) => setTreatments(event.target.value)} /></label>
      <label className="text-sm font-semibold sm:col-span-2">Notes<textarea className={field} rows={2} maxLength={10000} value={notes} onChange={(event) => setNotes(event.target.value)} /></label>
    </div>}
    <label className="block text-sm font-semibold">Photos (JPEG, PNG, WebP; up to 15 MB each)<input className={`${field} mt-1`} type="file" accept="image/jpeg,image/png,image/webp" multiple onChange={(event) => setFiles(Array.from(event.target.files ?? []))} /></label>
    {error && <p role="alert" className="text-sm text-red-700">{error} Saved fields or earlier photos may already be present; refresh history before retrying.</p>}
    <div className="flex flex-wrap gap-2"><button className={primary} disabled={busy}>{busy ? "Saving…" : "Save reaction"}</button>{current && <button className={secondary} type="button" onClick={onDone}>Cancel</button>}</div>
  </form>;
}

export default function DrinkTrackerScreen() {
  const now = new Date();
  const previous = new Date(now); previous.setDate(previous.getDate() - 30);
  const [start, setStart] = useState(dateKey(previous));
  const [end, setEnd] = useState(dateKey(now));
  const [drinks, setDrinks] = useState<Drink[]>([]);
  const [reactions, setReactions] = useState<Reaction[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [editingDrink, setEditingDrink] = useState<Drink | null>(null);
  const [editingReaction, setEditingReaction] = useState<Reaction | null>(null);
  const [editingDay, setEditingDay] = useState<string | null>(null);
  const [selectedDay, setSelectedDay] = useState(dateKey(now));
  useEffect(() => {
    if (start <= end && (selectedDay < start || selectedDay > end)) setSelectedDay(end);
  }, [start, end, selectedDay]);
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setBusy(true); setError("");
    if (!start || !end || start > end) {
      setBusy(false); setSummary(null); setDrinks([]); setReactions([]);
      setError("Choose a valid start and end date.");
      return () => { active = false; };
    }
    Promise.all([allPages((offset) => api.drinks(start, end, timezone, offset)),
      allPages((offset) => api.reactions(start, end, timezone, offset)), api.summary(start, end, timezone)])
      .then(([d, r, s]) => { if (active) { setDrinks(d); setReactions(r); setSummary(s); } })
      .catch((reason) => { if (active) setError(errorText(reason)); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [start, end, refresh]);
  const groups = useMemo(() => {
    const days = new Map<string, { drinks: Drink[]; reactions: Reaction[] }>();
    const day = (key: string) => { if (!days.has(key)) days.set(key, { drinks: [], reactions: [] }); return days.get(key)!; };
    if (selectedDay >= start && selectedDay <= end) day(selectedDay);
    drinks.forEach((drink) => day(dateKey(new Date(drink.consumed_at))).drinks.push(drink));
    reactions.forEach((reaction) => day(dateKey(new Date(reaction.onset_at ?? reaction.created_at))).reactions.push(reaction));
    return [...days.entries()].sort(([a], [b]) => b.localeCompare(a));
  }, [drinks, reactions, selectedDay, start, end]);
  function done() { setEditingDrink(null); setEditingReaction(null); setEditingDay(null); setRefresh((value) => value + 1); }
  async function removeDrink(drink: Drink) {
    if (!window.confirm(`Delete ${drink.name}? Linked reactions will remain in history.`)) return;
    try { await api.deleteDrink(drink.id); done(); } catch (reason) { setError(errorText(reason)); }
  }
  async function removeReaction(reaction: Reaction) {
    if (!window.confirm("Delete this reaction and its photos?")) return;
    try { await api.deleteReaction(reaction.id); done(); } catch (reason) { setError(errorText(reason)); }
  }
  async function assess(drink: Drink) {
    try { await api.assess(drink.id, drink.reaction_state !== "no_reaction"); done(); }
    catch (reason) { setError(errorText(reason)); }
  }
  return <main className="mx-auto max-w-5xl space-y-6 px-4 py-6 sm:px-6">
    <header><p className="text-xs font-bold uppercase tracking-wide text-emerald-700">Shared history</p><h1 className="text-3xl font-black text-slate-950">Drink Tracker</h1><p className="mt-1 text-sm text-slate-600">Log drinks and any reactions you notice later. An unrecorded reaction is never assumed to mean none occurred.</p></header>
    <details key={`drink-panel-${editingDrink?.id ?? refresh}`} className={card} open={Boolean(editingDrink)}><summary className="cursor-pointer text-lg font-bold text-slate-900">{editingDrink ? "Edit drink" : "Log a drink"}</summary><div className="mt-3"><DrinkForm key={`drink-${editingDrink?.id ?? `new-${refresh}`}`} current={editingDrink ?? undefined} onDone={done} /></div></details>
    <section className={card} aria-label="Historical filters"><div className="grid gap-3 sm:grid-cols-3"><label className="text-sm font-semibold">From<input type="date" className={field} value={start} onChange={(event) => setStart(event.target.value)} /></label><label className="text-sm font-semibold">Through<input type="date" className={field} value={end} onChange={(event) => setEnd(event.target.value)} /></label><label className="text-sm font-semibold">Day to log or view<input type="date" className={field} min={start} max={end} value={selectedDay} onChange={(event) => setSelectedDay(event.target.value)} /></label></div><p className="mt-2 text-xs text-slate-600">Dates use {timezone}. Reactions appear on their onset date, or their recorded date if onset is unknown.</p></section>
    {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-800">{error}</p>}
    <section className="space-y-3" aria-label="History"><h2 className="text-xl font-bold text-slate-950">History</h2>{busy && <p className="text-sm text-slate-600">Loading history…</p>}
      {!busy && !groups.length && <p className="rounded-xl border border-slate-200 bg-white p-5 text-sm text-slate-600">No records in this period.</p>}
      {groups.map(([date, entries]) => <details key={date} className={card}><summary className="cursor-pointer text-base font-bold text-slate-950">{new Date(`${date}T12:00:00`).toLocaleDateString(undefined, { dateStyle: "full" })}<span className="ml-2 text-sm font-normal text-slate-600">{entries.drinks.length} drinks · {entries.reactions.length} reactions{entries.reactions.length ? ` · Max severity ${Math.max(...entries.reactions.map((reaction) => reaction.severity))}/10` : ""}</span></summary>
        <details className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50/40 p-3"><summary className="cursor-pointer font-semibold text-emerald-900">Log a reaction</summary><div className="mt-3"><ReactionForm key={`reaction-new-${date}-${refresh}`} day={date} drinks={entries.drinks} onDone={done} /></div></details>
        {editingDay === date && editingReaction && <div className="mt-3"><ReactionForm key={`reaction-edit-${editingReaction.id}`} current={editingReaction} day={date} drinks={entries.drinks} onDone={done} /></div>}
        <div className="mt-4 space-y-4">{entries.drinks.map((drink) => <article key={drink.id} className="rounded-lg border border-slate-200 p-3"><div className="flex flex-wrap items-start justify-between gap-2"><div><h3 className="font-bold text-slate-900">{drink.name}</h3><p className="text-sm text-slate-600">{stamp(drink.consumed_at)} · {drink.quantity} {drink.quantity_unit}{drink.drink_type ? ` · ${drink.drink_type}` : ""}{drink.brand ? ` · ${drink.brand}` : ""}{drink.abv !== null ? ` · ${drink.abv}% ABV` : ""}</p><p className="mt-1 text-sm font-semibold text-emerald-900">{drink.reaction_state === "reaction" ? `${drink.reaction_count} recorded reaction${drink.reaction_count === 1 ? "" : "s"}` : drink.reaction_state === "no_reaction" ? "No reaction explicitly recorded" : "Reaction not recorded"}</p>{drink.ingredients.length > 0 && <p className="text-sm">Ingredients: {csv(drink.ingredients)}</p>}{drink.notes && <p className="whitespace-pre-wrap text-sm">{drink.notes}</p>}</div><div className="flex gap-2"><button type="button" className={secondary} onClick={() => { setEditingDrink(drink); window.scrollTo({ top: 0, behavior: "smooth" }); }}>Edit</button><button type="button" className={secondary} onClick={() => removeDrink(drink)}>Delete</button></div></div>{drink.reaction_state !== "reaction" && <button type="button" className="mt-2 text-sm text-emerald-800 underline" onClick={() => assess(drink)}>{drink.reaction_state === "no_reaction" ? "Clear no-reaction assessment" : "Record no reaction"}</button>}{drink.reaction_count > 0 && <LinkedReactions key={`${drink.id}-${refresh}`} drink={drink} refresh={refresh} onEdit={(reaction) => { setEditingReaction(reaction); setEditingDay(date); }} onDelete={removeReaction} />}</article>)}
          {entries.reactions.map((reaction) => <article key={reaction.id} className="rounded-lg border border-amber-200 bg-amber-50/40 p-3"><div className="flex flex-wrap items-start justify-between gap-2"><div><h3 className="font-bold text-slate-900">Reaction · severity {reaction.severity}/10</h3><p className="text-sm text-slate-600">{stamp(reaction.onset_at ?? reaction.created_at)}{reaction.duration_minutes !== null ? ` · ${reaction.duration_minutes} minutes` : ""}</p><p className="text-sm">{reaction.symptoms.length ? csv(reaction.symptoms) : "Symptoms not specified"}</p>{reaction.body_areas.length > 0 && <p className="text-sm">Affected areas: {csv(reaction.body_areas)}</p>}{reaction.timing_relative_minutes !== null && <p className="text-sm">Relative to consumption: {reaction.timing_relative_minutes} minutes</p>}{reaction.treatments.length > 0 && <p className="text-sm">Remedies: {csv(reaction.treatments)}</p>}{reaction.notes && <p className="whitespace-pre-wrap text-sm">{reaction.notes}</p>}<p className="text-xs text-slate-600">{reaction.drink_ids.length ? `Linked drinks: ${reaction.drink_ids.map((id) => drinks.find((drink) => drink.id === id)?.name ?? "Outside selected range").join(", ")}` : "No drink linked"}</p></div><div className="flex gap-2"><button type="button" className={secondary} onClick={() => { setEditingReaction(reaction); setEditingDay(date); }}>Edit</button><button type="button" className={secondary} onClick={() => removeReaction(reaction)}>Delete</button></div></div><ReactionPhotos reactionId={reaction.id} refresh={refresh} /></article>)}
        </div></details>)}
    </section>
    {summary && <details className={card}><summary className="cursor-pointer text-lg font-bold text-slate-950">Summary statistics</summary><section aria-label="Insights" className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
      {([["Drinks", summary.drink_count], ["Drinking days", summary.drinking_days], ["Reactions recorded", summary.reaction_count], ["Drinks with reactions", summary.drinks_with_reaction], ["Explicit no reaction", summary.explicit_no_reaction_count], ["Not recorded", summary.not_recorded_count]] as [string, number][]).map(([label, value]) => <div key={label} className={card}><strong className="block text-2xl text-slate-950">{value}</strong><span className="text-xs text-slate-600">{label}</span></div>)}
      {summary.average_recorded_severity !== null && <p className="col-span-full text-sm text-slate-600">Average severity of recorded reactions: {summary.average_recorded_severity.toFixed(1)}/10.</p>}
    </section></details>}
  </main>;
}
