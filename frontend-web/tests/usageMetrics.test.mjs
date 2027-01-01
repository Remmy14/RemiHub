import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_PACE_TOLERANCE, PACE_TOLERANCE_KEY, derivedInputTokens, parsePaceTolerance,
  quotaPaceReliable, readPaceTolerance, remainingDeviationText, remainingQuota, savePaceTolerance, usagePace,
  weeklyTargetRemaining, weeklyUsagePace,
} from "../src/usageMetrics.ts";
import { syntheticCodexQuota, syntheticCodexQuotaState } from "../src/syntheticCodexQuota.ts";

test("remaining quota drains and clamps reported usage", () => {
  assert.equal(remainingQuota(0, "available"), 100);
  assert.equal(remainingQuota(42, "available"), 58);
  assert.equal(remainingQuota(100, "available"), 0);
  assert.equal(remainingQuota(-20, "available"), 100);
  assert.equal(remainingQuota(120, "available"), 0);
  assert.equal(remainingQuota(null, "available"), null);
  assert.equal(remainingQuota(42, "unavailable"), null);
  assert.equal(remainingQuota(Number.NaN, "available"), null);
});

test("fresh and cached input derive only from consistent telemetry", () => {
  assert.deepEqual(derivedInputTokens(100, 30), { fresh: 70, cachedPercent: 30 });
  assert.deepEqual(derivedInputTokens(0, 0), { fresh: 0, cachedPercent: null });
  assert.deepEqual(derivedInputTokens(100, null), { fresh: null, cachedPercent: null });
  assert.deepEqual(derivedInputTokens(null, 0), { fresh: null, cachedPercent: null });
  assert.deepEqual(derivedInputTokens(10, 11), { fresh: null, cachedPercent: null });
  assert.deepEqual(derivedInputTokens(10, -1), { fresh: null, cachedPercent: null });
  assert.deepEqual(derivedInputTokens(Number.NaN, 1), { fresh: null, cachedPercent: null });
});

test("rounded ideal and inclusive tolerance classify both quota durations", () => {
  const now = Date.parse("2026-12-30T12:00:00Z");
  const fiveHourReset = new Date(now + 255 * 60_000).toISOString();
  const weeklyReset = new Date(now + 8_568 * 60_000).toISOString();
  for (const [duration, reset] of [[300, fiveHourReset], [10_080, weeklyReset]]) {
    for (const [remaining, expected] of [[82, "over"], [83, "on"], [87, "on"], [88, "spare"]]) {
      assert.deepEqual(usagePace(100 - remaining, "available", duration, reset, now, 2, true),
        { idealRemaining: 85, status: expected });
    }
  }
  assert.equal(usagePace(18, "available", 300, fiveHourReset, now, 3, true)?.status, "on");
  assert.equal(usagePace(13, "available", 10_080, weeklyReset, now, 1, true)?.status, "spare");
  assert.equal(usagePace(15, "available", 300, new Date(now + 253.5 * 60_000).toISOString(), now, 0, true)?.idealRemaining, 85);
});

test("unreliable and expired readings never claim a pace", () => {
  const now = Date.parse("2026-12-30T12:00:00Z");
  const reset = new Date(now + 255 * 60_000).toISOString();
  const base = [18, "available", 300, reset, now, 2, true];
  for (const overrides of [
    { 0: null }, { 0: -1 }, { 0: 101 }, { 1: "unavailable" }, { 2: null }, { 2: 0 },
    { 3: null }, { 3: "invalid" }, { 3: new Date(now).toISOString() },
    { 3: new Date(now + 301 * 60_000).toISOString() }, { 5: -1 }, { 5: 101 }, { 6: false },
  ]) {
    const args = Object.assign([...base], overrides);
    assert.equal(usagePace(...args), null);
  }
});

