import json
import os
import unittest
from datetime import datetime, timezone

from unittest.mock import Mock, patch

from fastapi import HTTPException

from backend.routers import plex, plex_v2
from backend.services.plex_service import DownloadRequest


class PlexRouterCompatibilityTests(unittest.TestCase):

    def test_malformed_password_is_redacted_from_both_endpoint_errors(self):
        api = Mock()
        secret = "private archive secret"
        for model, endpoint, body in (
            (plex_v2.CreateSubmission, lambda request: plex_v2.create_submission(request, api), {
                "urls": "https://example.invalid/movie.mkv", "library": "Movies", "name": "Example",
            }),
            (DownloadRequest, plex.add_download, {
                "url": "https://example.invalid/movie.mkv", "category": "Movies", "name": "Example",
            }),
        ):
            with self.subTest(model=model.__name__):
                request = model.model_validate({
                    **body, "archive_password": {"value": secret},
                })
                with self.assertRaises(HTTPException) as caught:
                    endpoint(request)
                self.assertEqual(caught.exception.status_code, 422)
                self.assertEqual(caught.exception.detail, "Invalid archive password")
                self.assertNotIn(secret, repr(request))

        api.create_submission.assert_not_called()

    def test_malformed_password_is_redacted_with_other_validation_errors(self):
        for model, body in (
            (plex_v2.CreateSubmission, {
                "urls": "https://example.invalid/movie.mkv", "library": "Movies", "name": "",
            }),
            (DownloadRequest, {
                "url": {"value": "invalid"}, "category": "Movies", "name": "Example",
            }),
        ):
            with self.subTest(model=model.__name__):
                with self.assertRaises(ValueError) as caught:
                    model.model_validate({
                        **body, "archive_password": {"value": "private archive secret"},
                    })
                self.assertNotIn("private archive secret", repr(caught.exception.errors()))

    @patch("backend.services.plex_worker_mode.v2_submission_enabled", return_value=True)
    def test_v2_endpoint_forwards_password_without_echoing_it(self, _enabled):
        password = " Exact PASSWORD with spaces "
        api = Mock()
        api.create_submission.return_value = {
            "id": "6dbf95a6-2b4f-4c0c-9c50-01da15077b07",
            "job_id": "123",
            "outcome": "succeeded",
            "message": "Accepted",
        }
        request = plex_v2.CreateSubmission(
            urls="https://example.invalid/movie.mkv",
            library="Movies", name="Example", archive_password=password,
        )

        result = plex_v2.create_submission(request, api)

        self.assertEqual(api.create_submission.call_args.kwargs["archive_password"], password)
        self.assertNotIn(password, repr(request))
        self.assertNotIn(password, repr(result))

    @patch.dict(os.environ, {
        "REMIHUB_PLEX_V2_ENABLED": "1",
        "REMIHUB_PLEX_V2_ACCEPT_SUBMISSIONS": "1",
    })
    @patch("backend.routers.plex_v2.get_monitor_api")
    @patch("backend.services.plex_worker_mode.worker_mode", return_value="v2")
    def test_legacy_endpoint_forwards_password_in_v2_mode(self, _mode, get_api):
        api = Mock()
        api.create_submission.return_value = {
            "id": "6dbf95a6-2b4f-4c0c-9c50-01da15077b07",
            "job_id": "123", "outcome": "succeeded", "message": "Accepted",
        }
        get_api.return_value = api
        password = "  keep whitespace  "

        response = plex.add_download(DownloadRequest(
            url="https://example.invalid/movie.mkv",
            category="Movies", name="Example", archive_password=password,
        ))

        self.assertEqual(api.create_submission.call_args.kwargs["archive_password"], password)
        self.assertNotIn(password, response.body.decode())

    @patch.dict(os.environ, {
        "REMIHUB_PLEX_V2_ENABLED": "1",
        "REMIHUB_PLEX_V2_ACCEPT_SUBMISSIONS": "1",
    })
    @patch("backend.routers.plex_v2.get_monitor_api")
    @patch("backend.services.plex_worker_mode.worker_mode", return_value="v2")
    def test_legacy_android_submission_is_forwarded_to_v2(self, _mode, get_api):
        api = Mock()
        api.create_submission.return_value = {
            "id": "6dbf95a6-2b4f-4c0c-9c50-01da15077b07",
            "job_id": "123",
            "outcome": "succeeded",
            "message": "JD2 accepted submission; discovery is not yet confirmed",
        }
        get_api.return_value = api

        response = plex.add_download(DownloadRequest(
            url="https://example.invalid/movie.mkv",
            category="Movies",
            name="Example",
        ))

        self.assertEqual(response.status_code, 200)
        body = json.loads(response.body)
        self.assertTrue(body["success"])
        self.assertEqual(body["count"], 1)
        self.assertEqual(body["requests"][0]["request_id"], api.create_submission.return_value["id"])
        self.assertEqual(body["requests"][0]["jd2_job_id"], 123)
        api.create_submission.assert_called_once_with(
            urls="https://example.invalid/movie.mkv",
            library="Movies",
            name="Example",
        )

    @patch.dict(os.environ, {}, clear=True)
    @patch("backend.services.plex_worker_mode.worker_mode", return_value="v2")
    def test_legacy_submission_is_disabled_until_v2_is_enabled(self, _mode):
        with self.assertRaises(HTTPException) as raised:
            plex.add_download(DownloadRequest(
                url="https://example.invalid/movie.mkv",
                category="Movies",
                name="Example",
            ))

        self.assertEqual(raised.exception.status_code, 503)

    @patch.dict(os.environ, {
        "REMIHUB_PLEX_V2_ENABLED": "1",
        "REMIHUB_PLEX_V2_ACCEPT_SUBMISSIONS": "0",
    })
    @patch("backend.services.plex_worker_mode.worker_mode", return_value="v2")
    def test_legacy_submission_stays_paused_when_acceptance_flag_is_off(self, _mode):
        with self.assertRaises(HTTPException) as raised:
            plex.add_download(DownloadRequest(
                url="https://example.invalid/movie.mkv",
                category="Movies",
                name="Example",
            ))

        self.assertEqual(raised.exception.status_code, 503)

    @patch("backend.services.plex_worker_mode.worker_mode", return_value="v2")
    @patch("backend.routers.plex_v2.get_monitor_api")
    @patch("backend.services.plex_service.get_recent_download_requests")
    def test_recent_requests_merges_and_sorts_v2_and_legacy_rows(
        self, get_legacy, get_api, _mode
    ):
        from datetime import timedelta

        now = datetime.now(timezone.utc)
        get_legacy.return_value = {
            "success": True,
            "data": [{
                "id": "legacy-id",
                "url": "https://example.invalid/legacy.mkv",
                "name": "Legacy",
                "category": "Movies",
                "requested_at": now - timedelta(minutes=1),
            }],
        }
        api = Mock()
        api.repository.list_legacy_requests.return_value = [{
            "id": "v2-id",
            "url": "https://example.invalid/v2.mkv",
            "name": "V2",
            "category": "Movies",
            "requested_at": now,
        }]
        get_api.return_value = api

        response = plex.getRecentRequests()

        self.assertTrue(response["success"])
        self.assertEqual([row["id"] for row in response["data"]], ["v2-id", "legacy-id"])
        api.repository.list_legacy_requests.assert_called_once_with(limit=10)

    @patch("backend.services.plex_worker_mode.worker_mode", return_value="v2")
    @patch("backend.services.plex_service.cleanup_download")
    def test_legacy_cleanup_cannot_run_under_v2_worker(self, cleanup, _mode):
        from uuid import uuid4

        with self.assertRaises(HTTPException) as raised:
            plex.cleanup_download(uuid4())

        self.assertEqual(raised.exception.status_code, 503)
        cleanup.assert_not_called()


if __name__ == "__main__":
    unittest.main()
