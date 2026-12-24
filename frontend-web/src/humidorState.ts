import type { Ratings } from './humidorRatings';

export type SmokeRequest = Ratings & {
  idempotency_key: string;
  placement_id: string;
  smoked_at: string;
  tasting_notes: string | null;
  flavors: string[];
  other_notes: string | null;
};

export type PendingSmoke = { owner: string; payload: SmokeRequest };

type Identity = { brand: string; line?: string | null; name: string; vitola?: string | null; length?: string | null; ring?: number | null };
const foldPart = (value: string) => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

export function concise(item: Identity): string {
  const parts = [item.brand, item.line, item.name].filter((x): x is string => Boolean(x?.trim()));
  const words: string[] = [];
  for (const part of parts) {
    const incoming = part.trim().split(/\s+/);
    const normalized = words.map(foldPart);
    const next = incoming.map(foldPart);
    if (normalized.join(' ').includes(next.join(' '))) continue;
    let shared = Math.min(words.length, incoming.length);
    while (shared && normalized.slice(-shared).join(' ') !== next.slice(0, shared).join(' ')) shared--;
    words.push(...incoming.slice(shared));
  }
  return words.join(' ') || 'Unnamed cigar';
}

export const shape = (item: Identity) => [item.vitola, [item.length, item.ring ? `${item.ring} ring` : null].filter(Boolean).join(' × ')].filter(Boolean).join(' · ');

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

export function catalogSaveOutcome<T extends { id: string; brand: string; line: string | null; name: string; vitola: string | null }>(
  saved: T, editingId: string | undefined, query: string, cigars: T[], localMatches: T[],
) {
  const fold = (value: string) => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/\s+/g, ' ').trim();
  const replace = (items: T[]) => items.map(item => item.id === saved.id ? saved : item);
  return {
    isEdit: editingId !== undefined,
    visible: fold(`${saved.brand} ${saved.line ?? ''} ${saved.name} ${saved.vitola ?? ''}`).includes(fold(query)),
    cigars: replace(cigars),
    localMatches: replace(localMatches),
  };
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