test("stale, failed and refresh-error snapshots cannot produce a pace", () => {
  const now = Date.parse("2026-12-30T12:00:00Z");
  const fresh = new Date(now - 5 * 60_000).toISOString();
  assert.equal(quotaPaceReliable("available", fresh, null, now), true);
  assert.equal(quotaPaceReliable("available", new Date(now - 900_000).toISOString(), null, now), true);
  for (const [status, collected, error] of [
    ["stale", fresh, null], ["collection_failed", fresh, null], ["unavailable", fresh, null],
    ["available", fresh, "Refresh failed"], ["available", null, null], ["available", "bad", null],
    ["available", new Date(now - 900_001).toISOString(), null],
    ["available", new Date(now + 1).toISOString(), null],
  ]) assert.equal(quotaPaceReliable(status, collected, error, now), false);
});

test("tolerance preference accepts only whole percentage points and falls back safely", () => {
  assert.equal(parsePaceTolerance("0"), 0);
  assert.equal(parsePaceTolerance("2"), 2);
  assert.equal(parsePaceTolerance("100"), 100);
  for (const value of [null, "", "-1", "2.5", "101", "02", "abc"]) assert.equal(parsePaceTolerance(value), null);
  assert.equal(readPaceTolerance({ getItem: (key) => key === PACE_TOLERANCE_KEY ? "4" : null }), 4);
  assert.equal(readPaceTolerance({ getItem: () => "bad" }), DEFAULT_PACE_TOLERANCE);
  assert.equal(readPaceTolerance({ getItem: () => { throw new Error("Storage blocked"); } }), DEFAULT_PACE_TOLERANCE);
  const stored = new Map();
  const storage = { getItem: (key) => stored.get(key) ?? null, setItem: (key, value) => stored.set(key, value) };
  savePaceTolerance(storage, 3);
  assert.equal(readPaceTolerance(storage), 3);
  savePaceTolerance({ setItem: () => { throw new Error("Storage blocked"); } }, 4);
});

test("QA fixtures have a fixed 85 percent ideal and a missing window", () => {
  const now = Date.parse("2026-12-30T12:00:00Z");
  const quota = syntheticCodexQuota(now);
  const windows = quota.buckets[0].windows;
  assert.equal(quota.source, "synthetic-local-fixture");
  assert.deepEqual(windows.slice(0, 2).map((item) => usagePace(item.used_percent, item.status,
    item.duration_minutes, item.reset_at, now, 2, true)), [
    { idealRemaining: 85, status: "over" }, { idealRemaining: 85, status: "on" },
  ]);
  assert.equal(usagePace(windows[2].used_percent, windows[2].status, windows[2].duration_minutes,
    windows[2].reset_at, now, 2, true), null);
});

test("weekly target hits every knot and remains continuous between days", () => {
  const day = 86_400_000;
  for (const [index, target] of [100, 75, 50, 30, 20, 15, 10, 0].entries()) {
    assert.equal(weeklyTargetRemaining(index * day), target);
    if (index > 0 && index < 7) {
      assert.ok(Math.abs(weeklyTargetRemaining(index * day - 1) - target) < 0.000001);
      assert.ok(Math.abs(weeklyTargetRemaining(index * day + 1) - target) < 0.000001);
    }
  }
  for (const [hours, target] of [[12, 87.5], [36, 62.5], [60, 40], [156, 5]]) {
    assert.equal(weeklyTargetRemaining(hours * 3_600_000), target);
  }
  assert.equal(weeklyTargetRemaining(-1), null);
  assert.equal(weeklyTargetRemaining(7 * day + 1), null);
});

test("weekly comparison uses unrounded points and inclusive tolerance", () => {
  const now = Date.parse("2026-12-30T12:00:00Z");
  const resetAt = new Date(now + 6 * 86_400_000).toISOString();
  const at = (remaining, reset = resetAt) => weeklyUsagePace(100 - remaining, "available", 10_080, reset, now, 2, true);
  for (const remaining of [73, 74, 75, 76, 77]) assert.equal(at(remaining).status, "on");
  assert.deepEqual(at(72), { status: "over", targetRemaining: 75, deviationPoints: 3 });
  assert.deepEqual(at(78), { status: "under", targetRemaining: 75, deviationPoints: -3 });
  const near = at(72, new Date(now + (6 * 86_400_000 - 3 * 60_000)).toISOString());
  assert.ok(Math.abs(near.targetRemaining - 74.9479166667) < 0.000001);
  assert.ok(Math.abs(near.deviationPoints - 2.9479166667) < 0.000001);
  assert.equal(near.status, "over");
});

