import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent, MouseEvent } from "react";
import { adventures, allPages } from "./api/adventuresApi";
import type { GroceryList, Ingredient, Meal, MealIngredient, MealPlan, PlannedMeal, Trip } from "./api/adventuresApi";
import "./AdventuresMeals.css";

type Tab = "plan" | "groceries" | "library";
type Editor = { id: string | null; name: string; suggested_type: string; favorite: boolean; notes: string; ingredients: MealIngredient[] };
const emptyEditor = (): Editor => ({ id: null, name: "", suggested_type: "", favorite: false, notes: "", ingredients: [] });
const message = (error: unknown) => error instanceof Error ? error.message : "Unable to save changes.";
const labelDate = (day: string) => new Date(`${day}T12:00:00`).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
const quantityText = (quantity: string | null, unit: string | null) => [quantity, unit].filter(Boolean).join(" ");
const normalizedName = (name: string) => name.trim().toLocaleLowerCase();
type Target = { day: string; type: string };

function IngredientPicker({ selectedIds, onSelect, onError }: { selectedIds: string[]; onSelect: (item: Ingredient) => void; onError: (error: string) => void }) {
  const [query, setQuery] = useState("");
  const [options, setOptions] = useState<Ingredient[]>([]);
  const [open, setOpen] = useState(false);
  const [searched, setSearched] = useState<string | null>(null);
  const [category, setCategory] = useState("");
  const [creating, setCreating] = useState(false);
  const choosing = useRef(false);
  useEffect(() => {
    if (!open) return;
    let active = true;
    setSearched(null);
    const timer = window.setTimeout(() => {
      adventures.ingredients(query.trim()).then(found => { if (active) { setOptions(found); setSearched(query.trim()); } })
        .catch(error => { if (active) onError(message(error)); });
    }, 180);
    return () => { active = false; window.clearTimeout(timer); };
  }, [open, query, onError]);
  const trimmed = query.trim();
  const exact = options.find(option => normalizedName(option.name) === normalizedName(trimmed));
  const matches = options.filter(option => !selectedIds.includes(option.id));
  function select(item: Ingredient) {
    onSelect(item); setQuery(""); setOptions([]); setCategory(""); setOpen(false);
  }
  async function chooseTyped() {
    if (!trimmed || choosing.current) return;
    choosing.current = true;
    setCreating(true);
    try {
      const found = searched === trimmed ? options : await adventures.ingredients(trimmed);
      const existing = found.find(item => normalizedName(item.name) === normalizedName(trimmed));
      if (existing) {
        if (selectedIds.includes(existing.id)) onError("This ingredient is already in the meal.");
        else select(existing);
      } else select(await adventures.saveIngredient(null, { name: trimmed, category: category.trim() || null }));
    }
    catch (error) {
      // Another editor may have created this name since the suggestions loaded.
      try {
        const found = await adventures.ingredients(trimmed);
        const existing = found.find(item => normalizedName(item.name) === normalizedName(trimmed));
        if (existing && !selectedIds.includes(existing.id)) select(existing);
        else onError(existing ? "This ingredient is already in the meal." : message(error));
      } catch { onError(message(error)); }
    } finally { choosing.current = false; setCreating(false); }
  }
  function handlePickerKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Enter") { event.preventDefault(); void chooseTyped(); }
    if (event.key === "Escape") setOpen(false);
  }
  return <div className="adventures-meals-picker" onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false); }}>
    <input value={query} onFocus={() => setOpen(true)} onKeyDown={handlePickerKey} onChange={event => { setQuery(event.target.value); setOpen(true); }} placeholder="Search or create ingredient" aria-label="Search or create ingredient" role="combobox" aria-expanded={open} aria-autocomplete="list" />
    {open && <div className="adventures-meals-picker-options" role="listbox" aria-label="Matching ingredients">
      {searched === trimmed && matches.slice(0, 12).map(option => <button type="button" role="option" aria-selected={false} key={option.id} onClick={() => select(option)}>{option.name}{option.category ? ` · ${option.category}` : ""}</button>)}
      {searched === trimmed && options.length > 12 && <small>Type more to narrow the results.</small>}
      {searched === trimmed && trimmed && !exact && <div className="adventures-meals-create-option"><input value={category} onChange={event => setCategory(event.target.value)} onKeyDown={handlePickerKey} placeholder="Category (optional)" aria-label="New ingredient category" /><button type="button" disabled={creating} onClick={() => void chooseTyped()}>+ Create “{trimmed}”</button></div>}
      {searched === trimmed && exact && selectedIds.includes(exact.id) && <small>Already in this meal</small>}
      {searched !== trimmed && <small>Searching…</small>}
    </div>}
  </div>;
}

