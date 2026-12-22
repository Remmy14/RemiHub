import { apiRequest, authenticatedImageBlob } from "./authenticatedApi";
import { agentRequestBody } from "./agentRequestBody";

export type AgentAttachment = {
  id: string;
  content_type: "image/jpeg" | "image/png" | "image/webp";
  width: number;
  height: number;
  byte_size: number;
  sha256: string;
};

export function getAgentAttachment(id: string): Promise<Blob> {
  return authenticatedImageBlob(`/agent/attachments/${encodeURIComponent(id)}`, "Unable to load Agent image.");
}

export const AgentActions = {
  ADD_FOLLOW_UP: "add_follow_up",
  APPROVE_IMPLEMENTATION: "approve_implementation",
  APPROVE_DEPLOYMENT: "approve_deployment",
  CONTINUE_CORRECTIONS: "continue_corrections",
  RETRY: "retry",
  RETURN_TO_IMPLEMENTATION: "return_to_implementation",
  RETRY_GITHUB_SYNC: "retry_github_sync",
  RETRY_REVIEW: "retry_review",
  CANCEL: "cancel",
  CLOSE: "close",
} as const;

export type AgentAction = (typeof AgentActions)[keyof typeof AgentActions];

export function agentActionSupportsImages(action: AgentAction): boolean {
  return action === AgentActions.RETURN_TO_IMPLEMENTATION ||
    action === AgentActions.RETRY || action === AgentActions.CONTINUE_CORRECTIONS;
}

export type BacklogPriority = "High" | "Medium" | "Low";
export type BacklogItem = {
  id: string;
  title: string;
  prompt: string;
  priority: BacklogPriority;
  created_by: string;
  promoted_card_id: string | null;
  promoted_at: string | null;
  created_at: string;
  updated_at: string;
  sort_order: number | null;
  attachments?: AgentAttachment[];
};
type BacklogItemResponse = { success: boolean; data: BacklogItem };
type BacklogListResponse = { success: boolean; data: BacklogItem[]; revision: number };
type BacklogPromotionResponse = { success: boolean; data: { backlog_item_id: string; card_id: string } };

export type BacklogOrder = "custom" | "priority" | "created_at";

export async function listBacklogItems(order: BacklogOrder = "custom"): Promise<BacklogListResponse> {
  const response = await apiRequest<BacklogListResponse>(`/agent/backlog?order=${order}`);
  return response;
}

export async function reorderBacklogItems(itemIds: string[], revision: number): Promise<number> {
  const response = await apiRequest<{ success: boolean; revision: number }>("/agent/backlog/order", {
    method: "PUT", body: JSON.stringify({ item_ids: itemIds, revision }),
  });
  return response.revision;
}

export async function getBacklogItem(id: string): Promise<BacklogItem> {
  const response = await apiRequest<BacklogItemResponse>(`/agent/backlog/${id}`);
  return response.data;
}

export async function saveBacklogItem(
  data: { title: string; prompt: string; priority: BacklogPriority }, id?: string,
  options: { images?: File[]; replaceImages?: boolean } = {},
): Promise<BacklogItem> {
  const request = { ...data, ...(id && options.replaceImages ? { replace_images: true } : {}) };
  const response = await apiRequest<BacklogItemResponse>(id ? `/agent/backlog/${id}` : "/agent/backlog", {
    method: id ? "PUT" : "POST",
    body: agentRequestBody(request, options.images, Boolean(id && options.replaceImages)),
  });
  return response.data;
}

export async function deleteBacklogItem(id: string): Promise<void> {
  await apiRequest<void>(`/agent/backlog/${id}`, { method: "DELETE" });
}

export async function sendBacklogToPlanning(id: string): Promise<string> {
  const response = await apiRequest<BacklogPromotionResponse>(
    `/agent/backlog/${id}/send-to-planning`, { method: "POST" },
  );
  return response.data.card_id;
}

export type AgentLatestRun = {
  independent_review?: Record<string, unknown> | null;
  id: string;
  phase: string;
  status: string;
  card_revision: number;
  attempt_count: number;
  blocked_reason: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
};

