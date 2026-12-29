import assert from 'node:assert/strict';
import test from 'node:test';
import { parseCodexAlertThreshold } from '../src/codexQuotaAlertPresentation.ts';

test('accepts every whole percentage in the supported range, including reset boundaries', () => {
  for (let percent = 1; percent <= 100; percent++) {
    assert.equal(parseCodexAlertThreshold(String(percent)), percent);
  }
  assert.equal(parseCodexAlertThreshold('94'), 94);
  assert.equal(parseCodexAlertThreshold('95'), 95);
  assert.equal(parseCodexAlertThreshold('100'), 100);
});

test('rejects missing, fractional, nonnumeric, and out-of-range input', () => {
  for (const value of ['', '0', '101', '-1', '95.5', '95%', ' 95', '95 ', '1e2', '01', 'Infinity']) {
    assert.equal(parseCodexAlertThreshold(value), null, value);
  }
});
