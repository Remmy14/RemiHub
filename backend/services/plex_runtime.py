"""Coordinate one Plex processing cycle.

This module does not start threads or own application configuration.
Production activation requires storage and ownership validation.
"""

import threading

from dataclasses import dataclass, replace
from typing import Callable
from uuid import UUID

from backend.services.plex_jd2_evidence import (
    observe_submission,
)

from backend.services.plex_archive_inventory import (
    ensure_archive_inventory,
    terminal_archive,
)

from backend.services.plex_completion import (
    CompletionBlocked,
    prepare_completion,
    finalize_completion,
)

from backend.services.plex_library import LIBRARIES

from backend.services.plex_processor import MediaProcessor

from backend.services.plex_readiness import SubmissionMode
from backend.services.plex_repository import PlexRepository


@dataclass(frozen=True)
class RuntimeIssue:
    stage: str
    scope: str
    error: str


@dataclass(frozen=True)
class RuntimeReport:
    paused: bool = False
    scopes_scanned: int = 0
    media_placed: int = 0
    submissions_completed: int = 0
    libraries_updated: tuple[str, ...] = ()
    issues: tuple[RuntimeIssue, ...] = ()


def _completion_error_message(exc: CompletionBlocked, scan_result) -> str | None:
    """Classify known waits; never expose raw completion diagnostics."""
    reason = str(exc)
    if reason in {
        "Terminal JD2 evidence unavailable",
        "Archive extraction has not finished",
        "Staging cleanup not complete",
    }:
        return None
    if reason == "Expected media has no database placement":
        if any(item.state == "waiting" for item in scan_result.items):
            return None
        return "Expected media is missing or has no placement record; review staging."
    if reason == "Submission staging directory still exists":
        if any(item.state == "unknown" for item in scan_result.items):
            return "Unrecognized staging files prevent finalization; review the submission."
        return None
    if reason == "No expected media":
        return "Download finished without supported media files; review the submission."
    if reason in {"No extracted media found", "No distinct extracted media found"}:
        return "Archive finished without extracted media; review the submission."
    if reason == "Unknown file requires reconciliation":
        return "Download contains an unsupported file; review the submission."
    return "Finalization needs operator review; check worker logs."