export type AgentDeploymentRecovery = {
  github_sync_status: string;
  retryable: boolean;
  blocker_code: string | null;
  last_error: string | null;
  candidate_commit: string | null;
  deployment_run_id: string;
  production_deployed: boolean;
};

export type AgentCardSummary = {
  id: string;
  title: string;
  description: string;
  status: string;
  repository_scope: string;
  revision: number;
  base_branch: string;
  feature_branch: string | null;
  worktree_path: string | null;
  codex_thread_id: string | null;
  resume_status: string | null;
  blocked_reason: string | null;
  blocked_until: string | null;
  created_by: string;
  closed_at: string | null;
  qa_candidate_owned: boolean;
  qa_candidate_commit: string | null;
  qa_candidate_tree: string | null;
  qa_candidate_digest: string | null;
  qa_portal_url: string | null;
  created_at: string;
  updated_at: string;
  latest_run: AgentLatestRun | null;
  deployment_recovery: AgentDeploymentRecovery | null;
  allowed_actions: AgentAction[];
};

export type AgentMessage = {
  id: string;
  card_id: string;
  author_type: string;
  content: string;
  created_by: string | null;
  client_message_id: string | null;
  created_at: string;
  attachments?: AgentAttachment[];
};

export type AgentRun = {
  id: string;
  card_id: string;
  phase: string;
  status: string;
  card_revision: number;
  input_message_id: string | null;
  requested_by: string;
  worker_id: string | null;
  lease_expires_at: string | null;
  attempt_count: number;
  last_heartbeat_at: string | null;
  available_at: string;
  blocked_reason: string | null;
  started_at: string | null;
  finished_at: string | null;
  error_message: string | null;
  result_message_id: string | null;
  result_metadata: Record<string, unknown>;
  independent_review?: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
};

export type AgentApproval = {
  id: string;
  card_id: string;
  approval_type: string;
  decision: string;
  card_revision: number;
  decided_by: string;
  notes: string | null;
  created_at: string;
};

export type AgentEvent = {
  id: string;
  card_id: string;
  event_type: string;
  actor_type: string;
  actor_user_id: string | null;
  payload: Record<string, unknown>;
  created_at: string;
};

export type AgentCardDetail = AgentCardSummary & {
  messages: AgentMessage[];
  runs: AgentRun[];
  approvals: AgentApproval[];
  events: AgentEvent[];
};

export type CodexUsageWindow = {
  name: string;
  used_percent: number | null;
  remaining_percent: number | null;
  duration_minutes: number | null;
  reset_at: string | null;
  status: "available" | "unavailable";
};

export type CodexQuota = {
  status: "available" | "unavailable" | "stale" | "collection_failed";
  source: string;
  collected_at: string | null;
  last_attempt_at: string | null;
  freshness_seconds: number | null;
  error_code: string | null;
  account_id: string | null;
  buckets: {
    limit_id: string | null;
    limit_name: string | null;
    model_slug: string | null;
    plan_type: string | null;
    windows: CodexUsageWindow[];
    credits: { balance?: string | null; has_credits?: boolean | null; unlimited?: boolean | null } | null;
  }[];
  ordinary_usage_allowed: boolean | null;
  available_reset_credits: number | null;
  metric_statuses: Record<string, string>;
};

export type CodexTokenAggregate = {
  execution_count: number;
  available_count: number;
  unavailable_count: number;
  input_tokens: number | null;
  output_tokens: number | null;
  cached_input_tokens: number | null;
  reasoning_tokens: number | null;
  total_tokens: number | null;
  stage: string | null;
  card_id: string | null;
  actual_model: string | null;
  reasoning_effort: string | null;
};

export type CodexSummary = {
  period_start: string;
  period_end: string;
  token_accounting: {
    overall: CodexTokenAggregate;
    by_stage: CodexTokenAggregate[];
    by_card: CodexTokenAggregate[];
    by_model: CodexTokenAggregate[];
  };
};

