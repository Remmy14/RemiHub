"""Durable local placement receipts, independent of PostgreSQL."""

import hashlib
import json
import os
import re
import stat
import tempfile

from dataclasses import asdict
from pathlib import Path

from backend.services.plex_placement import PlacementReceipt
from backend.services.plex_readiness import FileFingerprint


SCHEMA_VERSION = 1


class ReceiptError(RuntimeError):
    """A placement receipt could not be safely read or written."""


def _canonical_json(value) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")


def _receipt_filename(
    source: Path,
    fingerprint: FileFingerprint,
) -> str:
    identity = {
        "source": str(source),
        "fingerprint": asdict(fingerprint),
    }

    digest = hashlib.sha256(
        _canonical_json(identity)
    ).hexdigest()

    return f"{digest}.json"


def _serialize(receipt: PlacementReceipt) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "source": str(receipt.source),
        "destination": str(receipt.destination),
        "source_fingerprint": asdict(
            receipt.source_fingerprint
        ),
        "size": receipt.size,
        "sha256": receipt.sha256,
        "replaced_existing": receipt.replaced_existing,
        "reused_existing": receipt.reused_existing,
    }


def _deserialize(data: dict) -> PlacementReceipt:
    try:
        if data["schema_version"] != SCHEMA_VERSION:
            raise ValueError("Unsupported receipt version")

        source = Path(data["source"])
        destination = Path(data["destination"])

        if not source.is_absolute():
            raise ValueError("Source must be absolute")

        if not destination.is_absolute():
            raise ValueError("Destination must be absolute")

        if ".." in source.parts or ".." in destination.parts:
            raise ValueError("Unsafe receipt path")

        if source == destination:
            raise ValueError("Source equals destination")

        fingerprint_data = data["source_fingerprint"]

        if any(
            type(value) is not int
            for value in fingerprint_data.values()
        ):
            raise ValueError("Invalid fingerprint values")

        fingerprint = FileFingerprint(
            **fingerprint_data
        )

        size = data["size"]

        if (
            type(size) is not int
            or size <= 0
            or size != fingerprint.size
        ):
            raise ValueError("Invalid receipt size")

        digest = data["sha256"]

        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Invalid content digest")

        for field in (
            "replaced_existing",
            "reused_existing",
        ):
            if type(data[field]) is not bool:
                raise ValueError(
                    f"Invalid receipt flag: {field}"
                )

        if (
            data["replaced_existing"]
            and data["reused_existing"]
        ):
            raise ValueError("Conflicting placement flags")

        return PlacementReceipt(
            source=source,
            destination=destination,
            source_fingerprint=fingerprint,
            size=size,
            sha256=digest,
            replaced_existing=data["replaced_existing"],
            reused_existing=data["reused_existing"],
        )

    except (
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
    ) as exc:
        raise ReceiptError(
            f"Invalid placement receipt: {exc}"
        ) from exc


def _fsync_directory(path: Path) -> None:
    fd = os.open(
        path,
        os.O_RDONLY | os.O_DIRECTORY,
    )

    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class ReceiptStore:
    """Immutable JSON receipts in a private local state directory.

    The runtime must provide a persistent, non-pooled directory.
    Its parent directory must already exist.

    Missing receipts are normal. Corrupt or unreadable receipts
    must fail closed rather than trigger a new placement.
    """

    def __init__(self, root: Path):
        self.root = Path(root)

        if not self.root.is_absolute():
            raise ReceiptError(
                "Receipt directory must be absolute"
            )

        if self.root.parent.resolve(strict=True) != self.root.parent:
            raise ReceiptError(
                "Unsafe receipt directory parent"
            )

        try:
            self.root.mkdir(mode=0o700)
        except FileExistsError:
            pass

        self._check_root()

        _fsync_directory(self.root.parent)

    def _check_root(self) -> None:
        info = self.root.lstat()

        if (
            not stat.S_ISDIR(info.st_mode)
            or self.root.resolve(strict=True) != self.root
        ):
            raise ReceiptError(
                "Unsafe receipt directory"
            )

        if info.st_mode & 0o077:
            raise ReceiptError(
                "Receipt directory must be private"
            )

    def _path(
        self,
        source: Path,
        fingerprint: FileFingerprint,
    ) -> Path:
        return self.root / _receipt_filename(
            source,
            fingerprint,
        )

    def _read(self, path: Path) -> PlacementReceipt:
        fd = os.open(
            path,
            os.O_RDONLY
            | os.O_NOFOLLOW
            | os.O_NONBLOCK,
        )

        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(
                os.fstat(handle.fileno()).st_mode
            ):
                raise ReceiptError(
                    "Receipt is not a regular file"
                )

            try:
                data = json.load(handle)
            except (ValueError, UnicodeError) as exc:
                raise ReceiptError(
                    "Unreadable receipt JSON"
                ) from exc

        receipt = _deserialize(data)

        expected_name = _receipt_filename(
            receipt.source,
            receipt.source_fingerprint,
        )

        if path.name != expected_name:
            raise ReceiptError(
                "Receipt identity does not match filename"
            )

        return receipt

    def load(
        self,
        source: Path,
        fingerprint: FileFingerprint,
    ) -> PlacementReceipt | None:
        """Return the exact receipt, or None if genuinely absent."""

        self._check_root()

        path = self._path(
            Path(source),
            fingerprint,
        )

        try:
            receipt = self._read(path)
        except FileNotFoundError:
            return None

        if (
            receipt.source != Path(source)
            or receipt.source_fingerprint != fingerprint
        ):
            raise ReceiptError(
                "Receipt identity mismatch"
            )

        return receipt

    def save(self, receipt: PlacementReceipt) -> None:
        """Publish an immutable receipt and flush it to disk."""

        self._check_root()

        payload = _serialize(receipt)

        # Validate the complete record before publishing it.
        _deserialize(payload)

        destination = self._path(
            receipt.source,
            receipt.source_fingerprint,
        )

        content = _canonical_json(payload) + b"\n"

        fd, temporary_name = tempfile.mkstemp(
            prefix=".receipt-tmp-",
            dir=self.root,
        )

        temporary = Path(temporary_name)

        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())

            try:
                # Publish without replacing an existing receipt.
                os.link(temporary, destination)

            except FileExistsError:
                existing = self._read(destination)

                if existing != receipt:
                    raise ReceiptError(
                        "Conflicting receipt already exists"
                    )

        finally:
            temporary.unlink(missing_ok=True)

        _fsync_directory(self.root)

    def iter_receipts(self):
        """Enumerate durable receipts for monitor synchronization."""

        self._check_root()

        for path in sorted(self.root.glob("*.json")):
            yield self._read(path)
