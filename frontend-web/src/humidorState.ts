export type SmokeRequest = {
  idempotency_key: string;
  placement_id: string;
  smoked_at: string;
  rating: number;
  tasting_notes: string | null;
  flavors: string[];
  other_notes: string | null;
};

export type PendingSmoke = { owner: string; payload: SmokeRequest };

export const pendingKey = (owner: string) => `remihub:humidor:pending-smoke:${owner}`;

export function readPending(owner: string, storage: Pick<Storage, 'getItem'> = localStorage): PendingSmoke | null {
  try {
    const raw = storage.getItem(pendingKey(owner));
    if (!raw) return null;
    const payload = JSON.parse(raw) as SmokeRequest;
    if (typeof payload.idempotency_key !== 'string' || typeof payload.placement_id !== 'string' || typeof payload.smoked_at !== 'string') return null;
    return { owner, payload };
  } catch { return null; }
}

export function savePending(owner: string, payload: SmokeRequest, storage: Pick<Storage, 'setItem'> = localStorage) {
  storage.setItem(pendingKey(owner), JSON.stringify(payload));
}

export function clearPending(owner: string, storage: Pick<Storage, 'removeItem'> = localStorage) {
  storage.removeItem(pendingKey(owner));
}

export function catalogChoices<T extends { id: string }>(firstPage: T[], searched: T[]): T[] {
  return Array.from(new Map([...firstPage, ...searched].map(item => [item.id, item])).values());
}

export function showLoadFailure(state: 'loading' | 'ready' | 'unavailable', failedOwner: string, owner: string): boolean {
  return state === 'unavailable' && failedOwner === owner;
}

export function appendUnique<T extends { id: string }>(current: T[], next: T[]): T[] {
  return Array.from(new Map([...current, ...next].map(item => [item.id, item])).values());
}

export function groupPlacements<T extends { cigar_id: string; variant_total: number }>(placements: T[]) {
  const grouped = new Map<string, { cigarId: string; total: number; placements: T[] }>();
  for (const placement of placements) {
    let group = grouped.get(placement.cigar_id);
    if (!group) {
      group = { cigarId: placement.cigar_id, total: placement.variant_total, placements: [] };
      grouped.set(placement.cigar_id, group);
    }
    group.placements.push(placement);
  }
  return [...grouped.values()];
}
