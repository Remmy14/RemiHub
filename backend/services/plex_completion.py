"""Conservative submission completion and history preservation."""

import json

from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from backend.services.plex_jd2_evidence import JobSnapshot
from backend.services.plex_library import (
    FileKind,
    classify_file,
)
from backend.services.plex_readiness import SubmissionMode


class CompletionBlocked(RuntimeError):
    """A submission does not yet satisfy completion requirements."""


@dataclass(frozen=True)
class HistoryRecord:
    link_id: int
    package_id: int
    name: str
    payload: str


@dataclass(frozen=True)
class CompletionPlan:
    submission_id: UUID
    library: str
    root: Path
    job_id: int
    contains_archives: bool
    records: tuple[HistoryRecord, ...]
    expected_media: frozenset[Path]
    expected_destinations: tuple[tuple[Path, Path], ...]

    @property
    def download_ids(self) -> frozenset[int]:
        return frozenset(
            record.link_id for record in self.records
        )


def _identifier(value) -> int:
    if isinstance(value, str) and value.isdecimal():
        value = int(value)

    if type(value) is not int or not 0 < value <= 2**63 - 1:
        raise CompletionBlocked("Invalid JD2 identifier")

    return value


def _validate_media_path(root: Path, path: Path) -> None:
    if (
        not path.is_absolute()
        or ".." in path.parts
        or not path.is_relative_to(root)
        or path == root
        or classify_file(path) is not FileKind.MEDIA
    ):
        raise CompletionBlocked("Invalid expected media path")


def prepare_completion(
    submission,
    snapshot: JobSnapshot,
    placed_sources,
    *,
    archive_outputs: frozenset[Path] | None = None,
) -> CompletionPlan:
    """Construct a completion plan without modifying anything.

    Archive outputs come from the durable extraction inventory.
    """

    evidence = snapshot.evidence

    if (
        submission.outcome != "succeeded"
        or submission.jd2_job_id is None
    ):
        raise CompletionBlocked("Submission not accepted")

    if (
        not snapshot.available
        or not evidence.discovery_complete
        or not evidence.all_downloads_complete
        or evidence.extraction_active is not False
    ):
        raise CompletionBlocked(
            "Terminal JD2 evidence unavailable"
        )

    if evidence.mode not in {
        SubmissionMode.DIRECT,
        SubmissionMode.ARCHIVE,
    }:
        raise CompletionBlocked("Unknown submission mode")

    archive_mode = evidence.mode is SubmissionMode.ARCHIVE

    if archive_mode != submission.contains_archives:
        raise CompletionBlocked(
            "Archive classification not durably recorded"
        )

    if archive_mode and not evidence.all_extractions_successful:
        raise CompletionBlocked("Extraction not successful")

    if (
        not snapshot.download_ids
        or snapshot.download_ids
        != submission.known_download_ids
    ):
        raise CompletionBlocked(
            "Terminal inventory does not match durable registry"
        )

    root = submission.destination

    if not root.is_absolute() or ".." in root.parts:
        raise CompletionBlocked("Invalid submission root")

    job_id = _identifier(submission.jd2_job_id)

    expected = set(evidence.completed_media)

    if archive_mode:
        if not archive_outputs:
            raise CompletionBlocked(
                "Verified archive output inventory required"
            )

        if expected.intersection(archive_outputs):
            raise CompletionBlocked(
                "Direct and extracted media paths overlap"
            )

        expected.update(archive_outputs)

    elif archive_outputs is not None:
        raise CompletionBlocked(
            "Unexpected archive output inventory"
        )

    if not expected:
        raise CompletionBlocked("No expected media")

    for path in expected:
        _validate_media_path(root, path)

    # Samples are disposable even if an older worker placed one. Preserve
    # those historical rows without counting them toward completion.
    placed = {
        Path(source): Path(destination)
        for source, destination in placed_sources.items()
        if Path(source).is_relative_to(root)
    }
    if not expected.issubset(placed):
        raise CompletionBlocked("Expected media has no database placement")
    if any(classify_file(path) is FileKind.MEDIA for path in placed.keys() - expected):
        raise CompletionBlocked("Unexpected media placement requires reconciliation")
    destinations = [placed[source] for source in expected]
    if len(destinations) != len(set(destinations)):
        raise CompletionBlocked("Expected media shares a library destination")

    packages = {}

    for package in snapshot.packages:
        package_id = _identifier(package.get("uuid"))

        if package_id in packages:
            raise CompletionBlocked(
                "Duplicate package in terminal inventory"
            )

        packages[package_id] = package

    history = {}

    for link in snapshot.links:
        link_id = _identifier(link.get("uuid"))
        package_id = _identifier(link.get("packageUUID"))

        if _identifier(link.get("jobUUID")) != job_id:
            raise CompletionBlocked(
                "Foreign JD2 link in terminal inventory"
            )

        if link_id in history or package_id not in packages:
            raise CompletionBlocked(
                "Invalid terminal link inventory"
            )

        if (
            link.get("finished") is not True
            or link.get("running") is True
        ):
            raise CompletionBlocked(
                "Unfinished link in terminal inventory"
            )

        name = link.get("name")

        if not isinstance(name, str) or not name:
            raise CompletionBlocked("Invalid JD2 filename")

        kind = classify_file(name)

        if kind in {
            FileKind.INCOMPLETE,
            FileKind.REPLICATION_TEMP,
        }:
            raise CompletionBlocked(
                "Incomplete file in terminal inventory"
            )

        if (
            kind is FileKind.UNKNOWN
            and not (
                archive_mode
                and link.get("extractionStatus") == "SUCCESSFUL"
            )
        ):
            raise CompletionBlocked(
                "Unknown file requires reconciliation"
            )

        payload = json.dumps(
            {
                "link": link,
                "package": packages[package_id],
            },
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )

        history[link_id] = HistoryRecord(
            link_id=link_id,
            package_id=package_id,
            name=name,
            payload=payload,
        )

    if frozenset(history) != snapshot.download_ids:
        raise CompletionBlocked(
            "History inventory is incomplete"
        )

    return CompletionPlan(
        submission_id=submission.submission_id,
        library=submission.library,
        root=root,
        job_id=job_id,
        contains_archives=archive_mode,
        records=tuple(
            history[key] for key in sorted(history)
        ),
        expected_media=frozenset(expected),
        expected_destinations=tuple(sorted(
            ((source, placed[source]) for source in expected),
            key=lambda entry: str(entry[0]),
        )),
    )


def finalize_completion(plan: CompletionPlan, repository, *, guard_storage) -> bool:
    """Commit JD2 history and completion after staging cleanup."""
    guard_storage()
    parent = plan.root.parent
    if not parent.is_dir() or parent.resolve(strict=True) != parent:
        raise CompletionBlocked("Submission staging parent unavailable")
    if plan.root.exists() or plan.root.is_symlink():
        raise CompletionBlocked("Submission staging directory still exists")
    return repository.record_completion(plan)
