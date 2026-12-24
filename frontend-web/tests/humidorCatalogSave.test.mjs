import assert from 'node:assert/strict';
import { test } from 'node:test';
import { catalogChoices, catalogSaveOutcome } from '../src/humidorState.ts';

const variant = (id, vitola, flavors = ['cedar']) => ({
  id, brand: 'Bahia Norte', line: 'Casa Blanca', name: 'Connecticut', vitola,
  flavors, total: id === 'lancero' ? 6 : 2, provider: 'cigar_shelf',
  source_id: `shelf-${id}`, source_url: `https://www.thecigarshelf.com/${id}`,
  source_license: 'CC BY 4.0', source_edited: false,
});

test('editing the searched Lancero updates only its ID and retains stock and source details', () => {
  const lancero = variant('lancero', 'Lancero');
  const robusto = variant('robusto', 'Robusto');
  const saved = { ...lancero, flavors: ['hazelnut'], source_edited: true };
  const outcome = catalogSaveOutcome(saved, lancero.id, 'casa blanca', [lancero, robusto], [lancero, robusto]);
  assert.equal(outcome.isEdit, true);
  assert.equal(outcome.visible, true);
  assert.deepEqual(outcome.cigars, [saved, robusto]);
  assert.deepEqual(outcome.localMatches, [saved, robusto]);
  assert.equal(outcome.cigars[0].total, 6);
  assert.equal(outcome.cigars[0].source_url, lancero.source_url);
  assert.equal(outcome.cigars[0].source_license, 'CC BY 4.0');
  assert.equal(outcome.cigars[0].source_edited, true);
  assert.deepEqual(catalogChoices(outcome.cigars, [saved]).map(c => c.id), ['lancero', 'robusto']);
});

test('editing beyond the first saved page preserves search and offers recovery when the name changes', () => {
  const original = variant('lancero', 'Lancero');
  const saved = { ...original, name: 'New blend', source_edited: true };
  const outcome = catalogSaveOutcome(saved, original.id, 'connecticut', [], [original]);
  assert.equal(outcome.isEdit, true);
  assert.equal(outcome.visible, false);
  assert.deepEqual(outcome.localMatches, [saved]);
  assert.deepEqual(catalogChoices(outcome.cigars, [saved]), [saved]);
});

test('creating a new variant remains an acquisition handoff; existing selection keeps its ID', () => {
  const saved = variant('new', 'Torpedo');
  const outcome = catalogSaveOutcome(saved, undefined, 'Bahia', [], []);
  assert.equal(outcome.isEdit, false);
  assert.equal(outcome.visible, true);
  assert.deepEqual(outcome.cigars, []);
  assert.deepEqual(outcome.localMatches, []);
  assert.equal(saved.id, 'new');
});
