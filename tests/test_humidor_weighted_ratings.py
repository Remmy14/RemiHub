"""Weighted score and non-destructive schema contracts, without a database."""
from decimal import Decimal
from pathlib import Path
import unittest

from tests.test_humidor_service_offline import service


class WeightedRatingsTests(unittest.TestCase):
    def test_exact_fractional_score_and_legacy_projection(self):
        ratings = {'appearance': Decimal('8.5'), 'construction': Decimal('8'),
                   'draw': Decimal('9'), 'burn': Decimal('7.5'),
                   'flavor': Decimal('9'), 'overall_experience': Decimal('8.5')}
        self.assertEqual(service.weighted_score(ratings), Decimal('85.25'))
        self.assertEqual(service.weighted_score({key: Decimal('0') for key in ratings}), Decimal('0'))
        self.assertEqual(service.weighted_score({key: Decimal('10') for key in ratings}), Decimal('100'))
        self.assertEqual(service.present_smoke({'rating': Decimal('8.4'), 'score_100': None,
                                               'cigar_snapshot': {'brand': 'Test', 'name': 'Cigar'}})['score'], Decimal('84.0'))

    def test_migration_is_additive_and_downgrade_guard_cannot_be_dropped_early(self):
        folder = Path(__file__).parents[1] / 'backend' / 'database' / 'migrations'
        up = (folder / '0050_humidor_weighted_ratings.up.sql').read_text()
        down = (folder / '0050_humidor_weighted_ratings.down.sql').read_text()
        self.assertIn('ADD COLUMN score_100', up)
        self.assertNotIn('UPDATE public.humidor_smokes', up)
        self.assertNotIn('DO $$', up + down)
        self.assertIn('LOCK TABLE public.humidor_smokes IN ACCESS EXCLUSIVE MODE', down)
        self.assertIn('CHECK (score_100 IS NULL)', down)
        self.assertNotIn('DROP CONSTRAINT humidor_smokes_no_weighted_scores_on_downgrade', down)
        self.assertLess(down.index('CHECK (score_100 IS NULL)'), down.index('DROP COLUMN score_100'))


if __name__ == '__main__':
    unittest.main()
