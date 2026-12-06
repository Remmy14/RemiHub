"""Reconcile removal of durably archived JD2 download records.

The live runtime may enable this only after JD2's link-only operation has
been validated. Removal selections are exact link IDs; downloaded files and
whole packages are never selected for deletion.
"""

from dataclasses import dataclass
from uuid import UUID

from backend.services import jdownloader_api_service as jd2

MAX_INVENTORY_PAGES = 1000


class RemovalBlocked(RuntimeError):
    """Removal cannot be safely authorized or confirmed."""


@dataclass(frozen=True)
class ArchivedLink:
    link_id: int
    package_id: int
    name: str
    extraction_status: str | None


@dataclass(frozen=True)
class RemovalAuthorization:
    submission_id: UUID
    job_id: int
    links: tuple[ArchivedLink, ...]

    @property
    def download_ids(self) -> frozenset[int]:
        return frozenset(
            link.link_id for link in self.links
        )


@dataclass(frozen=True)
class JD2Inventory:
    """Complete, fresh inventories of both JD2 lists.

    The provider must reject incomplete, truncated or otherwise
    ambiguous API responses. Job-filtered absence alone is not
    sufficient to establish that a particular link disappeared.
    """

    downloads: tuple[dict, ...]
    grabbed: tuple[dict, ...]
    collecting: bool
    controller_idle: bool = False


@dataclass(frozen=True)
class RemovalResult:
    state: str
    remaining_ids: frozenset[int] = frozenset()


def read_complete_inventory() -> JD2Inventory:
    """Read complete, unfiltered JD2 lists and a stable idle state.

    The full lists are required because a job-filtered absence cannot
    prove that an authorized record did not move to LinkGrabber or that
    pagination did not hide an unexpected link.
    """

    def read_all(kind):
        rows = []

        for page in range(MAX_INVENTORY_PAGES):
            start = page * jd2.MAX_QUERY_RESULTS

            if kind == "downloads":
                batch = jd2.query_download_inventory_page(
                    "links",
                    start_at=start,
                    max_results=jd2.MAX_QUERY_RESULTS,
                )
            else:
                batch = jd2.query_linkgrabber_inventory_page(
                    start_at=start,
                    max_results=jd2.MAX_QUERY_RESULTS,
                )

            if not isinstance(batch, list) or len(batch) > jd2.MAX_QUERY_RESULTS:
                raise RemovalBlocked("Incomplete JD2 inventory")

            rows.extend(batch)

            if len(batch) < jd2.MAX_QUERY_RESULTS:
                return tuple(rows)

        raise RemovalBlocked("JD2 inventory exceeded the page limit")

    state_before = jd2.get_current_state()
    collecting_before = jd2.is_collecting()

    if not jd2.is_download_controller_idle(state_before) or collecting_before is not False:
        return JD2Inventory((), (), collecting_before, False)

    downloads = read_all("downloads")
    grabbed = read_all("grabbed")
    state_after = jd2.get_current_state()
    collecting_after = jd2.is_collecting()

    return JD2Inventory(
        downloads=downloads,
        grabbed=grabbed,
        collecting=(
            collecting_before is not False
            or collecting_after is not False
        ),
        controller_idle=(
            jd2.is_download_controller_idle(state_before)
            and jd2.is_download_controller_idle(state_after)
        ),
    )


def _identifier(value) -> int:
    if isinstance(value, str) and value.isdecimal():
        value = int(value)

    if type(value) is not int or not 0 < value <= 2**63 - 1:
        raise RemovalBlocked("Invalid JD2 identifier")

    return value


def validate_authorization(
    authorization: RemovalAuthorization,
) -> None:
    _identifier(authorization.job_id)

    if not authorization.links:
        raise RemovalBlocked("Empty removal authorization")

    if len(authorization.download_ids) != len(
        authorization.links
    ):
        raise RemovalBlocked("Duplicate authorized link IDs")

    for link in authorization.links:
        _identifier(link.link_id)
        _identifier(link.package_id)

        if not isinstance(link.name, str) or not link.name:
            raise RemovalBlocked("Invalid archived filename")


