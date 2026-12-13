import { apiRequest, authenticatedImageBlob } from "./authenticatedApi";

export type Trip = {
  id: string; owner_user_id: string; attendee_user_ids: string[];
  title: string; description: string | null; destination: string | null;
  campground_id: string | null; campground_name: string | null;
  arrival_date: string | null; departure_date: string | null;
  intent: string; state: string; classification: string;
  days_until_arrival: number | null; nights: number | null;
  cover_photo_id: string | null; notes: string | null;
  campsite_number: string | null; confirmation_number: string | null;
  reservation_status: string | null; reservation_notes: string | null;
  booking_website: string | null; electricity: string;
  water_hookup: boolean | null; sewer_hookup: boolean | null;
};
export type Page<T> = { items: T[]; total: number; limit: number; offset: number };
export type Photo = { id: string; caption: string | null; original_filename: string; thumbnail_url: string; original_url: string };
export type Campground = { id: string; name: string; address: string | null; city: string | null; state_province: string | null; postal_code: string | null; country: string | null; website: string | null; notes: string | null };
export type Stay = { id: string; campground_id: string; campground_name: string; arrival_date: string | null; departure_date: string | null; campsite_number: string | null; confirmation_number: string | null; reservation_status: string | null; reservation_notes: string | null; booking_website: string | null; check_in_time: string | null; check_out_time: string | null; electricity: string; water_hookup: boolean | null; sewer_hookup: boolean | null };
export type Activity = { id: string; title: string; description: string | null; activity_date: string | null; activity_time: string | null; location: string | null; notes: string | null };
export type Checklist = { items: { id: string; text: string; category: string; completed: boolean; notes: string | null }[]; completed_count: number; total_count: number };
export type Memory = { id: string; title: string; long_text: string | null; memory_date: string | null; photo_ids: string[] };
export type Journal = { overall_summary: string | null; favorite_part: string | null; family_enjoyed: string | null; went_well: string | null; could_improve: string | null; do_differently: string | null; would_visit_again: boolean | null };
export type Rating = { overall: number | null; campsite_quality: number | null; facilities: number | null; activities: number | null; family_friendliness: number | null; would_return: string | null; review: string | null };
export type Choice = { id: string; display_name: string | null; email: string };
export type CalendarEntry = { id: string; title: string; arrival_date: string; departure_date: string; intent: string; state: string };
export type Dashboard = { next_trip: Trip | null; active: Trip[]; upcoming: Trip[];
  summary: { year: number; total_planned: number; upcoming: number; active: number; completed: number; planned_nights: number; completed_nights: number; distinct_visited_campgrounds: number };
  looking_back: { start_date: string; end_date: string; adventures_completed: number; nights_away: number; unique_campgrounds_visited: number };
  looking_ahead: { start_date: string; end_date: string; planned_adventures: number; booked_adventures: number; adventures_under_consideration: number; nights_planned: number; unique_destinations_planned: number; days_until_next_adventure: number | null } };
export type Ingredient = { id: string; name: string; category: string | null };
export type MealIngredient = { id?: string; ingredient_id: string; name?: string; category?: string | null; quantity: string | null; unit: string | null };
export type Meal = { id: string; name: string; suggested_type: string | null; favorite: boolean; notes: string | null; ingredients: MealIngredient[]; recently_used_at: string | null };
export type PlannedMeal = { id: string; meal_id: string | null; meal_date: string; meal_type: string; name: string; notes: string | null; ingredients: MealIngredient[]; outside_dates: boolean };
export type MealSlot = { meal_type: string; eating_out: boolean; meals: PlannedMeal[] };
export type MealPlan = { days: { date: string; stays: string[]; arrivals: string[]; departures: string[]; slots: MealSlot[] }[]; outside_dates: PlannedMeal[] };
export type Grocery = { id: string; ingredient_id: string | null; name: string; category: string | null; manual: boolean; quantity: string | null; unit: string | null; completed: boolean; additional_needed: boolean; totals: { quantity: string | null; unit: string | null; unspecified_count: number }[]; requirements: { quantity: string | null; unit: string | null; planned_meal_id: string; meal_name: string }[] };
export type GroceryList = { items: Grocery[]; completed_count: number; total_count: number };

