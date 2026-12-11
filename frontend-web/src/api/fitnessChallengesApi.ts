import { apiRequest, authenticatedImageBlob } from "./authenticatedApi";

export type Participant = {
  user_id: string; display_name: string | null; email: string;
  total_distance_miles?: number; percent_complete?: number; remaining_miles?: number;
  average_daily_miles_needed?: number | null;
  current_week?: WeeklyResult | null; weekly_results?: WeeklyResult[];
  successful_weeks?: number; completed_weeks?: number; success_percentage?: number;
  current_success_streak?: number; longest_success_streak?: number; total_workouts?: number;
  total_steps?: number; rank?: number; daily_average_steps?: number; steps_behind_leader?: number;
  recorded_days?: number; zero_step_days?: number; unreported_elapsed_days?: number;
  goal_percent_complete?: number | null; steps_to_goal?: number | null; goal_reached_on?: string | null;
};
export type StepsResult = { status: "pending" | "decided" | "no_winner";
  winner_ids: string[]; winning_date: string | null; leading_steps: number };
export type WeeklyResult = {
  week_start: string; week_end: string; eligible_start: string; eligible_end: string;
  required_workouts: number; workout_count: number; percent_complete: number; successful: boolean;
};
export type Challenge = {
  id: string; name: string; description: string | null; challenge_type: "cumulative_distance" | "weekly_workouts" | "percentage_weight_loss" | "cumulative_steps";
  activity: string | null; activity_description: string | null;
  start_date: string; deadline: string; target_distance_miles: number | null;
  required_workouts_per_week: number | null;
  weekly_checkin_day: number | null; target_weight_loss_percent: number | null;
  competition_mode: "most_steps" | "first_to_goal" | null; target_steps: number | null;
  competition_result?: StepsResult;
  rankings?: WeightRanking[];
  status: "active" | "upcoming" | "completed"; today: string; participants?: Participant[];
};
export type Photo = { id: string; thumbnail_url: string; original_url: string };
export type WeightPhoto = Photo & { share_photo: boolean };
export type Weighin = { id: string; checkin_date: string; weight_lb: number; photos: WeightPhoto[] };
export type WeightConsent = { share_percentage: boolean; share_current_weight: boolean; share_absolute_change: boolean };
export type WeightHistory = { weighins: Weighin[]; consent: WeightConsent; percentage_lost: number | null;
  checkin_status: "upcoming" | "recorded" | "due" | "no_checkin_recorded" };
export type WeightRanking = { user_id: string; display_name: string; percentage_lost: number;
  current_weight_lb?: number; absolute_change_lb?: number; photos?: Photo[] };
export type Entry = {
  id: string; user_id: string; display_name: string | null; email: string;
  activity_date: string; distance_miles: number | null; workout_details: string | null; duration_seconds: number | null;
  step_count: number | null;
  notes: string | null; photos: Photo[];
};
type Envelope<T> = { success: true; data: T };
const root = "/fitness-challenges";
const path = (id: string) => `${root}/${encodeURIComponent(id)}`;
const entryPath = (id: string, entryId: string) => `${path(id)}/entries/${encodeURIComponent(entryId)}`;
const weighinPath = (id: string, weighinId: string) => `${path(id)}/weighins/${encodeURIComponent(weighinId)}`;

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

export async function weightHistory(id: string) {
  return (await apiRequest<Envelope<WeightHistory>>(`${path(id)}/weighins`)).data;
}
export async function createWeighin(id: string, data: { checkin_date: string; weight_lb: number }) {
  return (await apiRequest<Envelope<Weighin>>(`${path(id)}/weighins`, { method: "POST", body: JSON.stringify(data) })).data;
}
export async function updateWeighin(id: string, weighinId: string, data: { checkin_date: string; weight_lb: number }) {
  return (await apiRequest<Envelope<Weighin>>(weighinPath(id, weighinId), { method: "PATCH", body: JSON.stringify(data) })).data;
}
export async function deleteWeighin(id: string, weighinId: string) {
  await apiRequest<void>(weighinPath(id, weighinId), { method: "DELETE" });
}
export async function setWeightConsent(id: string, data: WeightConsent) {
  return (await apiRequest<Envelope<WeightConsent>>(`${path(id)}/weight-consent`, { method: "PUT", body: JSON.stringify(data) })).data;
}
export async function uploadWeighinPhoto(id: string, weighinId: string, file: File) {
  const body = new FormData(); body.append("file", file);
  return (await apiRequest<Envelope<WeightPhoto>>(`${weighinPath(id, weighinId)}/photos`, { method: "POST", body })).data;
}
export async function shareWeighinPhoto(id: string, weighinId: string, photoId: string, share_photo: boolean) {
  return (await apiRequest<Envelope<{ share_photo: boolean }>>(`${weighinPath(id, weighinId)}/photos/${encodeURIComponent(photoId)}`,
    { method: "PATCH", body: JSON.stringify({ share_photo }) })).data;
}
export async function deleteWeighinPhoto(id: string, weighinId: string, photoId: string) {
  await apiRequest<void>(`${weighinPath(id, weighinId)}/photos/${encodeURIComponent(photoId)}`, { method: "DELETE" });
}
