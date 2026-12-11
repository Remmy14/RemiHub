import { apiRequest, authenticatedImageBlob } from './authenticatedApi';

export type Page<T> = { items: T[]; total: number; limit: number; offset: number };
export type Drink = { id: string; name: string; brand: string | null; drink_type: string | null; abv: string | null; ingredients: string[]; mixers: string[]; notes: string | null; archived_at: string | null };
export type DrinkInput = Omit<Drink, 'id' | 'archived_at'>;
export type Consumption = { id: string; drink_id: string; consumed_at: string; quantity: string; quantity_unit: 'serving' | 'ml' | 'oz'; notes: string | null; drink_snapshot: DrinkInput; reaction_state: 'not_recorded' | 'no_reaction' | 'reaction'; reaction_count: number };
export type ConsumptionInput = Pick<Consumption, 'drink_id' | 'consumed_at' | 'quantity' | 'quantity_unit' | 'notes'>;
export type Symptom = { id: string; name: string };
export type Reaction = { id: string; occurred_at: string; severity: number; onset_at: string | null; duration_minutes: number | null; body_areas: string[]; treatment: string | null; notes: string | null; symptom_ids: string[]; consumption_ids: string[] };
export type ReactionInput = Omit<Reaction, 'id'>;
export type Photo = { id: string; reaction_id: string; original_filename: string; original_url: string; thumbnail_url: string };
export type Summary = { drink_count: number; drinking_days: number; reaction_count: number; drinks_with_reaction: number; explicit_no_reaction_count: number; not_recorded_count: number; average_recorded_severity: number | null; maximum_recorded_severity: number | null };

type Envelope<T> = { success: boolean; data: T };
const base = '/drink-tracker';
const path = (kind: string, id: string) => `${base}/${kind}/${encodeURIComponent(id)}`;
const period = (start: string, end: string, timezone: string, offset = 0, limit = 200) => `?${new URLSearchParams({ start_date: start, end_date: end, timezone, limit: String(limit), offset: String(offset) })}`;
async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const result = await apiRequest<Envelope<T>>(url, { cache: 'no-store', ...options });
  if (!result.success) throw new Error('Drink Tracker request failed');
  return result.data;
}
const write = <T,>(url: string, method: string, data: unknown) => request<T>(url, { method, body: JSON.stringify(data) });
const remove = async (url: string) => { await apiRequest(url, { method: 'DELETE' }); };
export const drinkTrackerApi = {
  drinks: (query = '', offset = 0) => request<Page<Drink>>(`${base}/drinks?${new URLSearchParams({ query, limit: '200', offset: String(offset) })}`),
  createDrink: (data: DrinkInput) => write<Drink>(`${base}/drinks`, 'POST', data),
  updateDrink: (id: string, data: DrinkInput) => write<Drink>(path('drinks', id), 'PATCH', data),
  deleteDrink: (id: string) => remove(path('drinks', id)),
  consumptions: (start: string, end: string, timezone: string, offset = 0, limit = 200) => request<Page<Consumption>>(`${base}/consumptions${period(start, end, timezone, offset, limit)}`),
  consumption: (id: string) => request<Consumption>(path('consumptions', id)),
  createConsumption: (data: ConsumptionInput) => write<Consumption>(`${base}/consumptions`, 'POST', data),
  updateConsumption: (id: string, data: Partial<ConsumptionInput>) => write<Consumption>(path('consumptions', id), 'PATCH', data),
  deleteConsumption: (id: string) => remove(path('consumptions', id)),
  assess: (id: string, noReaction: boolean) => write<Consumption>(`${path('consumptions', id)}/no-reaction`, 'PUT', { no_reaction: noReaction }),
  symptoms: () => request<Symptom[]>(`${base}/symptoms`),
  createSymptom: (name: string) => write<Symptom>(`${base}/symptoms`, 'POST', { name }),
  reactions: (start: string, end: string, timezone: string, offset = 0) => request<Page<Reaction>>(`${base}/reactions${period(start, end, timezone, offset)}`),
  createReaction: (data: ReactionInput) => write<Reaction>(`${base}/reactions`, 'POST', data),
  updateReaction: (id: string, data: ReactionInput) => write<Reaction>(path('reactions', id), 'PATCH', data),
  deleteReaction: (id: string) => remove(path('reactions', id)),
  summary: (start: string, end: string, timezone: string) => request<Summary>(`${base}/summary${period(start, end, timezone)}`),
  photos: (id: string) => request<Photo[]>(`${path('reactions', id)}/photos`),
  uploadPhoto: (id: string, file: File) => { const body = new FormData(); body.append('file', file); return request<Photo>(`${path('reactions', id)}/photos`, { method: 'POST', body }); },
  deletePhoto: (id: string, photo: string) => remove(`${path('reactions', id)}/photos/${encodeURIComponent(photo)}`),
  image: (url: string) => authenticatedImageBlob(url, 'Unable to load reaction photo.'),
};
