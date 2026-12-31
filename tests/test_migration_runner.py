import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from backend.database.migration_runner import (
    MIGRATIONS_DIR,
    _acquire_lock,
    _validate_applied_checksums,
    discover_migrations,
    sha256_file,
)


HISTORICAL_MIGRATIONS = [
    ("0001", "auth_foundation"),
    ("0002", "remove_uv_alert_prototype"),
    ("0006", "weightlifting_foundation"),
    ("0007", "service_health_current_snapshot"),
    ("0008", "mead_foundation"),
    ("0009", "fitness_foundation"),
    ("0010", "fitness_planning_v2"),
    ("0011", "fitness_garmin_running_results"),
    ("0012", "fitness_repeat_training_week"),
    ("0013", "fitness_cycling_discipline"),
    ("0014", "vehicles_foundation"),
    ("0015", "fitness_weight_tracking"),
    ("0016", "finance_manual_accounts"),
    ("0017", "plex_jdownloader_tracking"),
]


class MigrationDiscoveryTests(unittest.TestCase):

    def test_manual_finance_migration_schema_is_preserved(self):
        up = MIGRATIONS_DIR / "0016_finance_manual_accounts.up.sql"
        down = MIGRATIONS_DIR / "0016_finance_manual_accounts.down.sql"
        sql = up.read_text(encoding="utf-8")
        self.assertIn("CREATE UNIQUE INDEX finance_manual_active_name_uidx", sql)
        self.assertIn("CREATE UNIQUE INDEX finance_manual_valuation_key_uidx", sql)
        self.assertNotIn("CREATE UNIQUE INDEX public.", sql)

    def test_repository_migration_is_discoverable(self):
        migrations = discover_migrations(MIGRATIONS_DIR)
        self.assertEqual(
            [(migration.version, migration.name) for migration in migrations[:len(HISTORICAL_MIGRATIONS)]],
            HISTORICAL_MIGRATIONS,
        )
        self.assertGreater(len(migrations), len(HISTORICAL_MIGRATIONS))
        self.assertEqual(
            [migration.version for migration in migrations],
            sorted(migration.version for migration in migrations),
        )
        self.assertGreater(migrations[-1].version, HISTORICAL_MIGRATIONS[-1][0])
        by_version = {migration.version: migration for migration in migrations}
        for version, name in (("0025", "finance_health_monitor"),
                              ("0026", "finance_connection_verification"),
                              ("0052", "codex_pace_preferences")):
            with self.subTest(version=version):
                migration = by_version[version]
                self.assertEqual(migration.name, name)
                self.assertEqual(migration.up_path.name, f"{version}_{name}.up.sql")
                self.assertIsNotNone(migration.down_path)
                self.assertEqual(migration.down_path.name, f"{version}_{name}.down.sql")
                self.assertTrue(migration.up_path.is_file())
                self.assertTrue(migration.down_path.is_file())
        self.assertLess([migration.version for migration in migrations].index("0025"),
                        [migration.version for migration in migrations].index("0026"))




    def test_fitness_garmin_migration_adds_partial_external_activity_uniqueness(self):
        up = (MIGRATIONS_DIR / "0011_fitness_garmin_running_results.up.sql").read_text(
            encoding="utf-8"
        )

        self.assertIn("ALTER TABLE public.fitness_running_workout_results", up)
        self.assertIn("external_provider text", up)
        self.assertIn("external_activity_id text", up)
        self.assertIn("fitness_running_results_external_activity_uidx", up)
        self.assertIn("WHERE external_provider IS NOT NULL", up)


    def test_fitness_weight_tracking_migration_enforces_daily_uniqueness(self):
        up = (MIGRATIONS_DIR / "0015_fitness_weight_tracking.up.sql").read_text(
            encoding="utf-8"
        )

        self.assertIn("CREATE TABLE public.fitness_weight_measurements", up)
        self.assertIn("weight_lb numeric(8, 2) NOT NULL", up)
        self.assertIn("fitness_weight_measurements_user_date_uidx", up)
        self.assertIn("(user_id, measurement_date)", up)
        self.assertIn("fitness_weight_reminder_runs_user_date_uidx", up)

    def test_service_health_migration_is_current_state_only(self):
        up = (
            MIGRATIONS_DIR / "0007_service_health_current_snapshot.up.sql"
        ).read_text(encoding="utf-8")

        self.assertIn("CREATE TABLE public.service_health_current_snapshot", up)
        self.assertIn("singleton_id text PRIMARY KEY", up)
        self.assertIn("snapshot jsonb NOT NULL", up)
        self.assertNotIn("history", up.lower())
        self.assertNotIn("event", up.lower())
        self.assertNotIn("uptime", up.lower())

    def test_discovers_up_and_down_migration(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            migrations_dir = Path(temp_dir)
            up = migrations_dir / "0001_auth_foundation.up.sql"
            down = migrations_dir / "0001_auth_foundation.down.sql"
            up.write_text("SELECT 1;\n", encoding="utf-8")
            down.write_text("SELECT 2;\n", encoding="utf-8")

            migrations = discover_migrations(migrations_dir)

            self.assertEqual(len(migrations), 1)
            self.assertEqual(migrations[0].version, "0001")
            self.assertEqual(migrations[0].name, "auth_foundation")
            self.assertEqual(migrations[0].up_path, up)
            self.assertEqual(migrations[0].down_path, down)
            self.assertEqual(
                migrations[0].checksum,
                hashlib.sha256(b"SELECT 1;\n").hexdigest(),
            )

    def test_rejects_duplicate_versions(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            migrations_dir = Path(temp_dir)
            for name in ("auth", "other"):
                (migrations_dir / f"0001_{name}.up.sql").write_text(
                    "SELECT 1;\n",
                    encoding="utf-8",
                )

            with self.assertRaisesRegex(RuntimeError, "Duplicate migration version"):
                discover_migrations(migrations_dir)

    def test_rejects_down_only_migration(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            migrations_dir = Path(temp_dir)
            (migrations_dir / "0001_auth.down.sql").write_text(
                "SELECT 1;\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(RuntimeError, "missing its up SQL"):
                discover_migrations(migrations_dir)

    def test_sha256_file_streams_file_content(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "migration.sql"
            content = b"SELECT gen_random_uuid();\n"
            path.write_bytes(content)

            self.assertEqual(sha256_file(path), hashlib.sha256(content).hexdigest())

    def test_rejects_changed_applied_migration(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            migrations_dir = Path(temp_dir)
            (migrations_dir / "0001_auth.up.sql").write_text(
                "SELECT 1;\n",
                encoding="utf-8",
            )
            migrations = discover_migrations(migrations_dir)

            with self.assertRaisesRegex(RuntimeError, "has been modified"):
                _validate_applied_checksums(
                    migrations,
                    {
                        "0001": {
                            "name": "auth",
                            "checksum": "wrong-checksum",
                            "applied_at": "2026-01-01T00:00:00+00:00",
                        }
                    },
                )

    def test_migration_lock_fails_fast_when_another_runner_holds_it(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = (False,)

        with self.assertRaisesRegex(RuntimeError, "already running"):
            _acquire_lock(conn)


if __name__ == "__main__":
    unittest.main()
