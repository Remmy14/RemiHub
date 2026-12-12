"""Copy verified media to the library and publish it atomically."""

import hashlib
import os
import stat
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from backend.services.plex_readiness import FileObservation, has_incomplete_companion


class PlacementError(RuntimeError):
    pass


@dataclass(frozen=True)
class Placement:
    source: Path
    destination: Path
    size: int
    sha256: str
    replaced_existing: bool
    reused_existing: bool
    placed_at: datetime
    source_identity: tuple | None = None
    publication_id: str = field(default_factory=lambda: uuid4().hex)


def _regular(path: Path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise PlacementError(f"Not a regular file: {path}")
    return info


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _require_ready_source(source: Path, info, ready: FileObservation | None) -> None:
    if ready is None:
        return
    fingerprint = ready.fingerprint
    expected = (
        fingerprint.device, fingerprint.inode, fingerprint.size,
        fingerprint.modified_ns, fingerprint.changed_ns,
    )
    if ready.path != source or _identity(info) != expected:
        raise PlacementError("Source changed since readiness observation")


def _reject_incomplete_companions(source: Path) -> None:
    if has_incomplete_companion(source):
        raise PlacementError("Incomplete companion appeared beside source")


def _require_unchanged_source(source: Path, before, ready: FileObservation | None) -> None:
    current = _regular(source)
    _require_ready_source(source, current, ready)
    if _identity(current) != _identity(before):
        raise PlacementError("Source changed during publication")


def _clear_abandoned_temporaries(parent: Path) -> None:
    """Remove only stale temporary files created by this worker."""
    threshold = time.time() - 3600
    for path in parent.glob(".rh-tmp-plex-*"):
        try:
            info = path.lstat()
            if (
                len(path.name) == len(".rh-tmp-plex-") + 8
                and stat.S_ISREG(info.st_mode)
                and info.st_mtime < threshold
            ):
                path.unlink()
        except FileNotFoundError:
            continue


def publish_media(
    source: Path, destination: Path, *, ready: FileObservation | None = None,
) -> Placement:
    """Verify a temporary copy, then replace the destination.

    The source stays in staging until the caller commits a placement row.
    A matching destination can be recovered after interruption without copying.
    """
    source, destination = Path(source), Path(destination)
    if not source.is_absolute() or not destination.is_absolute() or source == destination:
        raise PlacementError("Invalid placement paths")
    if source.parent.resolve(strict=True) != source.parent:
        raise PlacementError("Unsafe source directory")
    if destination.parent.resolve(strict=True) != destination.parent:
        raise PlacementError("Unsafe destination directory")

    before = _regular(source)
    _require_ready_source(source, before, ready)
    _reject_incomplete_companions(source)
    if before.st_size <= 0:
        raise PlacementError("Cannot place empty media")

    # Hash the source independently of the copy stream. A faulty read during
    # copying must not become the reference digest for the published file.
    source_digest = _digest(source)
    if _identity(_regular(source)) != _identity(before):
        raise PlacementError("Source changed while hashing")

    try:
        old = _regular(destination)
    except FileNotFoundError:
        old = None

    _clear_abandoned_temporaries(destination.parent)
    descriptor, name = tempfile.mkstemp(prefix=".rh-tmp-plex-", dir=destination.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as output, source.open("rb") as input_file:
            for chunk in iter(lambda: input_file.read(1024 * 1024), b""):
                output.write(chunk)
            os.fchmod(output.fileno(), before.st_mode & 0o777)
            output.flush()
            os.fsync(output.fileno())

        _require_unchanged_source(source, before, ready)
        if _regular(temporary).st_size != before.st_size or _digest(temporary) != source_digest:
            raise PlacementError("Checksum mismatch")
        _require_unchanged_source(source, before, ready)
        _reject_incomplete_companions(source)
        try:
            current = _regular(destination)
        except FileNotFoundError:
            current = None
        if (None if current is None else _identity(current)) != (None if old is None else _identity(old)):
            raise PlacementError("Destination changed while copying")
        # An interrupted publication may already be visible. Verify this
        # version once after copying, then retain the published inode.
        if current is not None and current.st_size == before.st_size:
            current_digest = _digest(destination)
            if _identity(_regular(destination)) != _identity(current):
                raise PlacementError("Destination changed while verifying")
            if current_digest == source_digest:
                _require_unchanged_source(source, before, ready)
                _reject_incomplete_companions(source)
                return Placement(
                    source, destination, before.st_size, source_digest,
                    False, True, datetime.now(timezone.utc), _identity(before),
                )
        _require_unchanged_source(source, before, ready)
        _reject_incomplete_companions(source)
        try:
            latest = _regular(destination)
        except FileNotFoundError:
            latest = None
        if (None if latest is None else _identity(latest)) != (None if current is None else _identity(current)):
            raise PlacementError("Destination changed before publication")
        os.replace(temporary, destination)
        _sync_directory(destination.parent)
        return Placement(source, destination, before.st_size, source_digest,
                         old is not None, False, datetime.now(timezone.utc), _identity(before))
    finally:
        temporary.unlink(missing_ok=True)


def remove_staged_source(placement: Placement) -> bool:
    """Clean up only the source version represented by a committed row."""
    _reject_incomplete_companions(placement.source)
    try:
        source = _regular(placement.source)
    except FileNotFoundError:
        return False
    if source.st_size != placement.size:
        raise PlacementError("Staged source changed after placement")
    if placement.source_identity is not None:
        if _identity(source) != placement.source_identity:
            raise PlacementError("Staged source changed after placement")
    elif _digest(placement.source) != placement.sha256:
        raise PlacementError("Staged source changed after placement")
    # A later placement may have replaced the destination. The database row
    # still authorizes cleanup of this exact staged content.
    if _identity(_regular(placement.source)) != _identity(source):
        raise PlacementError("Staged source changed during cleanup")
    placement.source.unlink()
    _sync_directory(placement.source.parent)
    return True


def recover_recorded_source(
    source: Path, destination: Path, size: int, digest: str,
    *, ready: FileObservation | None = None,
):
    """Return a committed placement for an unchanged staged source.

    None means the staged file is a new version. A changed destination means
    the old version must remain staged for explicit reconciliation.
    """
    info = _regular(source)
    _require_ready_source(source, info, ready)
    if info.st_size != size or _digest(source) != digest:
        return None
    if _identity(_regular(source)) != _identity(info):
        raise PlacementError("Source changed during recovery")
    try:
        published = _regular(destination)
    except FileNotFoundError:
        raise PlacementError("Previously placed destination is missing")
    if published.st_size != size or _digest(destination) != digest:
        raise PlacementError("Previously placed destination changed")
    if _identity(_regular(destination)) != _identity(published):
        raise PlacementError("Destination changed during recovery")
    _reject_incomplete_companions(source)
    return Placement(source, destination, size, digest, False, True,
                     datetime.now(timezone.utc), _identity(info))
