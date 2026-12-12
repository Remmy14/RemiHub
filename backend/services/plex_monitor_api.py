"""Read-only Plex monitor projections and submission entry point.

Dashboard queries must never trigger media processing, cleanup,
JD2 mutation, or progress-event persistence.
"""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.services.plex_jd2_evidence import observe_submission
from backend.services.plex_library import FileKind, classify_file
from backend.services.plex_submission import submit_download


def _nonnegative_integer(value):
    if type(value) is int and value >= 0:
        return value

    return None


def _iso(value):
    return value.isoformat() if value is not None else None


def _display_name(value):
    return value if isinstance(value, str) else "Unnamed"


_GENERATED_PACKAGE = re.compile(
    r"RemiHub - (?:Movies|TV|Concerts) - [0-9a-fA-F-]{36}"
)


def _package_display_name(package, children, submission_name=None):
    name = package.get("name")
    if isinstance(name, str) and name.strip() and not (
        _GENERATED_PACKAGE.fullmatch(name.strip())
        or name.startswith("RemiHub Automated Download - ")
    ):
        return name

    media = [
        file for file in children
        if classify_file(file["name"]) is FileKind.MEDIA
    ]
    archives = [
        file for file in children
        if classify_file(file["name"]) is FileKind.ARCHIVE
    ]
    titles = list(dict.fromkeys(
        Path(file["name"]).stem
        for file in (media or archives)
        if Path(file["name"]).stem.strip()
    ))
    if titles:
        return ", ".join(titles[:2]) + (
            f" + {len(titles) - 2} more" if len(titles) > 2 else ""
        )
    if isinstance(submission_name, str) and submission_name.strip():
        return submission_name.strip()
    return "Unnamed package"


def _link_projection(link):
    loaded = _nonnegative_integer(link.get("bytesLoaded"))
    total = _nonnegative_integer(link.get("bytesTotal"))

    return {
        "id": str(link["uuid"]),
        "package_id": str(link["packageUUID"]),
        "name": _display_name(link.get("name")),
        "bytes_loaded": loaded,
        "bytes_total": total,
        "speed_bytes_per_second": _nonnegative_integer(
            link.get("speed")
        ),
        "eta_seconds": _nonnegative_integer(
            link.get("eta")
        ),
        "finished": (
            link.get("finished") is True
            and link.get("running") is not True
        ),
        "enabled": link.get("enabled") is not False,
        "extraction_successful": (
            link.get("extractionStatus") == "SUCCESSFUL"
        ),
    }


def _aggregate(files):
    total_files = len(files)

    finished = sum(
        item["finished"] for item in files
    )

    known_sizes = bool(files) and all(
        item["bytes_total"] is not None
        and item["bytes_total"] > 0
        and item["bytes_loaded"] is not None
        for item in files
    )

    if known_sizes:
        total = sum(
            item["bytes_total"]
            for item in files
        )

        loaded = sum(
            min(
                item["bytes_loaded"],
                item["bytes_total"],
            )
            for item in files
        )

        percent = round(100 * loaded / total, 1)

    else:
        total = None
        loaded = None
        percent = None

    speed = sum(
        item["speed_bytes_per_second"] or 0
        for item in files
        if not item["finished"]
    )

    return {
        "total_files": total_files,
        "finished_files": finished,
        "bytes_loaded": loaded,
        "bytes_total": total,
        "percent": percent,
        "speed_bytes_per_second": speed,
    }


def project_snapshot(snapshot, *, submission_name=None):
    """Expose an allowlisted representation of observed JD2 data."""

    if not snapshot.available:
        return {
            "available": False,
            "state": "evidence_unavailable",
            "progress": None,
            "packages": [],
        }

    files = [
        _link_projection(link)
        for link in snapshot.links
    ]

    by_package = {}

    for item in files:
        by_package.setdefault(
            item["package_id"],
            [],
        ).append(item)

    packages = []

    for package in snapshot.packages:
        package_id = str(package["uuid"])

        children = by_package.get(
            package_id,
            [],
        )

        packages.append({
            "id": package_id,
            "name": _package_display_name(package, children, submission_name),
            "progress": _aggregate(children),
            "files": children,
        })

    # The parent and children must use the same unique link inventory.
    package_files = [file for package in packages for file in package["files"]]
    if (
        len(package_files) != len(files)
        or len({file["id"] for file in files}) != len(files)
    ):
        return {
            "available": False,
            "state": "evidence_unavailable",
            "progress": None,
            "packages": [],
        }
    progress = _aggregate(package_files)

    if not snapshot.discovery_candidate or not files:
        state = "discovering"

    elif snapshot.evidence.extraction_active is True:
        state = "extraction_active"

    elif progress["finished_files"] < progress["total_files"]:
        state = "downloading"

    elif (
        snapshot.evidence.mode.value == "archive"
        and not snapshot.evidence.all_extractions_successful
    ):
        state = "awaiting_extraction"

    else:
        # This is a display projection, not terminal readiness.
        # The processing worker independently confirms discovery.
        state = "awaiting_worker"

    return {
        "available": True,
        "state": state,
        "progress": progress,
        "packages": packages,
    }


