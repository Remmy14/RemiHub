import { apiRequest, authenticatedImageBlob } from "./authenticatedApi";

export type Participant = {
  user_id: string; display_name: string | null; email: string;
  total_distance_miles?: number; percent_complete?: number; remaining_miles?: number;
  average_daily_miles_needed?: number | null;
  current_week?: WeeklyResult | null; weekly_results?: WeeklyResult[];
  successful_weeks?: number; completed_weeks?: number; success_percentage?: number;
  current_success_streak?: number; longest_success_streak?: number; total_workouts?: number;
};
export type WeeklyResult = {
  week_start: string; week_end: string; eligible_start: string; eligible_end: string;
  required_workouts: number; workout_count: number; percent_complete: number; successful: boolean;
};
export type Challenge = {
  id: string; name: string; description: string | null; challenge_type: "cumulative_distance" | "weekly_workouts";
  activity: string | null; activity_description: string | null;
  start_date: string; deadline: string; target_distance_miles: number | null;
  required_workouts_per_week: number | null;
  status: "active" | "upcoming" | "completed"; today: string; participants?: Participant[];
};
export type Photo = { id: string; thumbnail_url: string; original_url: string };
export type Entry = {
  id: string; user_id: string; display_name: string | null; email: string;
  activity_date: string; distance_miles: number | null; workout_details: string | null; duration_seconds: number | null;
  notes: string | null; photos: Photo[];
};
type Envelope<T> = { success: true; data: T };
const root = "/fitness-challenges";
const path = (id: string) => `${root}/${encodeURIComponent(id)}`;
const entryPath = (id: string, entryId: string) => `${path(id)}/entries/${encodeURIComponent(entryId)}`;

export async function challenges() { return (await apiRequest<Envelope<Challenge[]>>(root)).data; }
export async function challenge(id: string) { return (await apiRequest<Envelope<Challenge>>(path(id))).data; }
export async function entries(id: string, offset = 0) {
  return (await apiRequest<Envelope<Entry[]>>(`${path(id)}/entries?limit=50&offset=${offset}`)).data;
}
export async function createChallenge(data: Record<string, unknown>) {
  return (await apiRequest<Envelope<Challenge>>(root, { method: "POST", body: JSON.stringify(data) })).data;
}
export async function updateChallenge(id: string, data: Record<string, unknown>) {
  return (await apiRequest<Envelope<Challenge>>(path(id), { method: "PATCH", body: JSON.stringify(data) })).data;
}
export async function replaceParticipants(id: string, participantIds: string[]) {
  return (await apiRequest<Envelope<Challenge>>(`${path(id)}/participants`, {
    method: "PUT", body: JSON.stringify({ participant_ids: participantIds }),
  })).data;
}
export async function createEntry(id: string, data: Record<string, unknown>) {
  return (await apiRequest<Envelope<Entry>>(`${path(id)}/entries`, { method: "POST", body: JSON.stringify(data) })).data;
}
export async function updateEntry(id: string, entryId: string, data: Record<string, unknown>) {
  return (await apiRequest<Envelope<Entry>>(entryPath(id, entryId), { method: "PATCH", body: JSON.stringify(data) })).data;
}
export async function deleteEntry(id: string, entryId: string) {
  await apiRequest<void>(entryPath(id, entryId), { method: "DELETE" });
}
export async function uploadPhoto(id: string, entryId: string, file: File) {
  const body = new FormData(); body.append("file", file);
  return (await apiRequest<Envelope<Photo>>(`${entryPath(id, entryId)}/photos`, { method: "POST", body })).data;
}
export async function deletePhoto(id: string, entryId: string, photoId: string) {
  await apiRequest<void>(`${entryPath(id, entryId)}/photos/${encodeURIComponent(photoId)}`, { method: "DELETE" });
}
export { authenticatedImageBlob };
