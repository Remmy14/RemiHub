export function positionMovement(start: number | null | undefined, finish: number): string {
  if (start == null) return '';
  const change = start - finish;
  return ` (${change > 0 ? '+' : ''}${change})`;
}

export type AverageComparison = {
  draft: string;
  final: string;
  change: string;
  direction: 'better' | 'worse' | 'equal';
};

export function averageComparison(
  status: string | null | undefined,
  original: number | null | undefined,
  final: number | null | undefined,
): AverageComparison | null {
  if (status !== 'RACE_COMPLETED' ||
      typeof original !== 'number' || !Number.isFinite(original) || original < 0 ||
      typeof final !== 'number' || !Number.isFinite(final) || final < 0) {
    return null;
  }

  const draftCents = Math.round((original + Number.EPSILON) * 100);
  const finalCents = Math.round((final + Number.EPSILON) * 100);
  if (!Number.isSafeInteger(draftCents) || !Number.isSafeInteger(finalCents)) return null;

  const difference = draftCents - finalCents;
  return {
    draft: (draftCents / 100).toFixed(2),
    final: (finalCents / 100).toFixed(2),
    change: (Math.abs(difference) / 100).toFixed(2),
    direction: difference > 0 ? 'better' : difference < 0 ? 'worse' : 'equal',
  };
}
