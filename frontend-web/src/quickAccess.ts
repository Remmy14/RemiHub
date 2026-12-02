export type NavigationModule = { id: string; name: string };

export const DEFAULT_SHORTCUTS = [
  "race_day", "race_draft", "finance", "fitness", "plex", "rh_storage",
];

export function visibleShortcuts<T extends NavigationModule>(
  available: T[], saved: string[] | null,
): T[] {
  const byId = new Map(available.map((module) => [module.id, module]));
  return (saved === null ? DEFAULT_SHORTCUTS : saved)
    .slice(0, 6)
    .map((id) => byId.get(id))
    .filter((module): module is T => module !== undefined);
}

export function moveShortcut(shortcuts: string[], index: number, direction: -1 | 1): string[] {
  const next = [...shortcuts];
  const destination = index + direction;
  if (index < 0 || destination < 0 || destination >= next.length) return next;
  [next[index], next[destination]] = [next[destination], next[index]];
  return next;
}
