import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";

const source = (name) => readFileSync(new URL(`../src/${name}`, import.meta.url), "utf8");

test("portal home stays an authorized module launcher without a quota request or hero", () => {
  const app = source("App.tsx");
  const home = app.split("function PortalHome() {")[1].split("function PrivateApp() {")[0];
  assert.match(home, /modules\.filter\(\(module\) => canAccessModule\(user, module\)\)/);
  assert.match(home, /availableModules\.map\(\(module\) =>/);
  assert.doesNotMatch(home, /CodexHomeCard|getCodexQuota|codex-home/);
  assert.doesNotMatch(app, /from "\.\/CodexHomeCard"/);
  assert.match(app, /id: "agent",[\s\S]*?href: "\/agent"/);
});

test("weekly actuals and burndown share one responsive window group", () => {
  const usage = source("CodexUsage.tsx");
  const group = usage.split("function QuotaWindowGroup(")[1].split("export function QuotaPanel")[0];
  assert.match(group, /col-span-full grid min-w-0 gap-2 sm:grid-cols-/);
  assert.ok(group.indexOf("<QuotaWindow ") < group.indexOf("<WeeklyBurndown "));
  assert.match(usage, /<h5[^>]*>Burndown<\/h5>/);
  assert.match(usage, /if \(window\.duration_minutes === 10_080\) return "Weekly Usage"/);
  assert.match(usage, /weeklyTargetRemaining\(day \* WEEK_DAY_MS\)/);
  assert.match(usage, /<circle cx=\{markerX\} cy=\{markerY\}/);
  assert.match(usage, /No actual history is shown/);
  assert.match(usage, /remainingDeviationText\(pace\.deviationPoints\)/);
  assert.match(usage, /pace && remaining != null/);
  assert.match(usage, /window\.duration_minutes !== 10_080 && <div/);
});

test("QA detail uses the real quota panel with local examples and no live quota request", () => {
  const detail = source("SyntheticCodexDetail.tsx");
  assert.match(detail, /syntheticCodexQuotaState\(now, state\)/);
  assert.match(detail, /<QuotaPanel quota=\{quota\}/);
  assert.doesNotMatch(detail, /getCodexQuota|apiRequest/);
  assert.match(detail, /"populated", "over", "repeated", "unavailable", "stale", "failed", "expired", "loading"/);
});
