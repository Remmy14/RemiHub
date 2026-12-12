import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, Mock, patch

import requests
from fastapi import Depends, FastAPI, HTTPException

from backend.core.auth import get_current_principal, require_current_principal
from backend.routers import plex
from backend.services import jdownloader_api_service as jd2, plex_service


class JDownloaderClientTests(unittest.TestCase):
    def probe_session(self, *, payload=None, status_code=200, failure=None):
        response = Mock(status_code=status_code)
        if isinstance(payload, Exception):
            response.json.side_effect = payload
        else:
            response.json.return_value = payload
        session = MagicMock()
        session.__enter__.return_value = session
        if failure is not None:
            session.get.side_effect = failure
        else:
            session.get.return_value = response
        return session

    def test_version_probe_accepts_observed_response_and_reuses_client_settings(self):
        session = self.probe_session(payload={"data": 48637})
        with patch.object(requests, "Session", return_value=session), \
             patch.object(jd2, "_timeout", return_value=2.5):
            self.assertEqual(jd2.probe_version(), 48637)
        self.assertFalse(session.trust_env)
        session.get.assert_called_once_with(
            "http://127.0.0.1:3128/jd/version", timeout=2.5,
            allow_redirects=False,
        )
        session.post.assert_not_called()

    @patch.dict(os.environ, {"REMIHUB_JD2_LOCAL_PORT": "3129"})
    def test_local_api_port_can_select_an_isolated_loopback_jd2(self):
        session = self.probe_session(payload={"data": 48637})
        with patch.object(requests, "Session", return_value=session):
            self.assertEqual(jd2.probe_version(), 48637)

        self.assertEqual(
            session.get.call_args.args[0],
            "http://127.0.0.1:3129/jd/version",
        )

    def test_local_api_port_rejects_invalid_values(self):
        for port in ("0", "65536", "3128;127.0.0.1", "example.com", "-1"):
            with self.subTest(port=port), patch.dict(
                os.environ,
                {"REMIHUB_JD2_LOCAL_PORT": port},
            ):
                with self.assertRaises(jd2.JDownloaderError):
                    jd2._api_root()

    def test_version_probe_classifies_connection_refused_and_timeout(self):
        for failure, reason in (
            (requests.ConnectionError("connection refused"), "connection_failure"),
            (requests.Timeout("timed out"), "timeout"),
        ):
            with self.subTest(reason=reason):
                session = self.probe_session(failure=failure)
                with patch.object(requests, "Session", return_value=session):
                    with self.assertRaises(jd2.JDownloaderProbeError) as caught:
                        jd2.probe_version()
                self.assertEqual(caught.exception.reason, reason)
                self.assertNotIn(str(failure), str(caught.exception))

    def test_version_probe_rejects_malformed_and_unexpected_responses(self):
        for payload in (
            ValueError("malformed JSON"), {}, {"data": None},
            {"data": "48637"}, {"data": True}, {"data": 0},
            {"error": "bad", "data": 48637}, [48637],
        ):
            with self.subTest(payload=payload):
                session = self.probe_session(payload=payload)
                with patch.object(requests, "Session", return_value=session):
                    with self.assertRaises(jd2.JDownloaderProbeError) as caught:
                        jd2.probe_version()
                self.assertEqual(caught.exception.reason, "invalid_response")

    def test_version_probe_rejects_redirect_http_and_protocol_errors(self):
        for session, reason, status in (
            (self.probe_session(status_code=302), "redirect", None),
            (self.probe_session(status_code=503), "http_error", 503),
            (self.probe_session(failure=requests.exceptions.InvalidURL("bad URL")),
             "protocol_error", None),
        ):
            with self.subTest(reason=reason, status=status):
                with patch.object(requests, "Session", return_value=session):
                    with self.assertRaises(jd2.JDownloaderProbeError) as caught:
                        jd2.probe_version()
                self.assertEqual(caught.exception.reason, reason)
                self.assertEqual(caught.exception.status_code, status)

    def test_queries_request_verified_optional_metadata(self):
        with patch.object(jd2, "_call", side_effect=[[], []]) as call:
            jd2.query_links("downloadsV2", [42])
            jd2.query_packages([900])
        link_query = call.call_args_list[0].args[1]
        package_query = call.call_args_list[1].args[1]
        self.assertTrue(link_query["enabled"])
        self.assertTrue(link_query["packageUUID"])
        self.assertTrue(package_query["name"])
        self.assertTrue(package_query["childCount"])

    def test_extraction_calls_use_local_contract(self):
        with patch.object(jd2, "_call", side_effect=[[], []]) as call:
            self.assertEqual(jd2.get_extraction_queue(), [])
            self.assertEqual(jd2.get_archive_info([11], [22]), [])
        self.assertEqual(call.call_args_list[0].args, ("extraction/getQueue",))
        self.assertEqual(call.call_args_list[1].args,
                         ("extraction/getArchiveInfo", [11], [22]))

    def test_submission_uses_local_json_api_and_returns_job_id(self):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {"data": {"id": 42}}
        session = MagicMock()
        session.post.return_value = response
        session.__enter__.return_value = session
        with patch.object(requests, "Session", return_value=session):
            result = jd2.add_links("https://example.test/secret", "/mnt/plex-pool/Temp/TV", "TV")
        self.assertEqual(result, 42)
        self.assertFalse(session.trust_env)
        args, kwargs = session.post.call_args
        self.assertEqual(args[0], "http://127.0.0.1:3128/linkgrabberv2/addLinks")
        self.assertTrue(kwargs["json"]["params"][0]["assignJobID"])
        self.assertTrue(kwargs["json"]["params"][0]["autostart"])
        self.assertEqual(kwargs["json"]["params"][0]["packageName"],
                         "RemiHub Automated Download - TV")
        self.assertEqual(kwargs["json"]["params"][0]["destinationFolder"], "/mnt/plex-pool/Temp/TV")
        self.assertNotIn("extractPassword", kwargs["json"]["params"][0])
        self.assertFalse(kwargs["allow_redirects"])

    def test_submission_password_is_sent_unchanged_in_add_links_payload(self):
        password = "  spaced Unicode café:$\\\"  "
        with patch.object(jd2, "_call", return_value={"id": 42}) as call:
            jd2.add_links("https://example.test/file", "/tmp", "TV",
                          archive_password=password)
        self.assertEqual(call.call_args.args[0], "linkgrabberv2/addLinks")
        self.assertEqual(call.call_args.args[1]["extractPassword"], password)

    def test_redirect_is_rejected_without_following(self):
        response = Mock(status_code=302)
        session = MagicMock()
        session.__enter__.return_value = session
        session.post.return_value = response
        with patch.object(requests, "Session", return_value=session):
            with self.assertRaises(jd2.JDownloaderError):
                jd2.get_version()
        self.assertEqual(session.post.call_count, 1)

    def test_timeout_and_connection_failure_are_ambiguous(self):
        for failure in (requests.Timeout(), requests.ConnectionError()):
            session = MagicMock()
            session.post.side_effect = failure
            session.__enter__.return_value = session
            with patch.object(requests, "Session", return_value=session):
                with self.assertRaises(jd2.JDownloaderError) as caught:
                    jd2.add_links("https://example.test/secret", "/tmp", "TV")
            self.assertTrue(caught.exception.ambiguous)
            self.assertNotIn("secret", str(caught.exception))

    def test_api_error_and_invalid_id_are_not_success(self):
        for data in ({"error": "bad"}, {"data": {"id": "bad"}}):
            response = Mock()
            response.status_code = 200
            response.json.return_value = data
            session = MagicMock()
            session.post.return_value = response
            session.__enter__.return_value = session
            with patch.object(requests, "Session", return_value=session):
                with self.assertRaises(jd2.JDownloaderError):
                    jd2.add_links("https://example.test/secret", "/tmp", "TV")


