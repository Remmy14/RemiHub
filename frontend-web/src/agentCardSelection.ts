export function selectedAgentCardView<T extends { id: string }>(selectedId: string | null, card: T | null):
  { key: string; card: T } | null {
  return selectedId && card?.id === selectedId ? { key: selectedId, card } : null;
}

export function isCurrentAgentCard(selectedId: string | null, cardId: string): boolean {
  return selectedId === cardId;
}
