import assert from "node:assert/strict";
import test from "node:test";
import {
  chronologicalReleaseEvents,
  releaseEventSummary,
  releaseStages,
  releaseTone,
} from "../src/manualReleasePresentation.ts";

function release(state, overrides = {}) {
  return {
    state,
    validation_evidence: null, qa_evidence: null, review_evidence: null,
    production_evidence: null, github_sync_evidence: null,
    authorizations: [], ...overrides,
  };
}

test("lifecycle follows actual state and does not claim missing GitHub sync evidence", () => {
  const stages = releaseStages(release("awaiting_production_authorization", {
    qa_evidence: { status: "succeeded" },
  }));
  assert.deepEqual(stages.map((stage) => stage.status),
    ["succeeded", "succeeded", "succeeded", "active", "pending", "pending"]);
  const completed = releaseStages(release("completed"));
  assert.equal(completed[4].status, "succeeded");
  assert.equal(completed[5].status, "pending");
});

test("review findings and failure reasons remain readable while evidence stays intact", () => {
  const evidence = {
    status: "failed",
    started_at: "2026-01-01T00:00:00Z",
    completed_at: "2026-01-01T00:01:30Z",
    failure: { message: "Reviewer unavailable" },
    findings: [{ summary: "Check mobile layout" }],
  };
  const stage = releaseStages(release("review_failed", { review_evidence: evidence }))[2];
  assert.equal(stage.status, "failed");
  assert.equal(stage.duration, "1m 30s");
  assert.equal(stage.failure, "Reviewer unavailable");
  assert.deepEqual(stage.findings, ["Check mobile layout"]);
  assert.equal(evidence.failure.message, "Reviewer unavailable");
});

test("retry state takes precedence over an earlier failed attempt", () => {
  const stages = releaseStages(release("qa_queued", {
    validation_evidence: { status: "failed", failure: { message: "Previous attempt" } },
  }));
  assert.equal(stages[0].status, "succeeded");
  assert.equal(stages[1].status, "active");
  assert.equal(releaseStages(release("reviewing", {
    review_evidence: { status: "failed", failure: { message: "Previous attempt" } },
  }))[2].status, "active");
  assert.equal(releaseTone("validation_failed"), "danger");
});

test("events sort chronologically and preserve original records", () => {
  const later = { id: 2, created_at: "2026-01-02T00:00:00Z", payload: { message: "Deployed" } };
  const earlier = { id: 1, created_at: "2026-01-01T00:00:00Z", payload: { reason: "Submitted" } };
  assert.deepEqual(chronologicalReleaseEvents([later, earlier]), [earlier, later]);
  assert.equal(releaseEventSummary(earlier), "Submitted");
});
