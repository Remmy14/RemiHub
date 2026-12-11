import { apiRequest, authenticatedImageBlob } from "./authenticatedApi";

export type Page<T> = { items: T[]; total: number; limit: number; offset: number };
export type Drink = {
  id: string; name: string; drink_type: string | null; brand: string | null;
  consumed_at: string; quantity: string; quantity_unit: "serving" | "ml" | "oz";
  abv: string | null; ingredients: string[]; notes: string | null;
  reaction_state: "not_recorded" | "no_reaction" | "reaction"; reaction_count: number;
};
export type Reaction = {
  id: string; severity: number; symptoms: string[]; body_areas: string[];
  onset_at: string | null; duration_minutes: number | null;
  timing_relative_minutes: number | null; treatments: string[];
  notes: string | null; drink_ids: string[]; created_at: string;
};
export type Photo = {
  id: string; reaction_id: string; original_filename: string;
  original_url: string; thumbnail_url: string;
};
export type Summary = {
  start_date: string; end_date: string; drink_count: number; drinking_days: number;
  reaction_count: number; drinks_with_reaction: number;
  explicit_no_reaction_count: number; not_recorded_count: number;
  average_recorded_severity: number | null;
};
export type DrinkInput = Pick<Drink, "name" | "drink_type" | "brand" | "consumed_at" | "quantity" | "quantity_unit" | "abv" | "ingredients" | "notes">;
export type ReactionInput = Pick<Reaction, "severity" | "symptoms" | "body_areas" | "onset_at" | "duration_minutes" | "timing_relative_minutes" | "treatments" | "notes" | "drink_ids">;

type Envelope<T> = { success: boolean; data: T };
const base = "/drink-tracker";
const drinkPath = (id: string) => `${base}/drinks/${encodeURIComponent(id)}`;
const reactionPath = (id: string) => `${base}/reactions/${encodeURIComponent(id)}`;
const period = (start: string, end: string, timezone: string) =>
  `?${new URLSearchParams({ start_date: start, end_date: end, timezone })}`;

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const result = await apiRequest<Envelope<T>>(path, { cache: "no-store", ...options });
  if (!result.success) throw new Error("Drink Tracker request failed.");
  return result.data;
}
const write = <T,>(path: string, method: string, data: unknown) =>
  request<T>(path, { method, body: JSON.stringify(data) });
const remove = async (path: string) => { await apiRequest(path, { method: "DELETE" }); };

export const drinkTrackerApi = {
  rememberedDrinks: (query: string) =>
    request<Drink[]>(`${base}/drinks/remembered?${new URLSearchParams({ query })}`),
  drink: (id: string) => request<Drink>(drinkPath(id)),
  drinks: (start: string, end: string, timezone: string, offset = 0) =>
    request<Page<Drink>>(`${base}/drinks${period(start, end, timezone)}&limit=200&offset=${offset}`),
  reactions: (start: string, end: string, timezone: string, offset = 0) =>
    request<Page<Reaction>>(`${base}/reactions${period(start, end, timezone)}&limit=200&offset=${offset}`),
  reactionsForDrink: (id: string, offset = 0) =>
    request<Page<Reaction>>(`${drinkPath(id)}/reactions?limit=200&offset=${offset}`),
  summary: (start: string, end: string, timezone: string) =>
    request<Summary>(`${base}/summary${period(start, end, timezone)}`),
  createDrink: (data: DrinkInput) => write<Drink>(`${base}/drinks`, "POST", data),
  updateDrink: (id: string, data: DrinkInput) => write<Drink>(drinkPath(id), "PATCH", data),
  deleteDrink: (id: string) => remove(drinkPath(id)),
  assess: (id: string, noReaction: boolean) =>
    write<Drink>(`${drinkPath(id)}/no-reaction`, "PUT", { no_reaction: noReaction }),
  createReaction: (data: ReactionInput) => write<Reaction>(`${base}/reactions`, "POST", data),
  updateReaction: (id: string, data: ReactionInput) => write<Reaction>(reactionPath(id), "PATCH", data),
  deleteReaction: (id: string) => remove(reactionPath(id)),
  photos: (id: string) => request<Photo[]>(`${reactionPath(id)}/photos`),
  uploadPhoto: async (id: string, file: File) => {
    const body = new FormData();
    body.append("file", file);
    return request<Photo>(`${reactionPath(id)}/photos`, { method: "POST", body });
  },
  deletePhoto: (reactionId: string, photoId: string) =>
    remove(`${reactionPath(reactionId)}/photos/${encodeURIComponent(photoId)}`),
  image: (path: string) => authenticatedImageBlob(path, "Unable to load reaction photo."),
};
