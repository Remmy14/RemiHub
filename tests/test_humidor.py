"""Offline Humidor provider, chronology, and QA-boundary checks."""
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from fastapi import HTTPException

from backend.core.qa_isolation import qa_route_allowed
from backend.core.auth import AuthenticatedPrincipal, require_module_access
from backend.services import humidor_providers as providers
from backend.services import humidor_rules
from backend.services.humidor_labels import variant_label
from backend.models.humidor_models import SmokeInput


PROVIDER_SAMPLES = {
    "shelf_search": {
        "total": 205,
        "cigars": [{"slug": "padron-1964-anniversary", "brand": "Padrón", "line": "1964 Anniversary", "vitola": "Torpedo", "wrapper_shade": "Maduro"}]
    },
    "shelf_detail": {
        "slug": "padron-1964-anniversary", "brand": "Padrón", "line": "1964 Anniversary",
        "vitola": "Torpedo", "length_inches": 6, "ring_gauge": 52,
        "wrapper_leaf": "Habano", "wrapper_country": "Nicaragua", "wrapper_shade": "Maduro",
        "binder_country": "Nicaragua", "filler_countries": ["Nicaragua", "Honduras"],
        "origin_country": "Nicaragua", "strength": "Full", "flavour_tags": ["cocoa", "cedar"],
    },
    "elite_dropdown": {"results": [{"text": "Padrón 1964 Anniversary Maduro", "id": "padrón 1964 & more"}]},
    "elite_exact": "<table><thead><tr><th>Cigar</th><th>Wrapper</th><th>Binder</th><th>Color</th><th>Country</th><th>Filler</th><th>Length</th><th>Ring Gauge</th><th>Shape</th><th>Strength</th></tr></thead><tbody><tr><td><a href='/cigars/42/'>Padrón 1964 Anniversary Maduro</a></td><td>Habano</td><td>Nicaragua</td><td>Maduro</td><td>Nicaragua</td><td>Nicaragua, Honduras</td><td>6</td><td>52</td><td>Torpedo</td><td>Full</td></tr><tr><td><a href='/cigars/43/'>Padrón 1964 Anniversary Maduro</a></td><td>Connecticut</td><td>Nicaragua</td><td>Natural</td><td>Nicaragua</td><td>Nicaragua</td><td>5</td><td>50</td><td>Robusto</td><td>Medium</td></tr><tr><td><a href='/cigars/44/'>Other cigar</a></td><td>Habano</td><td></td><td></td><td></td><td></td><td></td><td></td><td></td></tr></tbody></table>",
}