test("burndown remaining direction agrees with Over and Under examples", () => {
  const now = Date.parse("2026-12-30T12:00:00Z");
  const reset = new Date(now + 6 * 86_400_000).toISOString();
  const burndownText = (remaining, resetAt = reset) => {
    const pace = weeklyUsagePace(100 - remaining, "available", 10_080, resetAt, now, 2, true);
    return { status: pace.status, target: pace.targetRemaining,
      text: `Remaining is ${remainingDeviationText(pace.deviationPoints)}` };
  };
  assert.deepEqual(burndownText(72), { status: "over", target: 75,
    text: "Remaining is 3 points below target" });
  assert.deepEqual(burndownText(78), { status: "under", target: 75,
    text: "Remaining is 3 points above target" });
  assert.deepEqual(burndownText(75), { status: "on", target: 75,
    text: "Remaining is at target" });
  const syntheticReset = new Date(now + 8_568 * 60_000).toISOString();
  assert.deepEqual(burndownText(87, syntheticReset), { status: "under", target: 73.75,
    text: "Remaining is 13.25 points above target" });
  const overWindow = syntheticCodexQuotaState(now, "over").buckets[0].windows
    .find((window) => window.duration_minutes === 10_080);
  assert.deepEqual(burndownText(overWindow.remaining_percent, overWindow.reset_at),
    { status: "over", target: 73.75, text: "Remaining is 3.75 points below target" });
});

test("weekly pace rejects invalid, expired, stale and unsupported windows", () => {
  const now = Date.parse("2026-12-30T12:00:00Z");
  const reset = new Date(now + 6 * 86_400_000).toISOString();
  const base = [25, "available", 10_080, reset, now, 2, true];
  for (const overrides of [
    { 0: null }, { 0: -1 }, { 0: 101 }, { 1: "unavailable" }, { 2: 300 },
    { 3: null }, { 3: "invalid" }, { 3: new Date(now).toISOString() },
    { 3: new Date(now + 8 * 86_400_000).toISOString() }, { 6: false },
  ]) assert.equal(weeklyUsagePace(...Object.assign([...base], overrides)), null);
  const earlyReset = new Date(now + 5 * 86_400_000).toISOString();
  assert.equal(weeklyUsagePace(...base).targetRemaining, 75);
  assert.equal(weeklyUsagePace(25, "available", 10_080, earlyReset, now, 2, true).targetRemaining, 50);
  // The older five-hour calculation remains linear and rounded.
  const shortReset = new Date(now + 255 * 60_000).toISOString();
  assert.deepEqual(usagePace(15, "available", 300, shortReset, now, 2, true),
    { idealRemaining: 85, status: "on" });
});

test("synthetic QA states stay local and cannot classify stale or expired quota", () => {
  const now = Date.parse("2026-12-30T12:00:00Z");
  const populated = syntheticCodexQuotaState(now, "populated");
  const stale = syntheticCodexQuotaState(now, "stale");
  const failed = syntheticCodexQuotaState(now, "failed");
  const expired = syntheticCodexQuotaState(now, "expired");
  const repeated = syntheticCodexQuotaState(now, "repeated");
  assert.equal(populated.source, "synthetic-local-fixture");
  const unavailable = syntheticCodexQuotaState(now, "unavailable");
  assert.equal(unavailable.buckets.length, 1);
  assert.equal(unavailable.buckets[0].windows.find((item) => item.duration_minutes === 10_080).used_percent, null);
  assert.equal(repeated.buckets.length, 2);
  assert.equal(repeated.buckets[0].windows.filter((item) => item.duration_minutes === 10_080).length, 1);
  assert.equal(repeated.buckets[1].windows.filter((item) => item.duration_minutes === 10_080).length, 1);
  for (const snapshot of [stale, failed]) {
    assert.equal(quotaPaceReliable(snapshot.status, snapshot.collected_at, null, now), false);
  }
  const window = expired.buckets[0].windows.find((item) => item.duration_minutes === 10_080);
  assert.equal(weeklyUsagePace(window.used_percent, window.status, window.duration_minutes,
    window.reset_at, now, 2, true), null);
});