def remaining_links(
    authorization: RemovalAuthorization,
    inventory: JD2Inventory,
) -> frozenset[int]:
    """Identify eligible remaining records and reject changes."""

    validate_authorization(authorization)

    if not isinstance(inventory, JD2Inventory):
        raise RemovalBlocked("Invalid inventory")

    if inventory.collecting is not False:
        raise RemovalBlocked("JD2 is collecting links")

    if inventory.controller_idle is not True:
        raise RemovalBlocked(
            "JD2 controller is not confirmed idle"
        )

    expected = {
        link.link_id: link
        for link in authorization.links
    }

    remaining = set()
    seen = set()

    for list_name, rows in (
        ("downloads", inventory.downloads),
        ("grabbed", inventory.grabbed),
    ):
        if not isinstance(rows, tuple):
            raise RemovalBlocked("Incomplete inventory")

        for row in rows:
            if not isinstance(row, dict):
                raise RemovalBlocked("Invalid inventory record")

            link_id = _identifier(row.get("uuid"))

            if link_id in seen:
                raise RemovalBlocked("Duplicate inventory record")

            seen.add(link_id)

            raw_owner = row.get("jobUUID")

            owner = (
                _identifier(raw_owner)
                if raw_owner not in (None, "", 0)
                else None
            )

            if link_id not in expected:
                if owner == authorization.job_id:
                    raise RemovalBlocked(
                        "Unexpected link in completed job"
                    )

                continue

            if list_name != "downloads":
                raise RemovalBlocked(
                    "Archived link returned to LinkGrabber"
                )

            archived = expected[link_id]

            if (
                owner != authorization.job_id
                or _identifier(row.get("packageUUID"))
                != archived.package_id
                or row.get("name") != archived.name
            ):
                raise RemovalBlocked(
                    "Archived link ownership or identity changed"
                )

            if (
                row.get("finished") is not True
                or (
                    "running" in row
                    and row["running"] is not False
                )
            ):
                raise RemovalBlocked(
                    "Archived link is no longer finished"
                )

            if (
                archived.extraction_status == "SUCCESSFUL"
                and row.get("extractionStatus") != "SUCCESSFUL"
            ):
                raise RemovalBlocked(
                    "Archived extraction status changed"
                )

            remaining.add(link_id)

    return frozenset(remaining)


def reconcile_removal(
    submission_id: UUID,
    repository,
    *,
    read_inventory,
    remove_links=jd2.remove_links_only,
    allow_removal: bool = False,
    batch_size: int = 50,
) -> RemovalResult:
    """Remove eligible entries and verify their actual disappearance.

    The runtime must serialize calls and supply a verified inventory
    provider. Live removal requires explicit activation.

    API response success is never used as proof of removal.
    """

    if type(batch_size) is not int or not 1 <= batch_size <= 50:
        raise ValueError("Invalid removal batch size")

    authorization = repository.get_removal_authorization(
        submission_id
    )

    if authorization is None:
        return RemovalResult("not_authorized")

    if authorization.submission_id != submission_id:
        raise RemovalBlocked("Authorization identity mismatch")

    first = remaining_links(
        authorization,
        read_inventory(),
    )

    # Require consistent observations before acting on a
    # potentially changing download inventory.
    second = remaining_links(
        authorization,
        read_inventory(),
    )

    if first != second:
        return RemovalResult("inventory_changed", second)

    if not second:
        repository.confirm_jd2_removal(authorization)
        return RemovalResult("removed")

    if not allow_removal:
        return RemovalResult("removal_disabled", second)

    # Refresh durable authorization before any external mutation.
    current = repository.get_removal_authorization(
        submission_id
    )

    if current != authorization:
        raise RemovalBlocked("Removal authorization changed")

    selected = sorted(second)[:batch_size]

    try:
        remove_links(selected)

    except jd2.JDownloaderError:
        # The external action may have succeeded despite the
        # response failing. Never assume either success or failure.
        pass

    after_first = remaining_links(
        authorization,
        read_inventory(),
    )

    after_second = remaining_links(
        authorization,
        read_inventory(),
    )

    if after_first != after_second:
        return RemovalResult(
            "inventory_changed",
            after_second,
        )

    if after_second:
        return RemovalResult(
            "removal_pending",
            after_second,
        )

    repository.confirm_jd2_removal(authorization)

    return RemovalResult("removed")
