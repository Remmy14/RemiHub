import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch


class PoolTimeout(TimeoutError):
    pass


class PlexRecoveryTests(unittest.TestCase):
    def test_timeout_retries_before_processing(self):
        plexapi = types.ModuleType('plexapi')
        server = types.ModuleType('plexapi.server')
        server.PlexServer = MagicMock()
        db = types.ModuleType('backend.database.database')
        db.PoolAcquisitionTimeout = PoolTimeout
        service = types.ModuleType('backend.services.plex_service')
        service.recover_processing_files = MagicMock(side_effect=[PoolTimeout(), None])
        service.refresh_link_inventory = MagicMock()
        spec = importlib.util.spec_from_file_location('isolated_plex_monitor', 'backend/tasks/plex_dl_monitor.py')
        module = importlib.util.module_from_spec(spec)
        with tempfile.TemporaryDirectory() as directory, \
             patch.dict(sys.modules, {'plexapi': plexapi, 'plexapi.server': server,
                                      'backend.database.database': db,
                                      'backend.services.plex_service': service}), \
             patch('backend.core.runtime_paths.ensure_log_directory', return_value=Path(directory)):
            spec.loader.exec_module(module)
            module.plex_service = service
            config = {'Plex Monitor': {'download_dir': '/unused', 'media_dir': '/unused',
                                       'baseurl': 'unused', 'plextoken': 'unused'}}
            with patch.object(module, 'load_application_config', return_value=config), \
                 patch.object(module, 'get_new_downloads', return_value=False) as downloads, \
                 patch.object(module.time, 'sleep', side_effect=[None, KeyboardInterrupt]):
                with self.assertRaises(KeyboardInterrupt):
                    module.main()
            self.assertEqual(service.recover_processing_files.call_count, 2)
            self.assertEqual(downloads.call_count, 2)
            service.refresh_link_inventory.assert_called_once()
            for handler in list(module.logger.handlers):
                handler.close()
                module.logger.removeHandler(handler)


if __name__ == '__main__':
    unittest.main()
