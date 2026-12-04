import type { AgentAttachment, BacklogItem, BacklogPriority } from "./api/agentApi";

export type BacklogEditor = { id?: string; title: string; prompt: string; priority: BacklogPriority; attachments?: AgentAttachment[] };

export function editorFromItem(item: BacklogItem): BacklogEditor {
  return { id: item.id, title: item.title, prompt: item.prompt, priority: item.priority, attachments: item.attachments };
}

export function hasUnsavedBacklogChanges(editor: BacklogEditor | null, saved: BacklogEditor | null): boolean {
  return editor !== null && JSON.stringify(editor) !== JSON.stringify(saved);
}

export function confirmBacklogDiscard(dirty: boolean, confirm: (message: string) => boolean): boolean {
  return !dirty || confirm("Discard unsaved backlog changes?");
}

export function confirmNewBacklogDraft(dirty: boolean, checkingImages: boolean, busy: boolean,
  confirm: (message: string) => boolean): boolean {
  return !checkingImages && !busy && confirmBacklogDiscard(dirty, confirm);
}

export function confirmBacklogPromotion(
  title: string, dirty: boolean, confirm: (message: string) => boolean,
): boolean {
  return confirmBacklogDiscard(dirty, confirm) &&
    confirm(`Send “${title}” to Planning? This creates an active Agent card and starts the normal workflow.`);
}

export async function saveBacklogEditor(
  editor: BacklogEditor,
  save: (values: { title: string; prompt: string; priority: BacklogPriority }, id?: string,
    options?: { images?: File[]; replaceImages?: boolean }) => Promise<BacklogItem>,
  options?: { images?: File[]; replaceImages?: boolean },
): Promise<BacklogItem> {
  const values = { title: editor.title, prompt: editor.prompt, priority: editor.priority };
  return options ? save(values, editor.id, options) : save(values, editor.id);
}

export async function promoteBacklogItem(
  item: BacklogItem,
  send: (id: string) => Promise<string>,
  removeActive: (id: string) => void,
  openCard: (id: string) => void,
): Promise<void> {
  const cardId = await send(item.id);
  removeActive(item.id);
  openCard(cardId);
}
