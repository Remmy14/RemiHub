"""Prepare historical JD2 reconciliation without removing records."""

import json

from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from backend.services import jdownloader_api_service as jd2

from backend.services.plex_historical_import import (
    HistoricalImportError,
    capture_inventory,
    load_backup,
    validate_inventory,
)

from backend.services.plex_library import (
    FileKind,
    classify_file,
)


@dataclass(frozen=True)
class CutoverPlan:
    eligible_links: frozenset[int]
    retained_links: frozenset[int]
    eligible_packages: frozenset[int]
    retained_packages: frozenset[int]
    retained_reasons: dict[str, int]

    def summary(self):
        return {
            "eligible_links": len(self.eligible_links),
            "retained_links": len(self.retained_links),
            "eligible_packages": len(self.eligible_packages),
            "retained_packages": len(self.retained_packages),
            "retained_reasons": self.retained_reasons,
        }


def require_empty_linkgrabber():
    rows = jd2._call(
        "linkgrabberv2/queryLinks",
        {
            "startAt": 0,
            "maxResults": 1,
            "uuid": True,
        },
    )

    if not isinstance(rows, list) or rows:
        raise HistoricalImportError(
            "LinkGrabber must be confirmed empty"
        )


def capture_cutover_inventory():
    require_empty_linkgrabber()

    inventory = capture_inventory()

    require_empty_linkgrabber()

    return inventory


def retention_reason(record):
    payload = json.loads(record.payload)
    link = payload["link"]
    package = payload["package"]

    if link.get("finished") is not True:
        return "unfinished"

    if (
        "running" in link
        and link["running"] is not False
    ):
        return "running_or_unknown"

    extraction = link.get("extractionStatus")

    if extraction not in (
        None, "", "SUCCESSFUL",
    ):
        return "extraction_unresolved"

    package_extraction = package.get(
        "extractionStatus"
    )

    if package_extraction not in (
        None, "", "SUCCESSFUL",
    ):
        return "package_extraction_unresolved"

    kind = classify_file(record.name)

    if kind is FileKind.ARCHIVE:
        if extraction != "SUCCESSFUL":
            return "archive_without_success"

    elif kind not in {
        FileKind.MEDIA,
        FileKind.DISCARD,
    }:
        return "unknown_or_incomplete_file"

    return None


def plan_cutover(inventory):
    records = validate_inventory(inventory)

    packages = defaultdict(list)

    for record in records:
        packages[record.package_id].append(record)

    eligible = set()
    retained = set()

    eligible_packages = set()
    retained_packages = set()

    reasons = Counter()

    for package_id, members in packages.items():
        blockers = {
            reason
            for member in members
            if (reason := retention_reason(member))
            is not None
        }

        ids = {
            member.link_id
            for member in members
        }

        if blockers:
            retained.update(ids)
            retained_packages.add(package_id)

            for reason in blockers:
                reasons[reason] += 1

        else:
            eligible.update(ids)
            eligible_packages.add(package_id)

    if eligible & retained:
        raise HistoricalImportError(
            "Cutover plan contains overlapping records"
        )

    if len(eligible | retained) != len(records):
        raise HistoricalImportError(
            "Cutover plan does not cover inventory"
        )

    return CutoverPlan(
        eligible_links=frozenset(eligible),
        retained_links=frozenset(retained),
        eligible_packages=frozenset(eligible_packages),
        retained_packages=frozenset(retained_packages),
        retained_reasons=dict(sorted(reasons.items())),
    )


def verify_cutover(backup: Path, repository, inventory):
    """Require exact backup, database and live inventory agreement.

    This function does not authorize or perform JD2 mutations.
    """

    archived = load_backup(backup)
    current = validate_inventory(inventory)

    if archived != current:
        raise HistoricalImportError(
            "Live inventory differs from archived backup"
        )

    repository.verify_historical_downloads(archived)

    return plan_cutover(inventory)
