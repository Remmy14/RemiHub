// These keys match the private routers registered in backend/main.py.
export const privateModules = [
  { key: "pool", label: "Pool" },
  { key: "plex", label: "Plex" },
  { key: "fieldwatch", label: "Fieldwatch" },
  { key: "auto_logins", label: "Auto Logins" },
  { key: "speedtest", label: "Speedtest" },
  { key: "autographs", label: "Autographs" },
  { key: "weather", label: "Weather" },
  { key: "rh_storage", label: "RH-Storage" },
  { key: "fitness", label: "Fitness" },
  { key: "fitness_challenges", label: "Fitness Challenges" },
  { key: "finance", label: "Finance" },
  { key: "kids_investing", label: "Kids Investing" },
  { key: "mead", label: "Mead" },
  { key: "weightlifting", label: "Weightlifting" },
  { key: "spotify", label: "Spotify" },
  { key: "vehicles", label: "Vehicles" },
  { key: "blue_jackets", label: "Blue Jackets" },
  { key: "adventures", label: "Adventures" },
  { key: "christmas", label: "Christmas Planner" },
  { key: "humidor", label: "Humidor" },
] as const;

export function grantOptions(current: string[]): { key: string; label: string }[] {
  const known = new Set<string>(privateModules.map((module) => module.key));
  return [
    ...privateModules,
    ...current.filter((key) => !known.has(key)).map((key) => ({ key, label: key })),
  ].sort((a, b) => a.label.localeCompare(b.label, undefined, { sensitivity: "base" }) || a.key.localeCompare(b.key));
}

export function replacementGrants(selected: Iterable<string>): string[] {
  return [...new Set(selected)].sort();
}

export function lastLoginLabel(value: string | null): string {
  if (!value) return "Never";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Unknown" : date.toLocaleString();
}

export function accountStatusLabel(isActive: boolean): string {
  return isActive ? "Active" : "Inactive";
}
