import { apiRequest } from "./authenticatedApi";

export type PacePreference = {
  shortcuts: string[] | null;
  pace_tolerance_points: number;
  pace_tolerance_is_set: boolean;
};
type Response = { success: true; data: PacePreference };
const PATH = "/portal/preferences/quick-access";
export const syntheticPacePreferences = import.meta.env.MODE === "qa" || import.meta.env.MODE === "qa-emulator";

function syntheticPreference(userId: string): PacePreference {
  const key = `qa-synthetic-codex-pace-${userId}`;
  const raw = window.localStorage.getItem(key);
  const points = raw === null ? Number.NaN : Number(raw);
  const valid = raw !== null && /^\d+$/.test(raw) && Number.isInteger(points) && points >= 0 && points <= 100;
  return { shortcuts: null, pace_tolerance_points: valid ? points : 2, pace_tolerance_is_set: valid };
}

export async function loadPacePreference(userId?: string): Promise<PacePreference> {
  if (syntheticPacePreferences && userId) return syntheticPreference(userId);
  return (await apiRequest<Response>(`${PATH}?include_pace=true`, { cache: "no-store" })).data;
}

export async function savePacePreference(points: number, importIfUnset = false, userId?: string): Promise<PacePreference> {
  if (syntheticPacePreferences && userId) {
    const prior = syntheticPreference(userId);
    if (importIfUnset && prior.pace_tolerance_is_set) return prior;
    window.localStorage.setItem(`qa-synthetic-codex-pace-${userId}`, String(points));
    return syntheticPreference(userId);
  }
  return (await apiRequest<Response>(PATH, {
    method: "PUT",
    body: JSON.stringify({ pace_tolerance_points: points, import_if_unset: importIfUnset }),
  })).data;
}
