import { apiRequest, authenticatedImageBlob } from './authenticatedApi';
import type { Ratings } from '../humidorRatings';

export type Page<T> = { items: T[]; total: number; limit: number; offset: number };
export type CigarInput = { brand: string; name: string; line: string | null; vitola: string | null; length: string | null; ring: number | null; wrapper: string | null; binder: string | null; filler: string | null; origin: string | null; strength: string | null; flavors: string[]; provider: string | null; source_id: string | null; source_url: string | null; source_edited?: boolean };
export type Cigar = CigarInput & { id: string; total: number; display_label: string; source_license: string | null; source_edited: boolean };
export type Match = { provider: string; source_id: string; display_text?: string; label: string; source_url: string | null; simulated: boolean };
export type ProviderVariant = CigarInput & { simulated: boolean; display_label?: string };
export type Location = { id: string; name: string; travel: boolean; notes: string | null; total: number };
export type Placement = { id: string; batch_id: string; cigar_id: string; location_id: string; location_name: string; display_label: string; brand: string; name: string; line: string | null; vitola: string | null; length: string | null; ring: number | null; wrapper: string | null; binder: string | null; filler: string | null; origin: string | null; strength: string | null; quantity: number; variant_total: number; original_count: number; acquired_on: string; placed_at: string; age_days: number; rest_days: number };
export type Batch = { id: string; cigar_id: string; original_count: number; remaining_count: number; acquired_on: string; notes: string | null };
export type BatchPlacement = { id: string; location_name: string; quantity: number; placed_at: string; closed_at: string | null };
export type Smoke = { id: string; cigar_id: string; batch_id: string; placement_id: string; display_label: string; smoked_at: string; age_days_at_smoking: number; score: number; appearance: number | null; construction: number | null; draw: number | null; burn: number | null; flavor: number | null; overall_experience: number | null; tasting_notes: string | null; flavors: string[]; other_notes: string | null; cigar_snapshot: CigarInput; remaining_in_placement?: number };
export type Event = { id: string; kind: string; quantity: number; occurred_at: string; display_label: string; brand: string; line: string | null; name: string; vitola: string | null; length: string | null; ring: number | null; from_placement_id: string | null; to_placement_id: string | null; from_location: string | null; to_location: string | null; notes: string | null };
export type Photo = { id: string; smoke_id: string; byte_size: number };
export type DashboardItem = { brand: string; line: string | null; name: string; vitola: string | null; length: string | null; ring: number | null; display_label: string };
export type Dashboard = { total: number; resting_180_days: number; smoke_count: number; personal_rating: number | null; highest_rated: (DashboardItem & { id: string; score: number })[]; recent: (DashboardItem & { kind: string; occurred_at: string })[]; locations: Location[] };

type Envelope<T> = { success: boolean; data: T };
const base = '/humidor';
const enc = encodeURIComponent;
async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await apiRequest<Envelope<T>>(base + path, { cache: 'no-store', ...options });
  return response.data;
}
function write<T>(path: string, value: unknown, method = 'POST'): Promise<T> { return request(path, { method, body: JSON.stringify(value) }); }
const params = (values: Record<string, string>) => '?' + new URLSearchParams(values);
export const humidorApi = {
  search: (q: string) => request<{ local: Cigar[]; matches: Match[]; errors: string[]; more: Record<string, { more: boolean; total: number | null; returned: number }> }>('/catalog/search' + params({ q })),
  details: (match: Match) => request<ProviderVariant | { variants: ProviderVariant[] }>(`/catalog/provider/${enc(match.provider)}/${enc(match.source_id)}${match.display_text ? params({ display_text: match.display_text }) : ''}`),
  cigars: (q = '', offset = 0) => request<Page<Cigar>>('/cigars' + params({ q, limit: '200', offset: String(offset) })),
  cigar: (id: string) => request<Cigar>(`/cigars/${enc(id)}`),
  saveCigar: (value: CigarInput, id?: string) => write<Cigar>(id ? `/cigars/${enc(id)}` : '/cigars', value, id ? 'PATCH' : 'POST'),
  locations: () => request<Location[]>('/locations'),
  saveLocation: (value: { name: string; travel: boolean; notes: string | null }, id?: string) => write<Location>(id ? `/locations/${enc(id)}` : '/locations', value, id ? 'PATCH' : 'POST'),
  archiveLocation: (id: string) => request<{ archived: boolean }>(`/locations/${enc(id)}`, { method: 'DELETE' }),
  inventory: (filters: { cigar_id?: string; location_id?: string; q?: string; min_age_days?: string; min_rest_days?: string; wrapper?: string; strength?: string } = {}, offset = 0) => request<Page<Placement>>('/inventory' + params({ ...Object.entries(filters).reduce<Record<string, string>>((result, [key, value]) => { if (value) result[key] = value; return result; }, {}), limit: '200', offset: String(offset) })),
  batches: (cigarId: string) => request<Batch[]>(`/cigars/${enc(cigarId)}/batches`),
  batchPlacements: (batchId: string) => request<BatchPlacement[]>(`/batches/${enc(batchId)}/placements`),
  add: (value: { cigar_id: string; location_id: string; quantity: number; acquired_on: string; placed_at: string; notes: string | null }) => write<{ batch: Batch; placement: Placement }>('/inventory/add', value),
  move: (kind: 'remove' | 'adjust' | 'transfer', value: unknown) => write<{ remaining: number }>('/inventory/' + kind, value),
  smoke: (value: { idempotency_key: string; placement_id: string; smoked_at: string; tasting_notes: string | null; flavors: string[]; other_notes: string | null } & Ratings) => write<Smoke>('/smokes', value),
  smokes: (cigar_id = '', offset = 0) => request<Page<Smoke>>('/smokes' + params({ ...(cigar_id ? { cigar_id } : {}), limit: '200', offset: String(offset) })),
  history: (offset = 0) => request<Page<Event>>('/history' + params({ limit: '200', offset: String(offset) })),
  dashboard: () => request<Dashboard>('/dashboard'),
  photos: (smokeId: string) => request<Photo[]>(`/smokes/${enc(smokeId)}/photos`),
  upload: (smokeId: string, file: File) => { const form = new FormData(); form.append('file', file); return request<Photo>(`/smokes/${enc(smokeId)}/photos`, { method: 'POST', body: form }); },
  deletePhoto: (smokeId: string, photoId: string) => apiRequest(`${base}/smokes/${enc(smokeId)}/photos/${enc(photoId)}`, { method: 'DELETE' }),
  image: (smokeId: string, photoId: string, size: 'original' | 'thumbnail') => authenticatedImageBlob(`${base}/smokes/${enc(smokeId)}/photos/${enc(photoId)}/${size}`),
};