export type CodexExecution = {
  run_id: string;
  attempt_count: number;
  turn_id: string;
  card_id: string;
  card_revision: number;
  stage: string;
  review_attempt: number | null;
  configured_model: string | null;
  actual_model: string | null;
  reasoning_effort: string | null;
  input_tokens: number | null;
  output_tokens: number | null;
  cached_input_tokens: number | null;
  reasoning_tokens: number | null;
  total_tokens: number | null;
  usage_status: string;
  usage_source: string;
  started_at: string | null;
  finished_at: string | null;
  recorded_at: string;
};

export type CodexExecutionList = {
  total: number;
  items: CodexExecution[];
  limit: number;
  offset: number;
};

export type CodexStageConfiguration = {
  stage: string;
  configured_model: string | null;
  configured_reasoning_effort: string | null;
  last_reported_configured_model: string | null;
  last_reported_reasoning_effort: string | null;
  configuration_source: string | null;
  configuration_reported_at: string | null;
  actual_model_last_execution: string | null;
  reasoning_effort_last_execution: string | null;
  observed_at: string | null;
  actual_model_observed_at: string | null;
  status: string;
};

type UsageResponse<T> = { success: boolean; data: T };

export type StatisticsPeriod = "7d" | "30d" | "90d" | "all";
export type StatisticsCoverage = "complete" | "partial" | "unavailable";
export type StatisticsMetric = {
  value: number | null;
  sample_count: number;
  denominator?: number | null;
  coverage: StatisticsCoverage;
};
export type StatisticsTokenTotal = {
  input_tokens: number | null;
  cached_input_tokens: number | null;
  fresh_input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number | null;
  execution_count: number;
  available_execution_count: number;
  unavailable_execution_count: number;
  missing_usage_run_count: number;
  coverage: StatisticsCoverage;
  cache_hit_rate: StatisticsMetric;
  total_token_sample_count: number;
  metric_coverage: Record<string, { sample_count: number; denominator: number; status: StatisticsCoverage }>;
};
export type StatisticsActivityDay = {
  date: string;
  completed_cards: number;
  cards_created: number;
  total_tokens: number | null;
  token_data_status: StatisticsCoverage;
};
export type StatisticsTokenBucket = {
  day?: string;
  week_start?: string;
  total_tokens: number | null;
  available_records?: number;
  unavailable_records?: number;
  sample_count?: number;
};
export type StatisticsData = {
  period: StatisticsPeriod;
  period_start: string;
  period_end: string;
  timezone: string;
  week_starts_on: string;
  metric_definitions: Record<string, string>;
  summary: {
    cards_created: number;
    cards_completed: number;
    successful_deployments: number;
    average_cards_completed_per_week: number;
    completion_cohort_average_total_tokens: StatisticsMetric;
    period_token_consumption: StatisticsTokenTotal;
  };
  breakdowns: {
    cards_created_by_scope: { repository_scope: string; count: number }[];
    cards_completed_by_scope: { repository_scope: string; count: number }[];
    tokens_by_lifecycle_phase: { stage?: string; phase?: string; total_tokens: number | null }[];
    tokens_by_actual_model: { actual_model: string | null; total_tokens: number | null }[];
    tokens_by_card: { card_id: string; title?: string; total_tokens: number | null }[];
  };
  trends: {
    daily_completions: { day: string; completed: number }[];
    weekly_completions: { week_start: string; completed: number }[];
    daily_tokens: StatisticsTokenBucket[];
    weekly_tokens: StatisticsTokenBucket[];
  };
  activity: StatisticsActivityDay[];
  efficiency: {
    creation_to_completion_seconds: StatisticsMetric;
    phase_durations_seconds: Record<string, StatisticsMetric>;
    first_pass_review_approval_rate: StatisticsMetric;
    first_pass_review_approved: number;
    implementation_iterations: number;
    review_iterations: number;
    review_correction_cycles: number;
    worker_execution_retries: number;
    execution_failure_rate: StatisticsMetric;
    execution_retry_rate: StatisticsMetric;
  };
  records: {
    most_cards_completed_day: { date: string; value: number } | null;
    most_cards_completed_week: { week_start: string; week_end: string; value: number } | null;
    most_tokens_day: { date: string; value: number; coverage: StatisticsCoverage } | null;
    most_tokens_week: { week_start: string; week_end: string; value: number; coverage: StatisticsCoverage } | null;
    highest_tokens_single_card: { card_id: string; title: string; total_tokens: number; coverage: StatisticsCoverage } | null;
    fastest_completed_card: { card_id: string; title: string; duration_seconds: number } | null;
    longest_completed_card: { card_id: string; title: string; duration_seconds: number } | null;
    current_activity_streak_days: number;
    longest_activity_streak_days: number;
    streak_definition: string;
  };
  coverage: {
    status: StatisticsCoverage;
    earliest_observed_activity_at: string | null;
    earliest_completion_at: string | null;
    earliest_token_usage_at: string | null;
    metrics: Record<string, StatisticsCoverage>;
    notes: string[];
  };
};