class HumidorTests(unittest.TestCase):
    def test_synthetic_two_provider_search_and_failures_never_call_network(self):
        with patch.dict(os.environ, {"REMIHUB_QA_ISOLATED": "true"}), patch.object(providers.requests, "get", side_effect=AssertionError("network")):
            result = providers.search("Padron 1964")
            self.assertEqual([m["provider"] for m in result["matches"]], ["cigar_shelf", "elite"])
            self.assertTrue(all(m["simulated"] for m in result["matches"]))
            self.assertEqual(providers.search("shelf failure")["errors"], ["cigar_shelf"])
            self.assertEqual(len(providers.search("shelf failure")["matches"]), 1)
            self.assertEqual(providers.search("elite failure")["errors"], ["elite"])
            self.assertEqual(providers.search("provider failure")["matches"], [])
            self.assertEqual(providers.details("elite", "qa-1964", "Padrón 1964 Anniversary Series")["variants"][0]["provider"], "elite")

    def test_provider_parsers_with_fixtures(self):
        samples = PROVIDER_SAMPLES
        def fixture(url):
            if "dropdown-options" in url: return samples["elite_dropdown"]
            if "api/v1/cigars/" in url: return samples["shelf_detail"]
            return samples["shelf_search"]
        with patch.object(providers, "_json", side_effect=fixture):
            shelf_result = providers.shelf_search("Padrón & Co.")
            shelf = shelf_result["matches"][0]
            self.assertTrue(shelf_result["more"])
            self.assertEqual(shelf_result["total"], 205)
            self.assertEqual(shelf["source_id"], "padron-1964-anniversary")
            self.assertEqual(shelf["label"], "Padrón 1964 Anniversary Torpedo Maduro")
            details = providers.details("cigar_shelf", "padron-1964-anniversary")
            self.assertEqual(details["ring"], 52)
            self.assertEqual(details["length"], "6 in")
            self.assertEqual(details["wrapper"], "Habano Nicaragua Maduro")
            self.assertEqual(details["binder"], "Nicaragua")
            self.assertEqual(details["filler"], "Nicaragua, Honduras")
            self.assertEqual(details["origin"], "Nicaragua")
            self.assertEqual(details["flavors"], ["cocoa", "cedar"])
            self.assertEqual(providers.elite_search("Padron")[0]["source_id"], "padrón 1964 & more")
            with self.assertRaises(ValueError): providers.details("cigar_shelf", "wrong-slug")
        exact = samples["elite_exact"]
        variants = providers.elite_details_fixture(exact, "padrón 1964 & more", "Padrón 1964 Anniversary Maduro")
        self.assertEqual([v["source_id"] for v in variants], ["42", "43"])
        self.assertEqual(variants[0]["source_url"], "https://www.elitecigarlibrary.com/cigars/42/")
        self.assertEqual(variants[0]["wrapper"], "Habano Maduro")
        self.assertEqual(variants[0]["binder"], "Nicaragua")
        self.assertEqual(variants[1]["length"], "5 in")
        self.assertEqual(variants[1]["ring"], 50)
        self.assertEqual(variants[1]["vitola"], "Robusto")
        with patch.object(providers, "_text", return_value=exact) as fetch:
            self.assertEqual(len(providers.elite_details("padrón 1964 & more", "Padrón 1964 Anniversary Maduro")), 2)
            self.assertIn("cigar=padr%C3%B3n+1964+%26+more", fetch.call_args.args[0])
        with self.assertRaises(ValueError): providers.elite_details_fixture(exact, "padrón 1964 & more", "Wrong name")

    def test_fixture_combined_provider_search_and_partial_failure(self):
        samples = PROVIDER_SAMPLES
        def fixture(url):
            if "dropdown-options" in url: return samples["elite_dropdown"]
            return samples["shelf_search"]
        adapters = (("cigar_shelf", providers.shelf_search), ("elite", providers.elite_search))
        with patch.object(providers, "_json", side_effect=fixture):
            result = providers.search_sources("Padron 1964", adapters)
        self.assertEqual([item["provider"] for item in result["matches"]], ["cigar_shelf", "elite"])
        self.assertEqual(result["errors"], [])
        def shelf_failure(url):
            if "thecigarshelf" in url: raise ValueError("fixture failure")
            return samples["elite_dropdown"]
        with patch.object(providers, "_json", side_effect=shelf_failure):
            result = providers.search_sources("Padron 1964", adapters)
        self.assertEqual([item["provider"] for item in result["matches"]], ["elite"])
        self.assertEqual(result["errors"], ["cigar_shelf"])

    def test_full_provider_results_normalization_and_failures(self):
        dropdown = {"results": [{"id": f"lookup-{i}", "text": f"Padrón No. {i}"} for i in range(41)]}
        shelf = {"total": 230, "cigars": [{"slug": f"cigar-{i}", "brand": "Padrón", "line": "1964", "vitola": "Torpedo"} for i in range(200)]}
        urls = []
        def fixture(url):
            urls.append(url)
            return dropdown if "dropdown-options" in url else shelf
        adapters = (("cigar_shelf", providers.shelf_search), ("elite", providers.elite_search))
        with patch.object(providers, "_json", side_effect=fixture):
            combined = providers.search_sources("Padrón & 1964", adapters)
        self.assertEqual(len(combined["matches"]), 241)
        self.assertEqual(combined["more"]["cigar_shelf"], {"more": True, "total": 230, "returned": 200})
        self.assertTrue(any("q=Padron+%26+1964&limit=200" in url for url in urls))
        self.assertTrue(any("term=Padron+%26+1964" in url for url in urls))
        self.assertEqual(combined["matches"][-1]["display_text"], "Padrón No. 40")
        with patch.object(providers, "_json", side_effect=ValueError("offline")):
            unavailable = providers.search_sources("Padrón", adapters)
        self.assertEqual(unavailable["matches"], [])
        self.assertEqual(unavailable["errors"], ["cigar_shelf", "elite"])

    def test_shelf_encodes_selected_slug_and_rejects_returned_mismatch(self):
        slug = "padrón & 1964?"
        response = {**PROVIDER_SAMPLES["shelf_detail"], "slug": slug}
        with patch.object(providers, "_json", return_value=response) as fetch:
            selected = providers.details("cigar_shelf", slug)
        self.assertEqual(selected["source_id"], slug)
        self.assertIn("padr%C3%B3n%20%26%201964%3F", fetch.call_args.args[0])
        with patch.object(providers, "_json", return_value={**response, "slug": "other"}):
            with self.assertRaises(ValueError): providers.details("cigar_shelf", slug)

    def test_elite_rejects_mismatched_rows_and_preserves_blend(self):
        exact = PROVIDER_SAMPLES["elite_exact"]
        variants = providers.elite_details_fixture(exact, "lookup text & punctuation", "Padrón 1964 Anniversary Maduro")
        self.assertEqual(len(variants), 2)
        self.assertEqual(variants[0]["origin"], "Nicaragua")
        self.assertEqual(variants[0]["filler"], "Nicaragua, Honduras")
        self.assertEqual(variants[0]["strength"], "Full")
        self.assertNotEqual(variants[0]["display_label"], variants[1]["display_label"])
        with self.assertRaises(ValueError):
            providers.elite_details_fixture(exact.replace("/cigars/42/", "/wrong/"), "lookup", "Padrón 1964 Anniversary Maduro")
        with self.assertRaises(ValueError):
            providers.elite_details_fixture(exact.replace("<td>Full</td>", ""), "lookup", "Padrón 1964 Anniversary Maduro")

    def test_same_name_labels_distinguish_variants_without_repeated_brand(self):
        common = {"brand": "Padrón", "line": "1964 Anniversary", "name": "Padrón 1964 Anniversary Maduro"}
        torpedo = variant_label({**common, "vitola": "Torpedo", "length": "6 in", "ring": 52, "wrapper": "Habano Maduro"})
        robusto = variant_label({**common, "vitola": "Robusto", "length": "5 in", "ring": 50, "wrapper": "Connecticut"})
        self.assertEqual(torpedo, "Padrón 1964 Anniversary Maduro · Torpedo · 6 × 52 · Habano Maduro wrapper")
        self.assertEqual(robusto, "Padrón 1964 Anniversary Maduro · Robusto · 5 × 50 · Connecticut wrapper")

    def test_smoke_contract_rating_bounds(self):
        base = {"idempotency_key": "55555555-5555-4555-8555-555555555555",
                "placement_id": "33333333-3333-4333-8333-333333333333",
                "smoked_at": datetime.now(timezone.utc),
                **{key: 0 for key in ("appearance", "construction", "draw", "burn", "flavor", "overall_experience")}}
        self.assertEqual(SmokeInput(**base).flavor, 0)
        for invalid in (11, -0.5, 0.1):
            with self.assertRaises(ValueError): SmokeInput(**{**base, "flavor": invalid})
        with self.assertRaises(ValueError): SmokeInput(**{key: value for key, value in base.items() if key != "burn"})
        with self.assertRaises(ValueError): SmokeInput(**{**base, "rating": 8.5})
        with self.assertRaises(ValueError): SmokeInput(**{**base, "score": 100})

    def test_partial_and_full_splits_conserve_batch_and_historical_age(self):
        original = 5
        source = humidor_rules.stock_after(original, -2)
        destination = 2
        self.assertEqual(source + destination, original)
        self.assertEqual(humidor_rules.stock_after(source, -3), 0)
        with self.assertRaises(ValueError): humidor_rules.stock_after(0, -1)
        with self.assertRaises(ValueError): humidor_rules.stock_after(1, 0)
        acquired = datetime(2025, 10, 1, tzinfo=timezone.utc).date()
        self.assertEqual(humidor_rules.age_days(acquired, datetime(2025, 10, 2, tzinfo=timezone.utc)), 1)
        with self.assertRaises(ValueError): humidor_rules.age_days(acquired, datetime(2025, 9, 30, tzinfo=timezone.utc))

    def test_qa_only_local_humidor_paths(self):
        for method, path in (("GET", "/portal/humidor"), ("GET", "/humidor/catalog/search"),
                             ("GET", "/humidor/smokes/abc/photos/xyz/original"),
                             ("POST", "/humidor/smokes"), ("POST", "/humidor/inventory/transfer"),
                             ("DELETE", "/humidor/smokes/abc/photos/xyz")):
            self.assertTrue(qa_route_allowed(method, path), (method, path))
        self.assertFalse(qa_route_allowed("GET", "/humidor/../finance/verification"))

    def test_humidor_grant_is_required_for_members(self):
        check = require_module_access("humidor")
        base = ("user", "firebase-user", "qa@example.invalid", "QA", "member")
        with self.assertRaises(HTTPException) as denied:
            check(AuthenticatedPrincipal(*base, ()))
        self.assertEqual(denied.exception.status_code, 403)
        self.assertEqual(check(AuthenticatedPrincipal(*base, ("humidor",))).id, "user")


if __name__ == "__main__": unittest.main()