class MonitorAPI:

    def __init__(
        self,
        repository,
        *,
        observe=observe_submission,
        submit=submit_download,
    ):
        self.repository = repository
        self.observe = observe
        self.submit = submit

    def project_submission(
        self,
        submission,
        *,
        include_live=False,
        include_packages=False,
        placement_summary=None,
    ):
        if placement_summary is None:
            placement_summary = (
                self.repository.count_submission_placements(submission.submission_id),
                self.repository.latest_submission_placement(submission.submission_id),
            )
        progress_stale = (
            submission.processing_phase in {"processing", "finalizing"}
            and submission.processing_updated_at is not None
            and datetime.now(timezone.utc) - submission.processing_updated_at
                > timedelta(minutes=10)
        )
        data = {
            "id": str(submission.submission_id),
            "library": submission.library,
            "name": submission.name,
            "outcome": submission.outcome,
            "job_id": (
                str(submission.jd2_job_id)
                if submission.jd2_job_id is not None
                else None
            ),
            "contains_archives": submission.contains_archives,
            "created_at": _iso(submission.created_at),
            "completed_at": _iso(submission.completed_at),
            "jd2_removed_at": _iso(submission.jd2_removed_at),
            "placed_files": placement_summary[0],
            "latest_placement_at": _iso(placement_summary[1]),
            "processing": {
                "phase": submission.processing_phase,
                "current_file": submission.processing_file,
                "error": submission.processing_error,
                "updated_at": _iso(submission.processing_updated_at),
                "stale": progress_stale,
            },
            "known_download_files": len(
                submission.known_download_ids
            ),
            "expected_archive_media": (
                sum(
                    classify_file(path) is FileKind.MEDIA
                    for path in submission.archive_media_paths
                )
                if submission.archive_media_paths is not None
                else None
            ),
            "live": None,
        }

        if submission.completed_at is not None:
            data["state"] = "completed"

        elif submission.outcome != "succeeded":
            data["state"] = "attention_required"

        else:
            data["state"] = "active"

            if include_live:
                try:
                    snapshot = self.observe(
                        submission.destination,
                        submission.jd2_job_id,
                        previous_download_ids=None,
                        known_download_ids=(
                            submission.known_download_ids
                        ),
                        previously_archive=(
                            submission.contains_archives
                        ),
                    )

                    live = project_snapshot(snapshot, submission_name=submission.name)

                except Exception:
                    live = {
                        "available": False,
                        "state": "evidence_unavailable",
                        "progress": None,
                        "packages": [],
                    }

                if not include_packages:
                    live.pop("packages", None)

                data["live"] = live
                data["state"] = live["state"]

        return data

    def list_submissions(
        self,
        *,
        state="active",
        limit=10,
        offset=0,
        include_live=False,
        completed_window="all",
    ):
        # Bound the number of live JD2 observations per request.
        if include_live and limit > 10:
            raise ValueError(
                "Live monitoring is limited to 10 submissions"
            )

        submissions = self.repository.list_monitor_submissions(
            state=state,
            limit=limit,
            offset=offset,
            completed_window=completed_window,
        )
        summaries = self.repository.monitor_placement_summaries(
            [item.submission_id for item in submissions]
        )

        return {
            "data": [
                self.project_submission(
                    item,
                    include_live=include_live,
                    placement_summary=summaries.get(item.submission_id, (0, None)),
                )
                for item in submissions
            ],
            "limit": limit,
            "offset": offset,
            "has_more": len(submissions) == limit,
        }

    def get_submission(self, submission_id):
        submission = self.repository.get(
            submission_id
        )

        if submission is None:
            return None

        return self.project_submission(
            submission,
            include_live=True,
            include_packages=True,
        )

    def create_submission(
        self,
        *,
        urls,
        library,
        name,
        archive_password=None,
    ):
        password_option = (
            {"archive_password": archive_password}
            if archive_password else {}
        )
        result = self.submit(
            urls,
            library,
            name,
            paths=self.repository.paths,
            record_pending=self.repository.record_pending,
            record_outcome=self.repository.record_outcome,
            **password_option,
        )

        return {
            "id": str(result.submission_id),
            "job_id": (
                str(result.jd2_job_id)
                if result.jd2_job_id is not None
                else None
            ),
            "outcome": result.outcome,
            "message": result.message,
        }
