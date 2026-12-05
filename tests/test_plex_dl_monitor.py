import errno
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from backend.tasks import plex_dl_monitor as monitor


class PlexMonitorLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.staging = self.root / "Temp" / "Movies"
        self.library = self.root / "Library"
        self.staging.mkdir(parents=True)
        (self.library / "Movies").mkdir(parents=True)
        self.states = []
        self.conflicts = {}
        self.record_patch = patch.object(monitor.plex_service, "record_file_state",
                                         side_effect=self.record)
        self.record_patch.start()
        self.read_patch = patch.object(monitor.plex_service, "read_destination_conflict",
                                       side_effect=lambda source: self.conflicts.get(source))
        self.read_patch.start()

    def tearDown(self):
        self.record_patch.stop()
        self.read_patch.stop()
        self.temp.cleanup()

    def record(self, source, state, **kwargs):
        self.states.append((source, state, kwargs))
        if kwargs.get("outcome") in {"destination_conflict", "placement_source_retained"}:
            self.conflicts[source] = {"destination": kwargs["destination"],
                                      "snapshot": kwargs["conflict_snapshot"]}
        elif state == "completed":
            self.conflicts.pop(source, None)
        return {"completed": False}

    def test_tv_episode_range_has_one_plex_destination(self):
        staging = self.root / "Temp" / "TV"
        staging.mkdir()
        source = staging / "SHOW.S08E23-E24.mkv"
        source.write_bytes(b"two episodes")

        self.assertTrue(monitor.get_new_downloads(str(staging), str(self.library), "TV"))

        destination = self.library / "TV" / "Show" / "Season 08" / "Show - S08E23-E24.mkv"
        self.assertEqual(destination.read_bytes(), b"two episodes")
        self.assertFalse(source.exists())
        self.assertEqual([Path(kwargs["destination"]) for _, state, kwargs in self.states
                          if state == "completed"], [destination])

    def test_tv_episode_range_preserves_year_and_episode_title(self):
        staging = self.root / "Temp" / "TV"
        staging.mkdir()
        source = staging / "EXAMPLE.SHOW.2020.S08E23-E24.Double.Finale.1080p.mkv"
        source.write_bytes(b"two episodes")

        self.assertTrue(monitor.get_new_downloads(str(staging), str(self.library), "TV"))

        destination = (self.library / "TV" / "Example Show (2020)" / "Season 08"
                       / "Example Show (2020) - S08E23-E24 - Double Finale.mkv")
        self.assertEqual(destination.read_bytes(), b"two episodes")

    def test_tv_episode_range_zero_pads_each_number(self):
        staging = self.root / "Temp" / "TV"
        staging.mkdir()
        (staging / "SHOW.S1E2-E3.mkv").write_bytes(b"two episodes")

        self.assertTrue(monitor.get_new_downloads(str(staging), str(self.library), "TV"))

        destination = self.library / "TV" / "Show" / "Season 01" / "Show - S01E02-E03.mkv"
        self.assertEqual(destination.read_bytes(), b"two episodes")

    def test_tv_single_episode_names_remain_unchanged(self):
        staging = self.root / "Temp" / "TV"
        staging.mkdir()
        names = {
            "EXAMPLE.SHOW.S01E02.Pilot.1080p.mkv":
                "Example Show/Season 01/Example Show - S01E02 - Pilot.mkv",
            "OTHER.SHOW.EP03.mkv": "Other Show/Season 01/Other Show - S01E03.mkv",
            "THIRD.SHOW.1x04.mkv": "Third Show/Season 01/Third Show - S01E04.mkv",
        }
        for filename in names:
            (staging / filename).write_bytes(b"single episode")

        self.assertTrue(monitor.get_new_downloads(str(staging), str(self.library), "TV"))

        for destination in names.values():
            self.assertEqual((self.library / "TV" / destination).read_bytes(), b"single episode")

    def test_nested_media_moves_and_verifies_each_destination(self):
        nested = self.staging / "Package" / "More"
        nested.mkdir(parents=True)
        for name in ("FIRST.2024.mkv", "SECOND.2025.mkv"):
            (nested / name).write_bytes(b"media")
        self.assertTrue(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual((self.library / "Movies" / "First (2024).mkv").read_bytes(), b"media")
        self.assertEqual((self.library / "Movies" / "Second (2025).mkv").read_bytes(), b"media")
        completed = [entry for entry in self.states if entry[1] == "completed"]
        self.assertEqual(len(completed), 2)
        self.assertTrue(all(Path(entry[2]["destination"]).is_file() for entry in completed))

    def test_move_failure_is_recorded_and_source_remains_for_retry(self):
        source = self.staging / "FILM.2024.mkv"
        source.write_bytes(b"media")
        with patch.object(monitor, "_place_without_replacement", side_effect=OSError("storage unavailable")):
            self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertTrue(source.is_file())
        self.assertIn("failed", [state for _, state, _ in self.states])
        self.assertNotIn("completed", [state for _, state, _ in self.states])

    def test_existing_destination_is_not_overwritten(self):
        source = self.staging / "FILM.2024.mkv"
        source.write_bytes(b"new")
        destination = self.library / "Movies" / "Film (2024).mkv"
        destination.write_bytes(b"existing")
        self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual(destination.read_bytes(), b"existing")
        self.assertTrue(source.exists())
        self.assertNotIn("completed", [state for _, state, _ in self.states])
        self.assertEqual(len([state for _, state, kwargs in self.states
                              if kwargs.get("outcome") == "destination_conflict"]), 1)
        with patch.object(monitor, "_place_without_replacement") as place:
            for _ in range(2):
                self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
            place.assert_not_called()
        self.assertEqual(len([state for _, state, kwargs in self.states
                              if kwargs.get("outcome") == "destination_conflict"]), 1)
        self.assertEqual(destination.read_bytes(), b"existing")
        source.write_bytes(b"changed")
        self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual(len([state for _, state, kwargs in self.states
                              if kwargs.get("outcome") == "destination_conflict"]), 2)
        destination.write_bytes(b"replacement")
        self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual(len([state for _, state, kwargs in self.states
                              if kwargs.get("outcome") == "destination_conflict"]), 3)
        destination.unlink()
        self.assertTrue(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual(destination.read_bytes(), b"changed")

    def test_destination_verification_failure_does_not_complete(self):
        source = self.staging / "FILM.2024.mkv"
        source.write_bytes(b"media")

        def broken_move(src, dst):
            Path(src).unlink()

        with patch.object(monitor, "_place_without_replacement", side_effect=broken_move):
            self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertIn("failed", [state for _, state, _ in self.states])
        self.assertNotIn("completed", [state for _, state, _ in self.states])

    def test_destination_created_during_placement_is_preserved(self):
        source = self.staging / "FILM.2024.mkv"
        source.write_bytes(b"source")
        destination = self.library / "Movies" / "Film (2024).mkv"

        def concurrent_destination(src, dst):
            Path(dst).write_bytes(b"other")
            raise FileExistsError(dst)

        with patch.object(monitor, "_place_without_replacement", side_effect=concurrent_destination):
            self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual(source.read_bytes(), b"source")
        self.assertEqual(destination.read_bytes(), b"other")
        self.assertEqual(len([state for _, state, kwargs in self.states
                              if kwargs.get("outcome") == "destination_conflict"]), 1)

    def test_no_clobber_reservation_keeps_source_when_destination_exists(self):
        source = self.staging / "FILM.2024.mkv"
        source.write_bytes(b"source")
        destination = self.library / "Movies" / "Film (2024).mkv"
        destination.write_bytes(b"other")
        with self.assertRaises(FileExistsError):
            monitor._place_without_replacement(str(source), str(destination))
        self.assertEqual(source.read_bytes(), b"source")
        self.assertEqual(destination.read_bytes(), b"other")

    def test_partial_cross_filesystem_copy_never_occupies_destination(self):
        source = self.staging / "FILM.2024.mkv"
        source.write_bytes(b"complete source")
        destination = self.library / "Movies" / "Film (2024).mkv"
        real_link = monitor.os.link

        def cross_filesystem_link(src, dst):
            if src == str(source):
                raise OSError(errno.EXDEV, "different filesystem")
            return real_link(src, dst)

        def failed_copy(src, dst):
            dst.write(b"partial")
            raise OSError(errno.ENOSPC, "full")

        with patch.object(monitor.os, "link", side_effect=cross_filesystem_link), \
             patch.object(monitor.shutil, "copyfileobj", side_effect=failed_copy):
            self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual(source.read_bytes(), b"complete source")
        self.assertFalse(destination.exists())
        self.assertEqual(list(destination.parent.glob(".Film (2024).mkv.plex-*")), [])
        self.assertFalse(any(kwargs.get("outcome") == "destination_conflict"
                             for _, _, kwargs in self.states))

        with patch.object(monitor.os, "link", side_effect=cross_filesystem_link):
            self.assertTrue(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual(destination.read_bytes(), b"complete source")
        self.assertFalse(source.exists())

    def test_cross_filesystem_final_name_race_preserves_both_files(self):
        source = self.staging / "FILM.2024.mkv"
        source.write_bytes(b"complete source")
        destination = self.library / "Movies" / "Film (2024).mkv"

        def concurrent_link(src, dst):
            if src == str(source):
                raise OSError(errno.EXDEV, "different filesystem")
            destination.write_bytes(b"independent media")
            raise FileExistsError(dst)

        with patch.object(monitor.os, "link", side_effect=concurrent_link):
            self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual(source.read_bytes(), b"complete source")
        self.assertEqual(destination.read_bytes(), b"independent media")
        self.assertEqual(list(destination.parent.glob(".Film (2024).mkv.plex-*")), [])
        self.assertEqual(len([1 for _, _, kwargs in self.states
                              if kwargs.get("outcome") == "destination_conflict"]), 1)

    def test_replaced_temporary_output_is_not_changed_or_deleted(self):
        source = self.staging / "FILM.2024.mkv"
        source.write_bytes(b"original")
        destination = self.library / "Movies" / "Film (2024).mkv"

        def cross_filesystem_link(src, dst):
            raise OSError(errno.EXDEV, "different filesystem")

        def replace_temporary(src, dst):
            dst.write(b"original")
            Path(dst.name).unlink()
            Path(dst.name).write_bytes(b"independent media")

        with patch.object(monitor.os, "link", side_effect=cross_filesystem_link), \
             patch.object(monitor.shutil, "copyfileobj", side_effect=replace_temporary):
            self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual(source.read_bytes(), b"original")
        self.assertFalse(destination.exists())
        temporary = list(destination.parent.glob(".Film (2024).mkv.plex-*"))
        self.assertEqual(len(temporary), 1)
        self.assertEqual(temporary[0].read_bytes(), b"independent media")

    def test_cross_filesystem_copy_preserves_source_permissions(self):
        source = self.staging / "FILM.2024.mkv"
        source.write_bytes(b"media")
        source.chmod(0o640)
        destination = self.library / "Movies" / "Film (2024).mkv"
        real_link = monitor.os.link

        def cross_filesystem_link(src, dst):
            if src == str(source):
                raise OSError(errno.EXDEV, "different filesystem")
            return real_link(src, dst)

        with patch.object(monitor.os, "link", side_effect=cross_filesystem_link):
            self.assertTrue(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual(destination.read_bytes(), b"media")
        self.assertEqual(stat.S_IMODE(destination.stat().st_mode), 0o640)
        self.assertFalse(source.exists())

    def test_replacement_during_source_retirement_is_preserved(self):
        source = self.staging / "FILM.2024.mkv"
        source.write_bytes(b"original")
        destination = self.library / "Movies" / "Film (2024).mkv"
        real_rename = monitor.os.rename

        def replace_before_rename(src, dst):
            if src == str(source):
                source.unlink()
                source.write_bytes(b"replacement")
            return real_rename(src, dst)

        with patch.object(monitor.os, "rename", side_effect=replace_before_rename), \
             patch.object(monitor, "quarantine_item") as quarantine:
            self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual(destination.read_bytes(), b"original")
        self.assertEqual(source.read_bytes(), b"replacement")
        quarantine.assert_not_called()
        self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual(len([1 for _, _, kwargs in self.states
                              if kwargs.get("outcome") == "destination_conflict"]), 1)

    def test_unlink_denied_preserves_both_paths_without_false_conflict(self):
        source = self.staging / "FILM.2024.mkv"
        source.write_bytes(b"original")
        destination = self.library / "Movies" / "Film (2024).mkv"
        real_unlink = monitor.os.unlink

        def deny_held_unlink(path, *args, **kwargs):
            if str(path).endswith('/held'):
                raise PermissionError('unlink denied')
            return real_unlink(path, *args, **kwargs)

        with patch.object(monitor.os, "unlink", side_effect=deny_held_unlink):
            self.assertTrue(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual(source.read_bytes(), b"original")
        self.assertEqual(destination.read_bytes(), b"original")
        self.assertTrue(monitor._same_file(str(source), str(destination)))
        self.assertEqual(len([1 for _, _, kwargs in self.states
                              if kwargs.get("outcome") == "placement_source_retained"]), 1)
        self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertFalse(any(kwargs.get("outcome") == "destination_conflict"
                             for _, _, kwargs in self.states))
        self.assertEqual(len([1 for _, state, kwargs in self.states
                              if state == "failed" and kwargs.get("outcome") == "placement_source_retained"]), 1)

    def test_cross_filesystem_unlink_denied_uses_placement_receipt(self):
        source = self.staging / "FILM.2024.mkv"
        source.write_bytes(b"original")
        destination = self.library / "Movies" / "Film (2024).mkv"
        real_link, real_unlink = monitor.os.link, monitor.os.unlink

        def cross_filesystem_link(src, dst):
            if src == str(source):
                raise OSError(errno.EXDEV, "different filesystem")
            return real_link(src, dst)

        def deny_held_unlink(path, *args, **kwargs):
            if str(path).endswith('/held'):
                raise PermissionError('unlink denied')
            return real_unlink(path, *args, **kwargs)

        with patch.object(monitor.os, "link", side_effect=cross_filesystem_link), \
             patch.object(monitor.os, "unlink", side_effect=deny_held_unlink):
            self.assertTrue(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertEqual(source.read_bytes(), b"original")
        self.assertEqual(destination.read_bytes(), b"original")
        self.assertFalse(monitor._same_file(str(source), str(destination)))
        self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertFalse(any(kwargs.get("outcome") == "destination_conflict"
                             for _, _, kwargs in self.states))
        self.assertEqual(len([1 for _, state, kwargs in self.states
                              if state == "failed" and kwargs.get("outcome") == "placement_source_retained"]), 1)

    def test_tracking_failure_does_not_move_or_quarantine(self):
        source = self.staging / "FILM.2024.mkv"
        source.write_bytes(b"media")
        with patch.object(monitor.plex_service, "record_file_state", side_effect=RuntimeError("db down")):
            with patch.object(monitor, "quarantine_item") as quarantine:
                self.assertFalse(monitor.get_new_downloads(str(self.staging), str(self.library), "Movies"))
        self.assertTrue(source.exists())
        quarantine.assert_not_called()


class PlexMonitorHealthLoopTests(unittest.TestCase):
    def _run_one_poll(self, updates):
        plex = MagicMock()
        with patch.object(monitor, 'load_application_config', return_value={
                'Plex Monitor': {'download_dir': '/staging', 'media_dir': '/media',
                                 'baseurl': 'http://localhost', 'plextoken': 'test'}}), \
             patch.object(monitor, 'PlexServer', return_value=plex), \
             patch.object(monitor.plex_service, 'recover_processing_files'), \
             patch.object(monitor.plex_service, 'refresh_link_inventory'), \
             patch.object(monitor.plex_service, 'retire_missing_destination_conflicts'), \
             patch.object(monitor, 'get_new_downloads', side_effect=updates), \
             patch.object(monitor.threading, 'Thread'), \
             patch.object(monitor, '_observe') as observe, \
             patch.object(monitor.time, 'sleep', side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                monitor.main()
        return plex, observe

    def test_idle_poll_does_not_count_library_scan(self):
        plex, observe = self._run_one_poll([False, False])
        plex.library.section.return_value.update.assert_not_called()
        observe.assert_called_once_with(poll_completed=True, library_scans=0,
                                        failure_kind=None)

    def test_successful_updates_count_only_completed_library_scans(self):
        plex, observe = self._run_one_poll([True, True])
        self.assertEqual(plex.library.section.return_value.update.call_count, 2)
        observe.assert_called_once_with(poll_completed=True, library_scans=2,
                                        failure_kind=None)

    def test_library_update_failure_is_recorded_without_successful_poll(self):
        plex = MagicMock()
        plex.library.section.return_value.update.side_effect = RuntimeError('scan failed')
        with patch.object(monitor, 'load_application_config', return_value={
                'Plex Monitor': {'download_dir': '/staging', 'media_dir': '/media',
                                 'baseurl': 'http://localhost', 'plextoken': 'test'}}), \
             patch.object(monitor, 'PlexServer', return_value=plex), \
             patch.object(monitor.plex_service, 'recover_processing_files'), \
             patch.object(monitor.plex_service, 'refresh_link_inventory'), \
             patch.object(monitor.plex_service, 'retire_missing_destination_conflicts'), \
             patch.object(monitor, 'get_new_downloads', return_value=True), \
             patch.object(monitor.threading, 'Thread'), \
             patch.object(monitor, '_observe') as observe:
            with self.assertRaises(RuntimeError):
                monitor.main()
        observe.assert_called_once_with(library_scans=0, failure_kind='scan')

    def test_heartbeat_continues_during_active_poll_and_stops_with_worker(self):
        worker = MagicMock()
        worker.is_alive.side_effect = [True, False]
        stop = MagicMock()
        stop.wait.return_value = False
        with patch.object(monitor, '_observe') as observe:
            monitor._heartbeat_while_worker_runs(worker, stop)
        observe.assert_called_once_with()
        self.assertEqual(stop.wait.call_count, 2)


if __name__ == "__main__":
    unittest.main()
