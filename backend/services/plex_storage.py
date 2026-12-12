"""Check that the configured media pool is available."""

import os
import subprocess

from pathlib import Path

from backend.services.plex_placement import PlacementError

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
