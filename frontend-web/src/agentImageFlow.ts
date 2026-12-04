export type BacklogImageMode = "preserve" | "replace" | "remove";

export function canChangeImageContext(checking: boolean, busy: boolean): boolean {
  return !checking && !busy;
}

export function backlogImageSaveOptions(mode: BacklogImageMode, images: File[], existingDraft: boolean):
  { images: File[]; replaceImages: boolean } {
  if (!existingDraft) return { images, replaceImages: false };
  if (mode === "preserve") return { images: [], replaceImages: false };
  if (mode === "remove") return { images: [], replaceImages: true };
  return { images, replaceImages: true };
}
