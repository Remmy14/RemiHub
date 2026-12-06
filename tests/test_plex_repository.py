import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest

from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

from backend.services.plex_jd2_evidence import JobSnapshot
from backend.services.plex_library import PlexPaths
from backend.services.plex_placement import PlacementReceipt
from backend.services.plex_readiness import (
    FileFingerprint,
    SubmissionEvidence,
    SubmissionMode,
)
from backend.services.plex_receipts import ReceiptStore
from backend.services.plex_repository import (
    PlexRepository,
    RepositoryError,
    placement_id,
    placement_owner,
)
from backend.services.plex_submission import (
    Submission,
    SubmissionResult,
)

try:
    import psycopg2
except ImportError:
    psycopg2 = None


MIGRATIONS = (
    Path(__file__).resolve().parents[1]
    / "backend/database/migrations"
)


def make_receipt(source, destination):
    return PlacementReceipt(
        source=source,
        destination=destination,
        source_fingerprint=FileFingerprint(
            device=1,
            inode=2,
            size=5,
            modified_ns=3,
            changed_ns=4,
        ),
        size=5,
        sha256=hashlib.sha256(b"media").hexdigest(),
        replaced_existing=False,
        reused_existing=False,
    )


class RepositoryUnitTests(unittest.TestCase):

    def setUp(self):
        self.paths = PlexPaths(
            Path("/test/Temp"),
            Path("/test"),
        )

    def test_manual_placement_owner(self):
        self.assertEqual(
            placement_owner(
                self.paths,
                Path("/test/Temp/Movies/Example.2026.mkv"),
            ),
            ("Movies", None),
        )

    def test_managed_placement_owner(self):
        submission_id = uuid4()

        source = (
            self.paths.submission_directory(
                "TV", submission_id
            )
            / "Package"
            / "Show.S01E01.mkv"
        )

        self.assertEqual(
            placement_owner(self.paths, source),
            ("TV", submission_id),
        )

    def test_external_source_rejected(self):
        with self.assertRaises(RepositoryError):
            placement_owner(
                self.paths,
                Path("/outside/Example.mkv"),
            )

    def test_path_traversal_rejected(self):
        with self.assertRaises(RepositoryError):
            placement_owner(
                self.paths,
                Path("/test/Temp/Movies/../TV/Example.mkv"),
            )

    def test_receipt_identity_matches_local_store(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)

            receipt = make_receipt(
                root / "Source.mkv",
                root / "Destination.mkv",
            )

            store = ReceiptStore(root / "receipts")
            store.save(receipt)

            file = next(store.root.glob("*.json"))

            self.assertEqual(
                file.stem,
                placement_id(receipt),
            )

    def test_transaction_commits_and_releases_connection(self):
        conn = Mock()

        cursor_context = Mock()
        cursor_context.__enter__ = Mock(return_value=Mock())
        cursor_context.__exit__ = Mock(return_value=False)

        conn.cursor.return_value = cursor_context

        acquire = Mock(return_value=conn)
        release = Mock()

        repo = PlexRepository(
            self.paths,
            get_conn=acquire,
            put_conn=release,
        )

        with repo._transaction():
            pass

        conn.commit.assert_called_once()
        conn.rollback.assert_not_called()
        release.assert_called_once_with(conn)

    def test_transaction_rolls_back_and_releases_on_failure(self):
        conn = Mock()

        cursor_context = Mock()
        cursor_context.__enter__ = Mock(return_value=Mock())
        cursor_context.__exit__ = Mock(return_value=False)

        conn.cursor.return_value = cursor_context

        release = Mock()

        repo = PlexRepository(
            self.paths,
            get_conn=lambda: conn,
            put_conn=release,
        )

        with self.assertRaises(RuntimeError):
            with repo._transaction():
                raise RuntimeError("database operation failed")

        conn.commit.assert_not_called()
        conn.rollback.assert_called_once()
        release.assert_called_once_with(conn)

    def test_list_legacy_requests_projects_android_response_shape(self):
        cursor = Mock()
        cursor.fetchall.return_value = [(
            uuid4(),
            "https://example.invalid/one.mkv\nhttps://example.invalid/two.mkv",
            "Example",
            "Movies",
            "2026-12-06T12:00:00+00:00",
        )]
        cursor_context = Mock()
        cursor_context.__enter__ = Mock(return_value=cursor)
        cursor_context.__exit__ = Mock(return_value=False)
        conn = Mock()
        conn.cursor.return_value = cursor_context

        repo = PlexRepository(
            self.paths,
            get_conn=lambda: conn,
            put_conn=Mock(),
        )

        rows = repo.list_legacy_requests(limit=10)

        self.assertEqual(rows[0]["url"], "https://example.invalid/one.mkv\nhttps://example.invalid/two.mkv")
        self.assertEqual(rows[0]["name"], "Example")
        self.assertEqual(rows[0]["category"], "Movies")
        self.assertEqual(rows[0]["requested_at"], "2026-12-06T12:00:00+00:00")
        self.assertIn("array_to_string(urls", cursor.execute.call_args.args[0])
        self.assertEqual(cursor.execute.call_args.args[1], (10,))
        conn.commit.assert_called_once()

    def test_list_legacy_requests_rejects_unbounded_page_size(self):
        repo = PlexRepository(
            self.paths,
            get_conn=Mock(),
            put_conn=Mock(),
        )

        with self.assertRaises(ValueError):
            repo.list_legacy_requests(limit=11)

    def test_unavailable_observation_does_not_access_database(self):
        acquire = Mock()

        repo = PlexRepository(
            self.paths,
            get_conn=acquire,
            put_conn=Mock(),
        )

        result = repo.record_observation(
            uuid4(),
            42,
            JobSnapshot(
                evidence=SubmissionEvidence(
                    mode=SubmissionMode.UNKNOWN,
                ),
                reason="evidence_unavailable",
            ),
        )

        self.assertFalse(result)
        acquire.assert_not_called()


