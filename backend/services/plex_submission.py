"""Submit isolated Plex download requests without owning database access."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal
from uuid import UUID, uuid4

from backend.services import jdownloader_api_service as jd2
from backend.services.plex_library import PlexPaths


@dataclass(frozen=True)
class Submission:
    submission_id: UUID
    library: str
    name: str
    urls: tuple[str, ...] = field(repr=False)
    destination: Path

    @property
    def package_name(self) -> str:
        return f"RemiHub - {self.library} - {self.submission_id}"


@dataclass(frozen=True)
class SubmissionResult:
    submission_id: UUID
    jd2_job_id: int | None
    outcome: Literal[
        "succeeded", "failed", "unknown", "not_attempted"
    ]
    message: str


def _create_staging_directory(
    paths: PlexPaths,
    library: str,
    submission_id: UUID,
    destination: Path,
) -> None:
    """Create one UUID-isolated directory below the staging root."""

    staging_root = paths.staging_root
    staging_directory = paths.staging_directory(library)

    if (
        not staging_root.is_absolute()
        or not staging_directory.is_absolute()
        or destination.parent != staging_directory
        or staging_directory.parent != staging_root
    ):
        raise ValueError("Invalid Plex staging directory")

    try:
        if (
            staging_root.resolve(strict=True) != staging_root
            or staging_directory.resolve(strict=True) != staging_directory
            or not staging_root.is_dir()
            or not staging_directory.is_dir()
        ):
            raise ValueError("Invalid Plex staging directory")

        destination.mkdir(mode=0o755, parents=False, exist_ok=False)
    except OSError as exc:
        raise ValueError("Plex staging destination is unavailable") from exc


def submit_download(
    raw_urls: str,
    library: str,
    name: str,
    *,
    paths: PlexPaths,
    record_pending: Callable[[Submission], None],
    record_outcome: Callable[[SubmissionResult], None],
    archive_password: str | None = None,
) -> SubmissionResult:
    """Persist intent before JD2 submission; never automatically retry.

    Persistence callbacks must commit before returning. A pending record
    left by a crash or uncertain write must be reconciled, not resubmitted.
    """

    urls = tuple(
        line.strip()
        for line in raw_urls.splitlines()
        if line.strip()
    )

    if not urls:
        raise ValueError("At least one download URL is required")

    submission_id = uuid4()

    destination = paths.submission_directory(
        library, submission_id
    )

    if not destination.is_absolute():
        raise ValueError("JD2 staging path must be absolute")

    submission = Submission(
        submission_id,
        library,
        name,
        urls,
        destination,
    )

    try:
        record_pending(submission)
    except Exception:
        return SubmissionResult(
            submission_id,
            None,
            "not_attempted",
            "Could not persist submission; JD2 was not contacted",
        )

    try:
        _create_staging_directory(
            paths,
            library,
            submission_id,
            destination,
        )
    except (OSError, ValueError):
        result = SubmissionResult(
            submission_id,
            None,
            "failed",
            "Plex staging destination is unavailable; JD2 was not contacted",
        )

        try:
            record_outcome(result)
        except Exception:
            return SubmissionResult(
                submission_id,
                None,
                "unknown",
                "Could not persist staging failure; reconcile before retrying",
            )

        return result

    job_id = None

    try:
        password_option = (
            {"archive_password": archive_password}
            if archive_password else {}
        )
        job_id = jd2.add_links(
            "\n".join(submission.urls),
            str(submission.destination),
            submission.library,
            package_name=submission.package_name,
            overwrite_packagizer_rules=True,
            **password_option,
        )

        result = SubmissionResult(
            submission_id,
            job_id,
            "succeeded",
            "JD2 accepted submission; discovery is not yet confirmed",
        )

    except jd2.JDownloaderError as exc:
        result = SubmissionResult(
            submission_id,
            None,
            "unknown" if exc.ambiguous else "failed",
            "JD2 outcome uncertain; reconcile before retrying"
            if exc.ambiguous else "JD2 rejected submission",
        )

    try:
        record_outcome(result)
    except Exception:
        return SubmissionResult(
            submission_id,
            job_id,
            "unknown",
            "Could not persist JD2 outcome; reconcile before retrying",
        )

    return result
