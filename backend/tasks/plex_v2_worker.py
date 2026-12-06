"""Production wiring for the replacement Plex processing runtime.

Activation is explicit. This module does not change storage mounts or
create library directories. It removes completed JD2 records only through
the individually verified link-only cleanup path, never downloaded files.
"""

import fcntl
import logging
import os
import stat
import subprocess
import threading

from contextlib import contextmanager
from pathlib import Path

from backend.config import load_application_config

from backend.services.plex_library import (
    LIBRARIES,
    PlexPaths,
)

from backend.services.plex_placement_journal import (
    PlacementJournal,
)
from backend.services import jdownloader_api_service as jd2
from backend.services.plex_jd2_removal import (
    read_complete_inventory,
    reconcile_removal,
)

from backend.services.plex_processor import MediaProcessor
from backend.services.plex_receipts import ReceiptStore
from backend.services.plex_repository import PlexRepository
from backend.services.plex_runtime import PlexRuntime
from backend.services.plex_storage import MergerFSStorage
from backend.services.plex_worker_mode import worker_mode


logger = logging.getLogger("PlexMonitor")

POLL_SECONDS = 30

BASE_DIR = Path(__file__).resolve().parents[2]


def require_state_directory(path):
    path = Path(path)

    if (
        not path.is_absolute()
        or ".." in path.parts
        or path.resolve(strict=True) != path
    ):
        raise RuntimeError("Invalid Plex state directory")

    info = path.lstat()

    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
    ):
        raise RuntimeError(
            "Plex state directory must be private"
        )

    if any(
        path.is_relative_to(root)
        for root in (
            Path("/tmp"),
            Path("/run"),
            Path("/dev/shm"),
        )
    ):
        raise RuntimeError(
            "Plex state directory must be persistent"
        )

    filesystem = subprocess.check_output(
        [
            "findmnt",
            "-rn",
            "-T",
            str(path),
            "-o",
            "FSTYPE",
        ],
        text=True,
        timeout=5,
    ).strip()

    if filesystem not in {
        "ext4", "xfs", "btrfs",
    }:
        raise RuntimeError(
            "Plex state requires validated local storage"
        )

    return path


@contextmanager
def exclusive_worker(state):
    """Hold a process-wide ownership lock for the worker lifetime."""

    fd = os.open(
        state / "worker.lock",
        os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
        0o600,
    )

    try:
        info = os.fstat(fd)

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o077
        ):
            raise RuntimeError("Unsafe worker lock")

        fcntl.flock(
            fd,
            fcntl.LOCK_EX | fcntl.LOCK_NB,
        )

        yield

    finally:
        os.close(fd)


def validate_library_directories(paths):
    if paths.staging_root != (
        paths.media_root / "Temp"
    ):
        raise RuntimeError(
            "Unexpected Plex staging configuration"
        )

    directories = [
        paths.staging_root,
        paths.media_root,
    ]

    for library in LIBRARIES:
        directories.extend((
            paths.staging_directory(library),
            paths.library_directory(library),
        ))

    for directory in directories:
        if (
            not directory.is_absolute()
            or directory.resolve(strict=True) != directory
            or not directory.is_dir()
        ):
            raise RuntimeError(
                "Required Plex directory is unavailable"
            )


