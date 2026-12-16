"""Run inside the Compose app after init has populated the real vector database."""
import os
import unittest
import psycopg
from metric_catalog import search_metrics


@unittest.skipUnless(os.environ.get('BI_METRICS_SOURCE') == 'postgres', 'Requires Compose pgvector catalog')
class VectorIntegrationTests(unittest.TestCase):
    def test_russian_synonyms_return_the_expected_candidates(self):
        for query, metric in [('средняя сумма покупки', 'avg_check'),
                              ('затраты на закупку проданных товаров', 'cost'),
                              ('выручка минус себестоимость', 'gross_profit')]:
            with self.subTest(query=query):
                self.assertIn(metric, [m['id'] for m in search_metrics(query)])

    def test_runtime_role_cannot_edit_the_catalog(self):
        with psycopg.connect(os.environ['BI_DATABASE_URL']) as db:
            self.assertFalse(db.execute("SELECT has_table_privilege(current_user, 'catalog.metrics', 'UPDATE')").fetchone()[0])
            self.assertTrue(db.execute("SELECT has_table_privilege(current_user, 'catalog.metrics', 'SELECT')").fetchone()[0])
