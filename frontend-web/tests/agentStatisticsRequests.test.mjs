import assert from "node:assert/strict";
import test from "node:test";
import { statisticsRequestForRefresh } from "../src/agentStatisticsRequests.ts";

test("lifetime and all-time performance share one request within a refresh", async () => {
  const calls = [];
  const fetchStatistics = async (period) => { calls.push(period); return { period }; };
  const request = statisticsRequestForRefresh(fetchStatistics);

  const lifetime = request("all");
  const performance = request("all");
  assert.strictEqual(lifetime, performance);
  assert.deepEqual(await lifetime, { period: "all" });
  assert.deepEqual(calls, ["all"]);

  await request("30d");
  await request("7d");
  assert.deepEqual(calls, ["all", "30d", "7d"]);

  const refreshed = statisticsRequestForRefresh(fetchStatistics);
  await refreshed("all");
  assert.deepEqual(calls, ["all", "30d", "7d", "all"]);
});