export async function getAgentStatistics(period: StatisticsPeriod = "30d"): Promise<StatisticsData> {
  const query = new URLSearchParams({ period });
  return (await apiRequest<UsageResponse<StatisticsData>>(`/agent/statistics?${query}`)).data;
}

export async function getCodexQuota(): Promise<CodexQuota> {
  return (await apiRequest<UsageResponse<CodexQuota>>("/agent/usage/quota")).data;
}

export async function getCodexSummary(fromTime: string, toTime: string): Promise<CodexSummary> {
  const query = new URLSearchParams({ from_time: fromTime, to_time: toTime });
  return (await apiRequest<UsageResponse<CodexSummary>>(`/agent/usage/summary?${query}`)).data;
}

export async function getCodexExecutions(
  fromTime: string, toTime: string, cardId?: string, offset = 0, limit = 100,
): Promise<CodexExecutionList> {
  const query = new URLSearchParams({ from_time: fromTime, to_time: toTime,
    offset: String(offset), limit: String(limit) });
  if (cardId) query.set("card_id", cardId);
  return (await apiRequest<UsageResponse<CodexExecutionList>>(`/agent/usage/executions?${query}`)).data;
}

export async function getCodexConfiguration(): Promise<CodexStageConfiguration[]> {
  return (await apiRequest<UsageResponse<CodexStageConfiguration[]>>("/agent/usage/configuration")).data;
}

type AgentCardListResponse = {
  success: true;
  data: AgentCardSummary[];
};

type AgentCardResponse = {
  success: true;
  data: AgentCardDetail;
};

type AgentDecisionRequest = {
  notes?: string;
};

function decisionBody(notes: string | null | undefined): string {
  const trimmed = notes?.trim();
  const request: AgentDecisionRequest = trimmed ? { notes: trimmed } : {};
  return JSON.stringify(request);
}

export async function listAgentCards(
  includeClosed: boolean,
): Promise<AgentCardSummary[]> {
  const params = new URLSearchParams({
    include_closed: includeClosed ? "true" : "false",
  });
  const response = await apiRequest<AgentCardListResponse>(
    `/agent/cards?${params.toString()}`,
  );
  return response.data;
}

export async function getAgentCard(cardId: string): Promise<AgentCardDetail> {
  const response = await apiRequest<AgentCardResponse>(`/agent/cards/${cardId}`);
  return response.data;
}

export async function createAgentCard(
  title: string,
  description: string,
  images: File[] = [],
): Promise<AgentCardDetail> {
  const response = await apiRequest<AgentCardResponse>("/agent/cards", {
    method: "POST",
    body: agentRequestBody({
      title,
      description,
      client_message_id: crypto.randomUUID(),
    }, images),
  });
  return response.data;
}

export async function addAgentFollowUp(
  cardId: string,
  content: string,
  images: File[] = [],
): Promise<AgentCardDetail> {
  const response = await apiRequest<AgentCardResponse>(
    `/agent/cards/${cardId}/messages`,
    {
      method: "POST",
      body: agentRequestBody({
        content,
        client_message_id: crypto.randomUUID(),
      }, images),
    },
  );
  return response.data;
}

