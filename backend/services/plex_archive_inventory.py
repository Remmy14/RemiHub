"""Establish an immutable archive media inventory before placement."""

import os
import stat

from pathlib import Path

from backend.services.plex_completion import CompletionBlocked
from backend.services.plex_library import (
    FileKind,
    classify_file,
)
from backend.services.plex_readiness import SubmissionMode


def terminal_archive(snapshot) -> bool:
    evidence = snapshot.evidence

    return (
        snapshot.available
        and evidence.mode is SubmissionMode.ARCHIVE
        and evidence.discovery_complete
        and evidence.all_downloads_complete
        and evidence.all_extractions_successful
        and evidence.extraction_active is False
    )


def _require_directory(path: Path) -> None:
    if (
        not path.is_absolute()
        or path.resolve(strict=True) != path
        or not stat.S_ISDIR(path.lstat().st_mode)
    ):
        raise CompletionBlocked(
            "Unsafe archive staging directory"
        )


def _walk_error(error):
    raise error


def discover_archive_media(root: Path) -> frozenset[Path]:
    """Read the isolated staging tree without modifying anything."""

    root = Path(root)

    _require_directory(root.parent)

    try:
        root.lstat()
    except FileNotFoundError:
        return frozenset()

    _require_directory(root)

    result = set()

    for directory, dirs, names in os.walk(
        root,
        topdown=True,
        followlinks=False,
        onerror=_walk_error,
    ):
        parent = Path(directory)

        _require_directory(parent)

        for name in dirs:
            child = parent / name
            _require_directory(child)

        for name in names:
            path = parent / name
            info = path.lstat()

            if not stat.S_ISREG(info.st_mode):
                raise CompletionBlocked(
                    "Unexpected nonregular archive output"
                )

            kind = classify_file(path)

            if kind is FileKind.INCOMPLETE:
                raise CompletionBlocked(
                    "Incomplete archive output remains"
                )

            if kind is FileKind.MEDIA:
                if info.st_size <= 0:
                    raise CompletionBlocked(
                        "Empty archive media output"
                    )

                result.add(path)

    return frozenset(result)


def receipt_sources(root, receipts) -> frozenset[Path]:
    result = set()

    for receipt in receipts:
        if not receipt.source.is_relative_to(root):
            continue

        if receipt.source in result:
            raise CompletionBlocked(
                "Multiple receipts for an archive output"
            )

        result.add(receipt.source)

    return frozenset(result)


def validate_archive_progress(
    manifest: frozenset[Path],
    present: frozenset[Path],
    recorded: frozenset[Path],
) -> None:
    """Every inventoried file must remain staged or have a receipt."""

    if not manifest:
        raise CompletionBlocked("Empty archive inventory")

    if present | recorded != manifest:
        raise CompletionBlocked(
            "Archive media inventory changed or is incomplete"
        )


def ensure_archive_inventory(
    submission,
    snapshot,
    receipts,
    repository,
) -> frozenset[Path]:
    """Capture the complete media inventory before the first move.

    On subsequent runs, validate against the durable inventory,
    allowing previously placed files to be represented by receipts.
    """

    if not terminal_archive(snapshot):
        raise CompletionBlocked(
            "Archive extraction has not finished"
        )

    if not submission.contains_archives:
        raise CompletionBlocked(
            "Archive classification not persisted"
        )

    if (
        not snapshot.download_ids
        or snapshot.download_ids
        != submission.known_download_ids
    ):
        raise CompletionBlocked(
            "Archive download inventory mismatch"
        )

    root = submission.destination

    present = discover_archive_media(root)
    recorded = receipt_sources(root, receipts)

    manifest = submission.archive_media_paths

    if manifest is None:
        # An inventory captured after processing has begun could
        # silently omit media. Require explicit reconciliation.
        if recorded:
            raise CompletionBlocked(
                "Archive placement predates durable inventory"
            )

        if not present:
            raise CompletionBlocked(
                "No extracted media found"
            )

        if not snapshot.evidence.completed_media.issubset(
            present
        ):
            raise CompletionBlocked(
                "Direct media missing from mixed submission"
            )

        if not present - snapshot.evidence.completed_media:
            raise CompletionBlocked(
                "No distinct extracted media found"
            )

        manifest = repository.record_archive_inventory(
            submission,
            present,
        )

        if manifest != present:
            raise CompletionBlocked(
                "Persisted archive inventory differs"
            )

    validate_archive_progress(
        manifest,
        present,
        recorded,
    )

    if not snapshot.evidence.completed_media.issubset(
        manifest
    ):
        raise CompletionBlocked(
            "Direct media absent from archive inventory"
        )

    return manifest
