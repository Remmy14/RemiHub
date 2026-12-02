const padSeconds = (value: number) => String(value).padStart(2, "0");

export function durationParts(totalSeconds: number | null): [string, string, string] {
  if (totalSeconds == null) return ["", "", ""];
  return [String(Math.floor(totalSeconds / 3600)), String(Math.floor(totalSeconds % 3600 / 60)), String(totalSeconds % 60)];
}

export function durationSeconds(hours: string, minutes: string, seconds: string): number | null {
  if (!hours && !minutes && !seconds) return null;
  const parts = [hours, minutes, seconds];
  if (parts.some((part) => part !== "" && !/^\d+$/.test(part))) {
    throw new Error("Duration must use whole hours, minutes, and seconds.");
  }
  const [h, m, s] = parts.map((part) => Number(part || 0));
  const total = h * 3600 + m * 60 + s;
  if (m > 59 || s > 59 || total < 1 || total > 864000) {
    throw new Error("Duration must be between 1 second and 240 hours, with minutes and seconds below 60.");
  }
  return total;
}

export function formatDuration(totalSeconds: number): string {
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor(totalSeconds % 3600 / 60);
  const seconds = totalSeconds % 60;
  return hours ? `${hours}:${padSeconds(minutes)}:${padSeconds(seconds)}` : `${minutes}:${padSeconds(seconds)}`;
}

export function formatPace(totalSeconds: number | null, distanceMiles: number | null): string | null {
  if (totalSeconds == null || distanceMiles == null || distanceMiles <= 0) return null;
  const secondsPerMile = Math.round(totalSeconds / distanceMiles);
  return `${Math.floor(secondsPerMile / 60)}:${padSeconds(secondsPerMile % 60)} /mi`;
}
