"""Conservative readiness checks for staged Plex media.

The caller supplies fresh JD2 evidence for managed submissions.
This module never communicates with JD2 or modifies the filesystem.
"""

import stat
import time

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from backend.services.plex_library import (
    FileKind,
    classify_file,
)


DEFAULT_STABILITY_SECONDS = 30.0


class SubmissionMode(str, Enum):
    MANUAL = "manual"
    UNKNOWN = "unknown"
    DIRECT = "direct"
    ARCHIVE = "archive"


@dataclass(frozen=True)
class SubmissionEvidence:
    """Normalized JD2 observations, not raw API responses.

    Unknown or missing evidence must not be treated as success.
    Archive mode includes submissions containing both direct media
    and archives.
    """

    mode: SubmissionMode

    discovery_complete: bool = False

    # Exact absolute paths of individually completed direct media.
    completed_media: frozenset[Path] = frozenset()

    all_downloads_complete: bool = False
    all_extractions_successful: bool = False

    # None means extraction activity could not be determined.
    extraction_active: bool | None = None


@dataclass(frozen=True)
class FileFingerprint:
    device: int
    inode: int
    size: int
    modified_ns: int
    changed_ns: int

    @classmethod
    def from_stat(cls, info):
        return cls(
            device=info.st_dev,
            inode=info.st_ino,
            size=info.st_size,
            modified_ns=info.st_mtime_ns,
            changed_ns=info.st_ctime_ns,
        )


@dataclass(frozen=True)
class FileObservation:
    path: Path
    fingerprint: FileFingerprint
    stable_since: float


class ReadinessReason(str, Enum):
    READY = "ready"
    NOT_MEDIA = "not_media"
    FILE_UNAVAILABLE = "file_unavailable"
    NOT_REGULAR_FILE = "not_regular_file"
    EMPTY_FILE = "empty_file"
    INCOMPLETE_COMPANION = "incomplete_companion"
    FILE_NOT_STABLE = "file_not_stable"
    DISCOVERY_INCOMPLETE = "discovery_incomplete"
    SUBMISSION_UNKNOWN = "submission_unknown"
    DOWNLOAD_INCOMPLETE = "download_incomplete"
    EXTRACTION_INCOMPLETE = "extraction_incomplete"
    EXTRACTION_ACTIVE = "extraction_active"
    EXTRACTION_STATE_UNKNOWN = "extraction_state_unknown"


@dataclass(frozen=True)
class ReadinessResult:
    reason: ReadinessReason
    observation: FileObservation | None = None

    @property
    def ready(self) -> bool:
        return self.reason is ReadinessReason.READY


def _has_incomplete_companion(path: Path) -> bool:
    """Check for JD2's known incomplete-file companions."""

    for suffix in (".encrypted", ".part"):
        companion = path.with_name(path.name + suffix)

        try:
            companion.lstat()
        except FileNotFoundError:
            continue

        # Any entry at this path, including a dangling symlink,
        # is enough to prevent processing.
        return True

    return False


def evaluate_readiness(
    path: Path,
    evidence: SubmissionEvidence,
    *,
    previous: FileObservation | None = None,
    now: float | None = None,
    stability_seconds: float = DEFAULT_STABILITY_SECONDS,
) -> ReadinessResult:
    """Evaluate one staged media file without changing anything.

    The caller must establish staging-directory ownership and
    reject paths that escape the staging root.

    The caller must retain observations across scans and recheck
    the source fingerprint before performing placement.
    """

    path = Path(path)

    if stability_seconds < 0:
        raise ValueError("Stability interval cannot be negative")

    now = time.monotonic() if now is None else now

    if classify_file(path) is not FileKind.MEDIA:
        return ReadinessResult(ReadinessReason.NOT_MEDIA)

    try:
        info = path.lstat()

        if not stat.S_ISREG(info.st_mode):
            return ReadinessResult(
                ReadinessReason.NOT_REGULAR_FILE
            )

        if info.st_size <= 0:
            return ReadinessResult(
                ReadinessReason.EMPTY_FILE
            )

        if _has_incomplete_companion(path):
            return ReadinessResult(
                ReadinessReason.INCOMPLETE_COMPANION
            )

    except OSError:
        return ReadinessResult(
            ReadinessReason.FILE_UNAVAILABLE
        )

    fingerprint = FileFingerprint.from_stat(info)

    if (
        previous is not None
        and previous.path == path
        and previous.fingerprint == fingerprint
        and previous.stable_since <= now
    ):
        stable_since = previous.stable_since
    else:
        stable_since = now

    observation = FileObservation(
        path=path,
        fingerprint=fingerprint,
        stable_since=stable_since,
    )

    def result(reason: ReadinessReason) -> ReadinessResult:
        return ReadinessResult(reason, observation)

    # Managed submissions require affirmative JD2 evidence.
    if evidence.mode is not SubmissionMode.MANUAL:

        if evidence.mode is SubmissionMode.UNKNOWN:
            return result(
                ReadinessReason.SUBMISSION_UNKNOWN
            )

        if not evidence.discovery_complete:
            return result(
                ReadinessReason.DISCOVERY_INCOMPLETE
            )

        if evidence.extraction_active is None:
            return result(
                ReadinessReason.EXTRACTION_STATE_UNKNOWN
            )

        if evidence.extraction_active:
            return result(
                ReadinessReason.EXTRACTION_ACTIVE
            )

        if evidence.mode is SubmissionMode.DIRECT:

            if path not in evidence.completed_media:
                return result(
                    ReadinessReason.DOWNLOAD_INCOMPLETE
                )

        elif evidence.mode is SubmissionMode.ARCHIVE:

            if not evidence.all_downloads_complete:
                return result(
                    ReadinessReason.DOWNLOAD_INCOMPLETE
                )

            if not evidence.all_extractions_successful:
                return result(
                    ReadinessReason.EXTRACTION_INCOMPLETE
                )

        else:
            return result(
                ReadinessReason.SUBMISSION_UNKNOWN
            )

    if (
        previous is None
        or previous.path != path
        or previous.fingerprint != fingerprint
        or now - stable_since < stability_seconds
    ):
        return result(
            ReadinessReason.FILE_NOT_STABLE
        )

    return result(ReadinessReason.READY)
