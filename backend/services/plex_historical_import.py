"""Preserve historical JD2 downloads without modifying JD2."""

import hashlib
import json
import os
import stat
import tempfile

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from backend.services import jdownloader_api_service as jd2


MAX_PAGES = 1000
SCHEMA_VERSION = 1


class HistoricalImportError(RuntimeError):
    """Historical inventory cannot be safely preserved."""


@dataclass(frozen=True)
class HistoricalRecord:
    link_id: int
    job_id: int | None
    package_id: int
    name: str
    payload: str


def _canonical(value) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")


def _identifier(value, *, optional=False):
    if optional and value in (None, "", 0, -1):
        return None

    if isinstance(value, str) and value.isdecimal():
        value = int(value)

    if type(value) is not int or not 0 < value <= 2**63 - 1:
        raise HistoricalImportError(
            "Invalid historical identifier"
        )

    return value


def _indexed(rows):
    if not isinstance(rows, list):
        raise HistoricalImportError("Invalid inventory list")

    result = {}

    for row in rows:
        if not isinstance(row, dict):
            raise HistoricalImportError(
                "Invalid inventory record"
            )

        identifier = _identifier(row.get("uuid"))

        if identifier in result:
            raise HistoricalImportError(
                "Duplicate inventory identifier"
            )

        result[identifier] = row

    return result


def validate_inventory(inventory):
    """Validate complete link and package coverage."""

    if (
        not isinstance(inventory, dict)
        or set(inventory) != {"packages", "links"}
    ):
        raise HistoricalImportError(
            "Invalid historical inventory"
        )

    packages = _indexed(inventory["packages"])
    links = _indexed(inventory["links"])

    counts = Counter()
    records = []

    for link_id, link in sorted(links.items()):
        package_id = _identifier(
            link.get("packageUUID")
        )

        if package_id not in packages:
            raise HistoricalImportError(
                "Historical link has no package"
            )

        name = link.get("name")

        if not isinstance(name, str) or not name:
            raise HistoricalImportError(
                "Historical link has no filename"
            )

        counts[package_id] += 1

        records.append(
            HistoricalRecord(
                link_id=link_id,
                job_id=_identifier(
                    link.get("jobUUID"),
                    optional=True,
                ),
                package_id=package_id,
                name=name,
                payload=_canonical({
                    "link": link,
                    "package": packages[package_id],
                }).decode("utf-8"),
            )
        )

    for package_id, package in packages.items():
        child_count = package.get("childCount")

        if (
            type(child_count) is not int
            or child_count != counts[package_id]
        ):
            raise HistoricalImportError(
                "Incomplete historical package inventory"
            )

    return tuple(records)


def _query_all(kind):
    rows = []
    size = jd2.MAX_QUERY_RESULTS

    for page in range(MAX_PAGES):
        batch = jd2.query_download_inventory_page(
            kind,
            start_at=page * size,
            max_results=size,
        )

        if not isinstance(batch, list) or len(batch) > size:
            raise HistoricalImportError(
                "Invalid historical inventory page"
            )

        rows.extend(batch)

        if len(batch) < size:
            return rows

    raise HistoricalImportError(
        "Historical inventory exceeded page limit"
    )


def _require_idle():
    if not jd2.is_download_controller_idle(jd2.get_current_state()):
        raise HistoricalImportError(
            "JD2 must be idle during historical export"
        )

    if jd2.is_collecting() is not False:
        raise HistoricalImportError(
            "JD2 is still discovering links"
        )

    queue = jd2.get_extraction_queue()

    if not isinstance(queue, list) or queue:
        raise HistoricalImportError(
            "JD2 extraction is not idle"
        )


def capture_inventory():
    """Read two consistent inventories without changing JD2."""

    def observe():
        _require_idle()

        inventory = {
            "packages": _query_all("packages"),
            "links": _query_all("links"),
        }

        validate_inventory(inventory)

        for kind in ("packages", "links"):
            inventory[kind].sort(
                key=lambda row: _identifier(row["uuid"])
            )

        _require_idle()

        return inventory

    first = observe()
    second = observe()

    if _canonical(first) != _canonical(second):
        raise HistoricalImportError(
            "JD2 inventory changed during export"
        )

    return second


def _require_private_directory(directory: Path):
    info = directory.lstat()

    if (
        not stat.S_ISDIR(info.st_mode)
        or directory.resolve(strict=True) != directory
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
    ):
        raise HistoricalImportError(
            "Backup directory must be private and owned by caller"
        )


def write_backup(destination: Path, inventory):
    """Publish an immutable, private backup without overwriting."""

    destination = Path(destination)

    if not destination.is_absolute():
        raise HistoricalImportError(
            "Backup path must be absolute"
        )

    directory = destination.parent

    _require_private_directory(directory)

    records = validate_inventory(inventory)

    body = {
        "schema_version": SCHEMA_VERSION,
        "captured_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "inventory": inventory,
    }

    digest = hashlib.sha256(
        _canonical(body)
    ).hexdigest()

    envelope = {
        "sha256": digest,
        "body": body,
    }

    fd, name = tempfile.mkstemp(
        prefix=".jd2-history-",
        dir=directory,
    )

    temporary = Path(name)

    try:
        with os.fdopen(fd, "wb") as output:
            output.write(_canonical(envelope))
            output.write(b"\n")
            output.flush()
            os.fsync(output.fileno())

        # Same-directory hard link provides no-clobber publication.
        os.link(temporary, destination)

        temporary.unlink()

        dir_fd = os.open(
            directory,
            os.O_RDONLY | os.O_DIRECTORY,
        )

        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)

    finally:
        temporary.unlink(missing_ok=True)

    if load_backup(destination) != records:
        raise HistoricalImportError(
            "Published backup verification failed"
        )

    return {
        "sha256": digest,
        "links": len(records),
        "packages": len(inventory["packages"]),
    }


def load_backup(source: Path):
    """Verify backup integrity and return historical records."""

    source = Path(source)

    _require_private_directory(source.parent)

    fd = os.open(
        source,
        os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
    )

    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o077
        ):
            raise HistoricalImportError(
                "Backup file is not private"
            )

        envelope = json.load(handle)

    try:
        body = envelope["body"]
        digest = envelope["sha256"]

        if body["schema_version"] != SCHEMA_VERSION:
            raise HistoricalImportError(
                "Unsupported backup version"
            )

        actual = hashlib.sha256(
            _canonical(body)
        ).hexdigest()

        if actual != digest:
            raise HistoricalImportError(
                "Backup checksum mismatch"
            )

        return validate_inventory(
            body["inventory"]
        )

    except (KeyError, TypeError, ValueError) as exc:
        raise HistoricalImportError(
            "Invalid historical backup"
        ) from exc


def import_backup(source: Path, repository):
    """Import only from a verified backup."""

    records = load_backup(source)

    inserted = repository.record_historical_downloads(
        records
    )

    return {
        "verified_records": len(records),
        "inserted_records": inserted,
        "existing_records": len(records) - inserted,
    }
