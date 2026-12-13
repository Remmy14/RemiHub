export type ReleaseIdentity = { id: string };
export type RequestSequence = { current: number };

export function nextManualReleaseRequest(sequence: RequestSequence): number {
  sequence.current += 1;
  return sequence.current;
}

export function isLatestManualReleaseRequest(
  sequence: RequestSequence,
  requestId: number,
): boolean {
  return sequence.current === requestId;
}

export function selectedManualRelease<T extends ReleaseIdentity>(
  selectedId: string | null,
  detail: T | null,
): T | null {
  return selectedId !== null && detail?.id === selectedId ? detail : null;
}

export function prependManualRelease<T extends ReleaseIdentity>(
  items: T[],
  release: T,
): T[] {
  return [release, ...items.filter((item) => item.id !== release.id)];
}

export function replaceManualRelease<T extends ReleaseIdentity>(
  items: T[],
  release: T,
): T[] {
  if (!items.some((item) => item.id === release.id)) return [release, ...items];
  return items.map((item) => item.id === release.id ? release : item);
}
