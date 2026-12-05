import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from backend.models.health_models import HealthStatus
from backend.services import plex_service, service_health_service as health


NOW = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)


def assessment(worker, pending=(0, None, None), failed=(0, None), unowned=(0, None)):
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [worker, pending, unowned, failed]
    with patch.object(health, 'get_db_conn', return_value=conn), \
         patch.object(health, 'put_db_conn') as release:
        result = health.evaluate_plex_monitor_component(NOW)
    release.assert_called_once_with(conn)
    return result


def worker(*, poll_age=timedelta(seconds=30), seen_age=None, scan_count=0,
           failure_age=None, failure_kind=None):
    return (NOW - (seen_age if seen_age is not None else poll_age), NOW - poll_age, 4,
            NOW - timedelta(minutes=5) if scan_count else None, scan_count,
            NOW - failure_age if failure_age else None, failure_kind)


class PlexMonitorAssessmentTests(unittest.TestCase):
    def test_idle_worker_is_alive_without_library_updates(self):
        result = assessment(worker())
        self.assertEqual(result.status, HealthStatus.IDLE)
        self.assertEqual([item.status for item in result.dependencies],
                         [HealthStatus.HEALTHY, HealthStatus.IDLE,
                          HealthStatus.HEALTHY, HealthStatus.IDLE, HealthStatus.IDLE])

    def test_unowned_completed_receipts_remain_visible_without_paths(self):
        result = assessment(worker(), unowned=(2, NOW - timedelta(hours=3)))
        self.assertEqual(result.status, HealthStatus.DEGRADED)
        receipt = result.dependencies[-1]
        self.assertEqual(receipt.status, HealthStatus.DEGRADED)
        self.assertIn('count=2', receipt.observed)
        self.assertNotIn('/mnt/', receipt.observed)

    def test_successful_scan_count_and_recency_are_visible(self):
        result = assessment(worker(scan_count=3))
        self.assertEqual(result.status, HealthStatus.HEALTHY)
        self.assertIn('count=3', result.dependencies[1].observed)
        self.assertIn('2026-12-04', result.dependencies[1].observed)

    def test_stale_poll_is_unhealthy_even_with_past_successes(self):
        result = assessment(worker(poll_age=timedelta(minutes=4), scan_count=3))
        self.assertEqual(result.status, HealthStatus.UNHEALTHY)

    def test_long_running_poll_keeps_fresh_liveness_signal(self):
        result = assessment(worker(poll_age=timedelta(minutes=4),
                                   seen_age=timedelta(seconds=30), scan_count=3))
        self.assertEqual(result.status, HealthStatus.DEGRADED)
        self.assertEqual(result.dependencies[0].status, HealthStatus.DEGRADED)
        self.assertIn('Worker is alive', result.dependencies[0].message)

    def test_sustained_poll_stall_escalates_even_with_heartbeat(self):
        result = assessment(worker(poll_age=timedelta(hours=7),
                                   seen_age=timedelta(seconds=30), scan_count=3))
        self.assertEqual(result.status, HealthStatus.UNHEALTHY)

    def test_aged_processing_file_escalates(self):
        result = assessment(worker(), pending=(1, NOW - timedelta(hours=7),
                                               NOW - timedelta(hours=7)))
        self.assertEqual(result.status, HealthStatus.UNHEALTHY)
        self.assertEqual(result.dependencies[3].status, HealthStatus.UNHEALTHY)

    def test_old_pending_file_is_degraded_before_unhealthy_window(self):
        result = assessment(worker(), pending=(1, NOW - timedelta(hours=3), None))
        self.assertEqual(result.status, HealthStatus.DEGRADED)
        self.assertEqual(result.dependencies[3].status, HealthStatus.DEGRADED)

    def test_recent_failure_is_sanitized_and_degraded(self):
        result = assessment(worker(failure_age=timedelta(minutes=10),
                                   failure_kind='tracking'),
                            failed=(2, NOW - timedelta(minutes=20)))
        self.assertEqual(result.status, HealthStatus.DEGRADED)
        self.assertIn('files=2', result.dependencies[2].observed)
        self.assertNotIn('/', result.dependencies[2].observed)

    def test_missing_observation_is_unknown(self):
        self.assertEqual(assessment(None).status, HealthStatus.UNKNOWN)

    def test_collector_degrades_to_unknown_when_plex_read_fails(self):
        with patch.object(health, 'evaluate_unit_component') as unit, \
             patch.object(health, 'evaluate_path_component') as path, \
             patch.object(health, 'evaluate_deployment_baseline_parity_component') as baseline, \
             patch.object(health, 'evaluate_jdownloader_component') as jd, \
             patch.object(health, 'evaluate_plex_monitor_component',
                          side_effect=RuntimeError('database unavailable')):
            unit.return_value = path.return_value = baseline.return_value = jd.return_value = \
                health._component(id='other', name='Other', group=health.HealthComponentGroup.CORE,
                                  kind=health.HealthComponentKind.COMPOSITE,
                                  status=HealthStatus.HEALTHY, checked_at=NOW,
                                  message='ok')
            snapshot = health.collect_service_health_snapshot()
        component = next(item for item in snapshot.components if item.id == 'plex-monitor-worker')
        self.assertEqual(component.status, HealthStatus.UNKNOWN)
        self.assertEqual(snapshot.overall, HealthStatus.DEGRADED)


class PlexMonitorObservationTests(unittest.TestCase):
    @patch.object(plex_service, '_execute_write')
    def test_observation_is_one_bounded_write(self, write):
        plex_service.record_monitor_observation(
            poll_completed=True, library_scans=2, failure_kind='move')
        write.assert_called_once()
        sql, params = write.call_args.args
        self.assertIn('ON CONFLICT', sql)
        self.assertEqual(params[0:6], (True, 1, 2, 2, 'move', 'move'))

if __name__ == '__main__':
    unittest.main()
