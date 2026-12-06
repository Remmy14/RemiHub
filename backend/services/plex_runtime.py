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

from backend.services.plex_receipts import ReceiptStore

from backend.services.plex_repository import (
    PlexRepository,
    placement_id,
    placement_owner,
)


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
    receipts_imported: int = 0
    libraries_updated: tuple[str, ...] = ()
    issues: tuple[RuntimeIssue, ...] = ()


class PlexRuntime:
    """Coordinate processing independently of dashboard synchronization.

    guard_storage must reject unsafe or unavailable storage.

    The application must ensure a single runtime owner across
    processes, in addition to this instance's internal lock.
    """

    def __init__(
        self,
        processor: MediaProcessor,
        receipts: ReceiptStore,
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
        self.receipts = receipts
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

        # These are optimizations, not durable history.
        # Receipt storage remains the recovery source.
        self._imported: set[str] = set()
        self._scanned: set[str] = set()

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
        receipts_imported = 0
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

        try:
            if self.maintenance_active():
                self._previous.clear()
                return RuntimeReport(paused=True)

            self.guard_storage()

            journal = getattr(
                self.processor,
                "placement_journal",
                None,
            )

            if journal is not None:
                # Finish any interrupted cleanup before a
                # submission directory can be removed.
                journal.recover_finished()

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

                    for _ in result.errors:
                        issues.append(
                            RuntimeIssue(
                                "processing",
                                library,
                                "MediaProcessingError",
                            )
                        )

                    if (
                        result.root_exists
                        and not result.errors
                        and self._journal_allows_cleanup()
                    ):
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
                        continue

                    self.guard_storage()

                    manifest = ensure_archive_inventory(
                        submission,
                        snapshot,
                        self.receipts.iter_receipts(),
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

                for _ in result.errors:
                    issues.append(
                        RuntimeIssue(
                            "processing",
                            str(sid),
                            "MediaProcessingError",
                        )
                    )

                if (
                    self.completion_enabled
                    and not result.errors
                    and snapshot.evidence.all_downloads_complete
                    and snapshot.evidence.discovery_complete
                    and snapshot.evidence.extraction_active is False
                ):
                    try:
                        completed = self._complete(
                            submission,
                            snapshot,
                        )

                        submissions_completed += int(completed)

                    except CompletionBlocked:
                        # Missing media or unfinished cleanup is
                        # an ordinary nonterminal state.
                        pass

            except Exception as exc:
                self._previous.pop(sid, None)
                issue("managed_processing", sid, exc)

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

        # Synchronize durable receipts and independently schedule
        # Plex scans. Failure of either consumer must not prevent
        # the other from making progress.

        pending_scans: dict[str, set[str]] = {}

        try:
            for receipt in self.receipts.iter_receipts():

                try:
                    identity = placement_id(receipt)

                    library, _ = placement_owner(
                        self.processor.paths,
                        receipt.source,
                    )

                except Exception as exc:
                    issue("receipt_identity", "runtime", exc)
                    continue

                if identity not in self._scanned:
                    pending_scans.setdefault(
                        library, set()
                    ).add(identity)

                if identity in self._imported:
                    continue

                try:
                    inserted = (
                        self.repository.record_placement(
                            receipt
                        )
                    )

                    self._imported.add(identity)
                    receipts_imported += int(inserted)

                except Exception as exc:
                    issue(
                        "receipt_import",
                        identity,
                        exc,
                    )

        except Exception as exc:
            issue("receipt_enumeration", "runtime", exc)

        for library, identities in pending_scans.items():

            try:
                self.guard_storage()

                self.update_library(
                    LIBRARIES[library].plex_section
                )

                self._scanned.update(identities)
                libraries_updated.append(library)

            except Exception as exc:
                issue("plex_scan", library, exc)

        return RuntimeReport(
            scopes_scanned=scopes_scanned,
            media_placed=media_placed,
            submissions_completed=submissions_completed,
            receipts_imported=receipts_imported,
            libraries_updated=tuple(libraries_updated),
            issues=tuple(issues),
        )


    def _journal_allows_cleanup(self):
        journal = getattr(
            self.processor,
            "placement_journal",
            None,
        )

        return (
            journal is None
            or journal.recover_finished()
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

        receipts = tuple(
            self.receipts.iter_receipts()
        )

        archive_outputs = None

        if submission.contains_archives:
            manifest = ensure_archive_inventory(
                submission,
                fresh,
                receipts,
                self.repository,
            )

            archive_outputs = (
                manifest - fresh.evidence.completed_media
            )

        plan = prepare_completion(
            submission,
            fresh,
            receipts,
            archive_outputs=archive_outputs,
        )

        self.guard_storage()

        if not self._journal_allows_cleanup():
            raise CompletionBlocked(
                "Placement recovery is outstanding"
            )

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
            confirm_storage=self.processor.confirm_storage,
        )