export function isBlockingReviewFinding(value: unknown): boolean {
  if (!value || typeof value !== "object") return false;
  const finding = value as Record<string, unknown>;
  if (typeof finding.blocking === "boolean") return finding.blocking;
  return finding.kind !== "advisory";
}

export type ReviewRevision = {
  review_run_id: string;
  candidate_digest: string;
  finding_indexes?: number[];
};

export function reviewRevisionForCard(
  card: AgentCardDetail,
  included: Record<number, boolean>,
  notes: string,
): ReviewRevision | null {
  const run = card.runs.find((item) => item.id === card.latest_run?.id);
  const review = run?.independent_review;
  const findings = review?.findings;
  if (!card.allowed_actions.includes(AgentActions.CONTINUE_CORRECTIONS) ||
      !run || run.phase !== "review" || run.status !== "succeeded" ||
      typeof review?.candidate_digest !== "string" || !/^[a-f0-9]{64}$/.test(review.candidate_digest)) return null;
  const decision = review.decision ?? review.verdict;
  if (card.status === "review_ready" && decision === "approve") {
    return notes.trim()
      ? { review_run_id: run.id, candidate_digest: review.candidate_digest }
      : null;
  }
  if (!Array.isArray(findings) || !findings.length) return null;
  const blockers = findings.map((finding, index) => isBlockingReviewFinding(finding) ? index : -1)
    .filter((index) => index >= 0);
  const selected = blockers.filter((index) => included[index] !== false);
  if (!selected.length || (selected.length !== blockers.length && !notes.trim())) return null;
  return { review_run_id: run.id, candidate_digest: review.candidate_digest,
           finding_indexes: selected };
}

export async function performAgentAction(
  card: AgentCardDetail,
  action: AgentAction,
  notes?: string | null,
  revision?: ReviewRevision,
  images: File[] = [],
): Promise<AgentCardDetail> {
  const correctionInstructions = notes?.trim() ?? "";
  const returningToImplementation =
    action === AgentActions.RETURN_TO_IMPLEMENTATION;

  if (returningToImplementation && !correctionInstructions) {
    throw new Error(
      "Correction instructions are required to return to implementation.",
    );
  }

  if (action === AgentActions.CONTINUE_CORRECTIONS && !revision) {
    throw new Error("The exact review candidate and correction findings are required.");
  }
  if (images.length && !agentActionSupportsImages(action)) {
    throw new Error("Images are not supported for this action.");
  }
  if (images.length && !correctionInstructions) {
    throw new Error("Instructions or notes are required when attaching images.");
  }
  const latestReview = action === AgentActions.RETRY_REVIEW
    ? card.runs?.find((run) => run.id === card.latest_run?.id)
    : undefined;
  const source = latestReview?.result_metadata.review_source as Record<string, unknown> | undefined;
  const candidate = source?.implementation_metadata as Record<string, unknown> | undefined;
  const reviewDigest = latestReview?.independent_review?.candidate_digest ?? candidate?.candidate_digest;
  if (action === AgentActions.RETRY_REVIEW &&
      (!card.allowed_actions.includes(AgentActions.RETRY_REVIEW) ||
       latestReview?.phase !== "review" ||
       !["failed", "succeeded"].includes(latestReview.status) ||
       typeof reviewDigest !== "string" || !/^[0-9a-f]{64}$/.test(reviewDigest))) {
    throw new Error("A retryable review execution with a verified candidate digest is required.");
  }
  const request = action === AgentActions.RETRY_REVIEW
    ? { candidate_digest: reviewDigest, notes: correctionInstructions || undefined }
    : action === AgentActions.CONTINUE_CORRECTIONS
    ? { candidate_digest: revision!.candidate_digest, finding_indexes: revision!.finding_indexes, notes: correctionInstructions || undefined }
    : returningToImplementation
    ? { content: correctionInstructions }
    : JSON.parse(decisionBody(notes)) as AgentDecisionRequest;
  const commonOptions = { method: "POST", body: agentRequestBody(request, images) };

  const path = (() => {
    switch (action) {
      case AgentActions.APPROVE_IMPLEMENTATION:
        return `/agent/cards/${card.id}/approve-implementation`;
      case AgentActions.APPROVE_DEPLOYMENT:
        return `/agent/cards/${card.id}/approve-deployment`;
      case AgentActions.CONTINUE_CORRECTIONS:
        return `/agent/cards/${card.id}/reviews/${revision!.review_run_id}/continue-corrections`;
      case AgentActions.RETRY:
        return `/agent/cards/${card.id}/retry`;
      case AgentActions.RETURN_TO_IMPLEMENTATION:
        return `/agent/cards/${card.id}/return-to-implementation`;
      case AgentActions.RETRY_REVIEW:
        return `/agent/cards/${card.id}/reviews/${latestReview!.id}/retry`;
      case AgentActions.RETRY_GITHUB_SYNC:
        if (!card.deployment_recovery?.deployment_run_id) {
          throw new Error("Deployment recovery details are no longer available.");
        }
        return `/agent/cards/${card.id}/deployments/${card.deployment_recovery.deployment_run_id}/retry-github-sync`;
      case AgentActions.CANCEL:
        return `/agent/cards/${card.id}/cancel`;
      case AgentActions.CLOSE:
        return `/agent/cards/${card.id}/close`;
      default:
        throw new Error("Unsupported Agent action.");
    }
  })();

  const response = await apiRequest<AgentCardResponse>(path, commonOptions);
  return response.data;
}


