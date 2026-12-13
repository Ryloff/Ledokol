import unittest
from datetime import date
from unittest.mock import Mock

from pydantic import ValidationError

from bi import interpret
from diagnosis import add_analysis, analysis_questions, comparison_period, diagnostic_query, verified_analysis
from giga import Advice, GigaChatError

LATEST = date(2026, 12, 10)
ROWS = [
    ("current", 7, None, 1500, 15, 21, 1000),
    ("previous", 7, None, 1200, 10, 14, 840),
    ("current", 3, "Москва", 1250, 12, 17, 850),
    ("previous", 3, "Москва", 900, 7, 10, 630),
    ("current", 3, "Казань", 250, 3, 4, 150),
    ("previous", 3, "Казань", 300, 3, 4, 210),
]


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.plan = interpret("Выручка за ноябрь", LATEST)
        self.reference = (date(2026, 10, 1), date(2026, 10, 31))

    def test_explicit_comparison_and_ordinary_question(self):
        self.assertIsNone(analysis_questions("Выручка за ноябрь"))
        question, explicit = analysis_questions("Почему выручка за ноябрь ниже по сравнению с октябрём?")
        self.assertEqual(question, "почему выручка за ноябрь ниже")
        self.assertEqual(comparison_period(self.plan, LATEST, explicit), self.reference)

    def test_partial_month_compares_same_calendar_days(self):
        plan = interpret("Выручка за декабрь", LATEST)
        self.assertEqual(comparison_period(plan, LATEST, None), (date(2026, 11, 1), date(2026, 11, 10)))

    def test_explicit_baseline_requires_an_explicit_report_period(self):
        plan = interpret("Выручка", LATEST)
        with self.assertRaisesRegex(ValueError, "Укажи отчётный период"):
            comparison_period(plan, LATEST, "октябрём")

    def test_factors_sum_to_revenue_change_and_ranking_is_by_magnitude(self):
        facts = verified_analysis(self.plan, self.reference, ROWS)
        self.assertEqual(facts["facts"][0]["percent"], 25)
        self.assertEqual([item["value"] for item in facts["factors"]], [600, -300])
        self.assertEqual(facts["groups"][0]["values"], [
            {"label": "Москва", "delta": 350}, {"label": "Казань", "delta": -50},
        ])

    def test_diagnostic_filters_are_parameterized(self):
        plan = interpret("Выручка в Москве за ноябрь", LATEST)
        sql, params = diagnostic_query(plan, self.reference)
        self.assertIn("sales.region = ANY(%s)", sql)
        self.assertNotIn("Москва", sql)
        self.assertEqual(params[-1], ["Москва"])

    def test_actual_growth_and_advice_use_verified_values(self):
        client = Mock()
        client.advise.return_value = Advice(hypotheses=["Возможно, изменился состав корзины."],
                                            actions=["Проверить структуру корзины по категориям."])
        report = add_analysis(dict(question="Почему продажи упали?", chart=None),
                              self.plan, self.reference, ROWS, client)
        self.assertIn("вырос", report["text"])
        self.assertEqual(report["chart"]["values"], [1200, 1500])
        self.assertEqual(report["analysis"]["source"], "gigachat")
        self.assertIn("частично компенсировало", report["analysis"]["summary"])
        self.assertEqual(client.advise.call_args.args[1]["facts"][0]["delta"], 300)

    def test_no_data_does_not_assert_a_decline(self):
        client = Mock()
        report = add_analysis(dict(question="Почему продажи упали?", chart=None),
                              self.plan, self.reference, ROWS[:1], client)
        self.assertFalse(report["analysis"]["comparable"])
        self.assertIsNone(report["analysis"]["facts"][0]["delta"])
        client.advise.assert_not_called()

    def test_provider_failure_has_local_recommendations(self):
        client = Mock()
        client.advise.side_effect = GigaChatError("GigaChat недоступен.")
        report = add_analysis(dict(question="Как увеличить продажи?", chart=None),
                              self.plan, self.reference, ROWS, client)
        self.assertEqual(report["analysis"]["source"], "local")
        self.assertIn("недоступен", report["analysis"]["notice"])
        self.assertTrue(report["analysis"]["advice"].actions)

    def test_advice_cannot_add_unverified_numeric_claims(self):
        with self.assertRaises(ValidationError):
            Advice(hypotheses=["Трафик упал на 25 процентов."],
                   actions=["Сверить трафик из журналов кампаний."])
