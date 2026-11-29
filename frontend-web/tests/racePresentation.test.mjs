import assert from 'node:assert/strict';
import test from 'node:test';
import { positionMovement, showOriginalAverage } from '../src/racePresentation.ts';

test('driver movement follows starting position minus finishing position', () => {
  assert.equal(positionMovement(12, 3), ' (+9)');
  assert.equal(positionMovement(3, 3), ' (0)');
  assert.equal(positionMovement(3, 12), ' (-9)');
  assert.equal(positionMovement(null, 3), '');
});

test('original average appears only for completed races with a saved baseline', () => {
  assert.equal(showOriginalAverage('RACE_COMPLETED', 0), true);
  assert.equal(showOriginalAverage('RACE_COMPLETED', null), false);
  assert.equal(showOriginalAverage('RACE_ACTIVE', 9), false);
});
