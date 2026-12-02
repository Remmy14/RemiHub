import assert from "node:assert/strict";
import test from "node:test";
import { participantsChanged, saveExistingChallenge } from "../src/fitnessChallengeSave.ts";

test("participant selection compares sets, ignoring order and duplicates", () => {
  assert.equal(participantsChanged(["a", "b"], ["b", "a", "a"]), false);
  assert.equal(participantsChanged(["a", "b"], ["a", "c"]), true);
});

test("editing details without participant changes sends only PATCH", async () => {
  const calls = [];
  const result = await saveExistingChallenge("challenge", { name: "Updated" }, ["b", "a"], ["a", "b"],
    async () => { calls.push("patch"); return { name: "Updated" }; },
    async () => { calls.push("put"); });
  assert.deepEqual(calls, ["patch"]);
  assert.deepEqual(result, { details: { name: "Updated" }, participantsFailed: false, participantsError: null });
});

test("participant failure exposes persisted PATCH result for UI recovery", async () => {
  const calls = [];
  const result = await saveExistingChallenge("challenge", { name: "Updated" }, ["b"], ["a"],
    async () => { calls.push("patch"); return { name: "Updated" }; },
    async () => { calls.push("put"); throw Error("participant update failed"); });
  assert.deepEqual(calls, ["patch", "put"]);
  assert.equal(result.details.name, "Updated");
  assert.equal(result.participantsFailed, true);
  assert.match(String(result.participantsError), /participant update failed/);
});
