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

const manualReleaseStateLabels: Record<string, string> = {
  validation_queued: "Queued for trusted validation",
  validating: "Trusted validation in progress",
  validation_failed: "Trusted validation failed",
  qa_queued: "Queued for QA deployment",
  qa_deploying: "Deploying candidate to QA",
  qa_failed: "QA deployment failed",
  qa_ready: "QA ready for independent review",
  review_queued: "QA ready; review queued",
  reviewing: "Independent review in progress",
  review_failed: "Independent review failed",
  review_blocked: "Review requested corrections",
  review_approved: "Independent review approved",
  awaiting_production_authorization: "Awaiting production authorization",
  production_queued: "Queued for production deployment",
  production_deploying: "Production deployment in progress",
  production_failed: "Production deployment failed",
  completed: "Completed",
  cancelled: "Cancelled",
};

export function manualReleaseStateLabel(state: string): string {
  return manualReleaseStateLabels[state] ?? state.replace(/_/g, " ");
}
