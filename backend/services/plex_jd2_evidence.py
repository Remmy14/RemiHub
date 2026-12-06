"""Translate read-only JD2 observations into media readiness evidence."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from backend.services import jdownloader_api_service as jd2

from backend.services.plex_library import (
    FileKind,
    classify_file,
)

from backend.services.plex_readiness import (
    SubmissionEvidence,
    SubmissionMode,
)


MAX_QUERY_PAGES = 100


class EvidenceError(RuntimeError):
    """JD2 evidence cannot safely establish submission readiness."""


@dataclass(frozen=True)
class JobSnapshot:
    evidence: SubmissionEvidence
    reason: str
    links: tuple[dict, ...] = ()
    packages: tuple[dict, ...] = ()
    download_ids: frozenset[int] = frozenset()
    discovery_candidate: bool = False

    @property
    def available(self) -> bool:
        return self.reason != "evidence_unavailable"


def _unknown() -> JobSnapshot:
    return JobSnapshot(
        evidence=SubmissionEvidence(
            mode=SubmissionMode.UNKNOWN,
        ),
        reason="evidence_unavailable",
    )


def _identifier(value) -> int:
    if isinstance(value, str) and value.isdecimal():
        value = int(value)

    if type(value) is not int or not 0 < value <= 2**63 - 1:
        raise EvidenceError("Invalid JD2 identifier")

    return value


def _owned_links(
    rows: list[dict],
    job_id: int,
) -> list[dict]:
    """Require affirmative job ownership for returned links."""

    result = []
    seen = set()

    for row in rows:
        if not isinstance(row, dict):
            raise EvidenceError("Invalid JD2 link record")

        owner = _identifier(row.get("jobUUID"))

        # JD2 query filters are not themselves proof of ownership.
        if owner != job_id:
            continue

        link_id = _identifier(row.get("uuid"))

        if link_id in seen:
            raise EvidenceError("Duplicate JD2 link record")

        seen.add(link_id)
        result.append(row)

    return result


def _package_map(
    packages: list[dict],
    expected_ids: set[int],
) -> dict[int, dict]:
    result = {}

    for package in packages:
        if not isinstance(package, dict):
            raise EvidenceError("Invalid JD2 package record")

        package_id = _identifier(package.get("uuid"))

        if package_id not in expected_ids:
            continue

        if package_id in result:
            raise EvidenceError("Duplicate JD2 package record")

        result[package_id] = package

    if set(result) != expected_ids:
        raise EvidenceError("Incomplete JD2 package inventory")

    return result


def _download_path(
    root: Path,
    package: dict,
    link: dict,
) -> Path:
    directory = package.get("saveTo")
    name = link.get("name")

    if not isinstance(directory, str) or not directory:
        raise EvidenceError("Missing JD2 destination")

    destination = Path(directory)

    if (
        not destination.is_absolute()
        or ".." in destination.parts
        or not destination.is_relative_to(root)
    ):
        raise EvidenceError(
            "JD2 destination escaped submission directory"
        )

    if (
        not isinstance(name, str)
        or not name
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or any(ord(char) < 32 for char in name)
    ):
        raise EvidenceError("Invalid JD2 download filename")

    return destination / name


def _finished(link: dict) -> bool:
    return (
        link.get("finished") is True
        and link.get("running") is not True
    )


def normalize_job(
    root: Path,
    job_id: int,
    *,
    downloads: list[dict],
    grabbed: list[dict],
    packages: list[dict],
    collecting: bool,
    extraction_queue: list,
    previous_download_ids: frozenset[int] | None = None,
    known_download_ids: frozenset[int] = frozenset(),
    previously_archive: bool = False,
) -> JobSnapshot:
    """Normalize a complete observation without modifying anything.

    previous_download_ids must come from the preceding observation.

    known_download_ids must retain previously observed download IDs
    until successful submission completion and authorized JD2 cleanup.

    previously_archive must remain true once archive evidence has
    been established, including across application restarts.
    """

    root = Path(root)
    job_id = _identifier(job_id)

    if not root.is_absolute() or ".." in root.parts:
        raise EvidenceError("Invalid submission root")

    if type(collecting) is not bool:
        raise EvidenceError("Invalid discovery state")

    if not isinstance(extraction_queue, list):
        raise EvidenceError("Invalid extraction queue")

    links = _owned_links(downloads, job_id)
    pending = _owned_links(grabbed, job_id)

    ids = frozenset(
        _identifier(link["uuid"])
        for link in links
    )

    if not known_download_ids.issubset(ids):
        raise EvidenceError(
            "Previously discovered download links disappeared"
        )

    package_counts = Counter(
        _identifier(link.get("packageUUID"))
        for link in links
    )

    package_by_id = _package_map(
        packages,
        set(package_counts),
    )

    for package_id, count in package_counts.items():
        child_count = package_by_id[package_id].get(
            "childCount"
        )

        if type(child_count) is not int or child_count != count:
            raise EvidenceError(
                "Package inventory incomplete or shared"
            )

    completed_media = set()
    archive_links = []
    paths = set()

    for link in links:
        package_id = _identifier(link["packageUUID"])

        path = _download_path(
            root,
            package_by_id[package_id],
            link,
        )

        if path in paths:
            raise EvidenceError(
                "Multiple JD2 links target the same file"
            )

        paths.add(path)

        kind = classify_file(path)
        extraction_status = link.get("extractionStatus")

        # Archive classification survives physical archive deletion.
        if (
            kind is FileKind.ARCHIVE
            or extraction_status not in (None, "")
        ):
            archive_links.append(link)

        elif kind is FileKind.MEDIA and _finished(link):
            completed_media.add(path)

    archive_mode = (
        previously_archive
        or bool(archive_links)
    )

    mode = (
        SubmissionMode.ARCHIVE
        if archive_mode
        else SubmissionMode.DIRECT
        if links
        else SubmissionMode.UNKNOWN
    )

    discovery_candidate = (
        bool(links)
        and not collecting
        and not pending
    )

    discovery_complete = (
        discovery_candidate
        and previous_download_ids is not None
        and previous_download_ids == ids
    )

    all_downloads_complete = (
        discovery_complete
        and all(_finished(link) for link in links)
    )

    all_extractions_successful = (
        archive_mode
        and bool(archive_links)
        and all(
            link.get("extractionStatus") == "SUCCESSFUL"
            for link in archive_links
        )
    )

    # Until queue ownership can be verified reliably, any queued
    # extraction conservatively delays managed media processing.
    extraction_active = bool(extraction_queue)

    evidence = SubmissionEvidence(
        mode=mode,
        discovery_complete=discovery_complete,
        completed_media=frozenset(completed_media),
        all_downloads_complete=all_downloads_complete,
        all_extractions_successful=all_extractions_successful,
        extraction_active=extraction_active,
    )

    if not discovery_complete:
        reason = "discovering"

    elif extraction_active:
        reason = "extracting"

    elif not all_downloads_complete:
        reason = "downloading"

    elif archive_mode and not all_extractions_successful:
        reason = "extraction_not_confirmed"

    else:
        reason = "downloads_complete"

    return JobSnapshot(
        evidence=evidence,
        reason=reason,
        links=tuple(links),
        packages=tuple(package_by_id.values()),
        download_ids=ids,
        discovery_candidate=discovery_candidate,
    )


def _query_all_links(
    list_name: str,
    job_id: int,
) -> list[dict]:
    rows = []

    for page in range(MAX_QUERY_PAGES):
        batch = jd2.query_links(
            list_name,
            [job_id],
            start_at=page * jd2.MAX_QUERY_RESULTS,
            max_results=jd2.MAX_QUERY_RESULTS,
        )

        if not isinstance(batch, list):
            raise EvidenceError(
                "Invalid JD2 link query response"
            )

        if len(batch) > jd2.MAX_QUERY_RESULTS:
            raise EvidenceError(
                "JD2 exceeded requested page size"
            )

        rows.extend(batch)

        if len(batch) < jd2.MAX_QUERY_RESULTS:
            return rows

    raise EvidenceError("JD2 link query exceeded page limit")


def observe_submission(
    root: Path,
    job_id: int,
    *,
    previous_download_ids: frozenset[int] | None = None,
    known_download_ids: frozenset[int] = frozenset(),
    previously_archive: bool = False,
) -> JobSnapshot:
    """Collect fresh, read-only JD2 evidence for one submission."""

    try:
        job_id = _identifier(job_id)

        collecting_before = jd2.is_collecting()

        grabbed = _query_all_links(
            "linkgrabberv2",
            job_id,
        )

        downloads = _query_all_links(
            "downloadsV2",
            job_id,
        )

        owned = _owned_links(
            downloads,
            job_id,
        )

        package_ids = sorted({
            _identifier(link.get("packageUUID"))
            for link in owned
        })

        packages = []

        # Existing JD2 client accepts up to 50 package IDs.
        for offset in range(0, len(package_ids), 50):
            batch = jd2.query_packages(
                package_ids[offset:offset + 50]
            )

            packages.extend(batch)

        queue = jd2.get_extraction_queue()

        collecting_after = jd2.is_collecting()

        return normalize_job(
            root,
            job_id,
            downloads=downloads,
            grabbed=grabbed,
            packages=packages,
            collecting=(
                collecting_before or collecting_after
            ),
            extraction_queue=queue,
            previous_download_ids=previous_download_ids,
            known_download_ids=known_download_ids,
            previously_archive=previously_archive,
        )

    except (jd2.JDownloaderError, EvidenceError):
        # API failures and ambiguous inventories never grant readiness.
        return _unknown()