function IngredientRows({ items, onChange, onError }: { items: MealIngredient[]; onChange: (items: MealIngredient[]) => void; onError: (error: string) => void }) {
  const [replaceIndex, setReplaceIndex] = useState<number | null>(null);
  function select(item: Ingredient) {
    if (items.some((existing, index) => existing.ingredient_id === item.id && index !== replaceIndex)) { onError("This ingredient is already in the meal."); return; }
    const next = { ingredient_id: item.id, name: item.name, category: item.category, quantity: null, unit: null };
    onChange(replaceIndex === null ? [...items, next] : items.map((existing, index) => index === replaceIndex ? { ...next, quantity: existing.quantity, unit: existing.unit } : existing));
    setReplaceIndex(null);
  }
  return <div className="adventures-meals-editor-ingredients">
    {items.map((item, index) => <div className="adventures-meals-ingredient-row" key={item.id || `${item.ingredient_id}-${index}`}>
      <span>{item.name}</span><span className="adventures-meals-amount">{quantityText(item.quantity, item.unit)}</span>
      <button type="button" onClick={() => setReplaceIndex(index)} aria-label={`Change ${item.name}`}>Change</button>
      <button type="button" onClick={() => { onChange(items.filter((_, n) => n !== index)); setReplaceIndex(null); }} aria-label={`Remove ${item.name}`}>×</button>
      <details className="adventures-meals-optional"><summary>{item.quantity || item.unit ? "Edit amount" : "Add amount"}</summary><div><input type="number" min="0.001" step="any" value={item.quantity || ""} onChange={event => onChange(items.map((x, n) => n === index ? { ...x, quantity: event.target.value || null } : x))} placeholder="Qty" aria-label={`Quantity for ${item.name}`} /><input value={item.unit || ""} onChange={event => onChange(items.map((x, n) => n === index ? { ...x, unit: event.target.value || null } : x))} placeholder="Unit" aria-label={`Unit for ${item.name}`} /></div></details>
    </div>)}
    {replaceIndex !== null && <p className="adventures-meals-replacing">Changing {items[replaceIndex]?.name} <button type="button" onClick={() => setReplaceIndex(null)}>Cancel</button></p>}
    <IngredientPicker selectedIds={items.filter((_, index) => index !== replaceIndex).map(item => item.ingredient_id)} onSelect={select} onError={onError} />
  </div>;
}