export type ManualRelease = {
  id: string; repository: string; components: string; candidate_ref: string;
  candidate_commit: string; candidate_tree: string; expected_baseline: string;
  candidate_digest: string; description: string; provenance: Record<string,string>;
  requirements: Record<string,unknown>; state: string;
  validation_evidence: Record<string,unknown>|null; review_evidence: Record<string,unknown>|null;
  qa_evidence: Record<string,unknown>|null; production_evidence: Record<string,unknown>|null;
  github_sync_evidence: Record<string,unknown>|null; rollback_evidence: Record<string,unknown>|null;
  allowed_actions?: string[];
  events?: Array<Record<string,unknown>>; authorizations?: Array<Record<string,unknown>>; created_at: string; updated_at: string;
};
type ManualResponse = {success:true;data:ManualRelease};
type ManualListResponse = {success:true;data:ManualRelease[]};
export async function listManualReleases(): Promise<ManualRelease[]> {
  return (await apiRequest<ManualListResponse>("/agent/releases")).data;
}
export async function submitManualRelease(data: {
  components:"backend"|"web_portal"|"backend_and_web"; candidate_ref:string;
  candidate_commit:string; expected_baseline:string; description:string;
  provenance:Record<string,string>;
}): Promise<ManualRelease> {
  return (await apiRequest<ManualResponse>("/agent/releases", {method:"POST",body:JSON.stringify(data)})).data;
}
export async function getManualRelease(id:string):Promise<ManualRelease> {
  return (await apiRequest<ManualResponse>(`/agent/releases/${encodeURIComponent(id)}`)).data;
}
export async function authorizeManualReleaseProduction(release:ManualRelease):Promise<void> {
  await apiRequest(`/agent/releases/${encodeURIComponent(release.id)}/authorize-production`, {
    method:"POST", body:JSON.stringify({candidate_digest:release.candidate_digest}),
  });
}


export async function retryManualRelease(id:string):Promise<ManualRelease> {
  return (await apiRequest<ManualResponse>(`/agent/releases/${encodeURIComponent(id)}/retry`, {
    method:"POST", body:JSON.stringify({}),
  })).data;
}

export async function cancelManualRelease(
  id: string, candidateDigest: string, notes: string,
): Promise<{ id: string; state: string; cancellation_requested: boolean; request_id: string }> {
  type CancellationResponse = {
    success: true;
    data: { id: string; state: string; cancellation_requested: boolean; request_id: string };
  };
  return (await apiRequest<CancellationResponse>(`/agent/releases/${encodeURIComponent(id)}/cancel`, {
    method: "POST",
    body: JSON.stringify({ candidate_digest: candidateDigest, notes }),
  })).data;
}
