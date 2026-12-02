import assert from "node:assert/strict";
import test from "node:test";
import { durationParts, durationSeconds, formatDuration, formatPace } from "../src/fitnessChallengeDuration.ts";

test("duration round trips exact seconds for new and historical activities", () => {
  for (const value of [1, 59, 60, 3723, 864000]) {
    assert.equal(durationSeconds(...durationParts(value)), value);
  }
  assert.deepEqual(durationParts(null), ["", "", ""]);
  assert.equal(durationSeconds("", "", ""), null);
  assert.equal(durationSeconds("", "", "7"), 7);
  assert.equal(formatDuration(3723), "1:02:03");
  assert.equal(formatDuration(600), "10:00");
});

test("duration rejects zero, fractions, oversized values and invalid components", () => {
  for (const parts of [["0", "0", "0"], ["", "60", ""], ["", "", "60"],
    ["1.5", "", ""], ["240", "0", "1"], ["-1", "", ""]]) {
    assert.throws(() => durationSeconds(...parts));
  }
});

test("pace is rounded to whole seconds per mile only for distance activities with duration", () => {
  assert.equal(formatPace(3723, 5), "12:25 /mi");
  assert.equal(formatPace(600, 1.25), "8:00 /mi");
  assert.equal(formatPace(59, 2), "0:30 /mi");
  assert.equal(formatPace(null, 1), null);
  assert.equal(formatPace(600, null), null);
  assert.equal(formatPace(600, 0), null);
});