function NotesField({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  const [open, setOpen] = useState(Boolean(value));
  return <details className="adventures-meals-notes" open={open} onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>{label}{value ? " · added" : ""}</summary>
    <textarea value={value} onChange={event => onChange(event.target.value)} aria-label={label} />
  </details>;
}

function DishRow({ meal, canEdit, busy, onEdit, onMove, onCopy, onSave, onRemove }: { meal: PlannedMeal; canEdit: boolean; busy: boolean; onEdit: () => void; onMove: () => void; onCopy: () => void; onSave: () => void; onRemove: () => void }) {
  function choose(event: MouseEvent<HTMLButtonElement>, action: () => void) {
    event.currentTarget.closest("details")?.removeAttribute("open"); action();
  }
  return <div className="adventures-meals-dish">
    <div className="adventures-meals-dish-main"><span className="adventures-meals-dish-name">{meal.name}</span>
      {canEdit && <details className="adventures-meals-actions"><summary aria-label={`Actions for ${meal.name}`} title="Meal actions">⋯</summary><div>
        <button type="button" disabled={busy} onClick={event => choose(event, onEdit)}>Edit</button><button type="button" disabled={busy} onClick={event => choose(event, onMove)}>Move to…</button><button type="button" disabled={busy} onClick={event => choose(event, onCopy)}>Copy to…</button><button type="button" disabled={busy} onClick={event => choose(event, onSave)}>Save as new meal</button><button type="button" disabled={busy} onClick={event => choose(event, onRemove)}>Remove</button>
      </div></details>}
    </div>
    {(meal.ingredients.length > 0 || meal.notes) && <details className="adventures-meals-dish-details"><summary>Details</summary>{meal.ingredients.map(item => <div key={item.id || item.ingredient_id}>{item.name}{quantityText(item.quantity, item.unit) && ` · ${quantityText(item.quantity, item.unit)}`}</div>)}{meal.notes && <p>{meal.notes}</p>}</details>}
  </div>;
}

export default function AdventuresMeals({ trip, canEdit }: { trip: Trip; canEdit: boolean }) {
  const [tab, setTab] = useState<Tab>("plan");
  const [plan, setPlan] = useState<MealPlan | null>(null);
  const [grocery, setGrocery] = useState<GroceryList | null>(null);
  const [meals, setMeals] = useState<Meal[]>([]);
  const [ingredients, setIngredients] = useState<Ingredient[]>([]);
  const [ingredientSearch, setIngredientSearch] = useState("");
  const [showLibraryPicker, setShowLibraryPicker] = useState(false);
  const [editingIngredient, setEditingIngredient] = useState<Ingredient | null>(null);
  const [trips, setTrips] = useState<Trip[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [search, setSearch] = useState("");
  const [favoriteOnly, setFavoriteOnly] = useState(false);
  const [typeFilter, setTypeFilter] = useState("");
  const [showCompleted, setShowCompleted] = useState(true);
  const [editor, setEditor] = useState<Editor | null>(null);
  const [plannedEditor, setPlannedEditor] = useState<PlannedMeal | null>(null);
  const [mealPicker, setMealPicker] = useState<Target | null>(null);
  const [mealQuery, setMealQuery] = useState("");
  const [mealOptions, setMealOptions] = useState<Meal[]>([]);
  const [mealOptionsQuery, setMealOptionsQuery] = useState<string | null>(null);
  const [mealOptionsLoading, setMealOptionsLoading] = useState(false);
  const [mealSearchError, setMealSearchError] = useState("");
  const [mealSearchAttempt, setMealSearchAttempt] = useState(0);
  const [destination, setDestination] = useState<{ meal: PlannedMeal; copy: boolean; day: string; type: string } | null>(null);
  const [manualName, setManualName] = useState("");
  const [manualCategory, setManualCategory] = useState("");
  const [manualQuantity, setManualQuantity] = useState("");
  const [manualUnit, setManualUnit] = useState("");
  const [sourceTrip, setSourceTrip] = useState("");
  const [target, setTarget] = useState<Target | null>(null);
  const savingEditor = useRef(false);

  async function refresh() {
    const [p, g, m, i] = await Promise.all([adventures.mealPlan(trip.id), adventures.groceries(trip.id), adventures.meals(search, favoriteOnly, typeFilter), adventures.ingredients(ingredientSearch)]);
    setPlan(p); setGrocery(g); setMeals(m); setIngredients(i);
  }
  useEffect(() => {
    let active = true;
    Promise.all([adventures.mealPlan(trip.id), adventures.groceries(trip.id), adventures.meals(), allPages(o => adventures.trips("all", undefined, o))])
      .then(([p, g, m, t]) => { if (active) { setPlan(p); setGrocery(g); setMeals(m); setTrips(t.filter(x => x.id !== trip.id)); } })
      .catch(e => { if (active) setError(message(e)); });
    return () => { active = false; };
  }, [trip.id]);
  useEffect(() => {
    let active = true;
    adventures.meals(search, favoriteOnly, typeFilter).then(items => { if (active) setMeals(items); }).catch(e => { if (active) setError(message(e)); });
    return () => { active = false; };
  }, [search, favoriteOnly, typeFilter]);
  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      adventures.ingredients(ingredientSearch.trim()).then(items => { if (active) setIngredients(items); })
        .catch(e => { if (active) setError(message(e)); });
    }, 180);
    return () => { active = false; window.clearTimeout(timer); };
  }, [ingredientSearch]);
  useEffect(() => {
    if (!mealPicker) return;
    let active = true;
    const query = mealQuery.trim();
    const timer = window.setTimeout(() => {
      adventures.meals(query).then(items => { if (active) { setMealOptions(items); setMealOptionsQuery(query); setMealOptionsLoading(false); } })
        .catch(e => { if (active) { setMealOptions([]); setMealOptionsQuery(null); setMealOptionsLoading(false); setMealSearchError(message(e)); } });
    }, 180);
    return () => { active = false; window.clearTimeout(timer); };
  }, [mealPicker, mealQuery, mealSearchAttempt]);
  async function act(work: () => Promise<unknown>) {
    setBusy(true); setError("");
    try { await work(); await refresh(); }
    catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  }
  const available = meals.filter(meal => meal.name.toLowerCase().includes(search.toLowerCase()) && (!favoriteOnly || meal.favorite) && (!typeFilter || meal.suggested_type === typeFilter));
  const orderedMeals = (mealOptionsQuery === mealQuery.trim() ? [...mealOptions] : []).sort((a, b) => Number(b.favorite) - Number(a.favorite)
    || Number(Boolean(b.recently_used_at)) - Number(Boolean(a.recently_used_at))
    || Number(b.suggested_type === mealPicker?.type) - Number(a.suggested_type === mealPicker?.type)
    || (b.recently_used_at || "").localeCompare(a.recently_used_at || "") || a.name.localeCompare(b.name));
  function openMealPicker(day: string, type: string) { setMealPicker({ day, type }); setMealQuery(""); setMealOptions([]); setMealOptionsQuery(null); setMealSearchError(""); setMealOptionsLoading(true); }
  async function addMeal(mealId: string) {
    if (!mealPicker) return;
    const choice = mealPicker;
    setBusy(true); setError("");
    try { await adventures.addPlannedMeal(trip.id, { meal_id: mealId, meal_date: choice.day, meal_type: choice.type }); setMealPicker(null); await refresh(); }
    catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  }
  async function saveEditor(event: FormEvent) {
    event.preventDefault(); if (!editor || savingEditor.current) return;
    savingEditor.current = true;
    setBusy(true); setError("");
    try {
      const saved = await adventures.saveMeal(editor.id, { name: editor.name, suggested_type: editor.suggested_type || null, favorite: editor.favorite, notes: editor.notes || null,
        ingredients: editor.ingredients.map(x => ({ ingredient_id: x.ingredient_id, quantity: x.quantity || null, unit: x.unit || null })) });
      setEditor(current => current ? { ...current, id: saved.id } : current);
      if (target) await adventures.addPlannedMeal(trip.id, { meal_id: saved.id, meal_date: target.day, meal_type: target.type });
      // The write is complete. Dismiss its planning context before any read can fail.
      setEditor(null); setTarget(null);
    } catch (e) { setError(message(e)); savingEditor.current = false; setBusy(false); return; }
    try { await refresh(); }
    catch (e) { setError(`Meal saved, but the plan could not be refreshed: ${message(e)}`); }
    finally { setBusy(false); }
    savingEditor.current = false;
  }
  async function changePlanned(event: FormEvent) {
    event.preventDefault(); if (!destination) return;
    const choice = destination;
    setBusy(true); setError("");
    try {
      if (choice.copy) await adventures.copyPlannedMeal(trip.id, choice.meal.id, { meal_date: choice.day, meal_type: choice.type });
      else await adventures.updatePlannedMeal(trip.id, choice.meal.id, { meal_date: choice.day, meal_type: choice.type });
      setDestination(null); await refresh();
    } catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  }
  async function savePlannedEditor(event: FormEvent) {
    event.preventDefault(); if (!plannedEditor) return;
    await act(async () => {
      await adventures.updatePlannedMeal(trip.id, plannedEditor.id, { name: plannedEditor.name,
        notes: plannedEditor.notes || null, ingredients: plannedEditor.ingredients.map(x => ({ ingredient_id: x.ingredient_id, quantity: x.quantity || null, unit: x.unit || null })) });
      setPlannedEditor(null);
    });
  }
  async function saveLibraryIngredient(event: FormEvent) {
    event.preventDefault(); if (!editingIngredient) return;
    const item = editingIngredient;
    await act(async () => {
      await adventures.saveIngredient(item.id, { name: item.name.trim(), category: item.category?.trim() || null });
      setEditingIngredient(null);
    });
  }
  function dishRow(meal: PlannedMeal) {
    return <div key={meal.id}>
      <DishRow meal={meal} canEdit={canEdit} busy={busy}
        onEdit={() => setPlannedEditor({ ...meal, ingredients: meal.ingredients.map(x => ({ ...x })) })}
        onMove={() => setDestination({ meal, copy: false, day: meal.meal_date, type: meal.meal_type })}
        onCopy={() => setDestination({ meal, copy: true, day: meal.meal_date, type: meal.meal_type })}
        onSave={() => act(() => adventures.saveVariation(trip.id, meal.id))}
        onRemove={() => act(() => adventures.removePlannedMeal(trip.id, meal.id))} />
      {canEdit && destination?.meal.id === meal.id && <form className="adventures-meals-destination" onSubmit={changePlanned}>
        <strong>{destination.copy ? "Copy dish to" : "Move dish to"}</strong>
        <input type="date" required value={destination.day} onChange={event => setDestination({ ...destination, day: event.target.value })} aria-label="Destination date" />
        <select value={destination.type} onChange={event => setDestination({ ...destination, type: event.target.value })} aria-label="Destination meal slot">{["breakfast", "lunch", "dinner"].map(type => <option key={type} value={type}>{type}</option>)}</select>
        <button disabled={busy}>Apply</button><button type="button" onClick={() => setDestination(null)}>Cancel</button>
      </form>}
    </div>;
  }
  return <section className="adventures-meals" aria-label="Meals">
    <div className="adventures-meals-tabs" role="tablist" aria-label="Meals sections">
      {([ ["plan", "Meal Plan"], ["groceries", "Grocery List"], ["library", "Meal Library"] ] as const).map(([key, title]) =>
        <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)}>{title}</button>)}
    </div>
    {error && <p role="alert" className="adventures-error">{error}</p>}
    {tab === "plan" && <div>
      <div className="adventures-meals-toolbar"><h2>Meal Plan</h2>{canEdit && <details className="adventures-meals-copy-plan"><summary>Copy a trip’s plan</summary><label>From <select value={sourceTrip} onChange={e => setSourceTrip(e.target.value)}><option value="">Choose adventure</option>{trips.filter(x => x.arrival_date).map(x => <option key={x.id} value={x.id}>{x.title}</option>)}</select><button disabled={!sourceTrip || busy} onClick={() => act(() => adventures.copyMealPlan(trip.id, sourceTrip))}>Copy plan</button></label></details>}</div>
      {!plan ? <p>Loading meal plan…</p> : !plan.days.length ? <p>Add adventure dates or dated campground stays to start planning meals.</p> : plan.days.map(day => <article className="adventures-meals-day" key={day.date}>
        <header><h3>{labelDate(day.date)}</h3><small>{day.arrivals.length > 0 && `Arrive: ${day.arrivals.join(", ")}. `}{day.departures.length > 0 && `Depart: ${day.departures.join(", ")}. `}{day.stays.length > 0 && `Staying: ${day.stays.join(", ")}`}</small></header>
        {day.slots.map(slot => <div className="adventures-meals-slot" key={slot.meal_type}><div className="adventures-meals-slot-title"><strong>{slot.meal_type}</strong>{slot.eating_out && canEdit && <button disabled={busy} onClick={() => act(() => adventures.setMealSlot(trip.id, day.date, slot.meal_type, false))}>Change or clear</button>}</div>
          {slot.eating_out ? <p className="adventures-meals-eating-out">Eating Out</p> : <>
            {slot.meals.map(dishRow)}
            {canEdit && <button className={slot.meals.length ? "adventures-meals-add-dish" : "adventures-meals-plan-action"} disabled={busy} onClick={() => openMealPicker(day.date, slot.meal_type)}>{slot.meals.length ? "+ Add dish" : "+ Plan meal"}</button>}
            {canEdit && mealPicker?.day === day.date && mealPicker.type === slot.meal_type && <div className="adventures-meals-meal-picker">
              <div className="adventures-meals-picker-heading"><strong>Add to {slot.meal_type}</strong><button type="button" onClick={() => setMealPicker(null)} aria-label="Close meal picker">×</button></div>
              <input autoFocus value={mealQuery} onChange={event => { setMealQuery(event.target.value); setMealOptions([]); setMealOptionsQuery(null); setMealSearchError(""); setMealOptionsLoading(true); }} placeholder="Search all meals" aria-label={`Search meals for ${day.date} ${slot.meal_type}`} />
              <div className="adventures-meals-meal-options">{mealOptionsLoading ? <small>Searching…</small> : mealSearchError ? <><small role="alert">{mealSearchError}</small><button type="button" onClick={() => { setMealSearchError(""); setMealOptionsLoading(true); setMealSearchAttempt(attempt => attempt + 1); }}>Retry search</button></> : orderedMeals.length ? orderedMeals.map(meal => <button key={meal.id} type="button" disabled={busy} onClick={() => addMeal(meal.id)}><span>{meal.favorite && "★ "}{meal.name}</span><small>{[meal.favorite && "Favorite", meal.recently_used_at && "Recent", meal.suggested_type].filter(Boolean).join(" · ")}</small></button>) : <small>No matching meals</small>}</div>
              <button type="button" onClick={() => { setTarget({ day: day.date, type: slot.meal_type }); setEditor({ ...emptyEditor(), suggested_type: slot.meal_type }); setMealPicker(null); }}>+ Create new meal</button>
              {slot.meals.length ? <small>Remove planned dishes before marking Eating Out.</small> : <button type="button" disabled={busy} onClick={() => act(async () => { await adventures.setMealSlot(trip.id, day.date, slot.meal_type, true); setMealPicker(null); })}>Eating Out</button>}
            </div>}
          </>}
        </div>)}
      </article>)}
      {plan && plan.outside_dates.length > 0 && <div className="adventures-meals-outside"><h3>Plans outside current dates</h3><p>These dishes are preserved after the adventure dates changed. Move or remove them when ready.</p>{plan.outside_dates.map(meal => <div key={meal.id}><small>{meal.meal_date} · {meal.meal_type}</small>{dishRow(meal)}</div>)}</div>}
    </div>}
    {tab === "groceries" && <div><div className="adventures-meals-toolbar"><h2>Grocery List</h2><label><input type="checkbox" checked={!showCompleted} onChange={e => setShowCompleted(!e.target.checked)} /> Hide completed</label></div>
      {grocery && <><p>{grocery.completed_count} of {grocery.total_count} ready</p><progress max={grocery.total_count || 1} value={grocery.completed_count} aria-label="Grocery progress" />
        {Object.entries(grocery.items.filter(x => showCompleted || !x.completed || x.additional_needed).reduce<Record<string, GroceryList["items"]>>((groups, item) => { (groups[item.category || "Other"] ||= []).push(item); return groups; }, {})).map(([category, items]) => <div key={category} className="adventures-meals-grocery-group"><h3>{category}</h3>{items.map(item => <div className="adventures-meals-grocery" key={item.id}><label><input type="checkbox" checked={item.completed} disabled={!canEdit || busy} onChange={e => act(() => adventures.updateGrocery(trip.id, item.id, { completed: e.target.checked }))} /><span>{item.name}</span></label><small>{item.manual ? quantityText(item.quantity, item.unit) : item.totals.map(x => `${quantityText(x.quantity, x.unit)}${x.unspecified_count ? `${x.quantity ? ", plus " : ""}${x.unspecified_count} unspecified` : ""}`.trim()).join("; ")}</small>{item.additional_needed && <><strong className="adventures-meals-needed">More needed</strong>{canEdit && <button disabled={busy} onClick={() => act(() => adventures.updateGrocery(trip.id, item.id, { completed: true }))}>Mark current amount ready</button>}</>}{!item.manual && !item.requirements.length && <small>Previously checked; no longer on the plan</small>}{item.requirements.length > 0 && <details><summary>Needed for {new Set(item.requirements.map(x => x.planned_meal_id)).size} meal(s)</summary>{item.requirements.map((x, n) => <div key={n}>{x.meal_name}: {quantityText(x.quantity, x.unit) || "amount unspecified"}</div>)}</details>}{canEdit && item.manual && <><button disabled={busy} onClick={() => { const name = window.prompt("Grocery item", item.name); if (!name) return; const category = window.prompt("Category (optional)", item.category || ""); if (category === null) return; const quantity = window.prompt("Quantity (optional)", item.quantity || ""); if (quantity === null) return; const unit = window.prompt("Unit (optional)", item.unit || ""); if (unit !== null) act(() => adventures.updateGrocery(trip.id, item.id, { name, category: category || null, quantity: quantity || null, unit: unit || null })); }}>Edit</button><button disabled={busy} onClick={() => act(() => adventures.removeGrocery(trip.id, item.id))}>Remove</button></>}</div>)}</div>)}
      </>}
      {canEdit && <form className="adventures-meals-inline" onSubmit={e => { e.preventDefault(); act(async () => { await adventures.addGrocery(trip.id, { name: manualName, category: manualCategory || null, quantity: manualQuantity || null, unit: manualUnit || null }); setManualName(""); setManualQuantity(""); setManualUnit(""); }); }}><input required value={manualName} onChange={e => setManualName(e.target.value)} placeholder="Add groceries, snacks, or supplies" aria-label="Grocery item" /><input value={manualCategory} onChange={e => setManualCategory(e.target.value)} placeholder="Category" aria-label="Grocery category" /><input value={manualQuantity} onChange={e => setManualQuantity(e.target.value)} type="number" min="0.001" step="any" placeholder="Qty" aria-label="Quantity" /><input value={manualUnit} onChange={e => setManualUnit(e.target.value)} placeholder="Unit" aria-label="Unit" /><button disabled={busy}>Add</button></form>}
    </div>}
    {tab === "library" && <div><div className="adventures-meals-toolbar"><h2>Meal Library</h2>{canEdit && <button onClick={() => { setTarget(null); setEditor(emptyEditor()); }}>+ New meal</button>}</div><div className="adventures-meals-filters"><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Find a meal" aria-label="Search meals" /><label><input type="checkbox" checked={favoriteOnly} onChange={e => setFavoriteOnly(e.target.checked)} /> Favorites</label><select value={typeFilter} onChange={e => setTypeFilter(e.target.value)} aria-label="Suggested meal type"><option value="">All types</option>{["breakfast", "lunch", "dinner"].map(x => <option key={x}>{x}</option>)}</select></div>
      <div className="adventures-meals-library">{available.map(meal => <article key={meal.id}><div><strong>{meal.favorite ? "★ " : ""}{meal.name}</strong><small>{meal.suggested_type || "Any time"}{meal.recently_used_at ? " · Recently used" : ""}</small></div><p>{meal.ingredients.map(x => x.name).join(", ") || "No ingredients"}</p>{meal.notes && <p>{meal.notes}</p>}{canEdit && <div><button onClick={() => act(() => adventures.saveMeal(meal.id, { favorite: !meal.favorite }))}>{meal.favorite ? "Unfavorite" : "Favorite"}</button><button onClick={() => { setTarget(null); setEditor({ id: meal.id, name: meal.name, suggested_type: meal.suggested_type || "", favorite: meal.favorite, notes: meal.notes || "", ingredients: meal.ingredients }); }}>Edit</button><button onClick={() => act(() => adventures.removeMeal(meal.id))}>Remove</button></div>}</article>)}</div>
      <h3>Ingredients</h3><input value={ingredientSearch} onChange={e => setIngredientSearch(e.target.value)} placeholder="Find ingredient by name" aria-label="Search ingredient library" />
      <div className="adventures-meals-ingredients">{ingredients.map(item => <div className="adventures-meals-library-ingredient" key={item.id}>
        <span>{item.name}{item.category ? ` · ${item.category}` : ""}</span>
        {canEdit && <><button type="button" onClick={() => setEditingIngredient({ ...item })}>Edit</button><button type="button" disabled={busy} onClick={() => act(() => adventures.removeIngredient(item.id))}>Remove</button></>}
        {canEdit && editingIngredient?.id === item.id && <form onSubmit={saveLibraryIngredient}>
          <input required maxLength={200} value={editingIngredient.name} onChange={event => setEditingIngredient(current => current && ({ ...current, name: event.target.value }))} aria-label="Ingredient name" />
          <input value={editingIngredient.category || ""} onChange={event => setEditingIngredient(current => current && ({ ...current, category: event.target.value }))} aria-label="Ingredient category" placeholder="Category (optional)" />
          <button disabled={busy}>Save</button><button type="button" onClick={() => setEditingIngredient(null)}>Cancel</button>
        </form>}
      </div>)}</div>
      {canEdit && <div className="adventures-meals-library-add"><button type="button" onClick={() => setShowLibraryPicker(!showLibraryPicker)}>{showLibraryPicker ? "Close ingredient picker" : "+ Add ingredient"}</button>{showLibraryPicker && <IngredientPicker selectedIds={[]} onSelect={() => { setShowLibraryPicker(false); void refresh().catch(e => setError(message(e))); }} onError={setError} />}</div>}
    </div>}
    {plannedEditor && canEdit && <div className="adventures-meals-editor" role="dialog" aria-modal="true" aria-label="Edit planned dish"><form onSubmit={savePlannedEditor}>
      <div className="adventures-meals-toolbar"><h2>Edit this trip’s dish</h2><button type="button" onClick={() => setPlannedEditor(null)}>Close</button></div>
      <label className="adventures-meals-name">Dish name<input required maxLength={200} value={plannedEditor.name} onChange={e => setPlannedEditor({ ...plannedEditor, name: e.target.value })} /></label>
      <h3>Ingredients for this trip</h3>
      <IngredientRows items={plannedEditor.ingredients} onChange={items => setPlannedEditor(current => current && ({ ...current, ingredients: items }))} onError={setError} />
      <NotesField label="Trip notes" value={plannedEditor.notes || ""} onChange={notes => setPlannedEditor(current => current && ({ ...current, notes }))} />
      <button className="adventures-button" disabled={busy}>Save trip dish</button>
    </form></div>}
    {editor && canEdit && <div className="adventures-meals-editor" role="dialog" aria-modal="true" aria-label={editor.id ? "Edit meal" : "Create meal"}><form onSubmit={saveEditor}>
      <div className="adventures-meals-toolbar"><h2>{editor.id ? "Edit meal" : "New meal"}</h2><button type="button" onClick={() => { setEditor(null); setTarget(null); }}>Close</button></div>
      <label className="adventures-meals-name">Meal name<input required maxLength={200} value={editor.name} onChange={e => setEditor({ ...editor, name: e.target.value })} /></label>
      <div className="adventures-meals-editor-meta"><label>Suggested type <select value={editor.suggested_type} onChange={e => setEditor({ ...editor, suggested_type: e.target.value })}><option value="">Any</option>{["breakfast", "lunch", "dinner"].map(x => <option key={x}>{x}</option>)}</select></label><label><input type="checkbox" checked={editor.favorite} onChange={e => setEditor({ ...editor, favorite: e.target.checked })} /> Favorite</label></div>
      <h3>Ingredients</h3><IngredientRows items={editor.ingredients} onChange={items => setEditor(current => current && ({ ...current, ingredients: items }))} onError={setError} />
      <NotesField label="Meal notes" value={editor.notes} onChange={notes => setEditor(current => current && ({ ...current, notes }))} />
      <button className="adventures-button" disabled={busy}>Save meal{target ? " & add to plan" : ""}</button>
    </form></div>}
  </section>;
}
