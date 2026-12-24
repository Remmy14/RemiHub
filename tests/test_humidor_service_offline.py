"""Exercise stock and retry paths without connecting to a database."""
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import importlib.util
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import patch
from uuid import uuid4
import psycopg2.errors  # Initialize psycopg2's SQLSTATE exception registry for later app imports.
from psycopg2.extensions import adapt
from fastapi import HTTPException
from backend.core.auth import AuthenticatedPrincipal


def offline_service():
    database = ModuleType("backend.database.database")
    database.get_db_conn = lambda: None
    database.put_db_conn = lambda _conn: None
    path = Path(__file__).parents[1] / "backend" / "services" / "humidor_service.py"
    spec = importlib.util.spec_from_file_location("offline_humidor_service", path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"backend.database.database": database}):
        spec.loader.exec_module(module)
    return module


service = offline_service()


def offline_router():
    path = Path(__file__).parents[1] / "backend" / "routers" / "humidor.py"
    spec = importlib.util.spec_from_file_location("offline_humidor_router", path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"backend.services.humidor_service": service}):
        spec.loader.exec_module(module)
    return module


router = offline_router()


class MemoryCursor:
    def __init__(self):
        self.user = str(uuid4())
        self.cigar = {"id": uuid4(), "user_id": self.user, "brand": "Padrón", "line": "1964", "name": "Maduro",
                      "vitola": None, "length": None, "ring": 52, "wrapper": None, "binder": None, "filler": None,
                      "origin": None, "strength": None, "flavors": []}
        self.batch = {"id": uuid4(), "user_id": self.user, "cigar_id": self.cigar["id"], "original_count": 5,
                      "acquired_on": date(2025, 10, 1)}
        self.location = {"id": uuid4(), "user_id": self.user, "archived_at": None}
        self.destination = {"id": uuid4(), "user_id": self.user, "archived_at": None}
        self.at = datetime.now(timezone.utc) - timedelta(days=1)
        self.placements = {uuid4(): {"id": None, "user_id": self.user, "batch_id": self.batch["id"],
                                    "location_id": self.location["id"], "quantity": 5, "placed_at": self.at,
                                    "closed_at": None}}
        first = next(iter(self.placements))
        self.placements[first]["id"] = first
        self.smokes = {}
        self.photo = {"id": uuid4(), "smoke_id": uuid4(), "user_id": self.user,
                      "image_bytes": memoryview(b"original"), "thumbnail_bytes": memoryview(b"thumb")}
        self.events = []
        self.result = None
        self.rows = []

    @property
    def first(self): return next(iter(self.placements))

    def execute(self, sql, args=()):
        if sql.startswith("SELECT pg_advisory_xact_lock"):
            self.result = None
        elif "FROM public.humidor_smokes WHERE user_id" in sql:
            self.result = self.smokes.get((str(args[0]), str(args[1])))
        elif "FROM public.humidor_placements WHERE user_id" in sql:
            self.result = self.placements.get(args[1]) if str(args[0]) == self.user else None
        elif "SELECT p.*,l.name AS location_name FROM public.humidor_placements" in sql:
            self.rows = [{**p, "location_name": "Home"} for p in self.placements.values() if str(args[0]) == self.user and p["batch_id"] == args[1]]
        elif "max(occurred_at) AS at" in sql:
            self.result = {"at": self.placements[args[1]]["placed_at"]}
        elif "FROM public.humidor_batches WHERE user_id" in sql:
            self.result = self.batch if str(args[0]) == self.user and args[1] == self.batch["id"] else None
        elif "FROM public.humidor_cigars WHERE user_id" in sql:
            self.result = self.cigar if str(args[0]) == self.user and args[1] == self.cigar["id"] else None
        elif "FROM public.humidor_photos WHERE user_id" in sql:
            self.result = self.photo if str(args[0]) == self.user and args[1] == self.photo["smoke_id"] and args[2] == self.photo["id"] else None
        elif "FROM public.humidor_locations WHERE user_id" in sql:
            self.result = next((loc for loc in (self.location, self.destination) if str(args[0]) == self.user and args[1] == loc["id"]), None)
        elif sql.startswith("INSERT INTO public.humidor_placements"):
            ident = uuid4()
            self.placements[ident] = {"id": ident, "user_id": args[0], "batch_id": args[1], "location_id": args[2],
                                      "quantity": args[3], "placed_at": args[4], "closed_at": None}
            self.result = self.placements[ident]
        elif sql.startswith("UPDATE public.humidor_placements SET quantity=%s"):
            self.placements[args[4]]["quantity"] = args[0]
            self.result = None
        elif sql.startswith("UPDATE public.humidor_placements SET quantity=quantity-1"):
            self.placements[args[2]]["quantity"] -= 1
            self.result = None
        elif sql.startswith("INSERT INTO public.humidor_smokes"):
            if sql.count("%s") != len(args):
                raise AssertionError("Smoke SQL placeholder count differs from bound values")
            row = {"id": uuid4(), "user_id": args[0], "cigar_id": args[1], "batch_id": args[2],
                   "placement_id": args[3], "idempotency_key": args[4], "request_hash": args[5],
                   "age_days_at_smoking": args[7], "rating": args[8], "score_100": args[9],
                   "appearance": args[10], "construction": args[11], "draw": args[12],
                   "burn": args[13], "flavor": args[14], "overall_experience": args[15],
                   "cigar_snapshot": args[19].adapted, "remaining_in_placement": args[20]}
            self.smokes[(str(args[0]), str(args[4]))] = row
            self.result = row
        elif sql.startswith("INSERT INTO public.humidor_events"):
            row = {"id": uuid4(), "kind": args[2] if "kind,quantity" in sql else "smoke"}
            self.events.append(row)
            self.result = row
        else:
            raise AssertionError("Unhandled SQL: " + sql)

    def fetchone(self): return self.result
    def fetchall(self): return self.rows


