import type { CodexQuota } from "./api/agentApi";

// Local, fixed-clock examples for the QA read-only view. Never fetched or submitted.
export function syntheticCodexQuota(now: number): CodexQuota {
  return {
    status: "available",
    source: "synthetic-local-fixture",
    collected_at: new Date(now).toISOString(),
    last_attempt_at: null,
    freshness_seconds: 0,
    error_code: null,
    account_id: null,
    buckets: [{
      limit_id: "synthetic-codex",
      limit_name: "Synthetic Codex allowance for pace review",
      model_slug: null,
      plan_type: "Example only",
      windows: [
        { name: "five_hour", used_percent: 18, remaining_percent: 82, duration_minutes: 300,
          reset_at: new Date(now + 255 * 60_000).toISOString(), status: "available" },
        { name: "weekly", used_percent: 13, remaining_percent: 87, duration_minutes: 10_080,
          reset_at: new Date(now + 8_568 * 60_000).toISOString(), status: "available" },
        { name: "unavailable", used_percent: null, remaining_percent: null, duration_minutes: null,
          reset_at: null, status: "unavailable" },
      ],
      credits: null,
    }],
    ordinary_usage_allowed: null,
    available_reset_credits: null,
    metric_statuses: {},
  };
}

export type SyntheticQuotaState = "populated" | "over" | "repeated" | "unavailable" | "stale" | "failed" | "expired" | "loading";

export function syntheticCodexQuotaState(now: number, state: SyntheticQuotaState): CodexQuota {
  const quota = syntheticCodexQuota(now);
  if (state === "over") return { ...quota, buckets: quota.buckets.map((bucket) => ({
    ...bucket, windows: bucket.windows.map((window) => window.duration_minutes === 10_080
      ? { ...window, used_percent: 30, remaining_percent: 70 } : window),
  })) };
  if (state === "repeated") return { ...quota, buckets: [quota.buckets[0], {
    ...quota.buckets[0], limit_id: "synthetic-codex-second-limit",
    limit_name: "Synthetic Codex allowance for a second reported limit with a longer name",
  }] };
  if (state === "unavailable") return { ...quota, status: "unavailable", buckets: quota.buckets.map((bucket) => ({
    ...bucket, windows: bucket.windows.map((window) => ({
      ...window, used_percent: null, remaining_percent: null, status: "unavailable" as const,
    })),
  })) };
  if (state === "stale") return { ...quota, status: "stale", collected_at: new Date(now - 20 * 60_000).toISOString() };
  if (state === "failed") return { ...quota, status: "collection_failed", collected_at: new Date(now - 20 * 60_000).toISOString() };
  if (state === "expired") return { ...quota, buckets: quota.buckets.map((bucket) => ({
    ...bucket, windows: bucket.windows.map((window) => window.duration_minutes === 10_080
      ? { ...window, reset_at: new Date(now - 60_000).toISOString() } : window),
  })) };
  return quota;
}
