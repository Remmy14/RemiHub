export function positionMovement(start: number | null | undefined, finish: number): string {
  if (start == null) return '';
  const change = start - finish;
  return ` (${change > 0 ? '+' : ''}${change})`;
}

export function showOriginalAverage(status: string | null, average: number | null | undefined): boolean {
  return status === 'RACE_COMPLETED' && average != null;
}