class ServiceOfflineTests(unittest.TestCase):
    def setUp(self):
        self.cur = MemoryCursor()
        @contextmanager
        def transaction():
            yield self.cur
        self.transaction = patch.object(service, "transaction", transaction)
        self.transaction.start()
        self.addCleanup(self.transaction.stop)

    def test_partial_full_transfer_keeps_original_batch_and_rejects_overdraw(self):
        at = self.cur.at + timedelta(hours=1)
        first = self.cur.first
        body = {"placement_id": first, "destination_id": self.cur.destination["id"], "quantity": 2,
                "occurred_at": at, "notes": None}
        result = service.move(self.cur.user, "transfer", body)
        self.assertEqual(result["remaining"], 3)
        self.assertEqual(self.cur.batch["original_count"], 5)
        self.assertEqual(sum(p["quantity"] for p in self.cur.placements.values()), 5)
        self.assertEqual(result["destination"]["placed_at"], at)
        service.move(self.cur.user, "transfer", {**body, "quantity": 3})
        self.assertEqual(self.cur.placements[first]["quantity"], 0)
        with self.assertRaises(service.Conflict): service.move(self.cur.user, "transfer", body)

    def test_smoke_retries_do_not_decrement_twice_and_foreign_owner_cannot_read(self):
        body = {"idempotency_key": uuid4(), "placement_id": self.cur.first,
                "smoked_at": self.cur.at + timedelta(hours=1), "appearance": Decimal("8.5"), "construction": Decimal("8.5"), "draw": Decimal("8.5"), "burn": Decimal("8.5"), "flavor": Decimal("8.5"), "overall_experience": Decimal("8.5"),
                "tasting_notes": "cocoa", "flavors": ["cocoa"], "other_notes": None}
        first = service.smoke(self.cur.user, body)
        self.assertNotIn("request_hash", first)
        self.assertEqual(first["score"], Decimal('85.0'))
        self.assertEqual(self.cur.smokes[(self.cur.user, str(body["idempotency_key"]))]["rating"], Decimal('8.5'))
        self.assertEqual(first["age_days_at_smoking"], (body["smoked_at"].date() - self.cur.batch["acquired_on"]).days)
        self.assertEqual(service.smoke(self.cur.user, body)["id"], first["id"])
        self.assertEqual(self.cur.placements[self.cur.first]["quantity"], 4)
        self.assertEqual(len(self.cur.events), 1)
        with self.assertRaises(service.Conflict): service.smoke(self.cur.user, {**body, "flavor": Decimal("7")})
        with self.assertRaises(service.NotFound): service.smoke(str(uuid4()), {**body, "idempotency_key": uuid4()})
        self.assertEqual(self.cur.placements[self.cur.first]["quantity"], 4)

    def test_lost_smoke_response_replays_exact_request_once(self):
        body = {"idempotency_key": uuid4(), "placement_id": self.cur.first,
                "smoked_at": self.cur.at + timedelta(hours=1), "appearance": Decimal("7.5"), "construction": Decimal("7.5"), "draw": Decimal("7.5"), "burn": Decimal("7.5"), "flavor": Decimal("7.5"), "overall_experience": Decimal("7.5"),
                "tasting_notes": "cedar", "flavors": ["cedar"], "other_notes": None}
        # The transaction committed, but the client never received its response.
        service.smoke(self.cur.user, body)
        replay = service.smoke(self.cur.user, body)
        self.assertEqual(replay["age_days_at_smoking"], (body["smoked_at"].date() - self.cur.batch["acquired_on"]).days)
        self.assertEqual(self.cur.placements[self.cur.first]["quantity"], 4)
        self.assertEqual(len(self.cur.smokes), 1)
        self.assertEqual(len(self.cur.events), 1)

    def test_fractional_score_is_persisted_authoritatively(self):
        body = {"idempotency_key": uuid4(), "placement_id": self.cur.first,
                "smoked_at": self.cur.at + timedelta(hours=1),
                "appearance": Decimal('8.5'), "construction": Decimal('8'),
                "draw": Decimal('9'), "burn": Decimal('7.5'),
                "flavor": Decimal('9'), "overall_experience": Decimal('8.5'),
                "tasting_notes": None, "flavors": [], "other_notes": None}
        saved = service.smoke(self.cur.user, body)
        self.assertEqual(saved["score"], Decimal('85.25'))
        stored = self.cur.smokes[(self.cur.user, str(body["idempotency_key"]))]
        self.assertEqual(stored["score_100"], Decimal('85.25'))
        self.assertEqual(stored["rating"], Decimal('8.5'))
        self.assertEqual(service.smoke(self.cur.user, body)["score"], Decimal('85.25'))
        self.assertEqual(self.cur.placements[self.cur.first]["quantity"], 4)

    def test_uuid_route_values_are_bindable_for_smoke_replay(self):
        self.assertTrue(adapt(uuid4()).getquoted().startswith(b"'"))

    def test_photo_bytes_require_owner_and_exact_smoke(self):
        def principal(user): return AuthenticatedPrincipal(user, "firebase", "qa@example.invalid", "QA", "member", ("humidor",))
        with patch.object(router.db, "transaction", service.transaction):
            response = router.image(self.cur.photo["smoke_id"], self.cur.photo["id"], "thumbnail", principal(self.cur.user))
            self.assertEqual(response.body, b"thumb")
            self.assertEqual(response.headers["Cache-Control"], "private, no-store")
            with self.assertRaises(HTTPException) as denied:
                router.image(self.cur.photo["smoke_id"], self.cur.photo["id"], "original", principal(str(uuid4())))
            self.assertEqual(denied.exception.status_code, 404)
            with self.assertRaises(HTTPException):
                router.image(uuid4(), self.cur.photo["id"], "original", principal(self.cur.user))

    def test_provider_source_cannot_link_to_other_host(self):
        with self.assertRaises(ValueError):
            service.save_cigar(self.cur.user, {"provider": "cigar_shelf", "source_id": "x", "source_url": "javascript:alert(1)"})
        with self.assertRaises(ValueError):
            service.save_cigar(self.cur.user, {"provider": "elite", "source_id": "x", "source_url": "https://evil.example/x"})

    def test_depleted_batch_placements_are_inspectable_only_by_owner(self):
        self.cur.placements[self.cur.first]["quantity"] = 0
        result = service.batch_placements(self.cur.user, self.cur.batch["id"])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["quantity"], 0)
        with self.assertRaises(service.NotFound): service.batch_placements(str(uuid4()), self.cur.batch["id"])

    def test_partial_search_folds_accents_across_brand_and_line(self):
        self.assertIn("padron 1964", service.fold("Padrón 1964 Anniversary Maduro"))
        self.assertEqual(service.variant_key({"brand":"Padrón","line":"1964","name":"Maduro"}),
                         service.variant_key({"brand":"Padron","line":"1964","name":"Maduro"}))

    def test_saved_variant_search_path_accepts_offset_beyond_twenty(self):
        principal = AuthenticatedPrincipal(self.cur.user, "firebase", "qa@example.invalid", "QA", "member", ("humidor",))
        page = {"items": [{"id": str(uuid4())}], "total": 251, "limit": 200, "offset": 20}
        with patch.object(router.db, "list_cigars", return_value=page) as listing:
            result = router.cigars("Padron", 200, 20, principal)
        self.assertEqual(result["data"], page)
        listing.assert_called_once_with(self.cur.user, "Padron", 200, 20)

    def test_provider_detail_passes_separate_dropdown_id_and_display_text(self):
        principal = AuthenticatedPrincipal(self.cur.user, "firebase", "qa@example.invalid", "QA", "member", ("humidor",))
        result = {"variants": [{"provider": "elite", "source_id": "42"}]}
        with patch.object(router.providers, "details", return_value=result) as lookup:
            self.assertEqual(router.provider_detail("elite", "text & id", "Padrón Maduro", principal)["data"], result)
        lookup.assert_called_once_with("elite", "text & id", "Padrón Maduro")

    def test_saved_local_cigar_is_available_when_provider_fails(self):
        principal = AuthenticatedPrincipal(self.cur.user, "firebase", "qa@example.invalid", "QA", "member", ("humidor",))
        local = {"items": [{"id": str(self.cur.cigar["id"]), "display_label": "Padrón 1964 Maduro · Robusto · 5 × 50"}]}
        with patch.object(router.db, "list_cigars", return_value=local), patch.object(router.providers, "search", return_value={"matches":[],"errors":["cigar_shelf"],"more":{}}):
            data = router.search("Padron 1964", principal)["data"]
        self.assertEqual(data["local"], local["items"])
        self.assertEqual(data["errors"], ["cigar_shelf"])


if __name__ == "__main__": unittest.main()