@unittest.skipIf(
    psycopg2 is None,
    "psycopg2 unavailable",
)
class RepositoryPostgresTests(unittest.TestCase):
    """Run against a private disposable PostgreSQL cluster only."""

    @classmethod
    def setUpClass(cls):
        configured = os.environ.get(
            "REMIHUB_TEST_POSTGRES_BIN"
        )

        if configured:
            candidates = [Path(configured)]

        else:
            candidates = sorted(
                Path("/usr/lib/postgresql").glob("*/bin"),
                reverse=True,
            )

            initdb = shutil.which("initdb")

            if initdb:
                candidates.insert(
                    0, Path(initdb).parent
                )

        cls.bin = next(
            (
                candidate
                for candidate in candidates
                if all(
                    (candidate / name).is_file()
                    for name in ("initdb", "pg_ctl")
                )
            ),
            None,
        )

        if cls.bin is None:
            raise unittest.SkipTest(
                "Disposable PostgreSQL binaries unavailable"
            )

        if os.geteuid() == 0:
            raise unittest.SkipTest(
                "initdb must run as an ordinary user"
            )

        temp = tempfile.TemporaryDirectory(
            prefix="plex-v2-pg-"
        )

        cls.addClassCleanup(temp.cleanup)

        cls.root = Path(temp.name)
        cls.socket = cls.root / "socket"
        cls.socket.mkdir()

        cls.data = cls.root / "data"
        cls.port = 55497

        subprocess.run(
            [
                str(cls.bin / "initdb"),
                "-D", str(cls.data),
                "-U", "plex_fixture",
                "--auth=trust",
                "--no-locale",
                "--encoding=UTF8",
            ],
            check=True,
            capture_output=True,
        )

        subprocess.run(
            [
                str(cls.bin / "pg_ctl"),
                "-D", str(cls.data),
                "-l", str(cls.root / "postgres.log"),
                "-o",
                (
                    f"-k {cls.socket} "
                    f"-p {cls.port} "
                    "-c listen_addresses=''"
                ),
                "-w", "start",
            ],
            check=True,
            capture_output=True,
        )

        cls.addClassCleanup(
            lambda: subprocess.run(
                [
                    str(cls.bin / "pg_ctl"),
                    "-D", str(cls.data),
                    "-m", "immediate",
                    "-w", "stop",
                ],
                check=True,
                capture_output=True,
            )
        )

        cls.execute_sql(
            (MIGRATIONS / "0040_plex_redesign.up.sql")
            .read_text()
        )

    @classmethod
    def connect(cls):
        return psycopg2.connect(
            host=str(cls.socket),
            port=cls.port,
            user="plex_fixture",
            dbname="postgres",
            connect_timeout=5,
        )

    @classmethod
    def execute_sql(cls, sql):
        conn = cls.connect()

        try:
            with conn, conn.cursor() as cursor:
                cursor.execute(sql)

        finally:
            conn.close()

    def setUp(self):
        self.execute_sql(
            """
            TRUNCATE
                public.plex_v2_jd2_history,
                public.plex_v2_placements,
                public.plex_v2_submissions
            """
        )

        self.paths = PlexPaths(
            Path("/test/Temp"),
            Path("/test"),
        )

        self.repo = PlexRepository(
            self.paths,
            get_conn=self.connect,
            put_conn=lambda conn: conn.close(),
        )

        self.submission_id = uuid4()

        self.submission = Submission(
            submission_id=self.submission_id,
            library="Movies",
            name="Example",
            urls=("https://example.test/download",),
            destination=self.paths.submission_directory(
                "Movies",
                self.submission_id,
            ),
        )

        self.accepted = SubmissionResult(
            self.submission_id,
            42,
            "succeeded",
            "Accepted",
        )

    def seed_accepted(self):
        self.repo.record_pending(self.submission)
        self.repo.record_outcome(self.accepted)

    def snapshot(self, ids, mode=SubmissionMode.DIRECT):
        return JobSnapshot(
            evidence=SubmissionEvidence(mode=mode),
            reason="downloading",
            links=tuple(
                {"uuid": value, "jobUUID": 42}
                for value in ids
            ),
            download_ids=frozenset(ids),
        )

    def managed_receipt(self):
        return make_receipt(
            self.submission.destination
            / "Example.2026.mkv",
            Path("/test/Movies/Example (2026).mkv"),
        )

    def test_pending_submission_persisted(self):
        self.repo.record_pending(self.submission)

        stored = self.repo.get(self.submission_id)

        self.assertEqual(stored.outcome, "pending")
        self.assertEqual(stored.destination, self.submission.destination)
        self.assertIsNone(stored.jd2_job_id)
        self.assertEqual(self.repo.list_active(), ())

    def test_successful_submission_becomes_active(self):
        self.seed_accepted()

        stored = self.repo.get(self.submission_id)

        self.assertEqual(stored.jd2_job_id, 42)
        self.assertEqual(stored.outcome, "succeeded")
        self.assertEqual(self.repo.list_active(), (stored,))

    def test_confirmed_outcome_cannot_be_overwritten(self):
        self.seed_accepted()

        conflicting = replace(
            self.accepted,
            jd2_job_id=99,
        )

        with self.assertRaises(RepositoryError):
            self.repo.record_outcome(conflicting)

        self.assertEqual(
            self.repo.get(self.submission_id).jd2_job_id,
            42,
        )

    def test_observation_persists_only_changed_facts(self):
        self.seed_accepted()

        snapshot = self.snapshot({10, 11})

        self.assertTrue(
            self.repo.record_observation(
                self.submission_id, 42, snapshot
            )
        )

        self.assertFalse(
            self.repo.record_observation(
                self.submission_id, 42, snapshot
            )
        )

        self.assertEqual(
            self.repo.get(
                self.submission_id
            ).known_download_ids,
            frozenset({10, 11}),
        )

    def test_archive_classification_is_durable(self):
        self.seed_accepted()

        self.repo.record_observation(
            self.submission_id,
            42,
            self.snapshot(
                {10, 11},
                SubmissionMode.ARCHIVE,
            ),
        )

        self.repo.record_observation(
            self.submission_id,
            42,
            self.snapshot({10, 11}),
        )

        self.assertTrue(
            self.repo.get(
                self.submission_id
            ).contains_archives
        )

    def test_disappearing_link_ids_rejected(self):
        self.seed_accepted()

        self.repo.record_observation(
            self.submission_id,
            42,
            self.snapshot({10, 11}),
        )

        with self.assertRaises(RepositoryError):
            self.repo.record_observation(
                self.submission_id,
                42,
                self.snapshot({10}),
            )

        self.assertEqual(
            self.repo.get(
                self.submission_id
            ).known_download_ids,
            frozenset({10, 11}),
        )

    def test_managed_receipt_import_is_idempotent(self):
        self.seed_accepted()

        receipt = self.managed_receipt()

        self.assertTrue(
            self.repo.record_placement(receipt)
        )

        self.assertFalse(
            self.repo.record_placement(receipt)
        )

    def test_manual_receipt_requires_no_submission(self):
        receipt = make_receipt(
            Path("/test/Temp/Movies/Example.2026.mkv"),
            Path("/test/Movies/Example (2026).mkv"),
        )

        self.assertTrue(
            self.repo.record_placement(receipt)
        )

    def test_unknown_submission_not_adopted(self):
        with self.assertRaises(RepositoryError):
            self.repo.record_placement(
                self.managed_receipt()
            )

    def test_conflicting_receipt_rejected(self):
        self.seed_accepted()

        receipt = self.managed_receipt()

        self.repo.record_placement(receipt)

        conflict = replace(
            receipt,
            sha256="0" * 64,
        )

        with self.assertRaises(RepositoryError):
            self.repo.record_placement(conflict)

    def test_migration_can_roll_back_and_reapply(self):
        # This cluster is private and contains synthetic data only.
        self.execute_sql(
            """
            CREATE TABLE public.legacy_plex_fixture (
                id integer PRIMARY KEY
            );
            INSERT INTO public.legacy_plex_fixture VALUES (1);
            """
        )

        try:
            self.execute_sql(
                (MIGRATIONS / "0040_plex_redesign.down.sql")
                .read_text()
            )

            conn = self.connect()

            try:
                with conn, conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT id FROM public.legacy_plex_fixture"
                    )
                    self.assertEqual(cursor.fetchall(), [(1,)])

                    cursor.execute(
                        """
                        SELECT to_regclass(
                            'public.plex_v2_submissions'
                        )
                        """
                    )
                    self.assertIsNone(cursor.fetchone()[0])

            finally:
                conn.close()

        finally:
            self.execute_sql(
                (MIGRATIONS / "0040_plex_redesign.up.sql")
                .read_text()
            )

            self.execute_sql(
                "DROP TABLE public.legacy_plex_fixture"
            )


    def completion_plan(self, *, include_disposable=False):
        from backend.services.plex_completion import (
            prepare_completion,
        )
        from backend.services.plex_jd2_evidence import (
            normalize_job,
        )

        links = [{
            "uuid": 10,
            "jobUUID": 42,
            "packageUUID": 100,
            "name": "Example.2026.mkv",
            "finished": True,
        }]

        if include_disposable:
            links.append({
                "uuid": 11,
                "jobUUID": 42,
                "packageUUID": 100,
                "name": "readme.txt",
                "finished": True,
            })

        ids = frozenset(
            link["uuid"] for link in links
        )

        snapshot = normalize_job(
            self.submission.destination,
            42,
            downloads=links,
            grabbed=[],
            packages=[{
                "uuid": 100,
                "saveTo": str(self.submission.destination),
                "childCount": len(links),
            }],
            collecting=False,
            extraction_queue=[],
            previous_download_ids=ids,
        )

        self.repo.record_observation(
            self.submission_id,
            42,
            snapshot,
        )

        return prepare_completion(
            self.repo.get(self.submission_id),
            snapshot,
            [self.managed_receipt()],
        )

    def history_ids(self):
        conn = self.connect()

        try:
            with conn, conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT jd2_link_id
                    FROM public.plex_v2_jd2_history
                    ORDER BY jd2_link_id
                    """
                )

                return [
                    row[0] for row in cursor.fetchall()
                ]

        finally:
            conn.close()

    def test_completion_archives_history_atomically(self):
        self.seed_accepted()

        plan = self.completion_plan(
            include_disposable=True
        )

        self.repo.record_placement(
            self.managed_receipt()
        )

        self.assertTrue(
            self.repo.record_completion(plan)
        )

        self.assertIsNotNone(
            self.repo.get(
                self.submission_id
            ).completed_at
        )

        self.assertEqual(
            self.history_ids(),
            [10, 11],
        )

        self.assertEqual(self.repo.list_active(), ())

        # Repeating completion must not duplicate history.
        self.assertFalse(
            self.repo.record_completion(plan)
        )

        self.assertEqual(
            self.history_ids(),
            [10, 11],
        )

    def test_completion_requires_imported_placement(self):
        self.seed_accepted()

        plan = self.completion_plan()

        with self.assertRaises(RepositoryError):
            self.repo.record_completion(plan)

        self.assertIsNone(
            self.repo.get(
                self.submission_id
            ).completed_at
        )

        self.assertEqual(self.history_ids(), [])

    def test_history_conflict_rolls_back_entire_completion(self):
        self.seed_accepted()

        plan = self.completion_plan(
            include_disposable=True
        )

        self.repo.record_placement(
            self.managed_receipt()
        )

        # Link 11 already belongs to an incompatible historical
        # record. Link 10 must not be partially committed.

        self.execute_sql(
            """
            INSERT INTO public.plex_v2_jd2_history (
                jd2_link_id,
                name,
                download_record
            )
            VALUES (11, 'Foreign history', '{}'::jsonb)
            """
        )

        with self.assertRaises(RepositoryError):
            self.repo.record_completion(plan)

        self.assertEqual(
            self.history_ids(),
            [11],
        )

        self.assertIsNone(
            self.repo.get(
                self.submission_id
            ).completed_at
        )

    def test_changed_inventory_blocks_completion(self):
        self.seed_accepted()

        plan = self.completion_plan()

        self.repo.record_placement(
            self.managed_receipt()
        )

        self.repo.record_observation(
            self.submission_id,
            42,
            self.snapshot({10, 11}),
        )

        with self.assertRaises(RepositoryError):
            self.repo.record_completion(plan)

        self.assertEqual(self.history_ids(), [])

        self.assertIsNone(
            self.repo.get(
                self.submission_id
            ).completed_at
        )


    def seed_completed(self):
        self.seed_accepted()

        plan = self.completion_plan(
            include_disposable=True
        )

        self.repo.record_placement(
            self.managed_receipt()
        )

        self.repo.record_completion(plan)

        return plan

    def test_removal_requires_completed_submission(self):
        self.seed_accepted()

        self.assertIsNone(
            self.repo.get_removal_authorization(
                self.submission_id
            )
        )

        self.assertEqual(
            self.repo.list_pending_removals(),
            (),
        )

    def test_completed_submission_has_exact_authorization(self):
        self.seed_completed()

        authorization = (
            self.repo.get_removal_authorization(
                self.submission_id
            )
        )

        self.assertEqual(
            authorization.download_ids,
            frozenset({10, 11}),
        )

        self.assertEqual(
            authorization.job_id,
            42,
        )

        self.assertEqual(
            self.repo.list_pending_removals(),
            (self.submission_id,),
        )

    def test_missing_history_blocks_removal_authorization(self):
        self.seed_completed()

        self.execute_sql(
            """
            DELETE FROM public.plex_v2_jd2_history
            WHERE jd2_link_id = 11
            """
        )

        with self.assertRaises(RepositoryError):
            self.repo.get_removal_authorization(
                self.submission_id
            )

    def test_removal_confirmation_preserves_history(self):
        self.seed_completed()

        authorization = (
            self.repo.get_removal_authorization(
                self.submission_id
            )
        )

        self.assertTrue(
            self.repo.confirm_jd2_removal(
                authorization
            )
        )

        stored = self.repo.get(self.submission_id)

        self.assertIsNotNone(
            stored.jd2_removed_at
        )

        self.assertEqual(
            self.history_ids(),
            [10, 11],
        )

        self.assertEqual(
            self.repo.list_pending_removals(),
            (),
        )

        self.assertFalse(
            self.repo.confirm_jd2_removal(
                authorization
            )
        )

        conn = self.connect()

        try:
            with conn, conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT count(*)
                    FROM public.plex_v2_jd2_history
                    WHERE removal_confirmed_at IS NOT NULL
                    """
                )

                self.assertEqual(
                    cursor.fetchone()[0],
                    2,
                )

        finally:
            conn.close()


    def seed_archive_inventory(self):
        self.seed_accepted()

        self.repo.record_observation(
            self.submission_id,
            42,
            self.snapshot(
                {10},
                SubmissionMode.ARCHIVE,
            ),
        )

        stored = self.repo.get(self.submission_id)

        paths = frozenset({
            self.submission.destination / "Example.2026.mkv",
        })

        self.repo.record_archive_inventory(
            stored,
            paths,
        )

        return paths

    def test_archive_inventory_persists_across_repository_instances(self):
        paths = self.seed_archive_inventory()

        restarted = PlexRepository(
            self.paths,
            get_conn=self.connect,
            put_conn=lambda conn: conn.close(),
        )

        stored = restarted.get(self.submission_id)

        self.assertEqual(
            stored.archive_media_paths,
            paths,
        )

        self.assertEqual(
            restarted.record_archive_inventory(stored, paths),
            paths,
        )

    def test_archive_inventory_cannot_be_replaced(self):
        paths = self.seed_archive_inventory()

        stored = self.repo.get(self.submission_id)

        with self.assertRaises(RepositoryError):
            self.repo.record_archive_inventory(
                stored,
                paths | {
                    stored.destination / "Other.2026.mkv",
                },
            )

        self.assertEqual(
            self.repo.get(
                self.submission_id
            ).archive_media_paths,
            paths,
        )

    def test_archive_link_inventory_frozen_after_capture(self):
        self.seed_archive_inventory()

        with self.assertRaises(RepositoryError):
            self.repo.record_observation(
                self.submission_id,
                42,
                self.snapshot(
                    {10, 11},
                    SubmissionMode.ARCHIVE,
                ),
            )


    def historical_records(self):
        from backend.services.plex_historical_import import (
            validate_inventory,
        )

        return validate_inventory({
            "packages": [{
                "uuid": 100,
                "name": "Legacy package",
                "childCount": 2,
            }],
            "links": [
                {
                    "uuid": 10,
                    "packageUUID": 100,
                    "name": "Example.mkv",
                    "finished": True,
                },
                {
                    "uuid": 11,
                    "packageUUID": 100,
                    "name": "Unfinished.mkv",
                    "finished": False,
                },
            ],
        })

    def test_historical_import_is_idempotent(self):
        records = self.historical_records()

        self.assertEqual(
            self.repo.record_historical_downloads(records),
            2,
        )

        self.assertEqual(
            self.repo.record_historical_downloads(records),
            0,
        )

        self.assertEqual(
            self.history_ids(),
            [10, 11],
        )

        self.assertEqual(
            self.repo.list_monitor_placements(),
            [],
        )

        history = self.repo.list_monitor_history()

        self.assertTrue(
            all(item["historical_import"] for item in history)
        )

    def test_historical_import_conflict_rolls_back(self):
        self.execute_sql(
            """
            INSERT INTO public.plex_v2_jd2_history (
                jd2_link_id, name, download_record
            )
            VALUES (11, 'Conflict', '{}'::jsonb)
            """
        )

        with self.assertRaises(RepositoryError):
            self.repo.record_historical_downloads(
                self.historical_records()
            )

        self.assertEqual(self.history_ids(), [11])

    def test_historical_import_requires_pre_cutover_registry(self):
        self.seed_accepted()

        with self.assertRaises(RepositoryError):
            self.repo.record_historical_downloads(
                self.historical_records()
            )

        self.assertEqual(self.history_ids(), [])


    def test_historical_exact_verification(self):
        records = self.historical_records()

        self.repo.record_historical_downloads(records)

        self.assertEqual(
            self.repo.verify_historical_downloads(records),
            2,
        )

    def test_historical_verification_detects_changed_content(self):
        records = self.historical_records()

        self.repo.record_historical_downloads(records)

        self.execute_sql(
            """
            UPDATE public.plex_v2_jd2_history
            SET name = 'Unexpected filename'
            WHERE jd2_link_id = 10
            """
        )

        with self.assertRaises(RepositoryError):
            self.repo.verify_historical_downloads(records)

    def test_historical_verification_detects_missing_record(self):
        records = self.historical_records()

        self.repo.record_historical_downloads(records)

        self.execute_sql(
            """
            DELETE FROM public.plex_v2_jd2_history
            WHERE jd2_link_id = 10
            """
        )

        with self.assertRaises(RepositoryError):
            self.repo.verify_historical_downloads(records)


if __name__ == "__main__":
    unittest.main()
