import copy
import json
import os
import unittest
from unittest.mock import patch

from metric_catalog import SEED, load_metrics, validated_metrics


class MetricCatalogTests(unittest.TestCase):
    def setUp(self):
        self.records = json.loads(SEED.read_text(encoding='utf-8'))

    def test_unapproved_formula_cannot_enter_the_query_builder(self):
        records = copy.deepcopy(self.records)
        records[0]['sql'] = 'SUM(amount) + 1'
        with self.assertRaisesRegex(ValueError, 'not been approved'):
            validated_metrics(records)

    def test_duplicate_ids_cannot_silently_replace_a_metric(self):
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            validated_metrics(self.records + [self.records[0]])

    def test_database_catalog_is_required_in_postgres_mode(self):
        with patch.dict(os.environ, {'BI_METRICS_SOURCE': 'postgres', 'BI_DATABASE_URL': 'postgresql://test'}):
            with patch('metric_catalog.psycopg.connect', side_effect=RuntimeError('offline')):
                with self.assertRaisesRegex(RuntimeError, 'offline'):
                    load_metrics()  # No silent fallback to seed data.

    def test_database_catalog_is_used_and_read_only(self):
        from unittest.mock import MagicMock
        db = MagicMock()
        db.execute.return_value.fetchall.return_value = [(r,) for r in self.records]
        context = MagicMock()
        context.__enter__.return_value = db
        with patch.dict(os.environ, {'BI_METRICS_SOURCE': 'postgres', 'BI_DATABASE_URL': 'postgresql://test'}):
            with patch('metric_catalog.psycopg.connect', return_value=context):
                result = load_metrics()
        self.assertTrue(db.read_only)
        self.assertEqual(len(result), 10)
        self.assertEqual(result['revenue'][3], 'SUM(amount)')