class PlexRuntime:
    """Coordinate processing independently of dashboard synchronization.

    guard_storage must reject unsafe or unavailable storage.

    The application must ensure a single runtime owner across
    processes, in addition to this instance's internal lock.
    """

    def __init__(
        self,
        processor: MediaProcessor,
        repository: PlexRepository,
        *,
        guard_storage: Callable[[], None],
        maintenance_active: Callable[[], bool],
        update_library: Callable[[str], None],
        observe=observe_submission,
        manual_staging_enabled: bool = False,
        manual_staging_guard: Callable[[], None] | None = None,
        completion_enabled: bool = False,
        reconcile_pending=None,
    ):
        self.processor = processor
        self.repository = repository

        self.guard_storage = guard_storage
        self.maintenance_active = maintenance_active
        self.update_library = update_library
        self.observe = observe

        self.manual_staging_enabled = manual_staging_enabled
        self.manual_staging_guard = manual_staging_guard or (lambda: None)
        self.completion_enabled = completion_enabled
        self.reconcile_pending = reconcile_pending

        self._lock = threading.Lock()

        # Only quiet, complete inventory observations qualify
        # as the first half of discovery confirmation.
        self._previous: dict[
            UUID,
            tuple[int, frozenset[int]],
        ] = {}

        self._pending_scans: set[str] = set()
        self._recovered_scans = False

    def run_once(
        self,
        *,
        now: float | None = None,
    ) -> RuntimeReport:

        with self._lock:
            return self._run_once(now=now)

    def _run_once(
        self,
        *,
        now: float | None,
    ) -> RuntimeReport:

        issues = []
        scopes_scanned = 0
        media_placed = 0
        submissions_completed = 0
        libraries_updated = []

        def issue(stage, scope, exc):
            # Do not include URLs, connection strings, credentials
            # or raw upstream responses in runtime health reports.
            issues.append(
                RuntimeIssue(
                    stage,
                    str(scope),
                    type(exc).__name__,
                )
            )

        def processing_error(sid, message, *, filename=None):
            # Fixed messages must not carry filesystem paths or JD2 data.
            self.repository.record_processing(
                sid, "error", filename=filename, error=message,
            )

        try:
            if self.maintenance_active():
                self._previous.clear()
                return RuntimeReport(paused=True)

            self.guard_storage()

        except Exception as exc:
            self._previous.clear()
            issue("storage_or_maintenance", "runtime", exc)

            return RuntimeReport(
                paused=True,
                issues=tuple(issues),
            )

        # Manual processing is deliberately independent of
        # registry and JD2 availability.
        if self.manual_staging_enabled:
            for library in LIBRARIES:
                try:
                    self.guard_storage()
                    self.manual_staging_guard()

                    result = self.processor.scan(
                        library,
                        now=now,
                    )

                    scopes_scanned += 1
                    media_placed += len(result.placed)
                    if result.placement_recorded:
                        self._pending_scans.add(library)

                    for _ in result.errors:
                        issues.append(
                            RuntimeIssue(
                                "processing",
                                library,
                                "MediaProcessingError",
                            )
                        )

                    if result.root_exists:
                        self.manual_staging_guard()
                        cleanup = self.processor.cleanup(
                            library
                        )

                        for _ in cleanup.errors:
                            issues.append(
                                RuntimeIssue(
                                    "cleanup",
                                    library,
                                    "CleanupError",
                                )
                            )

                except Exception as exc:
                    issue("manual_processing", library, exc)

        try:
            submissions = self.repository.list_active()

        except Exception as exc:
            issue("registry", "runtime", exc)

            self._previous.clear()
            submissions = ()

        active_ids = {
            submission.submission_id
            for submission in submissions
        }

        self._previous = {
            key: value
            for key, value in self._previous.items()
            if key in active_ids
        }

        for submission in submissions:
            sid = submission.submission_id
            job_id = submission.jd2_job_id

            prior = self._previous.pop(sid, None)

            try:
                self.guard_storage()

                if (
                    type(job_id) is not int
                    or not 0 < job_id <= 2**63 - 1
                ):
                    raise ValueError("Invalid JD2 job ID")

                expected_root = (
                    self.processor.paths.submission_directory(
                        submission.library,
                        sid,
                    )
                )

                if submission.destination != expected_root:
                    raise ValueError(
                        "Stored submission root mismatch"
                    )

                previous_ids = (
                    prior[1]
                    if prior is not None and prior[0] == job_id
                    else None
                )

                snapshot = self.observe(
                    expected_root,
                    job_id,
                    previous_download_ids=previous_ids,
                    known_download_ids=(
                        submission.known_download_ids
                    ),
                    previously_archive=(
                        submission.contains_archives
                    ),
                )

                if not snapshot.available:
                    issues.append(
                        RuntimeIssue(
                            "jd2_evidence",
                            str(sid),
                            "EvidenceUnavailable",
                        )
                    )
                    processing_error(sid, "JDownloader evidence is unavailable; processing will retry.")
                    continue

                if not submission.known_download_ids.issubset(
                    snapshot.download_ids
                ):
                    raise ValueError(
                        "Known download inventory disappeared"
                    )

                if (
                    submission.contains_archives
                    and snapshot.evidence.mode
                    is not SubmissionMode.ARCHIVE
                ):
                    raise ValueError(
                        "Archive classification was lost"
                    )

                # Commit newly learned ownership facts before
                # permitting the processor to act on them.
                new_ids = (
                    snapshot.download_ids
                    != submission.known_download_ids
                )

                new_archive = (
                    snapshot.evidence.mode
                    is SubmissionMode.ARCHIVE
                    and not submission.contains_archives
                )

                if new_ids or new_archive:
                    self.repository.record_observation(
                        sid,
                        job_id,
                        snapshot,
                    )

                if snapshot.discovery_candidate:
                    self._previous[sid] = (
                        job_id,
                        snapshot.download_ids,
                    )

                submission = replace(
                    submission,
                    known_download_ids=snapshot.download_ids,
                    contains_archives=(
                        submission.contains_archives
                        or snapshot.evidence.mode
                        is SubmissionMode.ARCHIVE
                    ),
                )

                manifest = None

                if submission.contains_archives:
                    if not terminal_archive(snapshot):
                        if (snapshot.evidence.all_downloads_complete
                                and snapshot.evidence.extraction_active is False
                                and any(link.get("extractionStatus") in {"ERROR", "FAILED"}
                                        for link in snapshot.links)):
                            processing_error(sid, "Archive extraction did not succeed; review the JD2 job.")
                        else:
                            self.repository.record_processing(sid, "awaiting_processing")
                        continue

                    self.guard_storage()

                    manifest = ensure_archive_inventory(
                        submission,
                        snapshot,
                        self.repository.placement_sources(sid),
                        self.repository,
                    )

                    submission = replace(
                        submission,
                        archive_media_paths=manifest,
                    )

                result = self.processor.scan(
                    submission.library,
                    submission_id=sid,
                    evidence=snapshot.evidence,
                    now=now,
                )

                scopes_scanned += 1
                media_placed += len(result.placed)
                if result.placement_recorded:
                    self._pending_scans.add(submission.library)

                for _ in result.errors:
                    issues.append(
                        RuntimeIssue(
                            "processing",
                            str(sid),
                            "MediaProcessingError",
                        )
                    )

                if result.errors:
                    detail = result.errors[0].detail
                    if "Multiple staged files share" in detail or "already belongs" in detail:
                        message = "Media files conflict at the library destination; review filenames."
                    elif "Recorded destination changed" in detail or "Previously placed destination" in detail:
                        message = "A previously placed destination changed; review the library file."
                    elif "Checksum mismatch" in detail or "Source changed" in detail:
                        message = "Media changed during placement; retry or review the source file."
                    else:
                        message = "Media placement failed; review worker logs and the current file."
                    processing_error(sid, message, filename=result.errors[0].source.name)
                    continue

                if (
                    self.completion_enabled
                    and snapshot.evidence.all_downloads_complete
                    and snapshot.evidence.discovery_complete
                    and snapshot.evidence.extraction_active is False
                ):
                    try:
                        self.repository.record_processing(sid, "finalizing")
                        completed = self._complete(
                            submission,
                            snapshot,
                        )

                        submissions_completed += int(completed)
                        if not completed:
                            self.repository.record_processing(sid, "awaiting_processing")

                    except CompletionBlocked as exc:
                        message = _completion_error_message(exc, result)
                        if message is None:
                            self.repository.record_processing(sid, "awaiting_processing")
                        else:
                            processing_error(sid, message)
                else:
                    self.repository.record_processing(sid, "awaiting_processing")

            except Exception as exc:
                self._previous.pop(sid, None)
                issue("managed_processing", sid, exc)
                try:
                    processing_error(sid, "Media processing failed; review worker logs.")
                except Exception as progress_exc:
                    issue("processing_progress", sid, progress_exc)

        if self.reconcile_pending is not None:
            try:
                self.guard_storage()

                pending = self.repository.list_pending_removals()

                for sid in pending:
                    try:
                        self.guard_storage()
                        self.reconcile_pending(sid)

                    except Exception as exc:
                        issue("jd2_removal", sid, exc)

            except Exception as exc:
                issue("pending_removals", "runtime", exc)

        # The placement table is durable; one scan per occupied library on
        # startup recovers a write interrupted before its Plex update.
        if not self._recovered_scans:
            try:
                self._pending_scans.update(self.repository.libraries_with_placements())
                self._recovered_scans = True
            except Exception as exc:
                issue("plex_scan_recovery", "runtime", exc)

        # A successful DB write schedules a Plex scan. Scan failures do not
        # prevent further placement or completion; retry on the next cycle.
        pending_scans = set(self._pending_scans)
        for library in pending_scans:
            try:
                self.guard_storage()
                self.update_library(LIBRARIES[library].plex_section)
                self._pending_scans.remove(library)
                libraries_updated.append(library)
            except Exception as exc:
                issue("plex_scan", library, exc)

        return RuntimeReport(
            scopes_scanned=scopes_scanned,
            media_placed=media_placed,
            submissions_completed=submissions_completed,
            libraries_updated=tuple(libraries_updated),
            issues=tuple(issues),
        )


    def _complete(self, submission, previous) -> bool:
        """Refresh terminal evidence before cleanup and completion."""

        self.guard_storage()

        fresh = self.observe(
            submission.destination,
            submission.jd2_job_id,
            previous_download_ids=(
                previous.download_ids
                if previous.discovery_candidate
                else None
            ),
            known_download_ids=submission.known_download_ids,
            previously_archive=submission.contains_archives,
        )

        placed_destinations = self.repository.placement_destinations(
            submission.submission_id
        )

        archive_outputs = None

        if submission.contains_archives:
            manifest = ensure_archive_inventory(
                submission,
                fresh,
                frozenset(placed_destinations),
                self.repository,
            )

            archive_outputs = (
                manifest - fresh.evidence.completed_media
            )

        plan = prepare_completion(
            submission,
            fresh,
            placed_destinations,
            archive_outputs=archive_outputs,
        )

        self.guard_storage()

        cleanup = self.processor.cleanup(
            submission.library,
            submission_id=submission.submission_id,
            evidence=fresh.evidence,
            placement_confirmed=True,
        )

        if cleanup.errors:
            raise CompletionBlocked(
                "Staging cleanup failed"
            )

        if cleanup.reason not in {
            "cleanup_scanned",
            "root_missing",
        }:
            raise CompletionBlocked(
                "Staging cleanup not complete"
            )

        return finalize_completion(
            plan,
            self.repository,
            guard_storage=self.guard_storage,
        )
