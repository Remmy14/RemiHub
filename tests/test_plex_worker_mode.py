import os
import tempfile
import threading
import unittest

from pathlib import Path
from unittest.mock import Mock, patch

from backend.services.plex_library import (
    LIBRARIES,
    PlexPaths,
)

from backend.services.plex_runtime import (
    RuntimeReport,
    RuntimeIssue,
)

from backend.services.plex_worker_mode import (
    worker_mode,
    legacy_submission_enabled,
    v2_submission_enabled,
)

from backend.tasks.plex_v2_worker import (
    exclusive_worker,
    run_cycles,
    validate_library_directories,
)


class WorkerModeTests(unittest.TestCase):

    def test_legacy_is_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(worker_mode(), "legacy")
            self.assertTrue(legacy_submission_enabled())
            self.assertFalse(v2_submission_enabled())

    def test_paused_disables_submissions(self):
        with patch.dict(
            os.environ,
            {
                "REMIHUB_PLEX_WORKER_MODE": "paused",
                "REMIHUB_PLEX_V2_ENABLED": "1",
                "REMIHUB_PLEX_V2_ACCEPT_SUBMISSIONS": "1",
            },
            clear=True,
        ):
            self.assertFalse(legacy_submission_enabled())
            self.assertFalse(v2_submission_enabled())

    def test_preview_does_not_enable_submission(self):
        with patch.dict(
            os.environ,
            {
                "REMIHUB_PLEX_WORKER_MODE": "v2",
                "REMIHUB_PLEX_V2_ENABLED": "1",
            },
            clear=True,
        ):
            self.assertFalse(legacy_submission_enabled())
            self.assertFalse(v2_submission_enabled())

    def test_explicit_v2_activation(self):
        with patch.dict(
            os.environ,
            {
                "REMIHUB_PLEX_WORKER_MODE": "v2",
                "REMIHUB_PLEX_V2_ENABLED": "1",
                "REMIHUB_PLEX_V2_ACCEPT_SUBMISSIONS": "1",
            },
            clear=True,
        ):
            self.assertFalse(legacy_submission_enabled())
            self.assertTrue(v2_submission_enabled())

    def test_invalid_mode_fails_closed(self):
        with patch.dict(
            os.environ,
            {
                "REMIHUB_PLEX_WORKER_MODE": "invalid",
            },
            clear=True,
        ):
            with self.assertRaises(ValueError):
                worker_mode()


class WorkerIntegrationTests(unittest.TestCase):

    def test_second_worker_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            with exclusive_worker(root):
                with self.assertRaises(BlockingIOError):
                    with exclusive_worker(root):
                        self.fail("Second worker acquired lock")

            # Lock released when previous owner exits.
            with exclusive_worker(root):
                pass

    def test_library_directories_must_exist(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            paths = PlexPaths(
                root / "Temp",
                root,
            )

            for library in LIBRARIES:
                paths.staging_directory(library).mkdir(
                    parents=True
                )

                paths.library_directory(library).mkdir()

            validate_library_directories(paths)

            paths.staging_directory("Concerts").rmdir()

            with self.assertRaises(OSError):
                validate_library_directories(paths)

    def test_cycle_publishes_health_observation(self):
        stop = threading.Event()

        runtime = Mock()

        runtime.run_once.return_value = RuntimeReport(
            libraries_updated=("Movies",),
        )

        def observe(**kwargs):
            stop.set()

        reporter = Mock(side_effect=observe)

        run_cycles(
            runtime,
            reporter,
            stop,
        )

        reporter.assert_called_once_with(
            poll_completed=True,
            library_scans=1,
            failure_kind=None,
        )

    def test_paused_cycle_not_reported_as_completed(self):
        stop = threading.Event()
        runtime = Mock()

        runtime.run_once.return_value = RuntimeReport(
            paused=True,
            issues=(
                RuntimeIssue(
                    "storage",
                    "runtime",
                    "PlacementError",
                ),
            ),
        )

        reporter = Mock(
            side_effect=lambda **kwargs: stop.set()
        )

        run_cycles(runtime, reporter, stop)

        reporter.assert_called_once_with(
            poll_completed=False,
            library_scans=0,
            failure_kind="v2_runtime",
        )

    def test_unexpected_cycle_failure_reported(self):
        stop = threading.Event()

        runtime = Mock()

        runtime.run_once.side_effect = RuntimeError(
            "Private information"
        )

        reporter = Mock(
            side_effect=lambda **kwargs: stop.set()
        )

        run_cycles(runtime, reporter, stop)

        reporter.assert_called_once_with(
            failure_kind="v2_runtime",
        )


if __name__ == "__main__":
    unittest.main()
