import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { adventures, allPages } from "./api/adventuresApi";
import type { GroceryList, Ingredient, Meal, MealIngredient, MealPlan, PlannedMeal, Trip } from "./api/adventuresApi";
import "./AdventuresMeals.css";

type Tab = "plan" | "groceries" | "library";
type Editor = { id: string | null; name: string; suggested_type: string; favorite: boolean; notes: string; ingredients: MealIngredient[] };
const emptyEditor = (): Editor => ({ id: null, name: "", suggested_type: "", favorite: false, notes: "", ingredients: [] });
const message = (error: unknown) => error instanceof Error ? error.message : "Unable to save changes.";
const labelDate = (day: string) => new Date(`${day}T12:00:00`).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
const quantityText = (quantity: string | null, unit: string | null) => [quantity, unit].filter(Boolean).join(" ");

function IngredientPicker({ item, onChange, onError }: { item: MealIngredient; onChange: (changes: Partial<MealIngredient>) => void; onError: (error: string) => void }) {
  const [query, setQuery] = useState(item.name || "");
  const [options, setOptions] = useState<Ingredient[]>([]);
  const [open, setOpen] = useState(false);
  useEffect(() => { setQuery(item.name || ""); }, [item.name]);
  useEffect(() => {
    if (!open) return;
    let active = true;
    const timer = window.setTimeout(() => {
      adventures.ingredients(query.trim()).then(found => { if (active) setOptions(found); })
        .catch(error => { if (active) onError(message(error)); });
    }, 180);
    return () => { active = false; window.clearTimeout(timer); };
  }, [open, query]);
  return <div className="adventures-meals-picker" onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false); }}>
    <input value={query} onFocus={() => setOpen(true)} onChange={event => { const name = event.target.value; setQuery(name); setOptions([]); onChange({ name, ingredient_id: "" }); setOpen(true); }} placeholder="Search ingredient" aria-label="Ingredient" required />
    {open && options.length > 0 && <div className="adventures-meals-picker-options" role="listbox" aria-label="Matching ingredients">
      {options.slice(0, 12).map(option => <button type="button" role="option" aria-selected={item.ingredient_id === option.id} key={option.id} onClick={() => { onChange({ ingredient_id: option.id, name: option.name, category: option.category }); setQuery(option.name); setOpen(false); }}>{option.name}{option.category ? ` · ${option.category}` : ""}</button>)}
      {options.length > 12 && <small>Type more to narrow the results.</small>}
    </div>}
  </div>;
}

