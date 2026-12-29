/** Parse exactly one whole percentage in the supported alert range. */
export function parseCodexAlertThreshold(value: string): number | null {
  if (!/^(?:[1-9]|[1-9][0-9]|100)$/.test(value)) return null;
  return Number(value);
}
