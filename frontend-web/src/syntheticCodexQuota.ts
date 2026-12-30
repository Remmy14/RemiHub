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