class SubmissionTests(unittest.TestCase):
    def request(self, url):
        return plex_service.DownloadRequest(url=url, name="Show", category="TV")

    @patch.object(plex_service, "_execute_write")
    @patch.object(plex_service.jd2, "add_links", side_effect=[101, 202])
    def test_multiline_submission_persists_independent_ids(self, add_links, write):
        result = plex_service.submit_downloads(self.request("https://one.test\n\n https://two.test "))
        self.assertTrue(result["success"])
        self.assertEqual(result["message"], "Download job added.")
        self.assertEqual(len(result["requests"]), 2)
        self.assertNotEqual(result["requests"][0]["request_id"], result["requests"][1]["request_id"])
        self.assertEqual([item["jd2_job_id"] for item in result["requests"]], [101, 202])
        self.assertEqual(write.call_count, 4)
        self.assertEqual(add_links.call_args_list[1].args[0], "https://two.test")

    @patch.object(plex_service, "_execute_write")
    @patch.object(plex_service.jd2, "add_links", side_effect=[101, 202])
    def test_legacy_submission_passes_password_to_each_job_without_storing_it(self, add_links, write):
        password = "  Keep This Exact  "
        request = plex_service.DownloadRequest(
            url="https://one.test\nhttps://two.test", name="Show",
            category="TV", archive_password=password,
        )

        result = plex_service.submit_downloads(request)

        self.assertEqual(add_links.call_count, 2)
        for call in add_links.call_args_list:
            self.assertEqual(call.kwargs["archive_password"], password)
        for call in write.call_args_list:
            self.assertNotIn(password, repr(call.args))
        self.assertNotIn(password, repr(result))
        self.assertNotIn(password, repr(request))

    @patch.object(plex_service, "_execute_write")
    @patch.object(plex_service.jd2, "add_links", side_effect=[101, jd2.JDownloaderError("timeout", ambiguous=True)])
    def test_partial_failure_is_not_reported_as_success(self, _add, write):
        result = plex_service.submit_downloads(self.request("https://one.test\nhttps://two.test"))
        self.assertFalse(result["success"])
        self.assertEqual([item["submission_outcome"] for item in result["requests"]], ["succeeded", "unknown"])
        self.assertEqual(write.call_args_list[-1].args[1][1], "unknown")

    @patch.object(plex_service, "_execute_write")
    @patch.object(plex_service.jd2, "add_links", side_effect=jd2.JDownloaderError("API rejected request"))
    def test_definite_api_failure_is_recorded(self, add, write):
        result = plex_service.submit_downloads(self.request("https://one.test"))
        self.assertFalse(result["success"])
        self.assertEqual(result["requests"][0]["submission_outcome"], "failed")
        self.assertEqual(write.call_args_list[-1].args[1][1], "failed")
        add.assert_called_once()

    @patch.object(plex_service, "_execute_write", side_effect=RuntimeError("database unavailable"))
    @patch.object(plex_service.jd2, "add_links")
    def test_persistence_failure_prevents_submission(self, add, _write):
        result = plex_service.submit_downloads(self.request("https://one.test"))
        self.assertFalse(result["success"])
        add.assert_not_called()

    @patch.object(plex_service, "_execute_write")
    @patch.object(plex_service.jd2, "add_links", return_value=101)
    def test_android_response_fields_and_no_folderwatch(self, _add, _write):
        with patch.object(plex_service, "_write_crawljob_file") as legacy:
            response = plex.add_download(self.request("https://one.test"))
        payload = json.loads(response.body)
        self.assertTrue(payload["success"])
        self.assertIn("message", payload)
        legacy.assert_not_called()


