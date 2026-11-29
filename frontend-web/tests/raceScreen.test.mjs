import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { compileFunction } from 'node:vm';
import { buildSync } from 'esbuild';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

// Bundle the actual TSX and its local helper in memory. Only React remains external;
// no dev server, hostname lookup, watcher, or generated file is needed.
const screenFile = fileURLToPath(new URL('../src/RaceScreen.tsx', import.meta.url));
const bundled = buildSync({
  entryPoints: [screenFile],
  bundle: true,
  platform: 'node',
  format: 'cjs',
  jsx: 'automatic',
  external: ['react', 'react/*'],
  write: false,
}).outputFiles[0].text;
const screenModule = { exports: {} };
compileFunction(bundled, ['require', 'module', 'exports'], { filename: screenFile })(
  createRequire(screenFile), screenModule, screenModule.exports,
);
const { RaceStandings } = screenModule.exports;

const driver = (name, number, position, starting_position) => ({
  name, number, position, starting_position,
});
const entry = (name, original_average_position, average_position, drivers = []) => ({
  name, original_average_position, average_position, drivers,
});
const render = (status, standings) =>
  renderToStaticMarkup(React.createElement(RaceStandings, { standings, raceStatus: status }));
const text = (markup) => markup.replace(/<[^>]*>/g, '');

test('completed pool 38 renders the accepted comparisons and preserves cards and driver movement', () => {
  const markup = render('RACE_COMPLETED', [
    entry('Danielle', 11.67, 8, [
      driver('Scott McLaughlin', '3', 3, 9), driver('Winning Driver', '6', 1, 2),
    ]),
    entry('Hadley', 18.67, 10.67, [driver('Even Driver', '4', 4, 4)]),
    entry('Papa Chris', 16.33, 13, [driver('Falling Driver', '5', 10, 3)]),
    entry('Granny', 10, 14.33),
  ]);
  const content = text(markup);

  assert.match(content, /Average position · Lower is better/);
  for (const pair of ['11.67→FINAL AVG8.00↑ 3.67 better',
    '18.67→FINAL AVG10.67↑ 8.00 better',
    '16.33→FINAL AVG13.00↑ 3.33 better',
    '10.00→FINAL AVG14.33↓ 4.33 worse']) {
    assert.ok(content.includes(pair), pair);
  }
  assert.equal((content.match(/DRAFT AVG/g) ?? []).length, 4);
  assert.equal((content.match(/FINAL AVG/g) ?? []).length, 4);
  assert.ok(content.includes('3 - #3 Scott McLaughlin (+6)'));
  assert.ok(content.includes('4 - #4 Even Driver (0)'));
  assert.ok(content.includes('10 - #5 Falling Driver (-7)'));
  assert.match(markup, /bg-yellow-100 border-yellow-300/);
  assert.match(markup, /bg-white border-gray-200/);
  assert.doesNotMatch(markup, /rounded-full/);
  assert.doesNotMatch(content, /Original Avg|Avg Pos:/);
});

test('all non-completed states render only the existing average badge even with a baseline', () => {
  const standing = entry('Alex Family', 11.67, 8, [driver('Scott McLaughlin', '3', 3, 9)]);
  for (const status of ['RACE_ACTIVE', 'PRE_RACE', 'NOT_INITIALIZED', 'DRAFT_READY',
    'DRAFT_ACTIVE', 'UNKNOWN', null, undefined]) {
    const markup = render(status, [standing]);
    const content = text(markup);
    assert.ok(content.includes('Avg Pos: 8.00'), String(status));
    assert.ok(content.includes('3 - #3 Scott McLaughlin (+6)'), String(status));
    assert.match(markup, /bg-blue-100 text-blue-800 px-2 py-1 rounded-full/);
    assert.doesNotMatch(content, /DRAFT AVG|FINAL AVG|Original Avg|better|worse|No change|Lower is better|[↑↓→]/);
  }
});

test('completed missing or invalid comparison data keeps a single average badge', () => {
  const markup = render('RACE_COMPLETED', [
    entry('No Baseline', null, 12.5),
    entry('Invalid Baseline', Infinity, 7),
    entry('Invalid Final', 10, NaN),
  ]);
  const content = text(markup);
  assert.ok(content.includes('Avg Pos: 12.50'));
  assert.ok(content.includes('Avg Pos: 7.00'));
  assert.ok(content.includes('Avg Pos: NaN'));
  assert.doesNotMatch(content, /DRAFT AVG|FINAL AVG|Original Avg|better|worse|No change|Lower is better|[↑↓→]/);
});

test('equal displayed averages show a neutral change and long names can wrap on mobile', () => {
  const markup = render('RACE_COMPLETED', [entry(
    'Alex Family With An Extraordinarily Long Participant Name', 1.004, 1.003,
  )]);
  const content = text(markup);
  assert.match(content, /Average position · Lower is better/);
  assert.ok(content.includes('1.00→FINAL AVG1.00No change'));
  assert.match(markup, /class="text-xs font-medium text-gray-500">No change<\/div>/);
  assert.doesNotMatch(markup, /class="text-xs font-medium text-(?:green|red)-700"/);
  assert.doesNotMatch(content, /-0\.00|[↑↓]|\d+\.\d{2} (?:better|worse)/);
  assert.match(markup, /flex flex-wrap justify-between items-start/);
  assert.match(markup, /min-w-0 break-words/);
  assert.match(markup, /w-full sm:w-auto max-w-full min-w-0/);
  assert.match(markup, /flex flex-wrap items-center/);
});
