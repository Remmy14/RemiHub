import assert from "node:assert/strict";
import test from "node:test";
import { activityCategory, displayMetric, displayToken, monthlyCompletions, retainedActivity, visibleActivity } from "../src/agentStatisticsView.ts";

test("monthly completions group New York calendar dates without timezone conversion", () => {
  assert.deepEqual(monthlyCompletions([
    { day: "2026-12-01", completed: 2 },
    { day: "2026-11-30", completed: 1 },
    { day: "2026-12-31", completed: 3 },
  ]), [{ label: "2026-11", value: 1 }, { label: "2026-12", value: 5 }]);
});

test("null and unavailable metrics are distinct from observed zero", () => {
  const format = (value) => `${value}%`;
  assert.equal(displayMetric({ value: null, sample_count: 0, coverage: "unavailable" }, format), "Unavailable");
  assert.equal(displayMetric({ value: 0, sample_count: 1, coverage: "complete" }, format), "0%");
  assert.equal(displayToken(null, "partial"), "Unavailable");
  assert.equal(displayToken(0, "partial"), "0");
  assert.equal(displayToken(0, "unavailable"), "Unavailable");
});

test("heatmap limits visible dates to a selected year and retained coverage", () => {
  const days = ["2024-12-31", "2025-01-01", "2025-01-02", "2026-01-01"].map((date) => ({ date, completed_cards: 0, cards_created: 0, total_tokens: null, token_data_status: "unavailable" }));
  assert.deepEqual(visibleActivity(days, 2025, "2025-01-02T12:00:00Z").map((day) => day.date), ["2025-01-02"]);
});

test("heatmap keeps New York activity before the UTC date and offers its year", () => {
  const days = ["2025-12-30", "2025-12-31", "2026-01-01"].map((date) => ({ date, completed_cards: 1, cards_created: 0, total_tokens: null, token_data_status: "unavailable" }));
  const earliest = "2026-01-01T02:00:00Z"; // December 31 in New York.
  assert.deepEqual(retainedActivity(days, earliest).map((day) => day.date), ["2025-12-31", "2026-01-01"]);
  assert.deepEqual(visibleActivity(days, 2025, earliest).map((day) => day.date), ["2025-12-31"]);
  assert.deepEqual([...new Set(retainedActivity(days, earliest).map((day) => Number(day.date.slice(0, 4))))], [2025, 2026]);
});

test("heatmap distinguishes creation and reported token days from inactive days", () => {
  const base = { date: "2026-12-01", completed_cards: 0, cards_created: 0, total_tokens: null, token_data_status: "unavailable" };
  assert.equal(activityCategory(base), "none");
  assert.equal(activityCategory({ ...base, cards_created: 1 }), "created");
  assert.equal(activityCategory({ ...base, total_tokens: 0, token_data_status: "complete" }), "tokens");
  assert.equal(activityCategory({ ...base, cards_created: 1, total_tokens: 10, token_data_status: "partial" }), "creation_and_tokens");
  assert.equal(activityCategory({ ...base, completed_cards: 1, cards_created: 1 }), "completed");
});