class MonitoringTests(unittest.TestCase):
    def setUp(self):
        self.tracking_patch = patch.object(
            plex_service, "read_tracking",
            return_value={"links": [], "processed": [], "event": None},
        )
        self.sync_patch = patch.object(plex_service, "sync_link_inventory")
        self.packages_patch = patch.object(plex_service.jd2, "query_packages", return_value=[])
        self.lifecycle_patch = patch.object(plex_service, "record_request_lifecycle")
        self.reconcile_patch = patch.object(plex_service, "reconcile_late_file_ownership")
        self.tracking_patch.start()
        self.sync_patch.start()
        self.packages_patch.start()
        self.lifecycle_patch.start()
        self.reconcile_patch.start()

    def tearDown(self):
        self.reconcile_patch.stop()
        self.lifecycle_patch.stop()
        self.packages_patch.stop()
        self.sync_patch.stop()
        self.tracking_patch.stop()

    def row(self, job_id=42, outcome="succeeded"):
        return {"id": uuid.uuid4(), "name": "Show", "category": "TV",
                "requested_at": datetime(2026, 10, 28), "jd2_job_id": job_id,
                "submission_outcome": outcome}

    def test_logical_archive_keys_distinguish_sets_inside_one_package(self):
        keys = []
        for part in range(1, 19):
            key, title = plex_service._logical_group({
                "id": part, "package_id": 900, "name": f"Movie.part{part:02}.rar"
            }, f"request-{part % 5}")
            keys.append(key)
            self.assertEqual(title, "Movie")
        self.assertEqual(len(set(keys)), 1)
        other, _ = plex_service._logical_group({
            "id": 19, "package_id": 900, "name": "Other.part01.rar"
        }, "request-1")
        self.assertNotEqual(keys[0], other)
        different_package, _ = plex_service._logical_group({
            "id": 20, "package_id": 901, "name": "Movie.part01.rar"
        }, "request-1")
        self.assertNotEqual(keys[0], different_package)

    def test_ambiguous_names_and_missing_package_do_not_merge(self):
        first = plex_service._logical_group({"id": 1, "package_id": 900,
                                               "name": "Film A.mkv"}, "request-1")
        second = plex_service._logical_group({"id": 2, "package_id": 900,
                                                "name": "Film B.mkv"}, "request-1")
        self.assertNotEqual(first[0], second[0])
        subtitle = plex_service._logical_group({"id": 6, "package_id": 900,
                                                  "name": "Film A.srt"}, "request-2")
        self.assertEqual(first[0], subtitle[0])
        without_package = plex_service._logical_group({"id": 3, "package_id": None,
                                                        "name": "Movie.part03.rar"}, "request-1")
        self.assertEqual(without_package[0], "request:request-1:archive:movie")
        episode_one = plex_service._logical_group({"id": 4, "package_id": 900,
                                                    "name": "Show.S01E01.mkv"}, "request-1")
        episode_two = plex_service._logical_group({"id": 5, "package_id": 900,
                                                    "name": "Show.S01E02.mkv"}, "request-1")
        self.assertNotEqual(episode_one[0], episode_two[0])

    @patch.object(plex_service.jd2, "query_links")
    def test_missing_job_uuid_uses_only_persisted_link_identity(self, query):
        query.side_effect = lambda source, *_: [] if source == "linkgrabberv2" else [
            {"uuid": 7, "packageUUID": 900, "name": "Movie.part01.rar",
             "bytesLoaded": 20, "bytesTotal": 100, "finished": False},
            {"uuid": 8, "packageUUID": 900, "name": "Unowned.part01.rar",
             "bytesLoaded": 20, "bytesTotal": 100, "finished": False},
        ]
        files, truncated = plex_service._query_job_files([42], known_link_jobs={"7": 42})
        self.assertFalse(truncated)
        self.assertEqual([item["id"] for item in files[42]], [7])
        self.assertEqual(files[42][0]["job_id"], 42)

    @patch.object(plex_service.jd2, "query_links")
    def test_linkgrabber_uuid_with_explicit_job_updates_jobless_download_progress(self, query):
        def fetch(source, *_):
            if source == "linkgrabberv2":
                return [{"uuid": 7, "jobUUID": 42, "name": "Movie.part01.rar"}]
            return [{"uuid": 7, "packageUUID": 900, "name": "Movie.part01.rar",
                     "bytesLoaded": 100, "bytesTotal": 100, "finished": True}]

        query.side_effect = fetch
        files, truncated = plex_service._query_job_files([42])
        self.assertFalse(truncated)
        self.assertEqual(len(files[42]), 1)
        self.assertEqual(files[42][0]["source"], "downloads")
        self.assertEqual(files[42][0]["bytes_downloaded"], 100)
        self.assertTrue(files[42][0]["finished"])

    @patch.object(plex_service.jd2, "query_links")
    def test_three_conflicting_tracking_jobs_never_claim_jobless_link(self, query):
        tracking = {str(job): {"links": [{"link_id": 7, "jd2_job_id": job}]}
                    for job in (41, 42, 43)}
        owners = plex_service._known_link_jobs(tracking)
        self.assertIn("7", owners)
        self.assertIsNone(owners["7"])
        query.side_effect = lambda source, *_: [] if source == "linkgrabberv2" else [
            {"uuid": 7, "packageUUID": 900, "name": "Movie.part01.rar",
             "bytesLoaded": 20, "bytesTotal": 100, "finished": False},
        ]
        files, truncated = plex_service._query_job_files([41, 42, 43], known_link_jobs=owners)
        self.assertFalse(truncated)
        self.assertTrue(all(not files[job] for job in (41, 42, 43)))

    def test_discovery_includes_older_unresolved_and_active_jobs(self):
        old = datetime(2025, 1, 1, tzinfo=timezone.utc)
        rows = [self.row(job_id=job) for job in (41, 42, 43)]
        for row in rows:
            row["requested_at"] = old
        tracking = {
            str(rows[0]["id"]): {"links": []},
            str(rows[1]["id"]): {"links": [{"finished": False}]},
            str(rows[2]["id"]): {"links": [{"finished": True}]},
        }
        self.assertEqual(plex_service._discovery_jobs(rows, tracking), [41, 42])
        for row, unresolved, active in zip(rows, (True, False, False), (False, True, False)):
            row["needs_discovery"] = unresolved
            row["has_unfinished_links"] = active
        self.assertEqual(plex_service._discovery_jobs(rows), [41, 42])

    def test_older_discovery_rotates_with_a_bounded_probe_window(self):
        rows = [self.row(job_id=job) for job in range(100, 112)]
        for row in rows:
            row["requested_at"] = datetime(2025, 1, 1, tzinfo=timezone.utc)
            row["needs_discovery"] = True
        start = datetime(2026, 11, 15, tzinfo=timezone.utc)
        first = plex_service._discovery_jobs(rows, now=start)
        second = plex_service._discovery_jobs(rows, now=start + timedelta(seconds=30))
        self.assertEqual(len(first), plex_service.MAX_DISCOVERY_JOBS)
        self.assertEqual(len(second), plex_service.MAX_DISCOVERY_JOBS)
        self.assertNotEqual(set(first), set(second))

    @patch.object(plex_service, "_read_requests")
    @patch.object(plex_service.jd2, "query_links")
    def test_unowned_jobless_links_are_not_claimed_from_filter_alone(self, query, read):
        row = self.row()
        row["requested_at"] = datetime.now(timezone.utc)
        read.return_value = [row]
        links = [{"uuid": part, "packageUUID": 900, "name": f"Movie.part{part:02}.rar",
                  "bytesLoaded": 20, "bytesTotal": 100, "speed": 10,
                  "status": "Downloading", "finished": False} for part in range(1, 6)]

        def filtered(source, ids, start, max_results=200):
            if source == "linkgrabberv2" or start:
                return []
            return links if ids == [42] else []

        query.side_effect = filtered
        item = plex_service.get_downloads()["data"][0]
        self.assertEqual(item["files"], [])
        self.assertIsNone(item["percentage_complete"])

    @patch.object(plex_service, "_read_requests")
    @patch.object(plex_service.jd2, "query_links")
    def test_unowned_jobless_multipart_links_stay_unassigned_with_empty_linkgrabber(self, query, read):
        row = self.row()
        read.return_value = [row]
        links = [{"uuid": part, "packageUUID": 900,
                  "name": f"Movie.part{part:02}.rar", "bytesLoaded": 20,
                  "bytesTotal": 100, "speed": 10, "finished": False}
                 for part in range(1, 6)]
        query.side_effect = lambda source, *_: [] if source == "linkgrabberv2" else links
        plex_service.jd2.query_packages.return_value = [{
            "uuid": 900, "name": "RemiHub Automated Download - TV",
            "childCount": 5, "saveTo": "/mnt/plex-pool/Temp/TV",
        }]
        item = plex_service.get_downloads()["data"][0]
        self.assertEqual(item["files"], [])
        self.assertIsNone(item["percentage_complete"])
        self.assertEqual(plex_service.sync_link_inventory.call_args.args[1], [])

    @patch.object(plex_service, "_read_requests")
    @patch.object(plex_service.jd2, "query_links")
    def test_shared_package_without_per_link_owner_stays_unassigned(self, query, read):
        rows = [self.row(job_id=job) for job in range(41, 46)]
        read.return_value = rows
        links = [{"uuid": part, "packageUUID": 900,
                  "name": f"Movie.part{part:02}.rar", "bytesLoaded": 20,
                  "bytesTotal": 100, "speed": 10, "finished": False}
                 for part in range(1, 6)]
        # Manual or otherwise unowned links cannot be assigned from a shared
        # package, even when a query returns them for several RemiHub jobs.
        query.side_effect = lambda source, *_: [] if source == "linkgrabberv2" else links
        plex_service.jd2.query_packages.return_value = [{
            "uuid": 900, "name": "RemiHub Automated Download - TV",
            "childCount": 5, "saveTo": "/mnt/plex-pool/Temp/TV",
        }]
        summaries = plex_service.get_downloads()["data"]
        self.assertEqual(len(summaries), 5)
        self.assertTrue(all(not summary["files"] for summary in summaries))
        self.assertTrue(all(summary["percentage_complete"] is None for summary in summaries))
        self.assertEqual(plex_service.sync_link_inventory.call_count, 5)
        self.assertTrue(all(call.args[1] == []
                            for call in plex_service.sync_link_inventory.call_args_list))

    @patch.object(plex_service, "_read_requests")
    @patch.object(plex_service.jd2, "query_links")
    def test_remihub_multipart_jobs_group_and_sync_their_own_links(self, query, read):
        rows = [self.row(job_id=job) for job in range(41, 48)]
        read.return_value = rows
        links = [{"uuid": part, "jobUUID": 40 + part, "packageUUID": 900,
                  "name": f"Movie.part{part:02}.rar", "bytesLoaded": 20,
                  "bytesTotal": 100, "speed": 10, "finished": False}
                 for part in range(1, 6)]
        query.side_effect = lambda source, *_: [] if source == "linkgrabberv2" else links
        plex_service.jd2.query_packages.return_value = [{
            "uuid": 900, "name": "RemiHub Automated Download - TV",
            "childCount": 5, "saveTo": "/mnt/plex-pool/Temp/TV",
        }]
        summaries = plex_service.get_downloads()["data"]
        self.assertEqual(len(summaries), 7)
        self.assertEqual([summary["files"][0]["id"] for summary in summaries[:5]],
                         [1, 2, 3, 4, 5])
        self.assertEqual(len({summary["files"][0]["logical_group_key"]
                              for summary in summaries[:5]}), 1)
        self.assertTrue(all(summary["percentage_complete"] == 20 for summary in summaries[:5]))
        self.assertTrue(all(not summary["files"] for summary in summaries[5:]))
        self.assertEqual([call.args[1][0]["id"] for call in
                          plex_service.sync_link_inventory.call_args_list[:5]],
                         [1, 2, 3, 4, 5])
        self.assertTrue(all(call.args[1] == [] for call in
                            plex_service.sync_link_inventory.call_args_list[5:]))

    @patch.object(plex_service.jd2, "query_links")
    def test_mixed_job_jobless_links_never_inherit_package_owner(self, query):
        query.side_effect = lambda source, *_: [] if source == "linkgrabberv2" else [
            {"uuid": 7, "packageUUID": 900, "name": "Movie.part01.rar", "finished": False},
            {"uuid": 8, "packageUUID": 900, "name": "Other.part01.rar", "finished": False},
            {"uuid": 9, "jobUUID": 42, "packageUUID": 900,
             "name": "Movie.part02.rar", "finished": False},
            {"uuid": 10, "jobUUID": 43, "packageUUID": 900,
             "name": "Other.part02.rar", "finished": False},
        ]
        plex_service.jd2.query_packages.return_value = [{
            "uuid": 900, "name": "RemiHub Automated Download - TV [request-42]", "childCount": 4,
        }]
        files, _ = plex_service._query_job_files([42, 43], include_packages=True)
        self.assertEqual([file["id"] for file in files[42]], [9])
        self.assertEqual([file["id"] for file in files[43]], [10])

    @patch.object(plex_service.jd2, "query_links")
    def test_filtered_explicit_job_uuid_can_resolve_jobless_global_link(self, query):
        link = {"uuid": 7, "packageUUID": 900, "name": "Movie.part01.rar",
                "bytesLoaded": 20, "bytesTotal": 100, "finished": False}
        calls = [0]

        def fetch(source, ids, start, max_results=200):
            if source == "linkgrabberv2" or start:
                return []
            calls[0] += 1
            return [link] if calls[0] == 1 else [{**link, "jobUUID": 42}]

        query.side_effect = fetch
        files, truncated = plex_service._query_job_files([42], discover_job_ids=[42])
        self.assertFalse(truncated)
        self.assertEqual([file["id"] for file in files[42]], [7])
        self.assertEqual(files[42][0]["job_id"], 42)

    @patch.object(plex_service.jd2, "query_links")
    def test_monitor_refresh_can_discover_initial_jobless_link(self, query):
        from contextlib import contextmanager
        row = self.row()
        row["requested_at"] = datetime.now(timezone.utc)
        link = {"uuid": 7, "packageUUID": 900, "name": "Movie.part01.rar",
                "bytesLoaded": 20, "bytesTotal": 100, "finished": False}
        calls = [0]

        def fetch(source, ids, start, max_results=200):
            if source == "linkgrabberv2" or start:
                return []
            calls[0] += 1
            return [link] if calls[0] == 1 else [{**link, "jobUUID": 42}]

        query.side_effect = fetch
        cursor = MagicMock()
        cursor.description = [(key,) for key in (*row.keys(), "needs_discovery", "has_unfinished_links")]
        cursor.fetchall.side_effect = [[(*row.values(), True, False)], []]

        @contextmanager
        def transaction():
            yield cursor

        with patch.object(plex_service, "_transaction", transaction):
            plex_service.refresh_link_inventory()
        self.assertEqual(plex_service.sync_link_inventory.call_args.args[1][0]["id"], 7)
        plex_service.reconcile_late_file_ownership.assert_called_once_with()

    @patch.object(plex_service.jd2, "query_links")
    def test_monitor_updates_tracked_part_and_discovers_later_jobless_part(self, query):
        from contextlib import contextmanager
        row = self.row()
        row["requested_at"] = datetime(2025, 1, 1, tzinfo=timezone.utc)
        phase = [0]
        calls = [0]

        def fetch(source, ids, start, max_results=200):
            if source == "linkgrabberv2" or start:
                return []
            calls[0] += 1
            links = [{"uuid": 7, "packageUUID": 900, "name": "Movie.part01.rar",
                      "bytesLoaded": 100 if phase[0] else 20, "bytesTotal": 100,
                      "finished": bool(phase[0])}]
            if phase[0]:
                links.append({"uuid": 8, "packageUUID": 900, "name": "Movie.part02.rar",
                              "bytesLoaded": 100, "bytesTotal": 100, "finished": True})
                if calls[0] > 1:
                    links[-1]["jobUUID"] = 42
            return links

        query.side_effect = fetch
        cursor = MagicMock()
        cursor.description = [(key,) for key in (*row.keys(), "needs_discovery", "has_unfinished_links")]

        @contextmanager
        def transaction():
            cursor.fetchall.side_effect = [[(*row.values(), False, True)], [(7, 42)]]
            yield cursor

        with patch.object(plex_service, "_transaction", transaction):
            plex_service.refresh_link_inventory()
            first = plex_service.sync_link_inventory.call_args.args[1]
            self.assertEqual([(file["id"], file["finished"]) for file in first], [(7, False)])
            phase[0] = 1
            calls[0] = 0
            plex_service.refresh_link_inventory()
            second = plex_service.sync_link_inventory.call_args.args[1]
        self.assertEqual({(file["id"], file["finished"]) for file in second},
                         {(7, True), (8, True)})
        self.assertEqual(plex_service.reconcile_late_file_ownership.call_count, 2)
        self.assertTrue(any(call.args[1] == [42] for call in query.call_args_list))

    @patch.object(plex_service.jd2, "query_links")
    def test_unverified_filter_cannot_claim_jobless_links(self, query):
        link = {"uuid": 7, "packageUUID": 900, "name": "Movie.part01.rar",
                "bytesLoaded": 20, "bytesTotal": 100, "finished": False}
        query.side_effect = lambda source, ids, start, max_results=200: (
            [] if source == "linkgrabberv2" or start else [link])
        files, _ = plex_service._query_job_files([42], discover_job_ids=[42])
        self.assertEqual(files[42], [])

    @patch.object(plex_service.jd2, "query_links")
    def test_jobless_link_seen_under_multiple_filters_is_ambiguous(self, query):
        link = {"uuid": 7, "packageUUID": 900, "name": "Movie.part01.rar",
                "bytesLoaded": 20, "bytesTotal": 100, "finished": False}
        query.side_effect = lambda source, ids, start, max_results=200: (
            [] if source == "linkgrabberv2" or ids == [2**63 - 1] or start else [link])
        files, _ = plex_service._query_job_files([42, 43], discover_job_ids=[42, 43])
        self.assertEqual(files[42], [])
        self.assertEqual(files[43], [])

    def test_contradictory_byte_counts_hide_percentage(self):
        row = self.row()
        files = [plex_service._file({"uuid": 1, "name": "Movie.part01.rar",
                                      "bytesLoaded": 30, "bytesTotal": 0,
                                      "finished": False}, "downloads")]
        summary = plex_service._summary(row, files)
        self.assertIsNone(summary["percentage_complete"])
        self.assertIsNone(summary["total_bytes"])

    @patch.object(plex_service, "_read_requests")
    @patch.object(plex_service.jd2, "query_links", return_value=[])
    def test_persisted_links_remain_groupable_without_live_job_uuid(self, _query, read):
        read.return_value = [self.row()]
        links = [{"link_id": part, "jd2_job_id": 42, "package_id": 900,
                  "name": f"Movie.part{part:02}.rar", "kind": "archive",
                  "finished": False, "extraction_status": None} for part in range(1, 6)]
        with patch.object(plex_service, "read_tracking", return_value={
            "links": links, "processed": [], "event": None,
        }):
            item = plex_service.get_downloads()["data"][0]
        self.assertEqual(len(item["files"]), 5)
        self.assertEqual({file["source"] for file in item["files"]}, {"persisted"})
        self.assertEqual(len({file["logical_group_key"] for file in item["files"]}), 1)
        self.assertIsNone(item["total_bytes"])

    @patch.object(plex_service, "_read_requests")
    @patch.object(plex_service.jd2, "query_links")
    def test_partial_live_inventory_keeps_persisted_links_without_claiming_completion(self, query, read):
        read.return_value = [self.row()]
        links = [{"link_id": part, "jd2_job_id": 42, "package_id": 900,
                  "name": f"Movie.part{part:02}.rar", "kind": "archive",
                  "finished": True, "extraction_status": None} for part in range(1, 3)]
        query.side_effect = lambda source, *_: [] if source == "linkgrabberv2" else [
            {"uuid": 1, "jobUUID": 42, "packageUUID": 900,
             "name": "Movie.part01.rar", "bytesLoaded": 100, "bytesTotal": 100,
             "finished": True}]
        with patch.object(plex_service, "read_tracking", return_value={
            "links": links, "processed": [], "event": None,
        }):
            item = plex_service.get_downloads()["data"][0]
        self.assertEqual(len(item["files"]), 2)
        self.assertEqual({file["source"] for file in item["files"]}, {"downloads", "persisted"})
        self.assertTrue(item["inventory_incomplete"])
        self.assertEqual(item["state"], "unavailable")
        self.assertIsNone(item["bytes_downloaded"])
        self.assertIsNone(item["total_bytes"])
        self.assertIsNone(item["percentage_complete"])
        self.assertIsNone(item["download_speed"])
        self.assertIsNone(item["eta"])

    @patch.object(plex_service, "_read_requests")
    @patch.object(plex_service.jd2, "query_links")
    def test_multiple_files_follow_job_when_package_changes(self, query, read):
        read.return_value = [self.row()]
        def fetch(source, ids, start):
            if start:
                return []
            if source == "linkgrabberv2":
                return []  # Auto-confirmed links have left LinkGrabber.
            return [
                {"uuid": 1, "jobUUID": 42, "packageUUID": 900, "name": "one.mkv",
                 "bytesLoaded": 50, "bytesTotal": 100, "speed": 10, "eta": 5, "finished": False},
                {"uuid": 2, "jobUUID": 42, "packageUUID": 901, "name": "two.mkv",
                 "bytesLoaded": 100, "bytesTotal": 100, "speed": 0, "finished": True},
            ]
        query.side_effect = fetch
        item = plex_service.get_downloads()["data"][0]
        self.assertEqual(item["state"], "downloading")
        self.assertEqual(item["discovered_files"], 2)
        self.assertEqual(item["finished_files"], 1)
        self.assertEqual(item["bytes_downloaded"], 150)
        self.assertEqual(item["total_bytes"], 200)
        self.assertEqual(item["percentage_complete"], 75.0)
        self.assertEqual(item["download_speed"], 10)
        self.assertEqual(item["eta"], 5)
        self.assertEqual({f["id"] for f in item["files"]}, {1, 2})

    @patch.object(plex_service, "_read_requests")
    @patch.object(plex_service.jd2, "query_links")
    def test_job_correlation_survives_linkgrabber_transition(self, query, read):
        read.return_value = [self.row()]
        query.side_effect = lambda source, *_: (
            [{"uuid": 7, "jobUUID": 42, "packageUUID": 11, "name": "show.mkv"}]
            if source == "linkgrabberv2" else []
        )
        self.assertEqual(plex_service.get_downloads()["data"][0]["state"], "discovering")
        query.side_effect = lambda source, *_: (
            [] if source == "linkgrabberv2" else
            [{"uuid": 8, "jobUUID": 42, "packageUUID": 99, "name": "show.mkv",
              "bytesLoaded": 100, "bytesTotal": 100, "finished": True}]
        )
        moved = plex_service.get_downloads()["data"][0]
        self.assertEqual(moved["state"], "download_complete")
        self.assertEqual(moved["jd2_job_id"], 42)
        self.assertEqual(moved["files"][0]["id"], 8)

    @patch.object(plex_service, "_read_requests")
    @patch.object(plex_service.jd2, "query_links")
    def test_unknown_size_and_eta(self, query, read):
        read.return_value = [self.row()]
        query.side_effect = lambda source, *_: [] if source == "linkgrabberv2" else [
            {"uuid": 1, "jobUUID": 42, "name": "unknown.mkv", "bytesLoaded": 10, "finished": False}
        ]
        item = plex_service.get_downloads()["data"][0]
        self.assertIsNone(item["total_bytes"])
        self.assertIsNone(item["percentage_complete"])
        self.assertIsNone(item["eta"])

    @patch.object(plex_service, "_read_requests")
    @patch.object(plex_service.jd2, "query_packages")
    @patch.object(plex_service.jd2, "query_links")
    def test_detail_uses_package_extraction_status(self, query, packages, read):
        row = self.row()
        read.return_value = [row]
        query.side_effect = lambda source, *_: [] if source == "linkgrabberv2" else [
            {"uuid": 1, "jobUUID": 42, "packageUUID": 900, "name": "one.mkv", "finished": True}
        ]
        packages.return_value = [{"uuid": 900, "extractionStatus": "running"}]
        item = plex_service.get_downloads(limit=1, request_id=str(row["id"]))["data"][0]
        self.assertEqual(item["extraction_status"], ["running"])
        packages.assert_called_once_with([900])

    @patch.object(plex_service, "_read_requests")
    @patch.object(plex_service.jd2, "query_links", side_effect=jd2.JDownloaderError("offline"))
    def test_outage_preserves_history(self, _query, read):
        read.return_value = [self.row()]
        item = plex_service.get_downloads()["data"][0]
        self.assertEqual(item["state"], "unavailable")
        self.assertEqual(item["name"], "Show")

    @patch.object(plex_service, "_read_requests")
    @patch.object(plex_service.jd2, "query_links")
    def test_legacy_row_is_readable_without_jd_query(self, query, read):
        read.return_value = [self.row(None, None)]
        item = plex_service.get_downloads()["data"][0]
        self.assertEqual(item["state"], "submitted")
        self.assertTrue(item["legacy"])
        query.assert_not_called()

    def test_durable_completion_survives_jd_outage(self):
        row = self.row()
        with patch.object(plex_service, "_read_requests", return_value=[row]):
            with patch.object(plex_service.jd2, "query_links",
                              side_effect=jd2.JDownloaderError("offline")):
                with patch.object(plex_service, "read_tracking", return_value={
                    "links": [{"kind": "media", "finished": True}],
                    "processed": [{"state": "completed", "link_id": 1,
                                   "destination_path": "/plex/one.mkv",
                                   "completed_at": datetime(2026, 10, 28), "error": None}],
                    "event": {"state": "completed"},
                }):
                    item = plex_service.get_downloads()["data"][0]
        self.assertEqual(item["state"], "completed")
        self.assertEqual(item["completed_file_count"], 1)

    def test_archive_remains_unresolved_without_output_manifest(self):
        row = self.row()
        item = plex_service._summary(row, [{"finished": True, "total_bytes": 10,
            "bytes_downloaded": 10, "download_speed": 0, "eta": 0,
            "extraction_status": None}], tracking={
                "links": [{"kind": "archive", "finished": True, "extraction_status": None}],
                "processed": [], "event": None})
        self.assertEqual(item["state"], "waiting_for_extraction")
        self.assertIsNone(item["file_count"])
        self.assertFalse(item["cleanup_eligible"])

    def test_lifecycle_summary_transitions(self):
        row = self.row()
        def summary(files=(), links=(), processed=(), event=None, unavailable=False):
            return plex_service._summary(row, list(files), unavailable=unavailable,
                tracking={"links": list(links), "processed": [
                    {"completed_at": None, "error": None, "destination_path": None,
                     "link_id": None, **item} for item in processed], "event": event})["state"]

        queued = {"source": "downloads", "finished": False, "download_speed": 0,
                  "total_bytes": 10, "bytes_downloaded": 0, "eta": 10,
                  "extraction_status": None}
        finished = {**queued, "finished": True, "bytes_downloaded": 10}
        self.assertEqual(summary(), "discovering")
        self.assertEqual(summary([queued]), "queued")
        self.assertEqual(summary([{**queued, "download_speed": 2}]), "downloading")
        self.assertEqual(summary([finished]), "download_complete")
        self.assertEqual(summary([finished], processed=[{"state": "queued_for_plex"}]),
                         "queued_for_plex")
        self.assertEqual(summary([finished], processed=[{"state": "processing"}]), "processing")
        self.assertEqual(summary([finished], processed=[{"state": "failed"}]), "failed")
        self.assertEqual(summary([finished], event={"state": "completed"}), "completed")
        self.assertEqual(summary(unavailable=True), "unavailable")
        self.assertEqual(summary([finished], links=[{"kind": "archive", "finished": True,
            "extraction_status": "running"}]), "extracting")

    def test_exact_package_path_must_stay_inside_category_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "TV"
            root.mkdir()
            with patch.dict(plex_service.CATEGORY_PATHS, {"TV": str(root)}):
                row = {"category": "TV"}
                self.assertEqual(plex_service._source_path(row, {
                    "name": "episode.mkv", "save_to": str(root / "Package")}),
                    str(root / "Package" / "episode.mkv"))
                self.assertIsNone(plex_service._source_path(row, {
                    "name": "../episode.mkv", "save_to": str(root)}))
                self.assertIsNone(plex_service._source_path(row, {
                    "name": "episode.mkv", "save_to": str(Path(directory) / "Other")}))

    def test_multifile_completion_requires_every_link(self):
        from unittest.mock import MagicMock
        cursor = MagicMock()
        cursor.fetchone.return_value = (True,)
        cursor.fetchall.side_effect = [
            [("media", True, "/stage/one.mkv", 1),
             ("media", True, "/stage/two.mkv", 2)],
            [("/stage/one.mkv", 1, "completed")],
        ]
        with patch.object(plex_service, "_append_request_event") as event:
            plex_service._maybe_complete(cursor, "request")
        event.assert_not_called()
        cursor.fetchall.side_effect = [
            [("media", True, "/stage/one.mkv", 1),
             ("media", True, "/stage/two.mkv", 2)],
            [("/stage/one.mkv", 1, "completed"),
             ("/stage/two.mkv", 2, "completed")],
        ]
        with patch.object(plex_service, "_append_request_event") as event:
            plex_service._maybe_complete(cursor, "request")
        event.assert_called_once_with(cursor, "request", "completed")

    def test_cleanup_is_disabled_without_mutating_jd2(self):
        from contextlib import contextmanager
        from unittest.mock import MagicMock
        cursor = MagicMock()
        cursor.fetchone.return_value = (uuid.uuid4(),)

        @contextmanager
        def transaction():
            yield cursor

        with patch.object(plex_service, "_transaction", transaction):
            with patch.object(jd2, "_call") as call:
                with self.assertRaisesRegex(RuntimeError, "disabled"):
                    plex_service.cleanup_download(str(uuid.uuid4()))
        call.assert_not_called()


