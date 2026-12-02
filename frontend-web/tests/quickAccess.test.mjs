import assert from 'node:assert/strict';
import test from 'node:test';
import { moveShortcut, visibleShortcuts } from '../src/quickAccess.ts';

const available = [
  { id: 'race_day', name: 'Race Day' },
  { id: 'finance', name: 'Finance' },
  { id: 'fitness', name: 'Fitness' },
];

test('defaults use only accessible modules, while an empty saved choice stays empty', () => {
  assert.deepEqual(visibleShortcuts(available, null).map((module) => module.id),
    ['race_day', 'finance', 'fitness']);
  assert.deepEqual(visibleShortcuts(available, []), []);
});

test('saved order is retained and revoked modules disappear', () => {
  assert.deepEqual(visibleShortcuts(available, ['fitness', 'plex', 'finance']).map((module) => module.id),
    ['fitness', 'finance']);
  assert.deepEqual(visibleShortcuts(available, ['finance', 'fitness', 'race_day', 'plex', 'x', 'y', 'z']).length, 3);
  assert.deepEqual(moveShortcut(['finance', 'fitness', 'race_day'], 1, -1),
    ['fitness', 'finance', 'race_day']);
});
