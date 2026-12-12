"""Durable Plex submission and placement persistence.

Uses the existing RemiHub PostgreSQL connection pool.

No JD2 requests, filesystem mutations or dashboard operations are
performed inside database transactions.
"""

import hashlib
import json

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import UUID

from backend.services.plex_jd2_evidence import JobSnapshot
from backend.services.plex_library import (
    LIBRARIES,
    FileKind,
    PlexPaths,
    classify_file,
)
from backend.services.plex_placement import Placement
from backend.services.plex_readiness import SubmissionMode
from backend.services.plex_submission import (
    Submission,
    SubmissionResult,
)


class RepositoryError(RuntimeError):
    """Persistence operation could not be safely completed."""


@dataclass(frozen=True)
class StoredSubmission:
    submission_id: UUID
    library: str
    name: str
    destination: Path
    jd2_job_id: int | None
    outcome: str
    message: str
    known_download_ids: frozenset[int]
    contains_archives: bool
    created_at: datetime
    completed_at: datetime | None
    jd2_removed_at: datetime | None
    archive_media_paths: frozenset[Path] | None = None
    processing_phase: str = "awaiting_processing"
    processing_file: str | None = None
    processing_error: str | None = None
    processing_updated_at: datetime | None = None


SUBMISSION_COLUMNS = """
    id, library, name, staging_path,
    jd2_job_id, submission_outcome, submission_message,
    known_download_ids, contains_archives,
    created_at, completed_at, jd2_removed_at,
    archive_media_paths, processing_phase, processing_file,
    processing_error, processing_updated_at
"""


def _submission_from_row(row) -> StoredSubmission:
    return StoredSubmission(
        submission_id=UUID(str(row[0])),
        library=row[1],
        name=row[2],
        destination=Path(row[3]),
        jd2_job_id=row[4],
        outcome=row[5],
        message=row[6],
        known_download_ids=frozenset(row[7]),
        contains_archives=row[8],
        created_at=row[9],
        completed_at=row[10],
        jd2_removed_at=row[11],
        archive_media_paths=(
            frozenset(Path(value) for value in row[12])
            if row[12] is not None
            else None
        ),
        processing_phase=row[13],
        processing_file=row[14],
        processing_error=row[15],
        processing_updated_at=row[16],
    )


def placement_id(placement: Placement) -> str:
    """Stable identity for one publication, including repeated content."""
    return hashlib.sha256(
        (
            str(placement.source) + "\0" + str(placement.destination)
            + "\0" + placement.sha256 + "\0" + placement.publication_id
        ).encode("utf-8")
    ).hexdigest()


def placement_owner(
    paths: PlexPaths,
    source: Path,
) -> tuple[str, UUID | None]:
    """Derive library and ownership from the staging directory."""

    source = Path(source)

    if not source.is_absolute() or ".." in source.parts:
        raise RepositoryError("Invalid placement source path")

    for library in LIBRARIES:
        root = paths.staging_directory(library)

        if not source.is_relative_to(root):
            continue

        relative = source.relative_to(root)

        if not relative.parts:
            raise RepositoryError("Source is a staging directory")

        if len(relative.parts) > 1:
            try:
                submission_id = UUID(relative.parts[0])
            except ValueError:
                pass
            else:
                if relative.parts[0] != str(submission_id):
                    raise RepositoryError(
                        "Noncanonical submission directory"
                    )

                return library, submission_id

        return library, None

    raise RepositoryError("Source is outside configured staging")


def _display_filename(filename: str) -> str:
    """Keep a POSIX basename readable without embedding control characters."""
    return "".join(
        char if char.isprintable() else " "
        for char in Path(filename).name
    )[:255]


