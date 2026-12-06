import unittest

from pathlib import Path
from unittest.mock import patch

from backend.services import jdownloader_api_service as jd2

from backend.services.plex_jd2_evidence import (
    EvidenceError,
    normalize_job,
    observe_submission,
)

from backend.services.plex_readiness import SubmissionMode


class JD2EvidenceTests(unittest.TestCase):

    def setUp(self):
        self.root = Path(
            "/test/Temp/TV/"
            "528faec8-8d03-4da8-9a77-6dc12cb9e811"
        )

        self.job = 42
        self.package = 100

    def link(self, link_id, name, **overrides):
        result = {
            "uuid": link_id,
            "jobUUID": self.job,
            "packageUUID": self.package,
            "name": name,
            "finished": True,
            "enabled": True,
            "extractionStatus": None,
        }

        result.update(overrides)

        return result

    def normalize(self, links, **overrides):
        package = {
            "uuid": self.package,
            "saveTo": str(self.root / "Season 01"),
            "childCount": len(links),
        }

        arguments = {
            "downloads": links,
            "grabbed": [],
            "packages": [package] if links else [],
            "collecting": False,
            "extraction_queue": [],
            "previous_download_ids": frozenset(
                link["uuid"] for link in links
            ),
        }

        arguments.update(overrides)

        return normalize_job(
            self.root,
            self.job,
            **arguments,
        )

    def test_completed_direct_download(self):
        result = self.normalize([
            self.link(1, "Show.S01E01.mkv"),
        ])

        self.assertEqual(
            result.evidence.mode,
            SubmissionMode.DIRECT,
        )

        self.assertTrue(
            result.evidence.discovery_complete
        )

        self.assertTrue(
            result.evidence.all_downloads_complete
        )

        self.assertEqual(
            result.evidence.completed_media,
            frozenset({
                self.root / "Season 01" / "Show.S01E01.mkv"
            }),
        )

    def test_direct_download_ready_incrementally(self):
        result = self.normalize([
            self.link(1, "Show.S01E01.mkv"),
            self.link(
                2, "Show.S01E02.mkv",
                finished=False,
            ),
        ])

        self.assertFalse(
            result.evidence.all_downloads_complete
        )

        self.assertEqual(
            len(result.evidence.completed_media),
            1,
        )

    def test_running_link_not_finished(self):
        result = self.normalize([
            self.link(
                1, "Show.S01E01.mkv",
                running=True,
            ),
        ])

        self.assertFalse(
            result.evidence.all_downloads_complete
        )

        self.assertFalse(
            result.evidence.completed_media
        )

    def test_first_inventory_not_discovery_complete(self):
        result = self.normalize(
            [self.link(1, "Show.S01E01.mkv")],
            previous_download_ids=None,
        )

        self.assertFalse(
            result.evidence.discovery_complete
        )

    def test_changing_inventory_not_discovery_complete(self):
        result = self.normalize(
            [
                self.link(1, "Show.S01E01.mkv"),
                self.link(2, "Show.S01E02.mkv"),
            ],
            previous_download_ids=frozenset({1}),
        )

        self.assertFalse(
            result.evidence.discovery_complete
        )

    def test_empty_inventory_not_success(self):
        result = self.normalize([])

        self.assertEqual(
            result.evidence.mode,
            SubmissionMode.UNKNOWN,
        )

        self.assertFalse(
            result.evidence.discovery_complete
        )

    def test_active_discovery_prevents_readiness(self):
        result = self.normalize(
            [self.link(1, "Show.S01E01.mkv")],
            collecting=True,
        )

        self.assertFalse(
            result.evidence.discovery_complete
        )

    def test_linkgrabber_entries_prevent_completion(self):
        result = self.normalize(
            [self.link(1, "Show.S01E01.mkv")],
            grabbed=[
                self.link(2, "Show.S01E02.mkv")
            ],
        )

        self.assertFalse(
            result.evidence.discovery_complete
        )

    def test_archive_success_for_all_volumes(self):
        links = [
            self.link(
                i,
                f"season.part{i}.rar",
                extractionStatus="SUCCESSFUL",
            )
            for i in range(1, 8)
        ]

        result = self.normalize(links)

        self.assertEqual(
            result.evidence.mode,
            SubmissionMode.ARCHIVE,
        )

        self.assertTrue(
            result.evidence.all_extractions_successful
        )

        self.assertTrue(
            result.evidence.all_downloads_complete
        )

    def test_one_failed_archive_volume_blocks_extraction(self):
        result = self.normalize([
            self.link(
                1, "season.part1.rar",
                extractionStatus="SUCCESSFUL",
            ),
            self.link(
                2, "season.part2.rar",
                extractionStatus="ERROR",
            ),
        ])

        self.assertFalse(
            result.evidence.all_extractions_successful
        )

    def test_archive_without_status_not_successful(self):
        result = self.normalize([
            self.link(1, "season.rar"),
        ])

        self.assertEqual(
            result.evidence.mode,
            SubmissionMode.ARCHIVE,
        )

        self.assertFalse(
            result.evidence.all_extractions_successful
        )

    def test_mixed_submission_uses_archive_mode(self):
        result = self.normalize([
            self.link(1, "Show.S01E01.mkv"),
            self.link(
                2, "season.rar",
                extractionStatus="SUCCESSFUL",
            ),
        ])

        self.assertEqual(
            result.evidence.mode,
            SubmissionMode.ARCHIVE,
        )

    def test_previously_archive_cannot_become_direct(self):
        result = self.normalize(
            [self.link(1, "Show.S01E01.mkv")],
            previously_archive=True,
        )

        self.assertEqual(
            result.evidence.mode,
            SubmissionMode.ARCHIVE,
        )

        self.assertFalse(
            result.evidence.all_extractions_successful
        )

    def test_active_extraction_queue_blocks_processing(self):
        result = self.normalize(
            [
                self.link(
                    1, "season.rar",
                    extractionStatus="SUCCESSFUL",
                )
            ],
            extraction_queue=[
                {"archiveId": "synthetic"}
            ],
        )

        self.assertTrue(
            result.evidence.extraction_active
        )

    def test_missing_known_link_rejected(self):
        with self.assertRaises(EvidenceError):
            self.normalize(
                [self.link(1, "Show.S01E01.mkv")],
                known_download_ids=frozenset({1, 2}),
            )

    def test_package_outside_submission_rejected(self):
        with self.assertRaises(EvidenceError):
            self.normalize(
                [self.link(1, "Show.S01E01.mkv")],
                packages=[{
                    "uuid": self.package,
                    "saveTo": "/test/Temp/TV/another-submission",
                    "childCount": 1,
                }],
            )

    def test_shared_or_incomplete_package_rejected(self):
        with self.assertRaises(EvidenceError):
            self.normalize(
                [self.link(1, "Show.S01E01.mkv")],
                packages=[{
                    "uuid": self.package,
                    "saveTo": str(self.root),
                    "childCount": 2,
                }],
            )

    def test_missing_package_rejected(self):
        with self.assertRaises(EvidenceError):
            self.normalize(
                [self.link(1, "Show.S01E01.mkv")],
                packages=[],
            )

    def test_unsafe_filename_rejected(self):
        with self.assertRaises(EvidenceError):
            self.normalize([
                self.link(1, "../Other.mkv"),
            ])

    def test_duplicate_file_targets_rejected(self):
        with self.assertRaises(EvidenceError):
            self.normalize([
                self.link(1, "Show.S01E01.mkv"),
                self.link(2, "Show.S01E01.mkv"),
            ])

    def test_duplicate_link_ids_rejected(self):
        with self.assertRaises(EvidenceError):
            self.normalize([
                self.link(1, "Show.S01E01.mkv"),
                self.link(1, "Show.S01E02.mkv"),
            ])

    def test_foreign_job_link_not_adopted(self):
        result = self.normalize(
            [
                self.link(1, "Show.S01E01.mkv"),
                self.link(
                    2, "Other.mkv",
                    jobUUID=99,
                ),
            ],
            packages=[{
                "uuid": self.package,
                "saveTo": str(self.root),
                "childCount": 1,
            }],
            previous_download_ids=frozenset({1}),
        )

        self.assertEqual(
            result.download_ids,
            frozenset({1}),
        )

        self.assertEqual(
            len(result.evidence.completed_media),
            1,
        )

    def test_missing_job_ownership_rejected(self):
        with self.assertRaises(EvidenceError):
            self.normalize([
                self.link(
                    1, "Show.S01E01.mkv",
                    jobUUID=None,
                ),
            ])

    def test_api_failure_returns_unknown_evidence(self):
        with patch.object(
            jd2,
            "is_collecting",
            side_effect=jd2.JDownloaderError("unavailable"),
        ):
            result = observe_submission(
                self.root,
                self.job,
            )

        self.assertFalse(result.available)

        self.assertEqual(
            result.evidence.mode,
            SubmissionMode.UNKNOWN,
        )

    def test_observe_submission_collects_live_evidence(self):
        links = [
            self.link(1, "Show.S01E01.mkv"),
        ]

        packages = [{
            "uuid": self.package,
            "saveTo": str(self.root),
            "childCount": 1,
        }]

        with (
            patch.object(
                jd2,
                "is_collecting",
                return_value=False,
            ),
            patch.object(
                jd2,
                "query_links",
                side_effect=[[], links],
            ),
            patch.object(
                jd2,
                "query_packages",
                return_value=packages,
            ),
            patch.object(
                jd2,
                "get_extraction_queue",
                return_value=[],
            ),
        ):
            result = observe_submission(
                self.root,
                self.job,
                previous_download_ids=frozenset({1}),
            )

        self.assertTrue(result.available)

        self.assertTrue(
            result.evidence.all_downloads_complete
        )

    def test_paginated_download_inventory(self):
        links = [
            self.link(1, "Show.S01E01.mkv"),
            self.link(2, "Show.S01E02.mkv"),
            self.link(3, "Show.S01E03.mkv"),
        ]

        with (
            patch.object(
                jd2,
                "MAX_QUERY_RESULTS",
                2,
            ),
            patch.object(
                jd2,
                "is_collecting",
                return_value=False,
            ),
            patch.object(
                jd2,
                "query_links",
                side_effect=[
                    [],
                    links[:2],
                    links[2:],
                ],
            ) as query,
            patch.object(
                jd2,
                "query_packages",
                return_value=[{
                    "uuid": self.package,
                    "saveTo": str(self.root),
                    "childCount": 3,
                }],
            ),
            patch.object(
                jd2,
                "get_extraction_queue",
                return_value=[],
            ),
        ):
            result = observe_submission(
                self.root,
                self.job,
                previous_download_ids=frozenset({1, 2, 3}),
            )

        self.assertTrue(
            result.evidence.all_downloads_complete
        )

        self.assertEqual(
            query.call_args_list[-1].kwargs["start_at"],
            2,
        )

    def test_truncated_inventory_fails_closed(self):
        with (
            patch(
                "backend.services.plex_jd2_evidence.MAX_QUERY_PAGES",
                1,
            ),
            patch.object(
                jd2,
                "MAX_QUERY_RESULTS",
                1,
            ),
            patch.object(
                jd2,
                "is_collecting",
                return_value=False,
            ),
            patch.object(
                jd2,
                "query_links",
                return_value=[
                    self.link(1, "Show.S01E01.mkv")
                ],
            ),
        ):
            result = observe_submission(
                self.root,
                self.job,
            )

        self.assertFalse(result.available)

    def test_invalid_collection_response_rejected(self):
        with patch.object(
            jd2,
            "_call",
            return_value=None,
        ):
            with self.assertRaises(jd2.JDownloaderError):
                jd2.is_collecting()


if __name__ == "__main__":
    unittest.main()
