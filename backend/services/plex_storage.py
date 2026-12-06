"""Validate mergerfs mounts and verify physical file replicas."""

import logging
import os
import subprocess
import time

from pathlib import Path

from backend.services.plex_placement import (
    FileChangedDuringVerification,
    PlacementError,
    _digest,
    _fingerprint,
    _optional_fingerprint,
)


logger = logging.getLogger(__name__)

VERIFICATION_ATTEMPTS = 3
VERIFICATION_RETRY_SECONDS = 1.2


class MergerFSStorage:
    def __init__(self, pool, branches):
        self.pool = Path(pool)
        self.branches = tuple(Path(path) for path in branches)

        if (
            not self.pool.is_absolute()
            or not self.branches
            or len(set(self.branches)) != len(self.branches)
            or any(
                not path.is_absolute()
                or ".." in path.parts
                for path in (self.pool, *self.branches)
            )
        ):
            raise PlacementError("Invalid storage configuration")

    def _setting(self, name):
        return os.getxattr(
            self.pool / ".mergerfs",
            "user.mergerfs." + name,
        ).decode()

    def guard(self):
        """Reject unavailable or unexpectedly configured storage."""

        filesystem = subprocess.check_output(
            [
                "findmnt", "-rn", "-M", str(self.pool),
                "-o", "FSTYPE",
            ],
            text=True,
            timeout=5,
        ).strip()

        if filesystem != "fuse.mergerfs":
            raise PlacementError("Expected mergerfs mount missing")

        if self.pool.resolve(strict=True) != self.pool:
            raise PlacementError("Unexpected pooled mount path")

        actual = tuple(
            Path(value)
            for value in self._setting("srcmounts").split(":")
        )

        if actual != self.branches:
            raise PlacementError("Physical branch configuration changed")

        expected_modes = ":".join(
            str(branch) + "=RW"
            for branch in self.branches
        )

        if self._setting("branches") != expected_modes:
            raise PlacementError("Physical branch modes changed")

        for branch in self.branches:
            if (
                not branch.is_dir()
                or branch.resolve(strict=True) != branch
                or not os.path.ismount(branch.parent)
            ):
                raise PlacementError("Physical branch unavailable")

        for name in ("func.rename", "func.unlink", "func.link"):
            if self._setting(name) != "epall":
                raise PlacementError("Storage action policy changed")

    @staticmethod
    def _file_content(path):
        # Retry only read-only fingerprint instability. Start each
        # attempt with a fresh fingerprint and a full content hash.
        # Never retry or suppress replica disagreement, missing mounts,
        # publication failures or destructive operations.
        for attempt in range(VERIFICATION_ATTEMPTS):
            try:
                fingerprint = _optional_fingerprint(path)

                if fingerprint is None:
                    if attempt:
                        raise PlacementError(
                            "File disappeared during verification retry"
                        )

                    return None

                digest = _digest(path)

                after = _fingerprint(path)

                if after != fingerprint:
                    raise FileChangedDuringVerification(
                        f"File changed during verification: {path}; "
                        f"before={fingerprint!r}; after={after!r}"
                    )

                return {
                    "size": fingerprint.size,
                    "sha256": digest,
                }

            except FileChangedDuringVerification as exc:
                if attempt + 1 >= VERIFICATION_ATTEMPTS:
                    raise

                logger.debug(
                    "Retrying unstable storage observation "
                    "(attempt %s): %s",
                    attempt + 1,
                    exc,
                )

                time.sleep(VERIFICATION_RETRY_SECONDS)

        raise AssertionError("Unreachable verification state")

    def inspect_content(self, path):
        """Compare the pooled file with every existing physical replica.

        Return None only when both the pooled path and every physical
        branch agree that the file is absent.
        """

        path = Path(path)

        if (
            not path.is_absolute()
            or ".." in path.parts
            or path == self.pool
            or not path.is_relative_to(self.pool)
        ):
            raise PlacementError("File outside storage pool")

        self.guard()

        relative = path.relative_to(self.pool)

        if path.parent.resolve(strict=False) != path.parent:
            raise PlacementError("Unsafe pooled parent path")

        pooled = self._file_content(path)
        replicas = []

        for branch in self.branches:
            physical = branch / relative

            if (
                physical.parent.resolve(strict=False)
                != physical.parent
            ):
                raise PlacementError("Unsafe physical parent path")

            content = self._file_content(physical)

            if content is not None:
                replicas.append(content)

        if pooled is None:
            if replicas:
                raise PlacementError(
                    "Physical replicas hidden by pooled mount"
                )
        else:
            if not replicas:
                raise PlacementError(
                    "Pooled file has no physical replicas"
                )

            if any(content != pooled for content in replicas):
                raise PlacementError(
                    "Physical replicas disagree with pooled file"
                )

        self.guard()

        return pooled

    def confirm_storage(self, receipt):
        """Verify all existing destination replicas against a receipt."""

        expected = {
            "size": receipt.size,
            "sha256": receipt.sha256,
        }

        if self.inspect_content(receipt.destination) != expected:
            raise PlacementError(
                "Published media not verified on physical storage"
            )
