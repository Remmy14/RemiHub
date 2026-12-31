export function remainingQuota(used: number | null, status: string): number | null {
  if (status !== "available" || used == null || !Number.isFinite(used)) return null;
  return 100 - Math.max(0, Math.min(100, used));
}

export const DEFAULT_PACE_TOLERANCE = 2;
export const PACE_TOLERANCE_KEY = "codex-usage-pace-tolerance-v1";
export const formatPacePoints = (value: number): string =>
  new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value);

// The model's delta is target minus actual remaining, so its sign is opposite
// the direction of the remaining quota shown to the user.
export function remainingDeviationText(deviationPoints: number): string {
  if (deviationPoints === 0) return "at target";
  return `${formatPacePoints(Math.abs(deviationPoints))} points ${deviationPoints > 0 ? "below" : "above"} target`;
}

export function parsePaceTolerance(value: string | null): number | null {
  if (value === null || !/^(?:0|[1-9]\d*)$/.test(value)) return null;
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) && parsed <= 100 ? parsed : null;
}

export function readPaceTolerance(storage: Pick<Storage, "getItem">): number {
  try {
    return parsePaceTolerance(storage.getItem(PACE_TOLERANCE_KEY)) ?? DEFAULT_PACE_TOLERANCE;
  } catch {
    return DEFAULT_PACE_TOLERANCE;
  }
}

export function savePaceTolerance(storage: Pick<Storage, "setItem">, tolerance: number): void {
  try { storage.setItem(PACE_TOLERANCE_KEY, String(tolerance)); }
  catch { /* The current in-memory choice still applies. */ }
}

export function quotaPaceReliable(
  status: string | undefined, collectedAt: string | null | undefined,
  error: string | null, now: number,
): boolean {
  if (status !== "available" || !!error || !collectedAt || !Number.isFinite(now)) return false;
  const collected = Date.parse(collectedAt);
  return Number.isFinite(collected) && collected <= now && now - collected <= 900_000;
}

export type UsagePace = { status: "over" | "on" | "spare"; idealRemaining: number } | null;

const WEEK_MS = 7 * 24 * 60 * 60 * 1000;
const WEEKLY_TARGETS = [100, 75, 50, 30, 20, 15, 10, 0] as const;

export function weeklyTargetRemaining(elapsedMs: number): number | null {
  if (!Number.isFinite(elapsedMs) || elapsedMs < 0 || elapsedMs > WEEK_MS) return null;
  const elapsedDays = elapsedMs / (24 * 60 * 60 * 1000);
  if (elapsedDays === 7) return 0;
  const day = Math.floor(elapsedDays);
  return WEEKLY_TARGETS[day] + (WEEKLY_TARGETS[day + 1] - WEEKLY_TARGETS[day]) * (elapsedDays - day);
}

export type WeeklyPace = { status: "over" | "on" | "under"; targetRemaining: number; deviationPoints: number };

export function weeklyUsagePace(
  usedPercent: number | null, windowStatus: string, durationMinutes: number | null,
  resetAt: string | null, now: number, tolerance: number, reliable: boolean,
): WeeklyPace | null {
  if (!reliable || windowStatus !== "available" || durationMinutes !== 10_080 ||
      usedPercent == null || !Number.isFinite(usedPercent) || usedPercent < 0 || usedPercent > 100 ||
      !resetAt || !Number.isFinite(now) || !Number.isInteger(tolerance) || tolerance < 0 || tolerance > 100) return null;
  const reset = Date.parse(resetAt);
  if (!Number.isFinite(reset) || now >= reset) return null;
  const targetRemaining = weeklyTargetRemaining(now - (reset - WEEK_MS));
  if (targetRemaining === null) return null;
  const deviationPoints = targetRemaining - (100 - usedPercent);
  return {
    targetRemaining,
    deviationPoints,
    status: deviationPoints > tolerance ? "over" : deviationPoints < -tolerance ? "under" : "on",
  };
}

export function usagePace(
  usedPercent: number | null, windowStatus: string, durationMinutes: number | null,
  resetAt: string | null, now: number, tolerance: number, reliable: boolean,
): UsagePace {
  if (!reliable || windowStatus !== "available" || usedPercent == null ||
      !Number.isFinite(usedPercent) || usedPercent < 0 || usedPercent > 100 ||
      durationMinutes == null || !Number.isFinite(durationMinutes) || durationMinutes <= 0 ||
      !resetAt || !Number.isFinite(now) || !Number.isInteger(tolerance) || tolerance < 0 || tolerance > 100) return null;
  const remainingTime = Date.parse(resetAt) - now;
  const durationTime = durationMinutes * 60_000;
  if (!Number.isFinite(remainingTime) || !Number.isFinite(durationTime) ||
      remainingTime <= 0 || remainingTime > durationTime) return null;
  const idealRemaining = Math.round(100 * remainingTime / durationTime);
  const remaining = 100 - usedPercent;
  return {
    idealRemaining,
    status: remaining < idealRemaining - tolerance ? "over" :
      remaining > idealRemaining + tolerance ? "spare" : "on",
  };
}

export function derivedInputTokens(input: number | null, cached: number | null): {
  fresh: number | null;
  cachedPercent: number | null;
} {
  if (input == null || cached == null || !Number.isFinite(input) || !Number.isFinite(cached) ||
    input < 0 || cached < 0 || cached > input) {
    return { fresh: null, cachedPercent: null };
  }
  return { fresh: input - cached, cachedPercent: input === 0 ? null : cached / input * 100 };
}
