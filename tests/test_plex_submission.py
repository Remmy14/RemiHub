import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from backend.services import jdownloader_api_service as jd2
from backend.services.plex_library import PlexPaths
from backend.services.plex_submission import submit_download


class SubmissionTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        root = Path(self.temp_dir.name)
        staging_root = root / "Temp"
        staging_root.mkdir()
        for library in ("Movies", "TV", "Concerts"):
            (staging_root / library).mkdir()

        self.paths = PlexPaths(
            staging_root,
            root,
        )

        self.pending = Mock()
        self.outcome = Mock()

        self.calls = Mock()
        self.calls.attach_mock(self.pending, "pending")
        self.calls.attach_mock(self.outcome, "outcome")

    def submit(
        self,
        urls="https://example.test/file",
        library="TV",
        archive_password=None,
    ):
        return submit_download(
            urls,
            library,
            "Example",
            paths=self.paths,
            record_pending=self.pending,
            record_outcome=self.outcome,
            archive_password=archive_password,
        )

    def test_persist_before_call_and_save_confirmed_job(self):
        with patch.object(
            jd2, "_call", return_value={"id": 42}
        ) as api:
            self.calls.attach_mock(api, "api")
            result = self.submit()

        submission = self.pending.call_args.args[0]

        self.assertEqual(
            result.submission_id,
            submission.submission_id,
        )

        self.assertEqual(result.jd2_job_id, 42)
        self.assertEqual(result.outcome, "succeeded")

        self.outcome.assert_called_once_with(result)

        self.assertEqual(
            [c[0] for c in self.calls.mock_calls],
            ["pending", "api", "outcome"],
        )

        endpoint, payload = api.call_args.args

        self.assertEqual(
            endpoint,
            "linkgrabberv2/addLinks",
        )

        self.assertEqual(
            payload["destinationFolder"],
            str(self.paths.submission_directory(
                "TV", submission.submission_id
            )),
        )
        self.assertTrue(submission.destination.is_dir())

        self.assertIn(
            str(submission.submission_id),
            payload["packageName"],
        )

        self.assertTrue(payload["assignJobID"])
        self.assertTrue(payload["autostart"])
        self.assertIs(payload["overwritePackagizerRules"], True)
        self.assertNotIn("extractPassword", payload)

    def test_archive_password_reaches_jd2_without_persistence_or_response(self):
        password = "  mixed Case:$\\\" unicode café  "
        with patch.object(jd2, "_call", return_value={"id": 42}) as api:
            result = self.submit(archive_password=password)

        self.assertEqual(api.call_args.args[1]["extractPassword"], password)
        self.assertNotIn(password, repr(self.pending.call_args.args[0]))
        self.assertNotIn(password, repr(result))
        self.assertNotIn(password, repr(self.outcome.call_args))

    def test_empty_archive_password_keeps_existing_jd2_payload(self):
        with patch.object(jd2, "_call", return_value={"id": 42}) as api:
            self.submit(archive_password="")
        self.assertNotIn("extractPassword", api.call_args.args[1])

    def test_multiline_submission_uses_one_uuid_and_one_job(self):
        with patch.object(
            jd2, "_call", return_value=42
        ) as api:
            self.submit(
                " https://example.test/a\n"
                "\n"
                "https://example.test/b "
            )

        self.pending.assert_called_once()
        api.assert_called_once()

        self.assertEqual(
            api.call_args.args[1]["links"],
            "https://example.test/a\nhttps://example.test/b",
        )

    def test_separate_submissions_have_unique_paths_and_names(self):
        with patch.object(
            jd2, "_call", side_effect=[42, 43]
        ) as api:
            first = self.submit(library="Concerts")
            second = self.submit(library="Concerts")

        self.assertNotEqual(
            first.submission_id,
            second.submission_id,
        )

        a, b = [c.args[1] for c in api.call_args_list]

        self.assertNotEqual(
            a["destinationFolder"],
            b["destinationFolder"],
        )

        self.assertNotEqual(
            a["packageName"],
            b["packageName"],
        )

        self.assertTrue(
            a["destinationFolder"].startswith(
                str(self.paths.staging_directory("Concerts")) + "/"
            )
        )

    def test_invalid_input_has_no_side_effects(self):
        with patch.object(jd2, "_call") as api:
            with self.assertRaises(ValueError):
                self.submit(" \n ")

            with self.assertRaises(ValueError):
                self.submit(library="../Movies")

        self.pending.assert_not_called()
        self.outcome.assert_not_called()
        api.assert_not_called()

    def test_missing_staging_parent_records_failure_without_jd2_call(self):
        self.paths = PlexPaths(
            Path(self.temp_dir.name) / "missing" / "Temp",
            Path(self.temp_dir.name) / "missing",
        )

        with patch.object(jd2, "_call") as api:
            result = self.submit()

        self.assertEqual(result.outcome, "failed")
        self.assertIsNone(result.jd2_job_id)
        self.assertIn("destination is unavailable", result.message)
        self.pending.assert_called_once()
        self.outcome.assert_called_once_with(result)
        api.assert_not_called()

    def test_relative_staging_path_rejected(self):
        self.paths = PlexPaths(
            Path("relative/Temp"),
            Path("relative"),
        )

        with patch.object(jd2, "_call") as api:
            with self.assertRaises(ValueError):
                self.submit()

        self.pending.assert_not_called()
        api.assert_not_called()

    def test_pending_write_failure_prevents_external_call(self):
        self.pending.side_effect = RuntimeError(
            "private DB details"
        )

        with patch.object(jd2, "_call") as api:
            result = self.submit()

        self.assertEqual(
            result.outcome,
            "not_attempted",
        )

        self.assertNotIn("private", result.message)

        api.assert_not_called()
        self.outcome.assert_not_called()

    def test_ambiguous_response_not_retried(self):
        with patch.object(
            jd2,
            "_call",
            side_effect=jd2.JDownloaderError(
                "timeout",
                ambiguous=True,
            ),
        ) as api:
            result = self.submit()

        self.assertEqual(result.outcome, "unknown")
        self.assertIsNone(result.jd2_job_id)

        api.assert_called_once()
        self.outcome.assert_called_once_with(result)

    def test_definite_rejection_recorded(self):
        with patch.object(
            jd2,
            "_call",
            side_effect=jd2.JDownloaderError("rejected"),
        ):
            result = self.submit()

        self.assertEqual(result.outcome, "failed")
        self.outcome.assert_called_once_with(result)

    def test_invalid_job_id_is_uncertain(self):
        with patch.object(
            jd2, "_call", return_value={"id": True}
        ) as api:
            result = self.submit()

        self.assertEqual(result.outcome, "unknown")
        api.assert_called_once()

    def test_outcome_write_failure_does_not_retry_jd2(self):
        self.outcome.side_effect = RuntimeError(
            "private DB details"
        )

        with patch.object(
            jd2, "_call", return_value=42
        ) as api:
            result = self.submit()

        self.assertEqual(result.outcome, "unknown")
        self.assertEqual(result.jd2_job_id, 42)
        self.assertNotIn("private", result.message)

        api.assert_called_once()
        self.outcome.assert_called_once()

    def test_original_jd2_client_call_remains_compatible(self):
        with patch.object(
            jd2, "_call", return_value=42
        ) as api:
            self.assertEqual(
                jd2.add_links("link", "/test", "TV"),
                42,
            )

        self.assertEqual(
            api.call_args.args[1]["packageName"],
            "RemiHub Automated Download - TV",
        )
        self.assertNotIn(
            "overwritePackagizerRules",
            api.call_args.args[1],
        )


if __name__ == "__main__":
    unittest.main()