def build_runtime(state):
    config = load_application_config()["Plex Monitor"]

    paths = PlexPaths(
        Path(config["download_dir"]),
        Path(config["media_dir"]),
    )

    branch_setting = os.getenv(
        "REMIHUB_PLEX_V2_BRANCHES",
        "",
    )

    if not branch_setting:
        raise RuntimeError(
            "Expected Plex branches not configured"
        )

    branches = tuple(
        Path(value)
        for value in branch_setting.split(":")
    )

    storage = MergerFSStorage(
        paths.media_root,
        branches,
    )

    def guard():
        storage.guard()
        validate_library_directories(paths)

    guard()

    if state.is_relative_to(paths.media_root):
        raise RuntimeError(
            "Journal cannot reside inside media pool"
        )

    receipts = ReceiptStore(
        state / "receipts"
    )

    journal = PlacementJournal(
        state / "journal",
        paths,
        receipts,
        guard_storage=guard,
        confirm_storage=storage.confirm_storage,
        inspect_content=storage.inspect_content,
    )

    processor = MediaProcessor(
        paths,
        load_receipt=receipts.load,
        save_receipt=receipts.save,
        confirm_storage=storage.confirm_storage,
        placement_journal=journal,
    )

    repository = PlexRepository(paths)

    def update_library(section):
        # A failed Plex connection must not prevent placement.
        # Connect only when a library update is needed.
        from plexapi.server import PlexServer

        plex = PlexServer(
            config["baseurl"],
            config["plextoken"],
        )

        plex.library.section(section).update()

    def guard_manual_staging():
        # Manual roots can contain legacy or operator-managed files.
        # Only touch them while JD2 confirms downloads, crawling, and
        # extraction are idle. Managed UUID directories are separately
        # excluded by MediaProcessor's manual traversal.
        if not jd2.is_download_controller_idle(jd2.get_current_state()):
            raise RuntimeError("JD2 download controller is active")

        if jd2.is_collecting() is not False:
            raise RuntimeError("JD2 is still collecting links")

        queue = jd2.get_extraction_queue()

        if not isinstance(queue, list) or queue:
            raise RuntimeError("JD2 extraction is active")

        if not jd2.is_download_controller_idle(jd2.get_current_state()):
            raise RuntimeError("JD2 became active during manual staging check")

    def reconcile_completed_submission(submission_id):
        # Link removal is an operator-visible JD2 mutation. Defer it while
        # the controller is active or the LinkGrabber is collecting.
        if (
            not jd2.is_download_controller_idle(jd2.get_current_state())
            or jd2.is_collecting() is not False
        ):
            return None

        return reconcile_removal(
            submission_id,
            repository,
            read_inventory=read_complete_inventory,
            allow_removal=True,
        )

    return PlexRuntime(
        processor,
        receipts,
        repository,
        guard_storage=guard,
        maintenance_active=lambda: (
            BASE_DIR / "maintenance.flg"
        ).exists(),
        update_library=update_library,

        manual_staging_enabled=(
            os.getenv("REMIHUB_PLEX_V2_MANUAL_STAGING", "1") == "1"
        ),
        manual_staging_guard=guard_manual_staging,

        completion_enabled=(
            os.getenv(
                "REMIHUB_PLEX_V2_COMPLETE", "1"
            ) == "1"
        ),

        reconcile_pending=reconcile_completed_submission,
    )


def run_cycles(runtime, observe, stop):
    while not stop.is_set():
        try:
            report = runtime.run_once()

            observe(
                poll_completed=(
                    not report.paused
                ),
                library_scans=len(
                    report.libraries_updated
                ),
                failure_kind=(
                    "v2_runtime"
                    if report.issues
                    else None
                ),
            )

            if report.issues:
                logger.warning(
                    "Plex V2 cycle reported %s issues",
                    len(report.issues),
                )

        except Exception as exc:
            logger.error(
                "Plex V2 cycle failed: %s",
                type(exc).__name__,
            )

            observe(
                failure_kind="v2_runtime"
            )

        stop.wait(POLL_SECONDS)


def main(observe):
    if worker_mode() != "v2":
        raise RuntimeError(
            "Plex V2 worker not selected"
        )

    raw_state = os.getenv(
        "REMIHUB_PLEX_V2_STATE_DIR",
        "",
    )

    if not raw_state:
        raise RuntimeError(
            "Plex V2 state directory not configured"
        )

    state = require_state_directory(raw_state)

    with exclusive_worker(state):
        runtime = build_runtime(state)

        stop = threading.Event()

        logger.info(
            "Starting Plex V2 worker"
        )

        run_cycles(
            runtime,
            observe,
            stop,
        )
