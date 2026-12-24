import assert from 'node:assert/strict';
import { test } from 'node:test';
import { completeRatings, completedCount, contribution, emptyRatings, ratingTotal, validRating } from '../src/humidorRatings.ts';

test('six explicit half-step ratings distinguish zero from incomplete', () => {
  const empty = emptyRatings();
  assert.equal(completeRatings(empty), false);
  assert.equal(completedCount(empty), 0);
  const zero = Object.fromEntries(Object.keys(empty).map(key => [key, 0]));
  assert.equal(completeRatings(zero), true);
  assert.equal(completedCount(zero), 6);
  assert.equal(ratingTotal(zero), 0);
  assert.equal(validRating(0.1), false);
  assert.equal(validRating(10.5), false);
});

test('fractional weighted totals retain quarter points without intermediate rounding', () => {
  const ratings = { appearance: 8.5, construction: 8, draw: 9, burn: 7.5, flavor: 9, overall_experience: 8.5 };
  assert.equal(completeRatings(ratings), true);
  assert.equal(contribution(7.5, 15), 11.25);
  assert.equal(ratingTotal(ratings), 85.25);
  assert.equal(ratingTotal(Object.fromEntries(Object.keys(ratings).map(key => [key, 10]))), 100);
});
