import assert from "node:assert/strict";
import test from "node:test";
import {
  isLatestManualReleaseRequest,
  nextManualReleaseRequest,
  prependManualRelease,
  replaceManualRelease,
  selectedManualRelease,
} from "../src/manualReleaseState.ts";

test("selected release is unavailable until detail matches the selected identity", () => {
  const older = { id: "release-old", state: "awaiting_production_authorization" };
  const newer = { id: "release-new", state: "validation_queued" };
  assert.equal(selectedManualRelease("release-new", older), null);
  assert.equal(selectedManualRelease("release-new", null), null);
  assert.equal(selectedManualRelease("release-new", newer), newer);
  assert.equal(selectedManualRelease(null, older), null);
});

test("newer reads invalidate an earlier poll or selection response", () => {
  const sequence = { current: 0 };
  const oldPoll = nextManualReleaseRequest(sequence);
  const postMutationRefresh = nextManualReleaseRequest(sequence);
  assert.equal(isLatestManualReleaseRequest(sequence, oldPoll), false);
  assert.equal(isLatestManualReleaseRequest(sequence, postMutationRefresh), true);
});

test("accepted submission is immediately represented once in visible history", () => {
  const old = { id: "release-old", state: "qa_ready" };
  const accepted = { id: "release-new", state: "validation_queued" };
  assert.deepEqual(prependManualRelease([old], accepted), [accepted, old]);
  assert.deepEqual(prependManualRelease([accepted, old], accepted), [accepted, old]);
});

test("mutation response replaces its matching history row without duplicating it", () => {
  const queued = { id: "release-a", state: "qa_queued" };
  const ready = { id: "release-a", state: "qa_ready" };
  const other = { id: "release-b", state: "validation_queued" };
  assert.deepEqual(replaceManualRelease([queued, other], ready), [ready, other]);
  assert.deepEqual(replaceManualRelease([other], ready), [ready, other]);
});

test("Manual Releases renders and calls only backend-eligible lifecycle actions", async () => {
  const fs = await import("node:fs/promises");
  const ui = await fs.readFile(new URL("../src/ManualReleases.tsx", import.meta.url), "utf8");
  const api = await fs.readFile(new URL("../src/api/agentApi.ts", import.meta.url), "utf8");
  assert.match(ui, /current\.allowed_actions\?\.includes\("cancel"\)/);
  assert.match(ui, /current\.allowed_actions\?\.includes\("retry"\)/);
  assert.match(ui, /current\.allowed_actions\?\.includes\("authorize-production"\)/);
  assert.match(ui, /Withdraw release/);
  assert.match(api, /\/agent\/releases\/\$\{encodeURIComponent\(id\)\}\/cancel/);
  assert.match(api, /candidate_digest: candidateDigest, notes/);
});
