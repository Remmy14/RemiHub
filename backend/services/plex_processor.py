"""Independent staged-media processing.

This module coordinates readiness, naming and placement without
depending on the monitor database or dashboard.
"""

import errno
import os
import stat
import threading
import time

from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from uuid import UUID

from backend.services.plex_library import (
    FileKind,
    PlexPaths,
    classify_file,
)

from backend.services.plex_naming import media_relative_path

from backend.services.plex_readiness import (
    FileObservation,
    SubmissionEvidence,
    SubmissionMode,
    evaluate_readiness,
)

from backend.services.plex_placement import (
    publish_media,
    PlacementError,
    recover_recorded_source,
    remove_staged_source,
)


@dataclass(frozen=True)
class ProcessingItem:
    source: Path
    state: str
    detail: str
    destination: Path | None = None


@dataclass(frozen=True)
class ScanResult:
    root: Path
    root_exists: bool
    items: tuple[ProcessingItem, ...]
    placement_recorded: bool = False

    @property
    def placed(self) -> tuple[ProcessingItem, ...]:
        return tuple(
            item for item in self.items
            if item.state == "placed"
        )

    @property
    def errors(self) -> tuple[ProcessingItem, ...]:
        return tuple(
            item for item in self.items
            if item.state == "error"
        )


@dataclass(frozen=True)
class CleanupResult:
    root: Path
    reason: str
    removed_files: tuple[Path, ...] = ()
    removed_directories: tuple[Path, ...] = ()
    errors: tuple[ProcessingItem, ...] = ()


def _is_uuid_directory(name: str) -> bool:
    try:
        UUID(name)
        return True
    except ValueError:
        return False


def _validate_directory(path: Path) -> None:
    """Reject symlinks, including symlinked parent directories."""

    if not path.is_absolute():
        raise ValueError(
            f"Directory must be absolute: {path}"
        )

    if path.resolve(strict=True) != path:
        raise ValueError(
            f"Unsafe directory path: {path}"
        )

    if not stat.S_ISDIR(path.lstat().st_mode):
        raise ValueError(
            f"Not a regular directory: {path}"
        )


def _raise_walk_error(error: OSError) -> None:
    raise error


def _discover_files(
    root: Path,
    *,
    manual: bool,
    visited_directories: list[Path] | None = None,
) -> list[Path]:
    """Discover files without entering other submission roots."""

    files = []

    for directory, dirs, names in os.walk(
        root,
        topdown=True,
        followlinks=False,
        onerror=_raise_walk_error,
    ):
        parent = Path(directory)

        _validate_directory(parent)

        if visited_directories is not None:
            visited_directories.append(parent)

        allowed_dirs = []

        for name in sorted(dirs):
            child = parent / name

            if (
                manual
                and parent == root
                and _is_uuid_directory(name)
            ):
                continue

            if ".rh-tmp-" in name.casefold():
                continue

            if stat.S_ISDIR(child.lstat().st_mode):
                allowed_dirs.append(name)

        dirs[:] = allowed_dirs

        for name in sorted(names):
            files.append(parent / name)

    return files


def _prepare_destination(
    paths: PlexPaths,
    library: str,
    source: Path,
) -> Path:
    relative = media_relative_path(library, source)

    _validate_directory(paths.media_root)

    parent = paths.media_root

    for component in relative.parts[:-1]:
        parent = parent / component

        try:
            parent.mkdir()
        except FileExistsError:
            pass

        _validate_directory(parent)

    return parent / relative.name


