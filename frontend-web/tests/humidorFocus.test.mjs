import assert from 'node:assert/strict';
import { test } from 'node:test';
import { closePlacementMenus, dismissPlacementMenuOnEscape, focusHumidorTarget, focusPlacementOrInventory, restoreHumidorFocus } from '../src/humidorFocus.ts';

function element(name = '', children = {}) {
  const attributes = new Map();
  const calls = [];
  return {
    dataset: { humFocus: name },
    isConnected: true,
    calls,
    matches: selector => selector === 'h1,h2' && Boolean(children.isHeading),
    querySelector: selector => selector === 'h1,h2' ? children.heading ?? null : children.button ?? null,
    hasAttribute: key => attributes.has(key),
    setAttribute: (key, value) => attributes.set(key, value),
    scrollIntoView: options => calls.push(['scroll', options.block]),
    focus: options => calls.push(['focus', options.preventScroll]),
    attributes,
  };
}

test('replacing an open editor with acquisition focuses the new heading and scrolls its context', () => {
  const editorHeading = element();
  const acquisitionHeading = element();
  const editor = element('editor', { heading: editorHeading });
  const acquisition = element('acquisition', { heading: acquisitionHeading });
  const root = { querySelectorAll: () => [editor, acquisition] };

  assert.equal(focusHumidorTarget(root, 'editor'), true);
  assert.equal(focusHumidorTarget(root, 'acquisition'), true);
  assert.deepEqual(acquisition.calls, [['scroll', 'start']]);
  assert.deepEqual(acquisitionHeading.calls, [['focus', true]]);
  assert.equal(acquisitionHeading.attributes.get('tabindex'), '-1');
  assert.deepEqual(editorHeading.calls, [['focus', true]]);
});

test('log editor focuses its h1 while preserving button fallback for other tasks', () => {
  const heading = element();
  const log = element('action-smoke', { heading });
  assert.equal(focusHumidorTarget({ querySelectorAll: () => [log] }, 'action-smoke'), true);
  assert.deepEqual(heading.calls, [['focus', true]]);
});

test('a tab handoff selects the visible view heading without touching form fields', () => {
  const heading = element();
  const view = element('history', { heading });
  assert.equal(focusHumidorTarget({ querySelectorAll: () => [view] }, 'history'), true);
  assert.deepEqual(heading.calls, [['focus', true]]);
  assert.deepEqual(view.calls, [['scroll', 'start']]);
});

test('batch inspection waits for asynchronous content and then focuses its exact batch control', () => {
  const root = { querySelectorAll: () => [] };
  assert.equal(focusHumidorTarget(root, 'batch-two'), false);
  const first = element('batch-one', { button: element() });
  const button = element();
  const second = element('batch-two', { button });
  root.querySelectorAll = () => [first, second];
  assert.equal(focusHumidorTarget(root, 'batch-two'), true);
  assert.deepEqual(button.calls, [['focus', true]]);
  assert.deepEqual(first.calls, []);
});

test('cancel returns to a connected trigger and falls back to the current tab if it disappeared', () => {
  const trigger = element();
  const tab = element();
  restoreHumidorFocus(trigger, tab);
  assert.deepEqual(trigger.calls, [['scroll', 'center'], ['focus', true]]);
  trigger.isConnected = false;
  restoreHumidorFocus(trigger, tab);
  assert.deepEqual(tab.calls, [['scroll', 'center'], ['focus', true]]);
});

test('opening another placement closes a stale popup and action selection closes every popup', () => {
  const first = { open: true };
  const split = { open: true };
  const root = { querySelectorAll: () => [first, split].filter(menu => menu.open) };
  closePlacementMenus(root, split);
  assert.equal(first.open, false);
  assert.equal(split.open, true);
  closePlacementMenus(root);
  assert.equal(split.open, false);
});

test('Escape closes an open menu and returns keyboard focus to its summary', () => {
  const trigger = element();
  const menu = { open: true, querySelector: () => trigger };
  const root = { querySelector: () => menu.open ? menu : null, querySelectorAll: () => menu.open ? [menu] : [] };
  const calls = [];
  const event = { key: 'Escape', preventDefault: () => calls.push('prevent'), stopPropagation: () => calls.push('stop') };
  assert.equal(dismissPlacementMenuOnEscape(root, event), true);
  assert.equal(menu.open, false);
  assert.deepEqual(calls, ['prevent', 'stop']);
  assert.deepEqual(trigger.calls, [['focus', true]]);
  assert.equal(dismissPlacementMenuOnEscape(root, event), false);
  assert.equal(dismissPlacementMenuOnEscape(root, { ...event, key: 'Enter' }), false);
});

test('cancel and saved split placement focus the exact visible More actions summary', () => {
  const first = element();
  first.dataset.humPlacementTrigger = 'placement-one';
  const split = element();
  split.dataset.humPlacementTrigger = 'placement-two';
  const inventory = element('inventory', { heading: element() });
  const root = { querySelectorAll: selector => selector === '[data-hum-placement-trigger]' ? [first, split] : [inventory] };
  assert.equal(focusPlacementOrInventory(root, 'placement-two'), true);
  assert.deepEqual(split.calls, [['scroll', 'center'], ['focus', true]]);
  assert.deepEqual(first.calls, []);
  assert.equal(focusPlacementOrInventory(root, 'placement-one'), true);
  assert.deepEqual(first.calls, [['scroll', 'center'], ['focus', true]]);
});

test('depletion focuses the visible Inventory heading when the placement disappears', () => {
  const heading = element();
  const inventory = element('inventory', { heading });
  const root = { querySelectorAll: selector => selector === '[data-hum-placement-trigger]' ? [] : [inventory] };
  assert.equal(focusPlacementOrInventory(root, 'depleted'), true);
  assert.deepEqual(heading.calls, [['focus', true]]);
});
