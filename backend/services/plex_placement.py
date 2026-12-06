"""Verified media publication and independent staging cleanup.

The caller owns directory validation, readiness and serialization
of operations targeting the same destination.

Multi-branch mergerfs behavior requires separate integration validation.
"""

import hashlib
import os
import stat
import tempfile

from dataclasses import dataclass
from pathlib import Path

from backend.services.plex_readiness import FileFingerprint


COPY_CHUNK_SIZE = 4 * 1024 * 1024


class PlacementError(RuntimeError):
    """Media placement or cleanup could not be safely completed."""


class FileChangedDuringVerification(PlacementError):
    """A file fingerprint changed during a read-only verification."""


@dataclass(frozen=True)
class PlacementReceipt:
    source: Path
    destination: Path
    source_fingerprint: FileFingerprint
    size: int
    sha256: str
    replaced_existing: bool
    reused_existing: bool


def _regular_file_stat(path: Path):
    info = path.lstat()

    if not stat.S_ISREG(info.st_mode):
        raise PlacementError(
            f"Not a regular file: {path}"
        )

    return info


def _fingerprint(path: Path) -> FileFingerprint:
    return FileFingerprint.from_stat(
        _regular_file_stat(path)
    )


def _optional_fingerprint(
    path: Path,
) -> FileFingerprint | None:
    try:
        return _fingerprint(path)
    except FileNotFoundError:
        return None


def _assert_source(
    source: Path,
    expected: FileFingerprint,
) -> None:
    if _fingerprint(source) != expected:
        raise PlacementError(
            f"Source changed after readiness check: {source}"
        )

    for suffix in (".encrypted", ".part"):
        companion = source.with_name(
            source.name + suffix
        )

        try:
            companion.lstat()
        except FileNotFoundError:
            continue

        raise PlacementError(
            f"Incomplete companion exists: {companion}"
        )


def _digest(path: Path) -> str:
    """Hash a regular file and reject changes during verification."""

    before = _fingerprint(path)

    digest = hashlib.sha256()

    with path.open("rb") as handle:
        while chunk := handle.read(COPY_CHUNK_SIZE):
            digest.update(chunk)

    after = _fingerprint(path)

    if after != before:
        raise FileChangedDuringVerification(
            f"File changed during verification: {path}; "
            f"before={before!r}; after={after!r}"
        )

    return digest.hexdigest()


def _fsync_directory(path: Path) -> None:
    fd = os.open(
        path,
        os.O_RDONLY | os.O_DIRECTORY,
    )

    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _copy_to_temporary(
    source: Path,
    output,
    mode: int,
) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0

    with source.open("rb") as handle:
        while chunk := handle.read(COPY_CHUNK_SIZE):
            written = output.write(chunk)

            if written != len(chunk):
                raise PlacementError(
                    "Incomplete destination write"
                )

            digest.update(chunk)
            size += written

    output.flush()

    # Preserve ordinary source permissions, not special mode bits.
    os.fchmod(output.fileno(), mode & 0o777)

    os.fsync(output.fileno())

    return size, digest.hexdigest()


def _verify_destination(
    destination: Path,
    size: int,
    sha256: str,
) -> None:
    if _fingerprint(destination).size != size:
        raise PlacementError(
            f"Destination size verification failed: {destination}"
        )

    if _digest(destination) != sha256:
        raise PlacementError(
            f"Destination content verification failed: {destination}"
        )


def publish_media(
    source: Path,
    destination: Path,
    *,
    expected: FileFingerprint,
) -> PlacementReceipt:
    """Publish verified media without removing its staging copy.

    Existing destinations are replaced only after the new temporary
    copy has been verified.

    The caller must persist a receipt before attempting source cleanup.
    """

    source = Path(source)
    destination = Path(destination)

    if not source.is_absolute() or not destination.is_absolute():
        raise PlacementError(
            "Placement paths must be absolute"
        )

    if source.resolve() == destination.resolve():
        raise PlacementError(
            "Source and destination are the same path"
        )

    _assert_source(source, expected)

    if expected.size <= 0:
        raise PlacementError(
            "Cannot place empty media"
        )

    if not destination.parent.is_dir():
        raise PlacementError(
            "Destination directory does not exist"
        )

    original = _optional_fingerprint(destination)

    # Recover an interrupted placement, including cases where
    # the old implementation left two names for the same inode.
    if original is not None and original.size == expected.size:
        source_digest = _digest(source)

        if _digest(destination) == source_digest:
            _assert_source(source, expected)

            if _fingerprint(destination) != original:
                raise PlacementError(
                    "Destination changed during recovery"
                )

            with destination.open("rb") as handle:
                os.fsync(handle.fileno())

            _fsync_directory(destination.parent)

            return PlacementReceipt(
                source=source,
                destination=destination,
                source_fingerprint=expected,
                size=expected.size,
                sha256=source_digest,
                replaced_existing=False,
                reused_existing=True,
            )

    # Use a name ignored by the existing RH-Storage scanner.
    # It also cannot be mistaken for a supported media extension.
    fd, temporary_name = tempfile.mkstemp(
        prefix=".rh-tmp-plex-",
        dir=destination.parent,
    )

    temporary = Path(temporary_name)

    try:
        with os.fdopen(fd, "wb") as output:
            mode = _regular_file_stat(source).st_mode

            size, digest = _copy_to_temporary(
                source,
                output,
                mode,
            )

        if size != expected.size:
            raise PlacementError(
                "Copied size differs from ready source size"
            )

        _assert_source(source, expected)

        _verify_destination(
            temporary,
            size,
            digest,
        )

        # Do not overwrite a destination that changed while we copied.
        if _optional_fingerprint(destination) != original:
            raise PlacementError(
                "Destination changed during placement"
            )

        _assert_source(source, expected)

        # On an ordinary filesystem this publishes the new file
        # atomically. Mergerfs requires additional validation.
        os.replace(temporary, destination)

        _fsync_directory(destination.parent)

        _verify_destination(
            destination,
            size,
            digest,
        )

        _assert_source(source, expected)

        return PlacementReceipt(
            source=source,
            destination=destination,
            source_fingerprint=expected,
            size=size,
            sha256=digest,
            replaced_existing=original is not None,
            reused_existing=False,
        )

    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def remove_staged_source(
    receipt: PlacementReceipt,
) -> bool:
    """Remove a staging copy after its placement receipt is durable.

    Returns False if the source was already removed.
    Never removes a changed source or an unverified destination.
    """

    if receipt.source.resolve() == receipt.destination.resolve():
        raise PlacementError(
            "Source and destination are the same path"
        )

    _verify_destination(
        receipt.destination,
        receipt.size,
        receipt.sha256,
    )

    try:
        current = _fingerprint(receipt.source)
    except FileNotFoundError:
        return False

    if current != receipt.source_fingerprint:
        raise PlacementError(
            "Staging source changed after placement"
        )

    _assert_source(
        receipt.source,
        receipt.source_fingerprint,
    )

    receipt.source.unlink()

    if _optional_fingerprint(receipt.source) is not None:
        raise PlacementError(
            "Staging source still exists after removal"
        )

    _fsync_directory(receipt.source.parent)

    return True


def verify_published_media(receipt: PlacementReceipt) -> None:
    """Reverify a published destination without modifying files."""

    _verify_destination(
        receipt.destination,
        receipt.size,
        receipt.sha256,
    )
