"""Humidor SQL regressions on a disposable, synthetic PostgreSQL cluster."""
import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg2
from fastapi import HTTPException, UploadFile
from PIL import Image

from backend.core.auth import AuthenticatedPrincipal
from tests.test_humidor_service_offline import service, router


class HumidorPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bin = Path(os.environ.get("REMIHUB_TEST_POSTGRES_BIN", "/usr/lib/postgresql/16/bin"))
        if not all((cls.bin / name).is_file() for name in ("initdb", "pg_ctl")):
            raise unittest.SkipTest("Disposable PostgreSQL tools unavailable")
        cls.temp = tempfile.TemporaryDirectory(prefix="humidor-pg-")
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name)
        cls.socket = root / "socket"
        cls.socket.mkdir()
        cls.data = root / "data"
        subprocess.run([str(cls.bin / "initdb"), "-D", str(cls.data), "-U", "humidor_fixture",
                        "--auth=trust", "--no-locale", "--encoding=UTF8"], check=True, capture_output=True)
        started = subprocess.run([str(cls.bin / "pg_ctl"), "-D", str(cls.data), "-l", str(root / "postgres.log"),
                                  "-o", f"-F -k {cls.socket} -p 55496 -c listen_addresses=''",
                                  "-w", "start"], capture_output=True)
        if started.returncode:
            log = (root / "postgres.log").read_text() if (root / "postgres.log").exists() else ""
            if "Operation not permitted" in log:
                raise unittest.SkipTest("Sandbox blocks disposable PostgreSQL Unix sockets")
            raise RuntimeError(f"Disposable PostgreSQL startup failed: {started.stderr.decode()} {log}")
        cls.addClassCleanup(cls.stop_cluster)
        with cls.connect() as conn, conn.cursor() as cur:
            # Test-only tables mirror the SQL contracts; production migrations are not applied.
            cur.execute("""
                CREATE TABLE public.humidor_cigars (
                    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL,
                    brand text NOT NULL, line text, name text NOT NULL, vitola text,
                    length text, ring integer, wrapper text, binder text, filler text,
                    origin text, strength text, flavors text[] NOT NULL DEFAULT '{}',
                    search_key text NOT NULL, variant_key text NOT NULL,
                    provider text, source_id text, source_url text, source_license text,
                    source_edited boolean NOT NULL DEFAULT false,
                    created_at timestamptz DEFAULT now(), updated_at timestamptz DEFAULT now());
                CREATE TABLE public.humidor_locations (
                    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL,
                    name text NOT NULL, travel boolean NOT NULL DEFAULT false, notes text,
                    archived_at timestamptz, created_at timestamptz DEFAULT now());
                CREATE TABLE public.humidor_batches (
                    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL,
                    cigar_id uuid NOT NULL, original_count integer NOT NULL,
                    acquired_on date NOT NULL, notes text, created_at timestamptz DEFAULT now());
                CREATE TABLE public.humidor_placements (
                    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL,
                    batch_id uuid NOT NULL, location_id uuid NOT NULL, quantity integer NOT NULL CHECK(quantity>=0),
                    placed_at timestamptz NOT NULL, closed_at timestamptz,
                    created_at timestamptz DEFAULT now());
                CREATE TABLE public.humidor_events (
                    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL,
                    batch_id uuid NOT NULL, kind text NOT NULL, quantity integer NOT NULL,
                    from_placement_id uuid, to_placement_id uuid, occurred_at timestamptz NOT NULL,
                    notes text, created_at timestamptz DEFAULT now());
                CREATE TABLE public.humidor_smokes (
                    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL,
                    cigar_id uuid NOT NULL, batch_id uuid NOT NULL, placement_id uuid NOT NULL,
                    idempotency_key uuid NOT NULL, request_hash text NOT NULL,
                    smoked_at timestamptz NOT NULL, age_days_at_smoking integer NOT NULL,
                    rating numeric(3,1) NOT NULL, tasting_notes text, flavors text[] NOT NULL DEFAULT '{}',
                    other_notes text, cigar_snapshot jsonb NOT NULL, remaining_in_placement integer NOT NULL,
                    created_at timestamptz DEFAULT now(), UNIQUE(user_id,idempotency_key));
                CREATE TABLE public.humidor_photos (
                    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL,
                    smoke_id uuid NOT NULL, content_type text NOT NULL,
                    image_bytes bytea NOT NULL, thumbnail_bytes bytea NOT NULL,
                    byte_size integer NOT NULL, created_at timestamptz DEFAULT now());
            """)
            migration = Path(__file__).parents[1] / 'backend' / 'database' / 'migrations' / '0050_humidor_weighted_ratings.up.sql'
            cur.execute(migration.read_text())

    @classmethod
    def stop_cluster(cls):
        subprocess.run([str(cls.bin / "pg_ctl"), "-D", str(cls.data), "-m", "immediate", "-w", "stop"],
                       check=True, capture_output=True)

    @classmethod
    def connect(cls):
        return psycopg2.connect(host=str(cls.socket), port=55496, user="humidor_fixture", dbname="postgres")

    def setUp(self):
        self.owner, self.other = str(uuid4()), str(uuid4())
        self.cigar, self.home, self.travel = (str(uuid4()) for _ in range(3))
        self.patches = [patch.object(service, "get_db_conn", side_effect=self.connect),
                        patch.object(service, "put_db_conn", side_effect=lambda conn: conn.close())]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("TRUNCATE public.humidor_photos,public.humidor_smokes,public.humidor_events,"
                        "public.humidor_placements,public.humidor_batches,public.humidor_locations,public.humidor_cigars")
            cur.execute("INSERT INTO public.humidor_cigars(id,user_id,brand,line,name,search_key,variant_key) "
                        "VALUES (%s,%s,'Padrón','1964','Maduro','padron 1964 maduro','test')", (self.cigar,self.owner))
            cur.executemany("INSERT INTO public.humidor_locations(id,user_id,name) VALUES (%s,%s,%s)",
                            [(self.home,self.owner,"Home"),(self.travel,self.owner,"Travel")])

    def principal(self, owner):
        return AuthenticatedPrincipal(owner, "firebase", "qa@example.invalid", "QA", "member", ("humidor",))

    def test_transfer_smoke_replay_depletion_history_and_photo(self):
        acquired = date.today() - timedelta(days=120)
        placed = datetime.now(timezone.utc) - timedelta(days=2)
        added = service.add(self.owner, {"cigar_id":self.cigar,"location_id":self.home,
                   "quantity":1,"acquired_on":acquired,"placed_at":placed,"notes":None})
        moved_at = placed + timedelta(hours=1)
        moved = service.move(self.owner,"transfer",{"placement_id":added["placement"]["id"],
                             "destination_id":self.travel,"quantity":1,"occurred_at":moved_at,"notes":None})
        at = moved_at + timedelta(hours=1)
        payload = {"idempotency_key":uuid4(),"placement_id":moved["destination"]["id"],
                   "smoked_at":at,"appearance":8.5,"construction":8.5,"draw":8.5,"burn":8.5,"flavor":8.5,"overall_experience":8.5,"tasting_notes":"cedar","flavors":["cedar"],"other_notes":None}
        saved = service.smoke(self.owner,payload)
        replay = service.smoke(self.owner,payload)
        self.assertEqual(saved["score"], Decimal('85.0'))
        self.assertEqual(saved["appearance"], Decimal('8.5'))
        self.assertEqual(service.dashboard(self.owner)["personal_rating"], Decimal('85.00'))
        self.assertEqual(saved["id"],replay["id"])
        self.assertEqual(saved["age_days_at_smoking"],(at.date()-acquired).days)
        self.assertEqual(service.smokes(self.owner,self.cigar)["total"],1)
        self.assertEqual(service.inventory(self.owner)["total"],0)
        self.assertEqual(service.batches(self.owner,self.cigar)[0]["original_count"],1)
        self.assertEqual(service.batches(self.owner,self.cigar)[0]["remaining_count"],0)
        self.assertEqual(len(service.batch_placements(self.owner,added["batch"]["id"])),2)
        self.assertEqual([e["kind"] for e in service.history(self.owner)["items"]],
                         ["smoke","transfer","add"])
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM public.humidor_events WHERE kind='smoke'")
            self.assertEqual(cur.fetchone()[0],1)
            cur.execute("SELECT quantity FROM public.humidor_placements WHERE id=%s",(moved["destination"]["id"],))
            self.assertEqual(cur.fetchone()[0],0)
        image = Image.new("RGB",(8,8),"blue")
        raw = BytesIO(); image.save(raw,format="PNG")
        upload = UploadFile(filename="synthetic.png", file=BytesIO(raw.getvalue()), headers={"content-type":"image/png"})
        with patch.object(router.db,"transaction",service.transaction):
            photo = asyncio.run(router.upload(saved["id"],upload,self.principal(self.owner)))["data"]
            shown = router.image(saved["id"],photo["id"],"thumbnail",self.principal(self.owner))
            self.assertEqual(shown.media_type,"image/jpeg")
            self.assertTrue(shown.body.startswith(b"\xff\xd8"))
            with self.assertRaises(HTTPException) as denied:
                router.image(saved["id"],photo["id"],"original",self.principal(self.other))
            self.assertEqual(denied.exception.status_code,404)

    def test_downgrade_refuses_exact_rows_and_preserves_legacy_only_rows(self):
        migration = Path(__file__).parents[1] / 'backend' / 'database' / 'migrations' / '0050_humidor_weighted_ratings.down.sql'
        down = migration.read_text()
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO public.humidor_smokes(user_id,cigar_id,batch_id,placement_id,idempotency_key,request_hash,smoked_at,age_days_at_smoking,rating,score_100,appearance,construction,draw,burn,flavor,overall_experience,cigar_snapshot,remaining_in_placement) VALUES (%s,%s,%s,%s,%s,'weighted',now(),0,8.5,85.25,8.5,8,9,7.5,9,8.5,'{}',0)",
                        (self.owner,self.cigar,str(uuid4()),str(uuid4()),str(uuid4())))
            cur.execute("SAVEPOINT before_down")
            with self.assertRaises(psycopg2.errors.CheckViolation):
                cur.execute(down)
            cur.execute("ROLLBACK TO SAVEPOINT before_down")
            cur.execute("SELECT score_100,rating FROM public.humidor_smokes WHERE request_hash='weighted'")
            self.assertEqual(cur.fetchone(), (Decimal('85.25'), Decimal('8.5')))
            cur.execute("DELETE FROM public.humidor_smokes WHERE request_hash='weighted'")
            cur.execute("INSERT INTO public.humidor_smokes(user_id,cigar_id,batch_id,placement_id,idempotency_key,request_hash,smoked_at,age_days_at_smoking,rating,cigar_snapshot,remaining_in_placement) VALUES (%s,%s,%s,%s,%s,'legacy',now(),0,8.4,'{}',0)",
                        (self.owner,self.cigar,str(uuid4()),str(uuid4()),str(uuid4())))
            cur.execute("SAVEPOINT before_clean_down")
            cur.execute(down)
            cur.execute("SELECT rating FROM public.humidor_smokes WHERE request_hash='legacy'")
            self.assertEqual(cur.fetchone()[0], Decimal('8.4'))
            cur.execute("SELECT count(*) FROM information_schema.columns WHERE table_schema='public' AND table_name='humidor_smokes' AND column_name='score_100'")
            self.assertEqual(cur.fetchone()[0], 0)
            cur.execute("ROLLBACK TO SAVEPOINT before_clean_down")

    def test_dashboard_and_journal_mix_legacy_and_exact_scores(self):
        with self.connect() as conn, conn.cursor() as cur:
            common = (self.owner,self.cigar,str(uuid4()),str(uuid4()),str(uuid4()))
            cur.execute("INSERT INTO public.humidor_smokes(user_id,cigar_id,batch_id,placement_id,idempotency_key,request_hash,smoked_at,age_days_at_smoking,rating,cigar_snapshot,remaining_in_placement) VALUES (%s,%s,%s,%s,%s,'legacy',now(),0,8.4,'{}',0)", common)
            cur.execute("INSERT INTO public.humidor_smokes(user_id,cigar_id,batch_id,placement_id,idempotency_key,request_hash,smoked_at,age_days_at_smoking,rating,score_100,appearance,construction,draw,burn,flavor,overall_experience,cigar_snapshot,remaining_in_placement) VALUES (%s,%s,%s,%s,%s,'weighted',now(),0,8.5,85.25,8.5,8,9,7.5,9,8.5,'{}',0)",
                        (self.owner,self.cigar,str(uuid4()),str(uuid4()),str(uuid4())))
        dashboard = service.dashboard(self.owner)
        self.assertEqual(dashboard['smoke_count'], 2)
        self.assertEqual(dashboard['personal_rating'], Decimal('84.63'))
        self.assertEqual(dashboard['highest_rated'][0]['score'], Decimal('84.63'))
        scores = {row['score'] for row in service.smokes(self.owner)['items']}
        self.assertEqual(scores, {Decimal('84.0'), Decimal('85.25')})

    def test_pages_reach_older_placements_smokes_and_history(self):
        acquired = date.today()-timedelta(days=10)
        placed = datetime.now(timezone.utc)-timedelta(days=2)
        added = service.add(self.owner,{"cigar_id":self.cigar,"location_id":self.home,
                    "quantity":1,"acquired_on":acquired,"placed_at":placed,"notes":None})
        batch = added["batch"]["id"]
        with self.connect() as conn, conn.cursor() as cur:
            for i in range(205):
                cur.execute("INSERT INTO public.humidor_placements(user_id,batch_id,location_id,quantity,placed_at) "
                            "VALUES (%s,%s,%s,1,%s) RETURNING id",(self.owner,batch,self.home,placed))
                pid = cur.fetchone()[0]
                cur.execute("INSERT INTO public.humidor_events(user_id,batch_id,kind,quantity,to_placement_id,occurred_at) "
                            "VALUES (%s,%s,'add',1,%s,%s)",(self.owner,batch,pid,placed+timedelta(seconds=i)))
                cur.execute("INSERT INTO public.humidor_smokes(user_id,cigar_id,batch_id,placement_id,"
                            "idempotency_key,request_hash,smoked_at,age_days_at_smoking,rating,cigar_snapshot,remaining_in_placement) "
                            "VALUES (%s,%s,%s,%s,%s,'synthetic',%s,10,8,'{}',0)",
                            (self.owner,self.cigar,batch,pid,uuid4(),placed+timedelta(seconds=i)))
        first, last = service.inventory(self.owner,limit=200),service.inventory(self.owner,limit=200,offset=200)
        self.assertEqual((first["total"],len(first["items"]),len(last["items"])),(206,200,6))
        self.assertTrue(all(item["variant_total"]==206 for item in last["items"]))
        self.assertEqual(service.smokes(self.owner,limit=200,offset=200)["total"],205)
        self.assertEqual(len(service.smokes(self.owner,limit=200,offset=200)["items"]),5)
        legacy = service.smokes(self.owner,limit=1)["items"][0]
        self.assertEqual(legacy["score"], Decimal('80'))
        self.assertIsNone(legacy["appearance"])
        self.assertEqual(service.dashboard(self.owner)["personal_rating"], Decimal('80.00'))
        self.assertEqual(service.history(self.owner,limit=200,offset=200)["total"],206)
        self.assertEqual(len(service.history(self.owner,limit=200,offset=200)["items"]),6)
        self.assertEqual(service.inventory(self.other)["total"],0)

    def test_same_name_variants_keep_distinct_stock_and_smoke_snapshot(self):
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("UPDATE public.humidor_cigars SET name=%s,vitola='Torpedo',length='6 in',"
                        "ring=52,wrapper='Habano Maduro' WHERE id=%s",
                        ("Padrón 1964 Anniversary Maduro", self.cigar))
        manual = service.save_cigar(self.owner, {
            "brand":"Padrón", "line":"1964 Anniversary", "name":"Padrón 1964 Anniversary Maduro",
            "vitola":"Robusto", "length":"5 in", "ring":50, "wrapper":"Connecticut",
            "binder":None, "filler":None, "origin":None, "strength":None, "flavors":[],
            "provider":None, "source_id":None, "source_url":None,
        })
        acquired = date.today()-timedelta(days=50)
        placed = datetime.now(timezone.utc)-timedelta(days=1)
        torpedo = service.add(self.owner,{"cigar_id":self.cigar,"location_id":self.home,
                    "quantity":2,"acquired_on":acquired,"placed_at":placed,"notes":None})
        robusto = service.add(self.owner,{"cigar_id":manual["id"],"location_id":self.home,
                    "quantity":3,"acquired_on":acquired,"placed_at":placed,"notes":None})
        listed = service.list_cigars(self.owner,"Padron 1964",200,0)["items"]
        self.assertEqual({str(row["id"]):row["total"] for row in listed},
                         {str(self.cigar):2,str(manual["id"]):3})
        self.assertNotEqual(listed[0]["display_label"],listed[1]["display_label"])
        self.assertEqual(service.cigar_detail(self.owner,manual["id"])["total"],3)
        with self.assertRaises(service.NotFound):
            service.cigar_detail(self.other,manual["id"])
        selected = service.inventory(self.owner,cigar_id=manual["id"])["items"][0]
        self.assertEqual(selected["variant_total"],3)
        self.assertIn("Robusto",selected["display_label"])
        smoked = service.smoke(self.owner,{"idempotency_key":uuid4(),
                "placement_id":robusto["placement"]["id"],"smoked_at":placed+timedelta(hours=1),
                "appearance":8,"construction":8,"draw":8,"burn":8,"flavor":8,"overall_experience":8,"tasting_notes":"cedar","flavors":[],"other_notes":None})
        self.assertEqual(smoked["batch_id"],robusto["batch"]["id"])
        self.assertIn("Robusto",smoked["display_label"])
        self.assertNotEqual(smoked["batch_id"],torpedo["batch"]["id"])
        with self.connect() as conn, conn.cursor() as cur:
            cur.execute("UPDATE public.humidor_cigars SET name='Corrected later' WHERE id=%s",(manual["id"],))
        experience = service.smokes(self.owner,manual["id"])["items"][0]
        self.assertEqual(experience["display_label"],smoked["display_label"])
        self.assertEqual(experience["cigar_snapshot"]["name"],"Padrón 1964 Anniversary Maduro")


if __name__ == "__main__": unittest.main()
