export function participantsChanged(before: string[], after: string[]): boolean {
  const original = new Set(before);
  const selected = new Set(after);
  return original.size !== selected.size || [...selected].some((id) => !original.has(id));
}

export async function saveExistingChallenge<T>(
  id: string, values: Record<string, unknown>, selected: string[], original: string[],
  patch: (id: string, values: Record<string, unknown>) => Promise<T>,
  replace: (id: string, ids: string[]) => Promise<unknown>,
): Promise<{ details: T; participantsFailed: boolean; participantsError: unknown | null }> {
  const details = await patch(id, values);
  if (participantsChanged(original, selected)) {
    try {
      await replace(id, selected);
    } catch (participantsError) {
      return { details, participantsFailed: true, participantsError };
    }
  }
  return { details, participantsFailed: false, participantsError: null };
}
