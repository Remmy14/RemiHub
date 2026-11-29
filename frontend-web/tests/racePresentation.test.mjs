import assert from 'node:assert/strict';
import test from 'node:test';
import { averageComparison, positionMovement } from '../src/racePresentation.ts';

test('driver movement follows starting position minus finishing position', () => {
  assert.equal(positionMovement(12, 3), ' (+9)');
  assert.equal(positionMovement(3, 3), ' (0)');
  assert.equal(positionMovement(3, 12), ' (-9)');
  assert.equal(positionMovement(null, 3), '');
});

test('comparison requires completed status and finite averages', () => {
  for (const status of ['RACE_ACTIVE', 'PRE_RACE', 'NOT_INITIALIZED', 'DRAFT_READY', 'DRAFT_ACTIVE', 'UNKNOWN', null, undefined]) {
    assert.equal(averageComparison(status, 11.67, 8), null, String(status));
  }
  for (const original of [null, undefined, NaN, Infinity, -Infinity, -1]) {
    assert.equal(averageComparison('RACE_COMPLETED', original, 8), null);
  }
  for (const final of [null, undefined, NaN, Infinity, -Infinity, -1]) {
    assert.equal(averageComparison('RACE_COMPLETED', 11.67, final), null);
  }
  assert.equal(averageComparison('RACE_COMPLETED', 0, 0)?.direction, 'equal');
});

test('lower final position is better and changes use displayed precision', () => {
  assert.deepEqual(averageComparison('RACE_COMPLETED', 11.67, 8), {
    draft: '11.67', final: '8.00', change: '3.67', direction: 'better',
  });
  assert.deepEqual(averageComparison('RACE_COMPLETED', 10, 14.33), {
    draft: '10.00', final: '14.33', change: '4.33', direction: 'worse',
  });
  assert.deepEqual(averageComparison('RACE_COMPLETED', 1.004, 1.003), {
    draft: '1.00', final: '1.00', change: '0.00', direction: 'equal',
  });
  assert.deepEqual(averageComparison('RACE_COMPLETED', -0, 0), {
    draft: '0.00', final: '0.00', change: '0.00', direction: 'equal',
  });
});
