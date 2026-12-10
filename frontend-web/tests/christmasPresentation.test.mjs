import assert from 'node:assert/strict';
import test from 'node:test';
import { budgetPercent, filterGifts, money, safeProductLink, shoppingLabels } from '../src/christmasPresentation.ts';

test('Christmas money distinguishes unknown prices from free gifts', () => {
  assert.equal(money(null), 'Price missing');
  assert.equal(money('0.00'), '$0.00');
  assert.equal(money('-5.25'), '-$5.25');
});

test('projected utilization uses projected spending and handles zero budgets', () => {
  assert.equal(budgetPercent({ budget: '20.00', projected_spending: '5.00' }), 25);
  assert.equal(budgetPercent({ budget: '0.00', projected_spending: '0.00' }), 0);
  assert.equal(budgetPercent({ budget: '0.00', projected_spending: '1.00' }), 100);
  assert.equal(budgetPercent({ budget: '10.00', projected_spending: '12.00' }), 100);
});

test('shopping filters combine recipient, giver, status, and text', () => {
  const gifts = [
    { id: '1', name: 'Skates', recipient_id: 'child', recipient_name: 'Ava', giver_name: 'Mom/Dad', retailer: 'Shop', status: 'Idea' },
    { id: '2', name: 'Book', recipient_id: 'child', recipient_name: 'Ava', giver_name: 'Big Guy', retailer: 'Store', status: 'Delivered' },
    { id: '3', name: 'Scarf', recipient_id: 'adult', recipient_name: 'Sam', giver_name: 'Mom/Dad', retailer: 'Shop', status: 'Idea' },
  ];
  assert.deepEqual(filterGifts(gifts, 'SKA', 'child', 'Mom/Dad', 'Idea').map((gift) => gift.id), ['1']);
  assert.deepEqual(filterGifts(gifts, 'store', '', '', 'Delivered').map((gift) => gift.id), ['2']);
  assert.equal(shoppingLabels.Purchased, 'Awaiting delivery');
  assert.equal(shoppingLabels.Delivered, 'Awaiting wrapping');
});

test('shopping in another year shows gifts after year-specific filters reset', () => {
  const nextYearGifts = [
    { id: 'new', name: 'Puzzle', recipient_id: 'next-year-recipient', recipient_name: 'Ava', giver_name: 'Family', retailer: 'Shop', status: 'Idea' },
  ];
  assert.deepEqual(filterGifts(nextYearGifts, '', 'prior-year-recipient', 'Big Guy', ''), []);
  assert.deepEqual(filterGifts(nextYearGifts, '', '', '', '').map((gift) => gift.id), ['new']);
});

test('product links allow only HTTP and HTTPS', () => {
  assert.equal(safeProductLink('https://example.com/gift'), 'https://example.com/gift');
  assert.equal(safeProductLink('javascript:alert(1)'), null);
  assert.equal(safeProductLink('data:text/html,test'), null);
  assert.equal(safeProductLink('not a link'), null);
});
