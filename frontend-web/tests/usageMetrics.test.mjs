import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_PACE_TOLERANCE, PACE_TOLERANCE_KEY, derivedInputTokens, parsePaceTolerance,
  quotaPaceReliable, readPaceTolerance, remainingQuota, savePaceTolerance, usagePace,
} from "../src/usageMetrics.ts";
import { syntheticCodexQuota } from "../src/syntheticCodexQuota.ts";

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
