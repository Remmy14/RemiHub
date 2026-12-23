import assert from 'node:assert/strict';
import test from 'node:test';
import { accountStatusLabel, grantOptions, lastLoginLabel, replacementGrants } from '../src/userManagementPresentation.ts';

test('last-login status distinguishes never and invalid timestamps', () => {
  assert.equal(accountStatusLabel(true), 'Active');
  assert.equal(accountStatusLabel(false), 'Inactive');
  assert.equal(lastLoginLabel(null), 'Never');
  assert.equal(lastLoginLabel('not-a-date'), 'Unknown');
  assert.notEqual(lastLoginLabel('2026-01-02T00:00:00Z'), 'Never');
});

test('grant options retain an existing unfamiliar grant for explicit removal', () => {
  const options = grantOptions(['fitness', 'future_module']);
  assert.equal(options.filter((option) => option.key === 'fitness').length, 1);
  assert.ok(options.some((option) => option.key === 'future_module'));
  assert.ok(options.some((option) => option.key === 'christmas'));
  assert.deepEqual(options.map((option) => option.label),
    [...options.map((option) => option.label)].sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' })));
  assert.deepEqual(replacementGrants([]), []);
  assert.deepEqual(replacementGrants(['plex', 'fitness', 'plex']), ['fitness', 'plex']);
});

test('Humidor grant can be selected and revoked without changing other grants', () => {
  assert.equal(grantOptions(['fitness']).filter(option => option.key === 'humidor').length, 1);
  const selected = replacementGrants(['fitness', 'plex', 'humidor']);
  assert.deepEqual(selected, ['fitness', 'humidor', 'plex']);
  assert.deepEqual(replacementGrants(selected.filter(key => key !== 'humidor')), ['fitness', 'plex']);
});
