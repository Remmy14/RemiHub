"""Explicit selection of the Plex processing pipeline."""

import os


def worker_mode():
    mode = os.getenv(
        "REMIHUB_PLEX_WORKER_MODE",
        "legacy",
    )

    if mode not in {"legacy", "paused", "v2"}:
        raise ValueError("Invalid Plex worker mode")

    return mode


def legacy_submission_enabled():
    return worker_mode() == "legacy"


def v2_submission_enabled():
    return (
        worker_mode() == "v2"
        and os.getenv(
            "REMIHUB_PLEX_V2_ENABLED"
        ) == "1"
        and os.getenv(
            "REMIHUB_PLEX_V2_ACCEPT_SUBMISSIONS"
        ) == "1"
    )