class EmptyDiscoveryReconciliationTests(unittest.TestCase):
    class Cursor:
        def __init__(self):
            self.event = None
            self.events = []
            self.has_links = False
            self.has_files = False
            self.result = None

        def execute(self, sql, params):
            if "INSERT INTO public.plex_download_events" in sql:
                self.event = (*params[1:], datetime.now(timezone.utc))
                self.events.append(self.event)
            elif "SELECT id FROM public.plex_download_requests" in sql:
                self.result = (params[0],)
            elif "SELECT EXISTS" in sql:
                self.result = (self.has_links, self.has_files)
            elif "SELECT state, detail, occurred_at" in sql:
                self.result = self.event
            elif "SELECT state, detail" in sql:
                self.result = self.event[:2] if self.event else None
            else:
                raise AssertionError(sql)

        def fetchone(self):
            return self.result

    def setUp(self):
        from contextlib import contextmanager
        self.cursor = self.Cursor()

        @contextmanager
        def transaction():
            yield self.cursor

        self.transaction_patch = patch.object(plex_service, "_transaction", transaction)
        self.transaction_patch.start()
        self.row = {"id": uuid.uuid4(), "name": "Show", "category": "TV",
                    "requested_at": datetime.now(timezone.utc) - timedelta(days=8),
                    "jd2_job_id": 42, "submission_outcome": "succeeded"}

    def tearDown(self):
        self.transaction_patch.stop()

    def mature_first_observation(self):
        plex_service._reconcile_empty_discovery(self.row, {})
        self.assertEqual(self.cursor.event[0:2],
                         ("discovering", plex_service.EMPTY_DISCOVERY_DETAIL))
        self.cursor.event = (*self.cursor.event[:2],
                             datetime.now(timezone.utc) - timedelta(hours=1))

    @patch.object(plex_service, "_query_job_files", return_value=({42: []}, False))
    def test_stale_empty_request_becomes_terminal_once_and_stays_visible(self, query):
        self.mature_first_observation()
        plex_service.record_request_lifecycle(str(self.row["id"]), "discovering")
        self.assertEqual(len(self.cursor.events), 1)
        plex_service._reconcile_empty_discovery(self.row, {})
        self.assertEqual(self.cursor.event[:2],
                         ("failed", plex_service.UNRESOLVED_DISCOVERY_DETAIL))
        summary = plex_service._summary(self.row, [], tracking={
            "links": [], "processed": [], "event": {
                "state": self.cursor.event[0], "detail": self.cursor.event[1]}})
        self.assertEqual(summary["state"], "failed")
        self.assertEqual(summary["failure"], plex_service.UNRESOLVED_DISCOVERY_DETAIL)
        plex_service.record_request_lifecycle(str(self.row["id"]), "failed")
        plex_service._reconcile_empty_discovery(self.row, {})
        self.assertEqual(len(self.cursor.events), 2)
        query.assert_called_once()

    @patch.object(plex_service, "_query_job_files")
    def test_temporary_api_error_does_not_confirm_empty_discovery(self, query):
        self.mature_first_observation()
        query.side_effect = jd2.JDownloaderError("JDownloader API timed out", ambiguous=True)
        with self.assertRaises(jd2.JDownloaderError):
            plex_service._reconcile_empty_discovery(self.row, {})
        self.assertEqual(len(self.cursor.events), 1)

    @patch.object(plex_service, "_query_job_files")
    def test_delayed_discovery_restarts_normal_download_lifecycle(self, query):
        self.mature_first_observation()
        file = plex_service._file({"uuid": 7, "jobUUID": 42, "name": "Show.mkv",
                                   "bytesLoaded": 0, "bytesTotal": 100,
                                   "speed": 0, "finished": False}, "downloads")
        query.return_value = ({42: [file]}, False)
        self.assertEqual(plex_service._reconcile_empty_discovery(self.row, {})[0]["id"], 7)
        self.assertEqual(len(self.cursor.events), 1)
        self.assertEqual(plex_service._summary(self.row, [file])["state"], "queued")

    @patch.object(plex_service, "_query_job_files", return_value=({42: []}, True))
    def test_incomplete_recheck_cannot_confirm_empty_discovery(self, query):
        self.mature_first_observation()
        plex_service._reconcile_empty_discovery(self.row, {})
        self.assertEqual(len(self.cursor.events), 1)

    def test_recent_or_already_tracked_request_does_not_start_empty_clock(self):
        self.row["requested_at"] = datetime.now(timezone.utc)
        plex_service._reconcile_empty_discovery(self.row, {})
        self.assertEqual(self.cursor.events, [])
        self.row["requested_at"] -= timedelta(days=8)
        self.cursor.has_links = True
        plex_service._reconcile_empty_discovery(self.row, {})
        self.assertEqual(self.cursor.events, [])

    @patch.object(plex_service, "_query_job_files", return_value=({42: []}, False))
    def test_duplicate_only_without_jd2_evidence_is_not_called_duplicate(self, query):
        self.mature_first_observation()
        plex_service._reconcile_empty_discovery(self.row, {})
        self.assertIn("outcome could not be verified", self.cursor.event[1])
        self.assertNotIn("duplicate", self.cursor.event[1].lower())

    @patch.object(plex_service.jd2, "query_links")
    def test_truncated_large_job_does_not_starve_stale_empty_job(self, query):
        large = {**self.row, "id": uuid.uuid4(), "jd2_job_id": 41}
        columns = [*self.row.keys(), "needs_discovery", "has_unfinished_links"]

        class MonitorCursor(self.Cursor):
            description = [(column,) for column in columns]

            def execute(self, sql, params=None):
                if "SELECT requests.id" in sql:
                    self.rows = [(*large.values(), False, True),
                                 (*self_request.values(), True, False)]
                elif "SELECT link_id, jd2_job_id FROM public.plex_download_links" in sql:
                    self.rows = []
                else:
                    super().execute(sql, params)

            def fetchall(self):
                return self.rows

        self_request = self.row
        self.cursor = MonitorCursor()
        saturated = [{"uuid": index, "jobUUID": 41, "name": f"part{index}.rar"}
                     for index in range(jd2.MAX_QUERY_RESULTS)]
        individual_incomplete = [True]
        query.side_effect = lambda source, jobs, start, max_results=200: (
            saturated if source == "linkgrabberv2" and
            (jobs == [41, 42] or (jobs == [42] and individual_incomplete[0])) else [])

        def tracking(request_id):
            event = self.cursor.event
            return {"links": [], "processed": [], "event": (
                {"state": event[0], "detail": event[1], "occurred_at": event[2]}
                if event and request_id == str(self.row["id"]) else None)}

        with patch.object(plex_service, "read_tracking", side_effect=tracking), \
             patch.object(plex_service, "sync_link_inventory") as sync:
            plex_service.refresh_link_inventory()
            self.assertIsNone(self.cursor.event)
            sync.assert_not_called()
            individual_incomplete[0] = False
            plex_service.refresh_link_inventory()
        self.assertEqual(self.cursor.event[:2],
                         ("discovering", plex_service.EMPTY_DISCOVERY_DETAIL))
        self.assertEqual(len(self.cursor.events), 1)
        self.assertEqual(sync.call_args.args[0]["id"], self.row["id"])
        self.assertTrue(any(call.args[1] == [42] for call in query.call_args_list))

    def test_restart_recovery_requires_destination_and_original_size(self):
        from contextlib import contextmanager
        from unittest.mock import MagicMock
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "missing.mkv"
            destination = Path(directory) / "placed.mkv"
            destination.write_bytes(b"media")
            cursor = MagicMock()
            cursor.fetchall.return_value = [(str(source), str(destination), 5)]

            @contextmanager
            def transaction():
                yield cursor

            with patch.object(plex_service, "_transaction", transaction):
                with patch.object(plex_service, "record_file_state") as record:
                    plex_service.recover_processing_files()
            record.assert_called_once_with(str(source), "completed",
                                           destination=str(destination))
            cursor.fetchall.return_value = [(str(source), str(destination), 6)]
            with patch.object(plex_service, "_transaction", transaction):
                with patch.object(plex_service, "record_file_state") as record:
                    plex_service.recover_processing_files()
            record.assert_called_once_with(str(source), "failed",
                error="Source missing and destination could not be verified")


