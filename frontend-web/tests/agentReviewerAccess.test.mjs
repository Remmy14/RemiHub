import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { canOpenAgent, qaAgentReviewer } from "../src/agentAccess.ts";
import { agentStatusName } from "../src/agentStatusName.ts";

const reviewer = { role: "member", modules: ["agent_read"] };
const administrator = { role: "admin", modules: [] };

test("existing grant opens Agent only in QA modes", () => {
  for (const mode of ["qa", "qa-emulator"]) {
    assert.equal(canOpenAgent(reviewer, mode), true);
    assert.equal(qaAgentReviewer(reviewer, mode), true);
  }
  for (const mode of ["production", "development", "test"]) {
    assert.equal(canOpenAgent(reviewer, mode), false);
    assert.equal(qaAgentReviewer(reviewer, mode), false);
  }
  assert.equal(canOpenAgent({ role: "member", modules: [] }, "qa"), false);
  assert.equal(canOpenAgent(null, "qa"), false);
});

test("QA administrators use the read-only Agent view and production administrators retain full access", () => {
  for (const mode of ["qa", "qa-emulator"]) {
    assert.equal(canOpenAgent(administrator, mode), true);
    assert.equal(qaAgentReviewer(administrator, mode), true);
  }
  for (const mode of ["production", "development"]) {
    assert.equal(canOpenAgent(administrator, mode), true);
    assert.equal(qaAgentReviewer(administrator, mode), false);
  }
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  const screen = readFileSync(new URL("../src/AgentScreen.tsx", import.meta.url), "utf8");
  assert.match(app, /<AgentScreen readOnly=\{qaAgentReviewer\(user, import\.meta\.env\.MODE\)\}/);
  assert.match(screen, /readOnly \? <AgentReviewerScreen \/> : <AdminAgentScreen \/>/);
});

test("status names include stage and state with a missing-phase fallback", () => {
  assert.equal(agentStatusName("implementation", "failed"), "Stage: Implementation; State: Failed");
  assert.equal(agentStatusName("deployment", "cancelled"), "Stage: Deployment; State: Cancelled");
  assert.equal(agentStatusName(null, "failed"), "Stage: Unknown; State: Failed");
});

test("both Agent badge views use the accessible name and reviewer view only imports approved reads", () => {
  const agentScreen = readFileSync(new URL("../src/AgentScreen.tsx", import.meta.url), "utf8");
  const reviewerScreen = readFileSync(new URL("../src/AgentReviewerScreen.tsx", import.meta.url), "utf8");
  assert.match(agentScreen, /aria-label=\{agentStatusName\(phase, status\)\}/);
  assert.match(reviewerScreen, /aria-label=\{agentStatusName\(phase, status\)\}/);
  assert.match(reviewerScreen, /getAgentCard, getManualRelease, listAgentCards, listManualReleases/);
  for (const forbidden of ["getAgentAttachment", "getAgentStatistics", "getAgentUsage", "performAgentAction", "createAgentCard", "addAgentFollowUp", "submitManualRelease", "authorizeManualReleaseProduction", "retryManualRelease", "cancelManualRelease", "approve", "retry", "cancel", "submit"]) {
    assert.equal(reviewerScreen.includes(forbidden), false, forbidden);
  }
});

test("reviewer Releases tabpanel has both visible headings and no denial or service error", () => {
  const source = readFileSync(new URL("../src/AgentReviewerScreen.tsx", import.meta.url), "utf8");
  assert.match(source, /<nav role="tablist" aria-label="Agent sections"/);
  const releasesTab = source.match(/<button\s+id="agent-reviewer-tab-releases"[\s\S]*?>Releases<\/button>/)?.[0];
  assert.ok(releasesTab);
  assert.match(releasesTab, /role="tab"/);
  assert.match(releasesTab, /aria-selected=\{tab === "releases"\}/);
  assert.match(releasesTab, /aria-controls="agent-reviewer-panel-releases"/);
  assert.match(source, /id="agent-reviewer-panel-releases" role="tabpanel" aria-labelledby="agent-reviewer-tab-releases"/);
  assert.match(source, /id="agent-reviewer-panel-releases" role="tabpanel"[\s\S]*?<section aria-label="Agent releases"[^>]*>\s*<h2[^>]*>Manual releases<\/h2>\s*<h3[^>]*>Release history<\/h3>\s*\{releases\.map/);
  assert.doesNotMatch(source, /Agent service unavailable|<h[1-6][^>]*>Access denied<\/h[1-6]>/);
});

test("QA reviewer offers local synthetic quota in the shared panel without a quota request", () => {
  const reviewer = readFileSync(new URL("../src/AgentReviewerScreen.tsx", import.meta.url), "utf8");
  const quotaPanel = readFileSync(new URL("../src/CodexUsage.tsx", import.meta.url), "utf8");
  assert.match(reviewer, /Synthetic Codex Usage<\/button>/);
  assert.match(reviewer, /<QuotaPanel quota=\{displayedQuota\} error=\{quotaExample === "error" \? "Synthetic refresh error" : null\}/);
  assert.doesNotMatch(reviewer, /getCodexQuota|\/agent\/usage\/quota/);
  assert.match(quotaPanel, /export function QuotaPanel/);
  assert.match(reviewer, /reviewerTabs: ReviewerTab\[\] = \["cards", "releases", "synthetic-usage"\]/);
  for (const state of ["Current windows", "Over pace", "Two reported limits", "Unavailable", "Stale reading", "Collection failed", "Expired weekly window", "Loading", "Refresh error", "No windows"]) {
    assert.match(reviewer, new RegExp(state));
  }
  assert.match(reviewer, /syntheticCodexQuotaState\(fixtureNow/);
  assert.match(reviewer, /loading=\{quotaExample === "loading"\}/);
});