export default function AdventuresMeals({ trip, canEdit }: { trip: Trip; canEdit: boolean }) {
  const [tab, setTab] = useState<Tab>("plan");
  const [plan, setPlan] = useState<MealPlan | null>(null);
  const [grocery, setGrocery] = useState<GroceryList | null>(null);
  const [meals, setMeals] = useState<Meal[]>([]);
  const [ingredients, setIngredients] = useState<Ingredient[]>([]);
  const [ingredientSearch, setIngredientSearch] = useState("");
  const [trips, setTrips] = useState<Trip[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [search, setSearch] = useState("");
  const [favoriteOnly, setFavoriteOnly] = useState(false);
  const [typeFilter, setTypeFilter] = useState("");
  const [showCompleted, setShowCompleted] = useState(true);
  const [editor, setEditor] = useState<Editor | null>(null);
  const [plannedEditor, setPlannedEditor] = useState<PlannedMeal | null>(null);
  const [newIngredient, setNewIngredient] = useState("");
  const [ingredientCategory, setIngredientCategory] = useState("");
  const [manualName, setManualName] = useState("");
  const [manualCategory, setManualCategory] = useState("");
  const [manualQuantity, setManualQuantity] = useState("");
  const [manualUnit, setManualUnit] = useState("");
  const [sourceTrip, setSourceTrip] = useState("");
  const [target, setTarget] = useState<{ day: string; type: string } | null>(null);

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
  async function act(work: () => Promise<unknown>) {
    setBusy(true); setError("");
    try { await work(); await refresh(); }
    catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  }
  const available = meals.filter(meal => meal.name.toLowerCase().includes(search.toLowerCase()) && (!favoriteOnly || meal.favorite) && (!typeFilter || meal.suggested_type === typeFilter));
  const setIngredientAt = (index: number, changes: Partial<MealIngredient>) => setEditor(current => current && ({ ...current, ingredients: current.ingredients.map((item, n) => n === index ? { ...item, ...changes } : item) }));
  const setPlannedIngredientAt = (index: number, changes: Partial<MealIngredient>) => setPlannedEditor(current => current && ({ ...current, ingredients: current.ingredients.map((item, n) => n === index ? { ...item, ...changes } : item) }));
  async function saveEditor(event: FormEvent) {
    event.preventDefault(); if (!editor) return;
    await act(async () => {
      const saved = await adventures.saveMeal(editor.id, { name: editor.name, suggested_type: editor.suggested_type || null, favorite: editor.favorite, notes: editor.notes || null,
        ingredients: editor.ingredients.map(x => ({ ingredient_id: x.ingredient_id, quantity: x.quantity || null, unit: x.unit || null })) });
      setEditor(null);
      if (target) { await adventures.addPlannedMeal(trip.id, { meal_id: saved.id, meal_date: target.day, meal_type: target.type }); setTarget(null); }
    });
  }
  async function createIngredient() {
    await act(async () => {
      const item = await adventures.saveIngredient(null, { name: newIngredient, category: ingredientCategory || null });
      setNewIngredient(""); setIngredientCategory("");
      setEditor(current => current && ({ ...current, ingredients: [...current.ingredients, { ingredient_id: item.id, name: item.name, category: item.category, quantity: null, unit: null }] }));
      setPlannedEditor(current => current && ({ ...current, ingredients: [...current.ingredients, { ingredient_id: item.id, name: item.name, category: item.category, quantity: null, unit: null }] }));
    });
  }
  async function changePlanned(meal: PlannedMeal, copy: boolean) {
    const day = window.prompt(copy ? "Copy to date (YYYY-MM-DD)" : "Move to date (YYYY-MM-DD)", meal.meal_date);
    if (!day) return;
    const type = window.prompt("Meal slot: breakfast, lunch, or dinner", meal.meal_type);
    if (!type || !["breakfast", "lunch", "dinner"].includes(type)) return;
    await act(() => copy ? adventures.copyPlannedMeal(trip.id, meal.id, { meal_date: day, meal_type: type }) : adventures.updatePlannedMeal(trip.id, meal.id, { meal_date: day, meal_type: type }));
  }
  async function savePlannedEditor(event: FormEvent) {
    event.preventDefault(); if (!plannedEditor) return;
    await act(async () => {
      await adventures.updatePlannedMeal(trip.id, plannedEditor.id, { name: plannedEditor.name,
        notes: plannedEditor.notes || null, ingredients: plannedEditor.ingredients.map(x => ({ ingredient_id: x.ingredient_id, quantity: x.quantity || null, unit: x.unit || null })) });
      setPlannedEditor(null);
    });
  }
  return <section className="adventures-meals" aria-label="Meals">
    <div className="adventures-meals-tabs" role="tablist" aria-label="Meals sections">
      {([ ["plan", "Meal Plan"], ["groceries", "Grocery List"], ["library", "Meal Library"] ] as const).map(([key, title]) =>
        <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)}>{title}</button>)}
    </div>
    {error && <p role="alert" className="adventures-error">{error}</p>}
    {tab === "plan" && <div>
      <div className="adventures-meals-toolbar"><h2>Meal Plan</h2>{canEdit && <label>Copy from a trip <select value={sourceTrip} onChange={e => setSourceTrip(e.target.value)}><option value="">Choose adventure</option>{trips.filter(x => x.arrival_date).map(x => <option key={x.id} value={x.id}>{x.title}</option>)}</select><button disabled={!sourceTrip || busy} onClick={() => act(() => adventures.copyMealPlan(trip.id, sourceTrip))}>Copy plan</button></label>}</div>
      {canEdit && <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Find a meal to add" aria-label="Find a meal to add" />}
      {!plan ? <p>Loading meal plan…</p> : !plan.days.length ? <p>Add adventure dates or dated campground stays to start planning meals.</p> : plan.days.map(day => <article className="adventures-meals-day" key={day.date}>
        <header><h3>{labelDate(day.date)}</h3><small>{day.arrivals.length > 0 && `Arrive: ${day.arrivals.join(", ")}. `}{day.departures.length > 0 && `Depart: ${day.departures.join(", ")}. `}{day.stays.length > 0 && `Staying: ${day.stays.join(", ")}`}</small></header>
        {day.slots.map(slot => <div className="adventures-meals-slot" key={slot.meal_type}><div className="adventures-meals-slot-title"><strong>{slot.meal_type}</strong>{canEdit && <button disabled={busy} onClick={() => act(() => adventures.setMealSlot(trip.id, day.date, slot.meal_type, !slot.eating_out))}>{slot.eating_out ? "Clear Eating Out" : "Eating Out"}</button>}</div>
          {slot.eating_out ? <p>Eating Out</p> : slot.meals.length ? slot.meals.map(meal => <div className="adventures-meals-dish" key={meal.id}><span>{meal.name}</span>{meal.ingredients.length > 0 && <small>{meal.ingredients.map(x => x.name).join(", ")}</small>}{canEdit && <div><button disabled={busy} onClick={() => setPlannedEditor({ ...meal, ingredients: meal.ingredients.map(x => ({ ...x })) })}>Edit</button><button disabled={busy} onClick={() => changePlanned(meal, false)}>Move</button><button disabled={busy} onClick={() => changePlanned(meal, true)}>Copy</button><button disabled={busy} onClick={() => act(() => adventures.saveVariation(trip.id, meal.id))}>Save as meal</button><button disabled={busy} onClick={() => act(() => adventures.removePlannedMeal(trip.id, meal.id))}>Remove</button></div>}</div>) : <small>Nothing planned</small>}
          {canEdit && !slot.eating_out && <div className="adventures-meals-add"><select aria-label={`Add meal for ${day.date} ${slot.meal_type}`} value="" onChange={e => { const id = e.target.value; if (id) act(() => adventures.addPlannedMeal(trip.id, { meal_id: id, meal_date: day.date, meal_type: slot.meal_type })); }}><option value="">+ Choose a meal</option>{available.map(x => <option key={x.id} value={x.id}>{x.favorite ? "★ " : ""}{x.name}{x.recently_used_at ? " · recent" : ""}</option>)}</select><button onClick={() => { setTarget({ day: day.date, type: slot.meal_type }); setEditor(emptyEditor()); }}>+ New meal</button></div>}
        </div>)}
      </article>)}
      {plan && plan.outside_dates.length > 0 && <div className="adventures-meals-outside"><h3>Plans outside current dates</h3><p>These dishes are preserved after the adventure dates changed. Move or remove them when ready.</p>{plan.outside_dates.map(meal => <div key={meal.id}>{meal.meal_date} · {meal.meal_type} · {meal.name} {canEdit && <><button onClick={() => changePlanned(meal, false)}>Move</button><button onClick={() => act(() => adventures.removePlannedMeal(trip.id, meal.id))}>Remove</button></>}</div>)}</div>}
    </div>}
    {tab === "groceries" && <div><div className="adventures-meals-toolbar"><h2>Grocery List</h2><label><input type="checkbox" checked={!showCompleted} onChange={e => setShowCompleted(!e.target.checked)} /> Hide completed</label></div>
      {grocery && <><p>{grocery.completed_count} of {grocery.total_count} ready</p><progress max={grocery.total_count || 1} value={grocery.completed_count} aria-label="Grocery progress" />
        {Object.entries(grocery.items.filter(x => showCompleted || !x.completed || x.additional_needed).reduce<Record<string, GroceryList["items"]>>((groups, item) => { (groups[item.category || "Other"] ||= []).push(item); return groups; }, {})).map(([category, items]) => <div key={category} className="adventures-meals-grocery-group"><h3>{category}</h3>{items.map(item => <div className="adventures-meals-grocery" key={item.id}><label><input type="checkbox" checked={item.completed} disabled={!canEdit || busy} onChange={e => act(() => adventures.updateGrocery(trip.id, item.id, { completed: e.target.checked }))} /><span>{item.name}</span></label><small>{item.manual ? quantityText(item.quantity, item.unit) : item.totals.map(x => `${quantityText(x.quantity, x.unit)}${x.unspecified_count ? `${x.quantity ? ", plus " : ""}${x.unspecified_count} unspecified` : ""}`.trim()).join("; ")}</small>{item.additional_needed && <><strong className="adventures-meals-needed">More needed</strong>{canEdit && <button disabled={busy} onClick={() => act(() => adventures.updateGrocery(trip.id, item.id, { completed: true }))}>Mark current amount ready</button>}</>}{!item.manual && !item.requirements.length && <small>Previously checked; no longer on the plan</small>}{item.requirements.length > 0 && <details><summary>Needed for {new Set(item.requirements.map(x => x.planned_meal_id)).size} meal(s)</summary>{item.requirements.map((x, n) => <div key={n}>{x.meal_name}: {quantityText(x.quantity, x.unit) || "amount unspecified"}</div>)}</details>}{canEdit && item.manual && <><button disabled={busy} onClick={() => { const name = window.prompt("Grocery item", item.name); if (!name) return; const category = window.prompt("Category (optional)", item.category || ""); if (category === null) return; const quantity = window.prompt("Quantity (optional)", item.quantity || ""); if (quantity === null) return; const unit = window.prompt("Unit (optional)", item.unit || ""); if (unit !== null) act(() => adventures.updateGrocery(trip.id, item.id, { name, category: category || null, quantity: quantity || null, unit: unit || null })); }}>Edit</button><button disabled={busy} onClick={() => act(() => adventures.removeGrocery(trip.id, item.id))}>Remove</button></>}</div>)}</div>)}
      </>}
      {canEdit && <form className="adventures-meals-inline" onSubmit={e => { e.preventDefault(); act(async () => { await adventures.addGrocery(trip.id, { name: manualName, category: manualCategory || null, quantity: manualQuantity || null, unit: manualUnit || null }); setManualName(""); setManualQuantity(""); setManualUnit(""); }); }}><input required value={manualName} onChange={e => setManualName(e.target.value)} placeholder="Add groceries, snacks, or supplies" aria-label="Grocery item" /><input value={manualCategory} onChange={e => setManualCategory(e.target.value)} placeholder="Category" aria-label="Grocery category" /><input value={manualQuantity} onChange={e => setManualQuantity(e.target.value)} type="number" min="0.001" step="any" placeholder="Qty" aria-label="Quantity" /><input value={manualUnit} onChange={e => setManualUnit(e.target.value)} placeholder="Unit" aria-label="Unit" /><button disabled={busy}>Add</button></form>}
    </div>}
    {tab === "library" && <div><div className="adventures-meals-toolbar"><h2>Meal Library</h2>{canEdit && <button onClick={() => { setTarget(null); setEditor(emptyEditor()); }}>+ New meal</button>}</div><div className="adventures-meals-filters"><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Find a meal" aria-label="Search meals" /><label><input type="checkbox" checked={favoriteOnly} onChange={e => setFavoriteOnly(e.target.checked)} /> Favorites</label><select value={typeFilter} onChange={e => setTypeFilter(e.target.value)} aria-label="Suggested meal type"><option value="">All types</option>{["breakfast", "lunch", "dinner"].map(x => <option key={x}>{x}</option>)}</select></div>
      <div className="adventures-meals-library">{available.map(meal => <article key={meal.id}><div><strong>{meal.favorite ? "★ " : ""}{meal.name}</strong><small>{meal.suggested_type || "Any time"}{meal.recently_used_at ? " · Recently used" : ""}</small></div><p>{meal.ingredients.map(x => x.name).join(", ") || "No ingredients"}</p>{meal.notes && <p>{meal.notes}</p>}{canEdit && <div><button onClick={() => act(() => adventures.saveMeal(meal.id, { favorite: !meal.favorite }))}>{meal.favorite ? "Unfavorite" : "Favorite"}</button><button onClick={() => { setTarget(null); setEditor({ id: meal.id, name: meal.name, suggested_type: meal.suggested_type || "", favorite: meal.favorite, notes: meal.notes || "", ingredients: meal.ingredients }); }}>Edit</button><button onClick={() => act(() => adventures.removeMeal(meal.id))}>Remove</button></div>}</article>)}</div>
      <h3>Ingredients</h3><input value={ingredientSearch} onChange={e => setIngredientSearch(e.target.value)} placeholder="Find ingredient by name" aria-label="Search ingredient library" /><div className="adventures-meals-ingredients">{ingredients.map(item => <span key={item.id}>{item.name}{item.category ? ` · ${item.category}` : ""}{canEdit && <><button onClick={() => { const name = window.prompt("Ingredient name", item.name); if (!name) return; const category = window.prompt("Grocery category (optional)", item.category || ""); if (category !== null) act(() => adventures.saveIngredient(item.id, { name, category: category || null })); }}>Edit</button><button onClick={() => act(() => adventures.removeIngredient(item.id))}>Remove</button></>}</span>)}</div>
      {canEdit && <form className="adventures-meals-inline" onSubmit={e => { e.preventDefault(); createIngredient(); }}><input required value={newIngredient} onChange={e => setNewIngredient(e.target.value)} placeholder="New ingredient" aria-label="Ingredient name" /><input value={ingredientCategory} onChange={e => setIngredientCategory(e.target.value)} placeholder="Grocery category" aria-label="Ingredient category" /><button disabled={busy}>Add ingredient</button></form>}
    </div>}
    {plannedEditor && canEdit && <div className="adventures-meals-editor" role="dialog" aria-modal="true" aria-label="Edit planned dish"><form onSubmit={savePlannedEditor}>
      <div className="adventures-meals-toolbar"><h2>Edit this trip’s dish</h2><button type="button" onClick={() => setPlannedEditor(null)}>Close</button></div>
      <label>Name <input required value={plannedEditor.name} onChange={e => setPlannedEditor({ ...plannedEditor, name: e.target.value })} /></label>
      <label>Trip notes <textarea value={plannedEditor.notes || ""} onChange={e => setPlannedEditor({ ...plannedEditor, notes: e.target.value })} /></label>
      <h3>Ingredients for this trip</h3>
      {plannedEditor.ingredients.map((item, index) => <div className="adventures-meals-ingredient-row" key={index}><IngredientPicker item={item} onChange={changes => setPlannedIngredientAt(index, changes)} onError={setError} /><input type="number" min="0.001" step="any" value={item.quantity || ""} onChange={e => setPlannedIngredientAt(index, { quantity: e.target.value || null })} placeholder="Qty" aria-label="Quantity" /><input value={item.unit || ""} onChange={e => setPlannedIngredientAt(index, { unit: e.target.value || null })} placeholder="Unit" aria-label="Unit" /><button type="button" onClick={() => setPlannedEditor({ ...plannedEditor, ingredients: plannedEditor.ingredients.filter((_, n) => n !== index) })}>×</button></div>)}
      <button type="button" onClick={() => setPlannedEditor({ ...plannedEditor, ingredients: [...plannedEditor.ingredients, { ingredient_id: "", name: "", quantity: null, unit: null }] })}>+ Ingredient</button>
      <div className="adventures-meals-inline"><input value={newIngredient} onChange={e => setNewIngredient(e.target.value)} placeholder="New ingredient" aria-label="New ingredient" /><input value={ingredientCategory} onChange={e => setIngredientCategory(e.target.value)} placeholder="Category" aria-label="Category" /><button type="button" disabled={!newIngredient || busy} onClick={() => createIngredient()}>Add ingredient</button></div>
      <button className="adventures-button" disabled={busy || plannedEditor.ingredients.some(x => !x.ingredient_id)}>Save trip dish</button>
    </form></div>}
    {editor && canEdit && <div className="adventures-meals-editor" role="dialog" aria-modal="true" aria-label={editor.id ? "Edit meal" : "Create meal"}><form onSubmit={saveEditor}><div className="adventures-meals-toolbar"><h2>{editor.id ? "Edit meal" : "New meal"}</h2><button type="button" onClick={() => { setEditor(null); setTarget(null); }}>Close</button></div><label>Name <input required value={editor.name} onChange={e => setEditor({ ...editor, name: e.target.value })} /></label><label>Suggested type <select value={editor.suggested_type} onChange={e => setEditor({ ...editor, suggested_type: e.target.value })}><option value="">Any</option>{["breakfast", "lunch", "dinner"].map(x => <option key={x}>{x}</option>)}</select></label><label><input type="checkbox" checked={editor.favorite} onChange={e => setEditor({ ...editor, favorite: e.target.checked })} /> Favorite</label><label>Notes <textarea value={editor.notes} onChange={e => setEditor({ ...editor, notes: e.target.value })} /></label><h3>Ingredients</h3>{editor.ingredients.map((item, index) => <div className="adventures-meals-ingredient-row" key={index}><IngredientPicker item={item} onChange={changes => setIngredientAt(index, changes)} onError={setError} /><input type="number" min="0.001" step="any" value={item.quantity || ""} onChange={e => setIngredientAt(index, { quantity: e.target.value || null })} placeholder="Qty" aria-label="Quantity" /><input value={item.unit || ""} onChange={e => setIngredientAt(index, { unit: e.target.value || null })} placeholder="Unit" aria-label="Unit" /><button type="button" onClick={() => setEditor({ ...editor, ingredients: editor.ingredients.filter((_, n) => n !== index) })}>×</button></div>)}<button type="button" onClick={() => setEditor({ ...editor, ingredients: [...editor.ingredients, { ingredient_id: "", name: "", quantity: null, unit: null }] })}>+ Ingredient</button><p>Choose an existing ingredient above, or add one here.</p><div className="adventures-meals-inline"><input value={newIngredient} onChange={e => setNewIngredient(e.target.value)} placeholder="New ingredient" aria-label="New ingredient" /><input value={ingredientCategory} onChange={e => setIngredientCategory(e.target.value)} placeholder="Category" aria-label="Category" /><button type="button" disabled={!newIngredient || busy} onClick={() => createIngredient()}>Add ingredient</button></div><button className="adventures-button" disabled={busy || editor.ingredients.some(x => !x.ingredient_id)}>Save meal{target ? " & add to plan" : ""}</button></form></div>}
  </section>;
}