class EndpointCompatibilityTests(unittest.TestCase):
    def test_download_endpoints_require_authentication(self):
        app = FastAPI()
        app.include_router(plex.router, dependencies=[Depends(get_current_principal)])
        paths = ("/plex/downloads", "/plex/downloads/{request_id}",
                 "/plex/downloads/{request_id}/cleanup")
        for route in app.routes:
            if getattr(route, "path", None) in paths:
                dependencies = [dep.call for dep in route.dependant.dependencies]
                self.assertIn(get_current_principal, dependencies)
                self.assertIn(require_current_principal, dependencies)
        with patch.dict(os.environ, {"REMIHUB_AUTH_MODE": "required"}):
            with self.assertRaises(HTTPException) as raised:
                require_current_principal(None)
        self.assertEqual(raised.exception.status_code, 401)
        with patch.dict(os.environ, {"REMIHUB_AUTH_MODE": "transition"}):
            with self.assertRaises(HTTPException) as raised:
                require_current_principal(None)
        self.assertEqual(raised.exception.status_code, 401)

    @patch.object(plex_service, "get_recent_download_requests")
    def test_recent_history_contract_is_unchanged(self, read):
        expected = {"success": True, "data": [{"id": str(uuid.uuid4()),
                    "url": "https://example.test", "name": "Show", "category": "TV",
                    "requested_at": "2026-10-28T00:00:00"}]}
        read.return_value = expected
        self.assertEqual(plex.getRecentRequests(), expected)


