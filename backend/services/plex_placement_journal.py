"""Single outstanding placement, durable across process restarts.

Use only with a private local state directory and a validated storage
provider. An unresolved intent blocks all new publications deliberately.
"""
import fcntl
import json
import os
import stat
import tempfile
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from backend.services.plex_library import LIBRARIES
from backend.services.plex_naming import media_relative_path
from backend.services.plex_placement import (
    PlacementError, PlacementReceipt, _assert_source, _copy_to_temporary,
    _digest, _fingerprint, _fsync_directory, _optional_fingerprint,
    _regular_file_stat, _verify_destination, publish_media,
    remove_staged_source,
)
from backend.services.plex_readiness import FileFingerprint


class PlacementJournal:
    def __init__(
        self, root, paths, receipts, *,
        guard_storage, confirm_storage,
        inspect_content=None,
    ):
        self.root = Path(root)
        self.paths = paths
        self.receipts = receipts
        self.guard_storage = guard_storage
        self.confirm_storage = confirm_storage
        self.inspect_content = inspect_content
        self.pending = self.root / 'pending.json'
        if not self.root.is_absolute():
            raise PlacementError('Journal path must be absolute')
        if self.root.parent.resolve(strict=True) != self.root.parent:
            raise PlacementError('Unsafe journal parent')
        self.root.mkdir(mode=0o700, exist_ok=True)
        self._check_root()
        _fsync_directory(self.root.parent)

    def _check_root(self):
        info = self.root.lstat()
        if (not stat.S_ISDIR(info.st_mode) or
                self.root.resolve(strict=True) != self.root or
                info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise PlacementError('Unsafe journal directory')

    @contextmanager
    def _locked(self):
        self._check_root()
        fd = os.open(
            self.root / 'lock',
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
            0o600,
        )
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise PlacementError('Unsafe journal lock')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)

    def _read(self):
        try:
            fd = os.open(
                self.pending,
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            )
        except FileNotFoundError:
            return None

        with os.fdopen(fd, 'r') as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise PlacementError('Invalid placement journal')
            value = json.load(handle)

        if value.get('version') != 1:
            raise PlacementError('Unknown journal version')

        return value

    def _write(self, value):
        fd, name = tempfile.mkstemp(
            prefix='.intent-',
            dir=self.root,
        )
        temporary = Path(name)

        try:
            with os.fdopen(fd, 'w') as output:
                json.dump(
                    value,
                    output,
                    sort_keys=True,
                    allow_nan=False,
                )
                output.flush()
                os.fsync(output.fileno())

            os.link(temporary, self.pending)
            _fsync_directory(self.root)

        finally:
            temporary.unlink(missing_ok=True)

    def _validate_paths(self, source, destination):
        if any(
            not path.is_absolute() or '..' in path.parts
            for path in (source, destination)
        ):
            raise PlacementError('Unsafe placement paths')

        for library in LIBRARIES:
            if source.is_relative_to(
                self.paths.staging_directory(library)
            ):
                if destination == (
                    self.paths.media_root
                    / media_relative_path(library, source)
                ):
                    break
        else:
            raise PlacementError(
                'Placement paths outside configured libraries'
            )

        for parent in (source.parent, destination.parent):
            if (
                parent.resolve(strict=True) != parent
                or not parent.is_dir()
            ):
                raise PlacementError('Unsafe placement parent')

    def _backup_path(self, intent):
        token = intent['token']

        if len(token) != 32 or any(
            c not in '0123456789abcdef' for c in token
        ):
            raise PlacementError('Invalid placement token')

        return Path(intent['destination']).parent / (
            '.rh-tmp-plex-backup-' + token
        )

    def _content(self, path):
        if self.inspect_content is not None:
            return self.inspect_content(path)

        return self._pooled_content(path)

    @staticmethod
    def _pooled_content(path):
        fingerprint = _optional_fingerprint(path)

        if fingerprint is None:
            return None

        digest = _digest(path)

        if _fingerprint(path) != fingerprint:
            raise PlacementError(
                'File changed during content observation'
            )

        return {
            'size': fingerprint.size,
            'sha256': digest,
        }

    def _preserve(self, intent):
        old = intent['old']

        if old is None or old == intent['incoming']:
            return

        backup = self._backup_path(intent)
        existing = self._content(backup)

        if existing == old:
            return

        destination = Path(intent['destination'])

        if (
            existing is not None
            or self._content(destination) != old
        ):
            raise PlacementError(
                'Previous destination cannot be safely preserved'
            )

        fd, name = tempfile.mkstemp(
            prefix='.rh-tmp-plex-preserve-',
            dir=backup.parent,
        )
        temporary = Path(name)

        try:
            with os.fdopen(fd, 'wb') as output:
                size, digest = _copy_to_temporary(
                    destination,
                    output,
                    _regular_file_stat(destination).st_mode,
                )

            if (
                {'size': size, 'sha256': digest} != old
                or self._content(destination) != old
            ):
                raise PlacementError(
                    'Previous destination changed during backup'
                )

            _verify_destination(temporary, size, digest)

            os.link(temporary, backup)
            _fsync_directory(backup.parent)

            _verify_destination(backup, size, digest)

            if self._content(backup) != old:
                raise PlacementError(
                    'Physical backup verification failed'
                )

        finally:
            temporary.unlink(missing_ok=True)

    def _finish(self, intent, receipt):
        source = Path(intent['source'])
        destination = Path(intent['destination'])

        if (
            receipt.source != source
            or receipt.destination != destination
            or receipt.source_fingerprint
                != FileFingerprint(**intent['fingerprint'])
            or {
                'size': receipt.size,
                'sha256': receipt.sha256,
            } != intent['incoming']
        ):
            raise PlacementError(
                'Receipt does not match reserved placement'
            )

        self.guard_storage()
        self.confirm_storage(receipt)

        source_content = self._content(source)

        if source_content not in (None, intent['incoming']):
            raise PlacementError(
                'Physical staging content changed'
            )

        self.guard_storage()
        remove_staged_source(receipt)
        _fsync_directory(source.parent)

        if self._content(source) is not None:
            raise PlacementError(
                'Physical staging replicas remain'
            )

        self.confirm_storage(receipt)

        backup = self._backup_path(intent)

        if self._content(backup) is not None:
            if self._content(backup) != intent['old']:
                raise PlacementError(
                    'Previous copy backup changed'
                )

            self.guard_storage()
            backup.unlink()

            if self._content(backup) is not None:
                raise PlacementError(
                    'Backup removal not confirmed'
                )

            _fsync_directory(backup.parent)

        self.pending.unlink()
        _fsync_directory(self.root)

    def _recover_finished(self, intent):
        source = Path(intent['source'])
        destination = Path(intent['destination'])

        self._validate_paths(source, destination)

        if self._content(source) is not None:
            return False

        receipt = self.receipts.load(
            source,
            FileFingerprint(**intent['fingerprint']),
        )

        if receipt is None:
            raise PlacementError(
                'Reserved source missing without receipt'
            )

        self._finish(intent, receipt)

        return True

    def recover_finished(self):
        """Clear a durable placement whose source was already removed."""

        with self._locked():
            self.guard_storage()

            intent = self._read()

            return (
                intent is None
                or self._recover_finished(intent)
            )

    def process(self, source, destination, *, expected):
        """Reserve, preserve, publish, receipt, clean."""

        source, destination = Path(source), Path(destination)

        with self._locked():
            self.guard_storage()

            self._validate_paths(source, destination)
            _assert_source(source, expected)

            intent = self._read()

            if (
                intent is not None
                and self._recover_finished(intent)
            ):
                intent = None

            if intent is not None and (
                intent['source'] != str(source)
                or intent['destination'] != str(destination)
                or intent['fingerprint'] != asdict(expected)
            ):
                raise PlacementError(
                    'Another placement requires recovery'
                )

            receipt = self.receipts.load(source, expected)

            if intent is None and receipt is not None:
                if (
                    receipt.source != source
                    or receipt.destination != destination
                    or receipt.source_fingerprint != expected
                ):
                    raise PlacementError(
                        'Existing receipt does not match source'
                    )

                self.confirm_storage(receipt)

                if self._content(source) != {
                    'size': receipt.size,
                    'sha256': receipt.sha256,
                }:
                    raise PlacementError(
                        'Physical staging content differs from receipt'
                    )

                self.guard_storage()
                remove_staged_source(receipt)

                if self._content(source) is not None:
                    raise PlacementError(
                        'Physical staging replicas remain'
                    )

                self.confirm_storage(receipt)

                return receipt

            if intent is None:
                incoming = self._content(source)
                _assert_source(source, expected)

                intent = {
                    'version': 1,
                    'token': uuid4().hex,
                    'source': str(source),
                    'destination': str(destination),
                    'fingerprint': asdict(expected),
                    'incoming': incoming,
                    'old': self._content(destination),
                }

                self._write(intent)

            if self._content(source) != intent['incoming']:
                raise PlacementError(
                    'Reserved source content changed'
                )

            if receipt is None:
                self.guard_storage()

                current = self._content(destination)

                if current not in (
                    intent['old'],
                    intent['incoming'],
                ):
                    raise PlacementError(
                        'Reserved destination changed'
                    )

                self._preserve(intent)

                _assert_source(source, expected)

                if self._content(destination) != current:
                    raise PlacementError(
                        'Destination changed before publication'
                    )

                self.guard_storage()

                result = publish_media(
                    source,
                    destination,
                    expected=expected,
                )

                if {
                    'size': result.size,
                    'sha256': result.sha256,
                } != intent['incoming']:
                    raise PlacementError(
                        'Publication does not match intent'
                    )

                receipt = PlacementReceipt(
                    source,
                    destination,
                    expected,
                    result.size,
                    result.sha256,
                    intent['old'] is not None
                        and intent['old'] != intent['incoming'],
                    intent['old'] == intent['incoming'],
                )

                self.guard_storage()
                self.confirm_storage(receipt)
                self.receipts.save(receipt)

            self._finish(intent, receipt)

            return receipt