type Envelope<T> = { success: true; data: T };
const api = async <T,>(path: string, options?: RequestInit) => (await apiRequest<Envelope<T>>(path, { cache: "no-store", ...options })).data;
export const adventures = {
  dashboard: (year?: number) => api<Dashboard>(`/adventures/dashboard${year === undefined ? "" : `?year=${year}`}`),
  calendar: (month: string) => api<CalendarEntry[]>(`/adventures/calendar?month=${month}`),
  trips: (kind = "all", year?: number, offset = 0) => api<Page<Trip>>(`/adventures/trips?kind=${kind}&limit=100&offset=${offset}${year ? `&year=${year}` : ""}`),
  trip: (id: string) => api<Trip>(`/adventures/trips/${encodeURIComponent(id)}`),
  saveTrip: (id: string | null, body: Record<string, unknown>) => api<Trip>(id ? `/adventures/trips/${encodeURIComponent(id)}` : "/adventures/trips", { method: id ? "PATCH" : "POST", body: JSON.stringify(body) }),
  choices: () => api<Choice[]>("/adventures/attendee-choices"),
  campgrounds: (offset = 0) => api<Page<Campground>>(`/adventures/campgrounds?limit=100&offset=${offset}`),
  campground: (id: string) => api<Campground>(`/adventures/campgrounds/${encodeURIComponent(id)}`),
  stays: (id: string, offset = 0) => api<Page<Stay>>(`/adventures/trips/${id}/stays?limit=200&offset=${offset}`),
  stayRating: (id: string, stay: string) => api<Rating | null>(`/adventures/trips/${id}/stays/${stay}/rating`),
  activities: (id: string, offset = 0) => api<Page<Activity>>(`/adventures/trips/${id}/activities?limit=200&offset=${offset}`),
  checklist: (id: string) => api<Checklist>(`/adventures/trips/${id}/checklist`),
  journal: (id: string) => api<Journal | null>(`/adventures/trips/${id}/journal`),
  memories: (id: string, offset = 0) => api<Page<Memory>>(`/adventures/trips/${id}/memories?limit=100&offset=${offset}`),
  rating: (id: string) => api<Rating | null>(`/adventures/trips/${id}/rating`),
  photos: (id: string, offset = 0) => api<Page<Photo>>(`/adventures/trips/${id}/photos?limit=100&offset=${offset}`),
  image: (path: string) => authenticatedImageBlob(path, "Unable to load adventure photo."),
  ingredients: (q = "") => api<Ingredient[]>(`/adventures/ingredients?q=${encodeURIComponent(q)}`),
  saveIngredient: (id: string | null, body: object) => api<Ingredient>(id ? `/adventures/ingredients/${id}` : "/adventures/ingredients", { method: id ? "PATCH" : "POST", body: JSON.stringify(body) }),
  removeIngredient: (id: string) => apiRequest<void>(`/adventures/ingredients/${id}`, { method: "DELETE" }),
  meals: (q = "", favorite = false, mealType = "") => api<Meal[]>(`/adventures/meals?q=${encodeURIComponent(q)}&favorite=${favorite}${mealType ? `&meal_type=${mealType}` : ""}`),
  saveMeal: (id: string | null, body: object) => api<Meal>(id ? `/adventures/meals/${id}` : "/adventures/meals", { method: id ? "PATCH" : "POST", body: JSON.stringify(body) }),
  removeMeal: (id: string) => apiRequest<void>(`/adventures/meals/${id}`, { method: "DELETE" }),
  mealPlan: (id: string) => api<MealPlan>(`/adventures/trips/${id}/meal-plan`),
  setMealSlot: (id: string, day: string, type: string, eating_out: boolean) => api<MealSlot>(`/adventures/trips/${id}/meal-plan/${day}/${type}`, { method: "PUT", body: JSON.stringify({ eating_out }) }),
  copyMealPlan: (id: string, source_trip_id: string) => api<MealPlan>(`/adventures/trips/${id}/meal-plan/copy`, { method: "POST", body: JSON.stringify({ source_trip_id }) }),
  addPlannedMeal: (id: string, body: object) => api<PlannedMeal>(`/adventures/trips/${id}/planned-meals`, { method: "POST", body: JSON.stringify(body) }),
  updatePlannedMeal: (id: string, planned: string, body: object) => api<PlannedMeal>(`/adventures/trips/${id}/planned-meals/${planned}`, { method: "PATCH", body: JSON.stringify(body) }),
  removePlannedMeal: (id: string, planned: string) => apiRequest<void>(`/adventures/trips/${id}/planned-meals/${planned}`, { method: "DELETE" }),
  copyPlannedMeal: (id: string, planned: string, body: object) => api<PlannedMeal>(`/adventures/trips/${id}/planned-meals/${planned}/copy`, { method: "POST", body: JSON.stringify(body) }),
  saveVariation: (id: string, planned: string) => api<Meal>(`/adventures/trips/${id}/planned-meals/${planned}/save-to-library`, { method: "POST" }),
  groceries: (id: string) => api<GroceryList>(`/adventures/trips/${id}/groceries`),
  addGrocery: (id: string, body: object) => api<Grocery>(`/adventures/trips/${id}/groceries`, { method: "POST", body: JSON.stringify(body) }),
  updateGrocery: (id: string, grocery: string, body: object) => api<Grocery>(`/adventures/trips/${id}/groceries/${grocery}`, { method: "PATCH", body: JSON.stringify(body) }),
  removeGrocery: (id: string, grocery: string) => apiRequest<void>(`/adventures/trips/${id}/groceries/${grocery}`, { method: "DELETE" }),
};
export async function allPages<T>(load: (offset: number) => Promise<Page<T>>): Promise<T[]> {
  const result: T[] = [];
  for (;;) {
    const page = await load(result.length);
    result.push(...page.items);
    if (!page.items.length || result.length >= page.total) return result;
  }
}