class PlexRepository:

    def record_processing(self, submission_id, phase, *, filename=None, error=None):
        """Persist only an allowlisted phase and display-safe text."""
        if phase not in {"awaiting_processing", "processing", "finalizing", "error"}:
            raise RepositoryError("Invalid processing phase")
        if filename is not None:
            # POSIX filenames may contain backslashes and control characters.
            # Normalize presentation without imposing placement restrictions.
            filename = _display_filename(filename)
        if error is not None and (not isinstance(error, str) or len(error) > 240):
            raise RepositoryError("Invalid processing error")
        with self._transaction() as cursor:
            cursor.execute("""
                UPDATE public.plex_v2_submissions
                SET processing_phase = %s, processing_file = %s,
                    processing_error = %s, processing_updated_at = CURRENT_TIMESTAMP
                WHERE id = %s AND completed_at IS NULL
                  AND submission_outcome = 'succeeded'
            """, (phase, filename, error, str(submission_id)))


    def __init__(
        self,
        paths: PlexPaths,
        *,
        get_conn=None,
        put_conn=None,
    ):
        self.paths = paths

        if (get_conn is None) != (put_conn is None):
            raise ValueError(
                "Connection callbacks must be supplied together"
            )

        self._get_conn = get_conn
        self._put_conn = put_conn

    @contextmanager
    def _transaction(self):
        # Import lazily: pure unit tests and disposable database
        # tests must not initialize the application's connection pool.
        if self._get_conn is None:
            from backend.database.database import (
                get_db_conn,
                put_db_conn,
            )

            get_conn = get_db_conn
            put_conn = put_db_conn

        else:
            get_conn = self._get_conn
            put_conn = self._put_conn

        conn = get_conn()

        try:
            with conn.cursor() as cursor:
                yield cursor

            conn.commit()

        except Exception:
            conn.rollback()
            raise

        finally:
            put_conn(conn)

    def record_pending(
        self,
        submission: Submission,
    ) -> None:
        expected = self.paths.submission_directory(
            submission.library,
            submission.submission_id,
        )

        if submission.destination != expected:
            raise RepositoryError(
                "Submission destination does not match its UUID"
            )

        with self._transaction() as cursor:
            cursor.execute(
                """
                INSERT INTO public.plex_v2_submissions
                    (id, library, name, urls, staging_path)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    str(submission.submission_id),
                    submission.library,
                    submission.name,
                    list(submission.urls),
                    str(submission.destination),
                ),
            )

    def record_outcome(
        self,
        result: SubmissionResult,
    ) -> None:
        if result.outcome not in {
            "succeeded", "failed", "unknown",
        }:
            raise RepositoryError("Invalid submission outcome")

        if result.outcome == "succeeded":
            if (
                type(result.jd2_job_id) is not int
                or not 0 < result.jd2_job_id <= 2**63 - 1
            ):
                raise RepositoryError("Invalid JD2 job ID")

        with self._transaction() as cursor:
            cursor.execute(
                """
                UPDATE public.plex_v2_submissions
                SET jd2_job_id = %s,
                    submission_outcome = %s,
                    submission_message = %s
                WHERE id = %s
                  AND completed_at IS NULL
                  AND (
                      submission_outcome = 'pending'
                      OR (
                          submission_outcome = %s
                          AND jd2_job_id IS NOT DISTINCT FROM %s
                      )
                  )
                """,
                (
                    result.jd2_job_id,
                    result.outcome,
                    result.message,
                    str(result.submission_id),
                    result.outcome,
                    result.jd2_job_id,
                ),
            )

            if cursor.rowcount != 1:
                raise RepositoryError(
                    "Submission missing or outcome already changed"
                )

    def get(
        self,
        submission_id: UUID,
    ) -> StoredSubmission | None:
        with self._transaction() as cursor:
            cursor.execute(
                f"""
                SELECT {SUBMISSION_COLUMNS}
                FROM public.plex_v2_submissions
                WHERE id = %s
                """,
                (str(submission_id),),
            )

            row = cursor.fetchone()

        return (
            _submission_from_row(row)
            if row is not None
            else None
        )

    def list_active(self) -> tuple[StoredSubmission, ...]:
        """Return accepted, noncompleted submissions for processing."""

        with self._transaction() as cursor:
            cursor.execute(
                f"""
                SELECT {SUBMISSION_COLUMNS}
                FROM public.plex_v2_submissions
                WHERE completed_at IS NULL
                  AND submission_outcome = 'succeeded'
                ORDER BY created_at, id
                """
            )

            rows = cursor.fetchall()

        return tuple(
            _submission_from_row(row)
            for row in rows
        )

    def record_observation(
        self,
        submission_id: UUID,
        job_id: int,
        snapshot: JobSnapshot,
    ) -> bool:
        """Persist new ownership facts, not progress telemetry."""

        if not snapshot.available:
            return False

        ids = snapshot.download_ids

        if any(
            type(value) is not int
            or not 0 < value <= 2**63 - 1
            for value in ids
        ):
            raise RepositoryError("Invalid observed link ID")

        for link in snapshot.links:
            if int(link["jobUUID"]) != job_id:
                raise RepositoryError(
                    "Observation belongs to another job"
                )

        with self._transaction() as cursor:
            cursor.execute(
                """
                SELECT known_download_ids, contains_archives,
                       archive_media_paths
                FROM public.plex_v2_submissions
                WHERE id = %s
                  AND jd2_job_id = %s
                  AND submission_outcome = 'succeeded'
                  AND completed_at IS NULL
                FOR UPDATE
                """,
                (str(submission_id), job_id),
            )

            row = cursor.fetchone()

            if row is None:
                raise RepositoryError(
                    "Observation has no active submission"
                )

            previous_ids = frozenset(row[0])
            previously_archive = row[1]

            if row[2] is not None and previous_ids != ids:
                raise RepositoryError(
                    "Download inventory changed after archive capture"
                )

            if not previous_ids.issubset(ids):
                raise RepositoryError(
                    "Previously known download IDs disappeared"
                )

            contains_archives = (
                previously_archive
                or snapshot.evidence.mode is SubmissionMode.ARCHIVE
            )

            if (
                previous_ids == ids
                and previously_archive == contains_archives
            ):
                return False

            cursor.execute(
                """
                UPDATE public.plex_v2_submissions
                SET known_download_ids = %s,
                    contains_archives = %s
                WHERE id = %s
                """,
                (
                    sorted(ids),
                    contains_archives,
                    str(submission_id),
                ),
            )

        return True

    def record_placement(self, placement: Placement) -> bool:
        """Record publication at its actual time before removing staging."""
        library, submission_id = placement_owner(self.paths, placement.source)
        destination = Path(placement.destination)
        if (
            not destination.is_absolute()
            or ".." in destination.parts
            or not destination.is_relative_to(self.paths.library_directory(library))
            or destination == self.paths.library_directory(library)
        ):
            raise RepositoryError("Placement destination is outside its library")

        identity = placement_id(placement)
        with self._transaction() as cursor:
            if submission_id is not None:
                cursor.execute(
                    "SELECT library, staging_path FROM public.plex_v2_submissions WHERE id = %s",
                    (str(submission_id),),
                )
                if cursor.fetchone() != (
                    library, str(self.paths.submission_directory(library, submission_id))
                ):
                    raise RepositoryError("Managed placement has no matching submission")

            # A recovery may re-observe a publication whose row was already
            # committed before staging cleanup. Only the latest matching row
            # is a retry; an older A row must not hide a new A after B.
            if placement.reused_existing:
                cursor.execute(
                    """SELECT destination_path, sha256
                       FROM public.plex_v2_placements
                       WHERE source_path = %s
                       ORDER BY recorded_at DESC, receipt_id DESC LIMIT 1""",
                    (str(placement.source),),
                )
                latest = cursor.fetchone()
                if latest == (str(destination), placement.sha256):
                    return False

            cursor.execute(
                """INSERT INTO public.plex_v2_placements (
                    receipt_id, submission_id, library, source_path,
                    destination_path, size_bytes, sha256, source_fingerprint,
                    replaced_existing, reused_existing, recorded_at
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s,
                    '{"not_recorded": true}'::jsonb, %s, %s, %s
                )
                ON CONFLICT (receipt_id) DO NOTHING""",
                (
                    identity, str(submission_id) if submission_id else None,
                    library, str(placement.source), str(destination),
                    placement.size, placement.sha256, placement.replaced_existing,
                    placement.reused_existing, placement.placed_at,
                ),
            )
            return cursor.rowcount == 1

    def prior_placement(self, source: Path):
        """Return the latest recorded content for interrupted source cleanup."""
        with self._transaction() as cursor:
            cursor.execute(
                """SELECT destination_path, size_bytes, sha256
                   FROM public.plex_v2_placements
                   WHERE source_path = %s
                   ORDER BY recorded_at DESC, receipt_id DESC LIMIT 1""",
                (str(source),),
            )
            row = cursor.fetchone()
        return (Path(row[0]), row[1], row[2]) if row else None

    def destination_owner(self, submission_id, destination: Path, source: Path) -> Path | None:
        """Find a managed media source already recorded at this destination."""
        with self._transaction() as cursor:
            cursor.execute(
                """SELECT source_path FROM public.plex_v2_placements
                   WHERE submission_id = %s AND destination_path = %s
                     AND source_path <> %s""",
                (str(submission_id), str(destination), str(source)),
            )
            sources = [Path(row[0]) for row in cursor.fetchall()]
        return next((source for source in sources if classify_file(source) is FileKind.MEDIA), None)

    def libraries_with_placements(self) -> frozenset[str]:
        """Recover Plex scan requests from committed placement rows at startup."""
        with self._transaction() as cursor:
            cursor.execute("SELECT DISTINCT library FROM public.plex_v2_placements")
            return frozenset(row[0] for row in cursor.fetchall() if row[0] in LIBRARIES)

    def placement_destinations(self, submission_id) -> dict[Path, Path]:
        with self._transaction() as cursor:
            cursor.execute(
                """SELECT source_path, destination_path FROM public.plex_v2_placements
                   WHERE submission_id = %s ORDER BY recorded_at""",
                (str(submission_id),),
            )
            rows = cursor.fetchall()
        destinations = {}
        for source, destination in rows:
            source, destination = Path(source), Path(destination)
            if source in destinations and destinations[source] != destination:
                raise RepositoryError("Source has conflicting recorded destinations")
            destinations[source] = destination
        return destinations

    def placement_sources(self, submission_id) -> frozenset[Path]:
        with self._transaction() as cursor:
            cursor.execute(
                "SELECT source_path FROM public.plex_v2_placements WHERE submission_id = %s",
                (str(submission_id),),
            )
            return frozenset(Path(row[0]) for row in cursor.fetchall())

    def record_completion(self, plan) -> bool:
        """Atomically archive terminal JD2 history and mark complete.

        Only the completion service should invoke this method,
        after filesystem cleanup and storage verification.
        """

        expected_root = self.paths.submission_directory(
            plan.library,
            plan.submission_id,
        )

        if (
            plan.root != expected_root
            or not plan.records
            or not plan.expected_media
            or len(plan.download_ids) != len(plan.records)
        ):
            raise RepositoryError("Invalid completion plan")

        with self._transaction() as cursor:
            cursor.execute(
                """
                SELECT library, staging_path, jd2_job_id,
                       submission_outcome, known_download_ids,
                       contains_archives, completed_at,
                       archive_media_paths
                FROM public.plex_v2_submissions
                WHERE id = %s
                FOR UPDATE
                """,
                (str(plan.submission_id),),
            )

            row = cursor.fetchone()

            if row is None:
                raise RepositoryError(
                    "Completion has no matching submission"
                )

            if (
                row[0] != plan.library
                or row[1] != str(plan.root)
                or row[2] != plan.job_id
                or row[3] != "succeeded"
                or frozenset(row[4]) != plan.download_ids
                or row[5] != plan.contains_archives
            ):
                raise RepositoryError(
                    "Submission changed before completion"
                )

            if plan.contains_archives:
                if row[7] is None:
                    raise RepositoryError(
                        "Durable archive inventory missing"
                    )

                expected_media = frozenset(
                    Path(value) for value in row[7]
                )

                if not plan.expected_media.issubset(expected_media):
                    raise RepositoryError("Archive completion inventory mismatch")

            already_completed = row[6] is not None

            cursor.execute(
                "SELECT source_path, destination_path FROM public.plex_v2_placements WHERE submission_id = %s",
                (str(plan.submission_id),),
            )
            stored_destinations = {}
            for source, destination in cursor.fetchall():
                source, destination = Path(source), Path(destination)
                if source in stored_destinations and stored_destinations[source] != destination:
                    raise RepositoryError("Source has conflicting recorded destinations")
                stored_destinations[source] = destination
            stored_sources = set(stored_destinations)
            if not plan.expected_media.issubset(stored_sources):
                raise RepositoryError("Expected placement missing from database")
            if tuple(sorted(
                ((source, stored_destinations[source]) for source in plan.expected_media),
                key=lambda entry: str(entry[0]),
            )) != plan.expected_destinations:
                raise RepositoryError("Completion destinations changed")
            if len(set(stored_destinations[source] for source in plan.expected_media)) != len(plan.expected_media):
                raise RepositoryError("Expected media shares a library destination")
            if any(
                classify_file(path) is FileKind.MEDIA
                for path in stored_sources - plan.expected_media
            ):
                raise RepositoryError("Unexpected media placement in database")

            for record in plan.records:
                if not already_completed:
                    cursor.execute(
                        """
                        INSERT INTO public.plex_v2_jd2_history (
                            jd2_link_id,
                            submission_id,
                            jd2_job_id,
                            jd2_package_id,
                            name,
                            download_record
                        )
                        VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                        ON CONFLICT (jd2_link_id) DO NOTHING
                        """,
                        (
                            record.link_id,
                            str(plan.submission_id),
                            plan.job_id,
                            record.package_id,
                            record.name,
                            record.payload,
                        ),
                    )

                cursor.execute(
                    """
                    SELECT submission_id::text,
                           jd2_job_id,
                           jd2_package_id,
                           name,
                           download_record
                    FROM public.plex_v2_jd2_history
                    WHERE jd2_link_id = %s
                    """,
                    (record.link_id,),
                )

                expected = (
                    str(plan.submission_id),
                    plan.job_id,
                    record.package_id,
                    record.name,
                    json.loads(record.payload),
                )

                if cursor.fetchone() != expected:
                    raise RepositoryError(
                        "Conflicting JD2 history record"
                    )

            if already_completed:
                return False

            cursor.execute(
                """
                UPDATE public.plex_v2_submissions
                SET completed_at = CURRENT_TIMESTAMP
                WHERE id = %s
                  AND completed_at IS NULL
                """,
                (str(plan.submission_id),),
            )

            if cursor.rowcount != 1:
                raise RepositoryError(
                    "Completion update failed"
                )

        return True


    def _read_removal_authorization(
        self,
        cursor,
        submission_id,
    ):
        from backend.services.plex_jd2_removal import (
            ArchivedLink,
            RemovalAuthorization,
            validate_authorization,
        )

        cursor.execute(
            """
            SELECT jd2_job_id, known_download_ids,
                   submission_outcome, completed_at,
                   jd2_removed_at
            FROM public.plex_v2_submissions
            WHERE id = %s
            FOR UPDATE
            """,
            (str(submission_id),),
        )

        row = cursor.fetchone()

        if (
            row is None
            or row[2] != "succeeded"
            or row[3] is None
            or row[4] is not None
        ):
            return None

        job_id = row[0]
        expected_ids = frozenset(row[1])

        cursor.execute(
            """
            SELECT jd2_link_id, jd2_job_id, jd2_package_id,
                   name, download_record
            FROM public.plex_v2_jd2_history
            WHERE submission_id = %s
            ORDER BY jd2_link_id
            """,
            (str(submission_id),),
        )

        records = cursor.fetchall()

        links = []

        for record in records:
            link_id, owner, package_id, name, payload = record

            if owner != job_id:
                raise RepositoryError(
                    "Archived job ownership mismatch"
                )

            try:
                link = payload["link"]
                package = payload["package"]

                if (
                    int(link["uuid"]) != link_id
                    or int(link["jobUUID"]) != job_id
                    or int(link["packageUUID"]) != package_id
                    or int(package["uuid"]) != package_id
                    or link["name"] != name
                    or link.get("finished") is not True
                    or link.get("running") is True
                ):
                    raise ValueError(
                        "Invalid archived link identity"
                    )

            except (
                KeyError,
                TypeError,
                ValueError,
                AttributeError,
            ) as exc:
                raise RepositoryError(
                    "Invalid archived removal history"
                ) from exc

            links.append(
                ArchivedLink(
                    link_id=link_id,
                    package_id=package_id,
                    name=name,
                    extraction_status=link.get(
                        "extractionStatus"
                    ),
                )
            )

        authorization = RemovalAuthorization(
            submission_id=submission_id,
            job_id=job_id,
            links=tuple(links),
        )

        validate_authorization(authorization)

        if authorization.download_ids != expected_ids:
            raise RepositoryError(
                "Archived removal inventory is incomplete"
            )

        return authorization

    def get_removal_authorization(self, submission_id):
        """Authorize removal only from committed terminal history."""

        with self._transaction() as cursor:
            return self._read_removal_authorization(
                cursor,
                submission_id,
            )

    def list_pending_removals(self):
        """Return completed submissions awaiting JD2 cleanup."""

        with self._transaction() as cursor:
            cursor.execute(
                """
                SELECT id
                FROM public.plex_v2_submissions
                WHERE submission_outcome = 'succeeded'
                  AND completed_at IS NOT NULL
                  AND jd2_removed_at IS NULL
                ORDER BY completed_at, id
                """
            )

            return tuple(
                UUID(str(row[0]))
                for row in cursor.fetchall()
            )

    def confirm_jd2_removal(self, authorization) -> bool:
        """Record verified absence of all authorized JD2 links.

        The removal coordinator must first establish actual absence
        using fresh, complete JD2 inventories.
        """

        with self._transaction() as cursor:
            current = self._read_removal_authorization(
                cursor,
                authorization.submission_id,
            )

            if current is None:
                return False

            if current != authorization:
                raise RepositoryError(
                    "Removal authorization changed"
                )

            cursor.execute(
                """
                UPDATE public.plex_v2_jd2_history
                SET removal_confirmed_at = CURRENT_TIMESTAMP
                WHERE submission_id = %s
                  AND jd2_link_id = ANY(%s)
                """,
                (
                    str(authorization.submission_id),
                    sorted(authorization.download_ids),
                ),
            )

            if cursor.rowcount != len(
                authorization.download_ids
            ):
                raise RepositoryError(
                    "Removal history update incomplete"
                )

            cursor.execute(
                """
                UPDATE public.plex_v2_submissions
                SET jd2_removed_at = CURRENT_TIMESTAMP
                WHERE id = %s
                  AND completed_at IS NOT NULL
                  AND jd2_removed_at IS NULL
                """,
                (str(authorization.submission_id),),
            )

            if cursor.rowcount != 1:
                raise RepositoryError(
                    "Submission removal confirmation failed"
                )

        return True


    def record_archive_inventory(
        self,
        submission: StoredSubmission,
        paths: frozenset[Path],
    ) -> frozenset[Path]:
        """Freeze an archive's media inventory before placement."""

        expected_root = self.paths.submission_directory(
            submission.library,
            submission.submission_id,
        )

        if (
            submission.destination != expected_root
            or not submission.contains_archives
            or not submission.known_download_ids
            or not paths
        ):
            raise RepositoryError(
                "Invalid archive inventory"
            )

        for path in paths:
            if (
                not path.is_absolute()
                or ".." in path.parts
                or path == expected_root
                or not path.is_relative_to(expected_root)
                or classify_file(path) is not FileKind.MEDIA
            ):
                raise RepositoryError(
                    "Invalid archive media path"
                )

        with self._transaction() as cursor:
            cursor.execute(
                """
                SELECT library, staging_path, jd2_job_id,
                       submission_outcome, known_download_ids,
                       contains_archives, completed_at,
                       archive_media_paths
                FROM public.plex_v2_submissions
                WHERE id = %s
                FOR UPDATE
                """,
                (str(submission.submission_id),),
            )

            row = cursor.fetchone()

            if (
                row is None
                or row[0] != submission.library
                or row[1] != str(expected_root)
                or row[2] != submission.jd2_job_id
                or row[3] != "succeeded"
                or frozenset(row[4])
                != submission.known_download_ids
                or row[5] is not True
                or row[6] is not None
            ):
                raise RepositoryError(
                    "Submission changed before inventory capture"
                )

            if row[7] is not None:
                existing = frozenset(
                    Path(value) for value in row[7]
                )

                if existing != paths:
                    raise RepositoryError(
                        "Conflicting archive inventory"
                    )

                return existing

            cursor.execute(
                "SELECT source_path FROM public.plex_v2_placements WHERE submission_id = %s",
                (str(submission.submission_id),),
            )
            if any(
                classify_file(row[0]) is FileKind.MEDIA
                for row in cursor.fetchall()
            ):
                raise RepositoryError(
                    "Archive media placement predates inventory capture"
                )

            cursor.execute(
                """
                UPDATE public.plex_v2_submissions
                SET archive_media_paths = %s
                WHERE id = %s
                  AND archive_media_paths IS NULL
                """,
                (
                    sorted(str(path) for path in paths),
                    str(submission.submission_id),
                ),
            )

            if cursor.rowcount != 1:
                raise RepositoryError(
                    "Archive inventory write failed"
                )

        return paths


    def list_monitor_submissions(
        self,
        *,
        state="active",
        limit=10,
        offset=0,
        completed_window="all",
    ):
        conditions = {
            "active": """
                completed_at IS NULL
                AND submission_outcome = 'succeeded'
            """,
            "attention": """
                completed_at IS NULL
                AND submission_outcome IN (
                    'pending', 'failed', 'unknown'
                )
            """,
            "completed": "completed_at IS NOT NULL",
            "all": "TRUE",
        }

        if state not in conditions:
            raise ValueError("Invalid submission filter")

        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Invalid pagination")

        if completed_window not in {
            "1", "2", "6", "12", "24", "all", "none",
        }:
            raise ValueError("Invalid completed history window")

        if state != "completed" and completed_window != "all":
            raise ValueError(
                "History window requires completed submissions"
            )

        if state == "completed" and completed_window == "none":
            return ()

        condition = conditions[state]
        params = []

        if state == "completed" and completed_window != "all":
            condition += (
                " AND completed_at >= CURRENT_TIMESTAMP "
                "- (%s * INTERVAL '1 hour')"
                " AND completed_at <= CURRENT_TIMESTAMP"
            )
            params.append(int(completed_window))

        params.extend((limit, offset))

        with self._transaction() as cursor:
            cursor.execute(
                f"""
                SELECT {SUBMISSION_COLUMNS}
                FROM public.plex_v2_submissions
                WHERE {condition}
                ORDER BY created_at DESC, id DESC
                LIMIT %s OFFSET %s
                """,
                tuple(params),
            )

            rows = cursor.fetchall()

        return tuple(
            _submission_from_row(row)
            for row in rows
        )

    def list_legacy_requests(self, *, limit=10):
        """Project V2 submissions into the long-lived Android response shape."""
        if not 1 <= limit <= 10:
            raise ValueError("Invalid legacy request page size")

        with self._transaction() as cursor:
            cursor.execute(
                """
                SELECT id, array_to_string(urls, E'\\n'), name,
                       library, created_at
                FROM public.plex_v2_submissions
                ORDER BY created_at DESC, id DESC
                LIMIT %s
                """,
                (limit,),
            )
            rows = cursor.fetchall()

        return tuple({
            "id": str(row[0]),
            "url": row[1],
            "name": row[2],
            "category": row[3],
            "requested_at": row[4],
        } for row in rows)

    def list_monitor_placements(
        self,
        *,
        submission_id=None,
        limit=50,
        offset=0,
    ):
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Invalid pagination")

        condition = (
            "WHERE submission_id = %s"
            if submission_id is not None
            else ""
        )

        params = (
            (str(submission_id), limit, offset)
            if submission_id is not None
            else (limit, offset)
        )

        with self._transaction() as cursor:
            cursor.execute(
                f"""
                SELECT receipt_id, submission_id::text,
                       library, source_path, destination_path,
                       size_bytes, replaced_existing,
                       reused_existing, recorded_at
                FROM public.plex_v2_placements
                {condition}
                ORDER BY recorded_at DESC, receipt_id DESC
                LIMIT %s OFFSET %s
                """,
                params,
            )

            rows = cursor.fetchall()

        return [
            {
                "id": row[0],
                "submission_id": row[1],
                "library": row[2],
                "source_name": Path(row[3]).name,
                "destination_name": Path(row[4]).name,
                "size_bytes": row[5],
                "replaced_existing": row[6],
                "reused_existing": row[7],
                "recorded_at": row[8].isoformat(),
            }
            for row in rows
        ]

    def count_submission_placements(self, submission_id):
        with self._transaction() as cursor:
            cursor.execute(
                """
                SELECT count(*)
                FROM public.plex_v2_placements
                WHERE submission_id = %s
                """,
                (str(submission_id),),
            )

            return cursor.fetchone()[0]

    def monitor_placement_summaries(self, submission_ids):
        """Read counts and latest actual placement time for one visible page."""
        if not submission_ids:
            return {}
        with self._transaction() as cursor:
            cursor.execute("""
                SELECT submission_id, count(*), max(recorded_at)
                FROM public.plex_v2_placements
                WHERE submission_id = ANY(%s::uuid[])
                GROUP BY submission_id
            """, ([str(sid) for sid in submission_ids],))
            rows = cursor.fetchall()
        return {UUID(str(sid)): (count, latest) for sid, count, latest in rows}

    def latest_submission_placement(self, submission_id):
        with self._transaction() as cursor:
            cursor.execute("""
                SELECT max(recorded_at) FROM public.plex_v2_placements
                WHERE submission_id = %s
            """, (str(submission_id),))
            return cursor.fetchone()[0]

    def list_monitor_history(
        self,
        *,
        submission_id=None,
        limit=50,
        offset=0,
    ):
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Invalid pagination")

        condition = (
            "WHERE submission_id = %s"
            if submission_id is not None
            else ""
        )

        params = (
            (str(submission_id), limit, offset)
            if submission_id is not None
            else (limit, offset)
        )

        with self._transaction() as cursor:
            cursor.execute(
                f"""
                SELECT jd2_link_id, submission_id::text,
                       jd2_job_id, jd2_package_id, name,
                       archived_at, removal_confirmed_at
                FROM public.plex_v2_jd2_history
                {condition}
                ORDER BY archived_at DESC, jd2_link_id DESC
                LIMIT %s OFFSET %s
                """,
                params,
            )

            rows = cursor.fetchall()

        return [
            {
                "id": str(row[0]),
                "submission_id": row[1],
                "job_id": (
                    str(row[2]) if row[2] is not None else None
                ),
                "package_id": (
                    str(row[3]) if row[3] is not None else None
                ),
                "name": row[4],
                "historical_import": row[1] is None,
                "archived_at": row[5].isoformat(),
                "removal_confirmed_at": (
                    row[6].isoformat() if row[6] else None
                ),
            }
            for row in rows
        ]


    def record_historical_downloads(self, records):
        """Import a one-time legacy snapshot before V2 cutover.

        Historical records never create placement receipts or
        assert that downloaded media was successfully published.
        """

        records = tuple(records)

        identifiers = {
            record.link_id for record in records
        }

        if len(identifiers) != len(records):
            raise RepositoryError(
                "Duplicate historical download records"
            )

        inserted = 0

        with self._transaction() as cursor:
            # Prevent concurrent V2 submissions during the import.
            cursor.execute(
                """
                LOCK TABLE public.plex_v2_submissions
                IN SHARE MODE
                """
            )

            cursor.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM public.plex_v2_submissions
                )
                """
            )

            if cursor.fetchone()[0]:
                raise RepositoryError(
                    "Historical import requires pre-cutover registry"
                )

            for record in records:
                payload = json.loads(record.payload)

                cursor.execute(
                    """
                    INSERT INTO public.plex_v2_jd2_history (
                        jd2_link_id,
                        submission_id,
                        jd2_job_id,
                        jd2_package_id,
                        name,
                        download_record
                    )
                    VALUES (%s, NULL, %s, %s, %s, %s::jsonb)
                    ON CONFLICT (jd2_link_id) DO NOTHING
                    """,
                    (
                        record.link_id,
                        record.job_id,
                        record.package_id,
                        record.name,
                        record.payload,
                    ),
                )

                if cursor.rowcount == 1:
                    inserted += 1
                    continue

                cursor.execute(
                    """
                    SELECT submission_id,
                           jd2_job_id,
                           jd2_package_id,
                           name,
                           download_record
                    FROM public.plex_v2_jd2_history
                    WHERE jd2_link_id = %s
                    """,
                    (record.link_id,),
                )

                expected = (
                    None,
                    record.job_id,
                    record.package_id,
                    record.name,
                    payload,
                )

                if cursor.fetchone() != expected:
                    raise RepositoryError(
                        "Conflicting historical download record"
                    )

        return inserted


    def verify_historical_downloads(self, records):
        """Verify exact historical records before cutover."""

        records = tuple(records)

        expected = {
            record.link_id: (
                record.job_id,
                record.package_id,
                record.name,
                json.loads(record.payload),
            )
            for record in records
        }

        if len(expected) != len(records):
            raise RepositoryError(
                "Duplicate expected historical records"
            )

        with self._transaction() as cursor:
            cursor.execute(
                """
                SELECT jd2_link_id,
                       jd2_job_id,
                       jd2_package_id,
                       name,
                       download_record
                FROM public.plex_v2_jd2_history
                WHERE submission_id IS NULL
                """
            )

            rows = cursor.fetchall()

        actual = {
            row[0]: tuple(row[1:])
            for row in rows
        }

        if len(actual) != len(rows):
            raise RepositoryError(
                "Duplicate stored historical records"
            )

        if actual != expected:
            raise RepositoryError(
                "Historical database verification failed"
            )

        return len(actual)
