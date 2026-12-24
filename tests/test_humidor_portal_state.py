"""Exercise the browser-independent Humidor retry and picker state with Node."""

from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node"), "Node is unavailable")
class HumidorPortalStateTests(unittest.TestCase):
    def run_node(self, source):
        result = subprocess.run(
            ["node", "--experimental-strip-types", "--input-type=module", "-e", source],
            cwd=ROOT, text=True, capture_output=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_pending_payload_survives_reload_and_is_owner_scoped(self):
        self.run_node("""
import assert from 'node:assert/strict';
import { readPending, savePending, clearPending } from './frontend-web/src/humidorState.ts';
const values = new Map();
const storage = { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: key => values.delete(key) };
const payload = { idempotency_key: 'same-uuid', placement_id: 'batch-placement', smoked_at: '2025-10-02T20:00:00Z', appearance: 8.5, construction: 8.5, draw: 8.5, burn: 8.5, flavor: 8.5, overall_experience: 8.5, tasting_notes: 'cedar', flavors: ['cedar'], other_notes: null };
savePending('user-a', payload, storage);
assert.deepEqual(readPending('user-a', storage).payload, payload);
assert.equal(readPending('user-b', storage), null);
const restoredAfterReload = readPending('user-a', storage).payload;
assert.equal(JSON.stringify(restoredAfterReload), JSON.stringify(payload));
clearPending('user-a', storage);
assert.equal(readPending('user-a', storage), null);
""")

    def test_search_local_variant_beyond_first_page_is_selectable(self):
        self.run_node("""
import assert from 'node:assert/strict';
import { catalogChoices } from './frontend-web/src/humidorState.ts';
const firstPage = Array.from({length: 200}, (_, i) => ({id: String(i), name: 'Variant ' + i}));
const local = [{id: '201', name: 'Saved variant beyond page'}];
const choices = catalogChoices(firstPage, local);
assert.equal(choices.length, 201);
assert.equal(choices.find(c => c.id === '201').name, 'Saved variant beyond page');
assert.equal(catalogChoices(firstPage, [firstPage[0]]).length, 200);
""")

    def test_more_than_twenty_local_matches_reach_last_page(self):
        self.run_node("""
import assert from 'node:assert/strict';
import { catalogChoices } from './frontend-web/src/humidorState.ts';
const matches = Array.from({length: 251}, (_, i) => ({id: String(i), brand: 'Same brand', vitola: String(i)}));
const choices = catalogChoices(catalogChoices(matches.slice(0, 20), matches.slice(20, 220)), matches.slice(220));
assert.equal(choices.length, 251);
assert.equal(choices.find(c => c.id === '250').vitola, '250');
""")

    def test_newly_saved_same_name_variant_is_selectable_after_provider_failure(self):
        self.run_node("""
import assert from 'node:assert/strict';
import { catalogChoices } from './frontend-web/src/humidorState.ts';
const firstPage = [{id: 'torpedo', brand: 'Padrón', name: 'Maduro', display_label: 'Padrón 1964 Anniversary Maduro · Torpedo · 6 × 52'}];
const saved = {id: 'robusto', brand: 'Padrón', name: 'Maduro', display_label: 'Padrón 1964 Anniversary Maduro · Robusto · 5 × 50'};
const providerMatches = []; // Lookup failed; local creation still succeeds.
const choices = catalogChoices(catalogChoices(firstPage, providerMatches), [saved]);
assert.equal(choices.length, 2);
assert.notEqual(choices[0].display_label, choices[1].display_label);
assert.equal(choices.find(c => c.id === 'robusto').display_label, saved.display_label);
""")

    def test_concise_identity_keeps_same_name_variants_distinct(self):
        self.run_node("""
import assert from 'node:assert/strict';
import { concise, shape } from './frontend-web/src/humidorState.ts';
const torpedo = {brand: 'Arroyo', line: 'Arroyo Reserve', name: 'Reserve Maduro', vitola: 'Torpedo', length: '6 in', ring: 52};
const robusto = {...torpedo, vitola: 'Robusto', length: '5 in', ring: 50};
assert.equal(concise(torpedo), 'Arroyo Reserve Maduro');
assert.equal(concise(robusto), concise(torpedo));
assert.notEqual(shape(torpedo), shape(robusto));
assert.match(shape(torpedo), /Torpedo.*52 ring/);
""")

    def test_initial_load_failure_shows_retry_before_any_success(self):
        self.run_node("""
import assert from 'node:assert/strict';
import { showLoadFailure } from './frontend-web/src/humidorState.ts';
assert.equal(showLoadFailure('unavailable', 'owner-a', 'owner-a'), true);
assert.equal(showLoadFailure('loading', 'owner-a', 'owner-a'), false);
assert.equal(showLoadFailure('unavailable', 'owner-a', 'owner-b'), false);
""")

    def test_grouped_inventory_and_pages_keep_distinct_variants(self):
        self.run_node("""
import assert from 'node:assert/strict';
import { appendUnique, groupPlacements } from './frontend-web/src/humidorState.ts';
const first = Array.from({length: 200}, (_, i) => ({id: String(i), cigar_id: 'same', variant_total: 206, quantity: 1}));
const older = Array.from({length: 6}, (_, i) => ({id: String(i + 200), cigar_id: 'same', variant_total: 206, quantity: 1}));
const other = {id: 'other', cigar_id: 'different', variant_total: 3, quantity: 3};
const combined = appendUnique(appendUnique(first, older), [older[0], other]);
assert.equal(combined.length, 207);
const groups = groupPlacements(combined);
assert.equal(groups.length, 2);
assert.equal(groups.find(g => g.cigarId === 'same').total, 206);
assert.equal(groups.find(g => g.cigarId === 'same').placements.length, 206);
assert.equal(groups.find(g => g.cigarId === 'different').total, 3);
""")

    def test_screen_wires_search_and_unavailable_retry(self):
        source = (ROOT / "frontend-web/src/HumidorScreen.tsx").read_text()
        self.assertIn("setLocalMatches(result.local)", source)
        self.assertIn("catalogChoices(cigars, localMatches)", source)
        self.assertIn("Use for acquisition", source)
        self.assertIn("openAcquisition(c.id)", source)
        self.assertIn("openAcquisition(saved.id, false)", source)
        self.assertIn("setCigarId(id)", source)
        self.assertIn("moveTo('acquisition', false)", source)
        self.assertIn("Humidor unavailable", source)
        self.assertIn('onClick={() => setRefresh(x => x + 1)}>Retry', source)
        self.assertIn("api.cigars(searchedQuery, offset)", source)
        self.assertIn("Load more saved variants", source)
        self.assertIn("setSavedVariant({ ...saved, total: saved.total ?? 0 })", source)
        self.assertIn("api.cigar(savedVariant.id)", source)
        self.assertIn("Load more placements", source)
        self.assertIn("Load more experiences", source)
        self.assertIn("Load more history", source)
        self.assertIn("[owner, refresh, openCigarId, openBatchId]", source)

    def test_qa_browser_proof_expects_rendered_provider_attribution(self):
        screen = (ROOT / "frontend-web/src/HumidorScreen.tsx").read_text()
        proof = (ROOT / "tests/qualification/humidor_browser_proof.py").read_text()
        self.assertIn("'The Cigar Shelf'", screen)
        self.assertIn("'Elite Cigar Library'", screen)
        self.assertIn('href="https://creativecommons.org/licenses/by/4.0/"', screen)
        self.assertIn("' · QA simulation'", screen)
        self.assertIn('get_by_text("The Cigar Shelf · CC BY 4.0 · QA simulation", exact=True)', proof)
        self.assertIn('get_by_text("Elite Cigar Library · QA simulation", exact=True)', proof)


if __name__ == "__main__":
    unittest.main()
