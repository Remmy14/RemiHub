import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { localSmokeTimestamp } from '../src/humidorDates.ts';
import { readPending, savePending } from '../src/humidorState.ts';

process.env.TZ = 'America/New_York';

test('evening smoke keeps December 23 and the October 23 batch age of 61 days', () => {
  const selected = '2026-12-23T19:05';
  const wire = localSmokeTimestamp(selected);
  assert.equal(wire, '2026-12-23T19:05:00-05:00');
  assert.equal(new Date(wire).toISOString(), '2026-12-24T00:05:00.000Z');
  assert.equal(new Date(wire).getTime(), new Date(selected).getTime());
  const smokingDay = wire.slice(0, 10);
  const age = (Date.parse(`${smokingDay}T00:00:00Z`) - Date.parse('2026-10-23T00:00:00Z')) / 86_400_000;
  assert.equal(age, 61);
});

test('daytime and summer smoke use the offset on the selected date', () => {
  assert.equal(localSmokeTimestamp('2026-12-23T09:05'), '2026-12-23T09:05:00-05:00');
  const summer = localSmokeTimestamp('2026-07-23T19:05');
  assert.equal(summer, '2026-07-23T19:05:00-04:00');
  assert.equal(new Date(summer).toISOString(), '2026-07-23T23:05:00.000Z');
  assert.equal(new Date(summer).getTime(), new Date('2026-07-23T19:05').getTime());
});

test('nonexistent local times are rejected instead of silently moving the selection', () => {
  assert.throws(() => localSmokeTimestamp('2026-03-08T02:30'), /valid local date and time/);
  assert.throws(() => localSmokeTimestamp('2026-02-30T19:05'), /valid local date and time/);
});

test('pending replay keeps the exact original body for older UTC and new offset timestamps', () => {
  const values = new Map();
  const storage = {
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
  };
  for (const smoked_at of ['2026-12-24T00:05:00.000Z', '2026-12-23T19:05:00-05:00']) {
    const payload = { idempotency_key: 'same-uuid', placement_id: 'same-placement', smoked_at, appearance: 8.5, construction: 8.5, draw: 8.5, burn: 8.5, flavor: 8.5, overall_experience: 8.5, tasting_notes: 'cedar', flavors: ['cedar'], other_notes: null };
    savePending('owner-a', payload, storage);
    const stored = values.get('remihub:humidor:pending-smoke:owner-a');
    assert.equal(readPending('owner-b', storage), null);
    const restored = readPending('owner-a', storage)?.payload;
    assert.deepEqual(restored, payload);
    assert.equal(JSON.stringify(restored), stored);
  }
  const screen = readFileSync(new URL('../src/HumidorScreen.tsx', import.meta.url), 'utf8');
  assert.match(screen, /smokedAt = localSmokeTimestamp\(actionDate\)/);
  assert.match(screen, /smoked_at: smokedAt/);
  assert.match(screen, /submitSmoke\(pendingSmoke\.payload\)/);
  assert.match(screen, /const result = await api\.smoke\(payload\)/);
});
