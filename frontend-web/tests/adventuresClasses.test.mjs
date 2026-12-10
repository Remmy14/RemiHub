import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const screen = readFileSync(new URL('../src/AdventuresScreen.tsx', import.meta.url), 'utf8');
const styles = readFileSync(new URL('../src/AdventuresScreen.css', import.meta.url), 'utf8');

test('Adventures classes use the full prefix and have matching CSS selectors', () => {
  assert.doesNotMatch(screen, /\bad-[a-z][\w-]*/i);
  assert.doesNotMatch(styles, /\.ad-[a-z][\w-]*/i);

  const classes = new Set(screen.match(/\badventures-[a-z][\w-]*/g) ?? []);
  const selectors = new Set(
    (styles.match(/\.adventures-[a-z][\w-]*/g) ?? []).map((selector) => selector.slice(1)),
  );
  assert.ok(classes.size > 0);
  assert.deepEqual([...classes].sort(), [...selectors].sort());
});
