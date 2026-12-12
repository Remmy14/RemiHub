"""Small, localhost-only client for JDownloader's Direct API."""

import os
import math

import requests


DEFAULT_API_PORT = 3128
MAX_TIMEOUT = 10.0
MAX_QUERY_RESULTS = 200


class JDownloaderError(Exception):
    def __init__(self, message: str, *, ambiguous: bool = False):
        super().__init__(message)
        self.ambiguous = ambiguous


class JDownloaderProbeError(JDownloaderError):
    """A sanitized reason for a failed, read-only local API probe."""

    def __init__(self, reason: str, *, status_code: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.status_code = status_code


def _api_root() -> str:
    raw_port = os.getenv(
        "REMIHUB_JD2_LOCAL_PORT",
        str(DEFAULT_API_PORT),
    )

    if not raw_port.isascii() or not raw_port.isdecimal():
        raise JDownloaderError("Invalid local JDownloader API port")

    port = int(raw_port)

    if not 1 <= port <= 65535:
        raise JDownloaderError("Invalid local JDownloader API port")

    return f"http://127.0.0.1:{port}"


def _timeout() -> float:
    try:
        value = float(os.getenv("REMIHUB_JD2_TIMEOUT_SECONDS", "3"))
    except ValueError:
        value = 3.0
    if not math.isfinite(value):
        value = 3.0
    return min(max(value, 0.25), MAX_TIMEOUT)


def _call(path: str, *params):
    # The endpoint and path are code constants; no caller-supplied host is accepted.
    try:
        with requests.Session() as session:
            session.trust_env = False  # Never route localhost through an environment proxy.
            response = session.post(
                f"{_api_root()}/{path}", json={"params": list(params)},
                timeout=_timeout(), allow_redirects=False,
            )
            if 300 <= response.status_code < 400:
                raise JDownloaderError("JDownloader API redirected unexpectedly")
            response.raise_for_status()
            payload = response.json()
    except requests.Timeout as exc:
        raise JDownloaderError("JDownloader API timed out", ambiguous=True) from exc
    except requests.ConnectionError as exc:
        raise JDownloaderError("JDownloader API connection failed", ambiguous=True) from exc
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else None
        raise JDownloaderError(
            "JDownloader API returned an HTTP error", ambiguous=status is None or status >= 500
        ) from exc
    except (requests.RequestException, ValueError) as exc:
        raise JDownloaderError("JDownloader API response was invalid", ambiguous=True) from exc
    if not isinstance(payload, dict) or payload.get("error") is not None:
        raise JDownloaderError("JDownloader API returned an error")
    if "data" not in payload:
        raise JDownloaderError("JDownloader API response omitted data", ambiguous=True)
    return payload["data"]


def add_links(
    url: str, destination: str, category: str, *,
    package_name: str | None = None,
    overwrite_packagizer_rules: bool = False,
    archive_password: str | None = None,
) -> int:
    payload = {
        "links": url,
        "destinationFolder": destination,
        "packageName": (
            package_name if package_name is not None
            else f"RemiHub Automated Download - {category}"
        ),
        "autostart": True,
        "assignJobID": True,
    }
    if overwrite_packagizer_rules:
        payload["overwritePackagizerRules"] = True
    if archive_password:
        payload["extractPassword"] = archive_password

    data = _call("linkgrabberv2/addLinks", payload)
    job_id = next((data[key] for key in ("id", "jobID", "jobId") if key in data), None) if isinstance(data, dict) else data
    if not isinstance(job_id, int) or isinstance(job_id, bool) or not 0 < job_id <= 2**63 - 1:
        raise JDownloaderError("JDownloader did not confirm a valid job ID", ambiguous=True)
    return job_id


def query_links(list_name: str, job_ids: list[int], start_at: int = 0, max_results: int = 200):
    if list_name not in {"linkgrabberv2", "downloadsV2"}:
        raise ValueError("Unsupported JDownloader list")
    if not job_ids or len(job_ids) > 50 or not 0 <= start_at or not 1 <= max_results <= MAX_QUERY_RESULTS:
        raise ValueError("JDownloader query exceeds bounds")
    data = _call(f"{list_name}/queryLinks", {
        "jobUUIDs": job_ids,
        "jobUUID": True,
        "startAt": start_at,
        "maxResults": max_results,
        "uuid": True,
        "name": True,
        "bytesLoaded": True,
        "bytesTotal": True,
        "speed": True,
        "eta": True,
        "status": True,
        "finished": True,
        "enabled": True,
        "extractionStatus": True,
        "packageUUID": True,
    })
    if not isinstance(data, list):
        raise JDownloaderError("JDownloader link query returned invalid data")
    return data


def query_packages(package_ids: list[int], start_at: int = 0, max_results: int = 200):
    if not package_ids or len(package_ids) > 50 or not 0 <= start_at or not 1 <= max_results <= MAX_QUERY_RESULTS:
        raise ValueError("JDownloader query exceeds bounds")
    data = _call("downloadsV2/queryPackages", {
        "packageUUIDs": package_ids, "startAt": start_at, "maxResults": max_results,
        "uuid": True,
        "name": True, "childCount": True,
        "status": True, "bytesLoaded": True, "bytesTotal": True,
        "extractionStatus": True,
        "saveTo": True,
    })
    if not isinstance(data, list):
        raise JDownloaderError("JDownloader package query returned invalid data")
    return data


def get_extraction_queue():
    data = _call("extraction/getQueue")
    if not isinstance(data, list):
        raise JDownloaderError("JDownloader extraction queue returned invalid data")
    return data


def get_archive_info(link_ids: list[int], package_ids: list[int]):
    data = _call("extraction/getArchiveInfo", link_ids, package_ids)
    if not isinstance(data, list):
        raise JDownloaderError("JDownloader archive information returned invalid data")
    return data


def remove_links_only(link_ids: list[int]):
    """Remove only the selected finished-download records, never their files."""
    if (
        not isinstance(link_ids, list)
        or not link_ids
        or len(link_ids) > 50
        or any(
            type(link_id) is not int
            or not 0 < link_id <= 2**63 - 1
            for link_id in link_ids
        )
        or len(set(link_ids)) != len(link_ids)
    ):
        raise ValueError("Invalid JD2 link-only removal selection")

    # The documented cleanup API exposes an explicit file-handling mode.
    # Keep packages empty and select only the named link IDs; never use the
    # package-wide or delete-files modes here.
    result = _call(
        "downloadsV2/cleanup",
        link_ids,
        [],
        "DELETE_FINISHED",
        "REMOVE_LINKS_ONLY",
        "SELECTED",
    )

    if result is not True:
        raise JDownloaderError("JDownloader did not confirm link-only removal")

    return True


def get_current_state():
    return _call("downloadcontroller/getCurrentState")


def is_download_controller_idle(state: object) -> bool:
    """Return whether JD2 reports a non-running download controller.

    JD2 versions report the quiescent controller as either ``IDLE`` or
    ``STOPPED_STATE``. Unknown values remain active/unsafe by default.
    """
    return isinstance(state, str) and state in ("IDLE", "STOPPED_STATE")


def get_version():
    version = _call("jd/getVersion")
    if version is None or version == "":
        raise JDownloaderError("JDownloader API did not report a version")
    return version


def probe_version() -> int:
    """Check the observed local version resource without changing JD2 state."""
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.get(
                f"{_api_root()}/jd/version", timeout=_timeout(), allow_redirects=False,
            )
            if 300 <= response.status_code < 400:
                raise JDownloaderProbeError("redirect")
            if response.status_code != 200:
                raise JDownloaderProbeError("http_error", status_code=response.status_code)
            payload = response.json()
    except requests.Timeout as exc:
        raise JDownloaderProbeError("timeout") from exc
    except requests.ConnectionError as exc:
        raise JDownloaderProbeError("connection_failure") from exc
    except requests.exceptions.InvalidURL as exc:
        raise JDownloaderProbeError("protocol_error") from exc
    except ValueError as exc:
        raise JDownloaderProbeError("invalid_response") from exc
    except requests.RequestException as exc:
        raise JDownloaderProbeError("protocol_error") from exc

    if (not isinstance(payload, dict) or payload.get("error") is not None
            or not isinstance(payload.get("data"), int)
            or isinstance(payload["data"], bool) or payload["data"] <= 0):
        raise JDownloaderProbeError("invalid_response")
    return payload["data"]


def is_collecting() -> bool:
    """Return whether JD2 is currently collecting links."""
    data = _call("linkgrabberv2/isCollecting")

    if type(data) is not bool:
        raise JDownloaderError(
            "JDownloader returned invalid collection state"
        )

    return data


def query_download_inventory_page(
    kind: str,
    *,
    start_at: int = 0,
    max_results: int = MAX_QUERY_RESULTS,
):
    """Read an unfiltered page of the download inventory."""

    if kind not in {"links", "packages"}:
        raise ValueError("Invalid inventory type")

    if (
        start_at < 0
        or not 1 <= max_results <= MAX_QUERY_RESULTS
    ):
        raise ValueError("Invalid inventory pagination")

    query = {
        "startAt": start_at,
        "maxResults": max_results,
        "uuid": True,
        "name": True,
        "bytesLoaded": True,
        "bytesTotal": True,
        "status": True,
        "extractionStatus": True,
    }

    if kind == "links":
        endpoint = "downloadsV2/queryLinks"

        query.update({
            "jobUUID": True,
            "packageUUID": True,
            "finished": True,
            "enabled": True,
            "running": True,
            "speed": True,
            "eta": True,
        })

    else:
        endpoint = "downloadsV2/queryPackages"

        query.update({
            "childCount": True,
            "saveTo": True,
        })

    data = _call(endpoint, query)

    if not isinstance(data, list):
        raise JDownloaderError(
            "Invalid historical inventory response"
        )

    if len(data) > max_results:
        raise JDownloaderError(
            "Historical inventory exceeded page size"
        )

    return data


def query_linkgrabber_inventory_page(
    *,
    start_at: int = 0,
    max_results: int = MAX_QUERY_RESULTS,
):
    """Read one unfiltered, bounded page of LinkGrabber links."""
    if start_at < 0 or not 1 <= max_results <= MAX_QUERY_RESULTS:
        raise ValueError("Invalid LinkGrabber inventory pagination")

    data = _call("linkgrabberv2/queryLinks", {
        "startAt": start_at,
        "maxResults": max_results,
        "uuid": True,
        "jobUUID": True,
        "packageUUID": True,
        "name": True,
        "finished": True,
        "running": True,
        "extractionStatus": True,
    })

    if not isinstance(data, list) or len(data) > max_results:
        raise JDownloaderError("Invalid LinkGrabber inventory page")

    return data