class JDownloaderHealthTests(unittest.TestCase):
    @patch("backend.services.service_health_service.jd2.probe_version", return_value=48637)
    def test_api_reachable(self, probe):
        from backend.services import service_health_service as health
        check = health.inspect_jdownloader_api()
        self.assertEqual(check.status.value, "healthy")
        self.assertEqual(check.observed, "reachable")
        probe.assert_called_once_with()

    @patch("backend.services.service_health_service.jd2.probe_version")
    def test_api_unavailable_and_diagnostics_are_sanitized(self, probe):
        from backend.services import service_health_service as health
        for error, reason in (
            (jd2.JDownloaderProbeError("connection_failure"), "connection_failure"),
            (jd2.JDownloaderProbeError("timeout"), "timeout"),
            (jd2.JDownloaderProbeError("invalid_response"), "invalid_response"),
            (jd2.JDownloaderProbeError("protocol_error"), "protocol_error"),
            (RuntimeError("secret response content"), "unexpected_error"),
        ):
            with self.subTest(reason=reason):
                probe.side_effect = error
                with self.assertLogs(health.logger, level="WARNING") as logs:
                    check = health.inspect_jdownloader_api()
                self.assertEqual(check.status.value, "degraded")
                self.assertEqual(check.observed, "unavailable")
                self.assertEqual(check.message, "JDownloader localhost API is unavailable")
                self.assertIn(f"reason={reason}", logs.output[0])
                self.assertNotIn("secret response content", logs.output[0])

    def test_current_paths_and_enablement_target(self):
        from backend.services import service_health_service as health
        self.assertTrue(all("/srv/remihub/Temp" not in item.path for item in health.JDOWNLOADER_PATHS))
        self.assertIn("/mnt/plex-pool/Temp/JDownloaderWatch", [item.path for item in health.JDOWNLOADER_PATHS])
        with patch.object(health.pwd, "getpwnam", return_value=Mock(pw_uid=1000, pw_dir="/home/alex")):
            runtime = health._jdownloader_user_runtime()
        self.assertIn("default.target.wants", str(runtime.enabled_link))


if __name__ == "__main__":
    unittest.main()