class MediaProcessor:
    """Scan isolated staging roots and record each published file."""

    def __init__(
        self,
        paths: PlexPaths,
        *,
        record_placement: Callable,
        prior_placement: Callable | None = None,
        destination_owner: Callable | None = None,
        on_file_start: Callable | None = None,
        stability_seconds: float = 30.0,
    ):
        self.paths = paths
        self.record_placement = record_placement
        self.prior_placement = prior_placement or (lambda source: None)
        self.destination_owner = destination_owner or (lambda sid, destination, source: None)
        self.on_file_start = on_file_start or (lambda sid, source: None)
        self.stability_seconds = stability_seconds
        self._lock = threading.Lock()
        self._observations: dict[
            tuple[str, UUID | None], dict[Path, FileObservation]
        ] = {}

    def scan(
        self,
        library: str,
        *,
        submission_id: UUID | None = None,
        evidence: SubmissionEvidence | None = None,
        now: float | None = None,
    ) -> ScanResult:
        """Process one managed submission or one manual library."""

        with self._lock:
            return self._scan(
                library,
                submission_id=submission_id,
                evidence=evidence,
                now=now,
            )

    def _scan(
        self,
        library: str,
        *,
        submission_id: UUID | None,
        evidence: SubmissionEvidence | None,
        now: float | None,
    ) -> ScanResult:

        manual = submission_id is None

        if manual:
            if evidence is not None:
                raise ValueError(
                    "Manual scan does not accept JD2 evidence"
                )

            root = self.paths.staging_directory(library)

            evidence = SubmissionEvidence(
                mode=SubmissionMode.MANUAL,
            )

        else:
            root = self.paths.submission_directory(
                library, submission_id
            )

            if (
                evidence is None
                or evidence.mode is SubmissionMode.MANUAL
            ):
                evidence = SubmissionEvidence(
                    mode=SubmissionMode.UNKNOWN,
                )

        key = (library, submission_id)

        previous = self._observations.pop(key, {})
        observations = {}

        now = time.monotonic() if now is None else now

        try:
            root.lstat()
        except FileNotFoundError:
            return ScanResult(root, False, ())

        _validate_directory(root)

        files = _discover_files(root, manual=manual)

        archive_present = any(
            classify_file(path) is FileKind.ARCHIVE
            for path in files
        )

        # Manual staging is intended for already completed media.
        # An archive in the manual tree may indicate an unmanaged
        # extraction. Do not guess whether its outputs are ready.
        archive_block = archive_present and (
            manual
            or evidence.mode is SubmissionMode.DIRECT
        )

        items = []
        placement_recorded = False
        destination_sources: dict[Path, list[Path]] = {}
        for source in files:
            if classify_file(source) is FileKind.MEDIA:
                try:
                    destination = self.paths.media_root / media_relative_path(library, source)
                    destination_sources.setdefault(destination, []).append(source)
                except ValueError:
                    pass

        for source in files:
            kind = classify_file(source)

            if kind is FileKind.DISCARD:
                items.append(
                    ProcessingItem(
                        source,
                        "discard_pending",
                        "Known disposable file",
                    )
                )
                continue

            if kind is FileKind.UNKNOWN:
                items.append(
                    ProcessingItem(
                        source,
                        "unknown",
                        "Unrecognized file retained",
                    )
                )
                continue

            if kind is not FileKind.MEDIA:
                items.append(
                    ProcessingItem(
                        source,
                        "ignored",
                        kind.value,
                    )
                )
                continue

            if archive_block:
                items.append(
                    ProcessingItem(
                        source,
                        "waiting",
                        "Archive readiness not established",
                    )
                )
                continue

            destination = None

            try:
                _validate_directory(source.parent)

                readiness = evaluate_readiness(
                    source,
                    evidence,
                    previous=previous.get(source),
                    now=now,
                    stability_seconds=self.stability_seconds,
                )

                if readiness.observation is not None:
                    observations[source] = (
                        readiness.observation
                    )

                if not readiness.ready:
                    items.append(
                        ProcessingItem(
                            source,
                            "waiting",
                            readiness.reason.value,
                        )
                    )
                    continue

                if submission_id is not None:
                    try:
                        self.on_file_start(submission_id, source)
                    except Exception:
                        # Dashboard progress is best effort; publication and
                        # its placement receipt must remain independent.
                        pass

                destination = _prepare_destination(
                    self.paths, library, source,
                )
                if len(destination_sources.get(destination, ())) > 1:
                    raise PlacementError("Multiple staged files share a library destination")
                if submission_id is not None:
                    owner = self.destination_owner(submission_id, destination, source)
                    if owner is not None:
                        raise PlacementError("Library destination already belongs to another submission file")
                prior = self.prior_placement(source)
                if prior is not None and prior[0] != destination:
                    raise PlacementError("Recorded destination changed")
                placement = (
                    recover_recorded_source(
                        source, destination, prior[1], prior[2],
                        ready=readiness.observation,
                    )
                    if prior is not None else None
                )
                if placement is None:
                    placement = publish_media(
                        source, destination, ready=readiness.observation,
                    )
                # Commit while the source is still available for crash recovery.
                self.record_placement(placement)
                placement_recorded = True
                remove_staged_source(placement)

                observations.pop(source, None)

                items.append(
                    ProcessingItem(
                        source,
                        "placed",
                        "Placement recorded; staging copy removed",
                        destination,
                    )
                )

            except Exception as exc:
                items.append(
                    ProcessingItem(
                        source,
                        "error",
                        f"{type(exc).__name__}: {exc}",
                        destination,
                    )
                )

        if observations:
            self._observations[key] = observations

        return ScanResult(
            root,
            True,
            tuple(items),
            placement_recorded,
        )


    def cleanup(
        self,
        library: str,
        *,
        submission_id: UUID | None = None,
        evidence: SubmissionEvidence | None = None,
        placement_confirmed: bool = False,
    ) -> CleanupResult:
        """Remove known disposable files and empty staging directories.

        Managed submissions require terminal JD2 evidence and
        confirmation of a successful, durably recorded placement.

        The runtime must ensure manual staging is not being used
        by an active unmanaged downloader or extractor.
        """

        with self._lock:
            return self._cleanup(
                library,
                submission_id=submission_id,
                evidence=evidence,
                placement_confirmed=placement_confirmed,
            )

    def _cleanup(
        self,
        library: str,
        *,
        submission_id: UUID | None,
        evidence: SubmissionEvidence | None,
        placement_confirmed: bool,
    ) -> CleanupResult:

        manual = submission_id is None

        if manual:
            if evidence is not None:
                raise ValueError(
                    "Manual cleanup does not accept JD2 evidence"
                )

            root = self.paths.staging_directory(library)

        else:
            root = self.paths.submission_directory(
                library, submission_id
            )

            if (
                evidence is None
                or evidence.mode not in {
                    SubmissionMode.DIRECT,
                    SubmissionMode.ARCHIVE,
                }
                or not evidence.discovery_complete
                or not evidence.all_downloads_complete
                or evidence.extraction_active is not False
            ):
                return CleanupResult(
                    root,
                    "submission_not_ready",
                )

            if (
                evidence.mode is SubmissionMode.ARCHIVE
                and not evidence.all_extractions_successful
            ):
                return CleanupResult(
                    root,
                    "extraction_not_complete",
                )

            if not placement_confirmed:
                return CleanupResult(
                    root,
                    "placement_not_confirmed",
                )

        try:
            root.lstat()
        except FileNotFoundError:
            return CleanupResult(root, "root_missing")

        _validate_directory(root)

        directories = []

        files = _discover_files(
            root,
            manual=manual,
            visited_directories=directories,
        )

        # Never discard supporting files while potentially
        # unprocessed media, incomplete downloads or archives remain.
        blockers = {
            FileKind.MEDIA,
            FileKind.INCOMPLETE,
            FileKind.ARCHIVE,
        }

        if any(
            classify_file(path) in blockers
            for path in files
        ):
            return CleanupResult(
                root,
                "unprocessed_files_remain",
            )

        removed_files = []
        removed_directories = []
        errors = []

        for path in files:
            if classify_file(path) is not FileKind.DISCARD:
                continue

            try:
                _validate_directory(path.parent)

                info = path.lstat()

                if not stat.S_ISREG(info.st_mode):
                    # Never delete symbolic links or special files.
                    continue

                path.unlink()

                # Check that the file disappeared from the
                # unified filesystem.
                try:
                    path.lstat()
                except FileNotFoundError:
                    removed_files.append(path)
                else:
                    raise RuntimeError(
                        "Discarded file remains visible"
                    )

            except FileNotFoundError:
                # Another process already removed the file.
                continue

            except Exception as exc:
                errors.append(
                    ProcessingItem(
                        path,
                        "error",
                        f"{type(exc).__name__}: {exc}",
                    )
                )

        # Remove nested empty directories before their parents.
        # rmdir, unlike recursive deletion, cannot delete contents.
        for directory in sorted(
            directories,
            key=lambda path: len(path.parts),
            reverse=True,
        ):
            if manual and directory == root:
                continue

            try:
                _validate_directory(directory)
                directory.rmdir()
                removed_directories.append(directory)

            except FileNotFoundError:
                continue

            except OSError as exc:
                if exc.errno in {
                    errno.ENOTEMPTY,
                    errno.EEXIST,
                }:
                    continue

                errors.append(
                    ProcessingItem(
                        directory,
                        "error",
                        f"{type(exc).__name__}: {exc}",
                    )
                )

            except Exception as exc:
                errors.append(
                    ProcessingItem(
                        directory,
                        "error",
                        f"{type(exc).__name__}: {exc}",
                    )
                )

        return CleanupResult(
            root=root,
            reason="cleanup_scanned",
            removed_files=tuple(removed_files),
            removed_directories=tuple(removed_directories),
            errors=tuple(errors),
        )
