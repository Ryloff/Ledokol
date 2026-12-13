import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import Mock

from app import resolve_plan
from bi import interpret, make_answer, period, query_for
from chat import use_chat
from giga import ReportIntent

LATEST = date(2026, 12, 10)
TODAY = date(2026, 12, 13)


class FinancialReportTests(unittest.TestCase):
    def test_calendar_days_and_days_with_data(self):
        self.assertEqual(period("выручка за прошлые два дня", LATEST, today=TODAY),
                         (date(2026, 12, 11), date(2026, 12, 12), False))
        self.assertEqual(period("средний чек за последние 3 дня", LATEST, today=TODAY),
                         (date(2026, 12, 8), LATEST, False))
        self.assertEqual(period("выручка два дня назад", LATEST, today=TODAY),
                         (date(2026, 12, 11), date(2026, 12, 11), False))

    def test_calendar_weeks_are_ordered_and_partial_week_is_labeled(self):
        plan = interpret("Выручка по неделям за последние 4 недели", LATEST)
        self.assertEqual((plan.dimension, plan.start, plan.end), ("week", date(2026, 11, 16), LATEST))
        sql, params = query_for(plan)
        self.assertIn("date_trunc('week', sale_date)", sql)
        self.assertIn("ORDER BY 1", sql)
        report = make_answer(plan, LATEST, [(date(2026, 12, 7), 1000)], sql, params)
        self.assertEqual(report["chart"]["labels"], ["07.12–10.12.2026"])
        self.assertEqual(report["chart"]["partial"], [True])

    def test_total_ignores_model_grouping_and_unsolicited_filters(self):
        client = Mock()
        client.interpret.return_value = ReportIntent(
            issue="", metric_id="revenue", dimension="month", start="2026-01-01", end="2026-12-31",
            regions=["Москва"], managers=[], categories=["Электроника"], limit=0,
        )
        plan, _, _ = resolve_plan("а суммарная выручка за 2026 год", LATEST, None, client)
        self.assertIsNone(plan.dimension)
        self.assertEqual(plan.filters, {})

    def test_report_and_financial_explanation_are_routed_separately(self):
        self.assertTrue(use_chat("Как рассчитать чистую прибыль?", "auto"))
        self.assertTrue(use_chat("Какой ROI, если вложил 100 рублей и получил 200?", "auto"))
        self.assertFalse(use_chat("Какая у нас чистая прибыль за ноябрь?", "auto"))
        result = interpret("Какая у нас чистая прибыль за ноябрь?", LATEST)
        self.assertEqual(result["reason"], "data")
        self.assertIn("операционные расходы", result["text"])

    def test_gross_margin_uses_test_cost_and_retains_decimal_places(self):
        plan = interpret("Валовая маржа за ноябрь", LATEST)
        sql, params = query_for(plan)
        self.assertIn("SUM(amount - cost)", sql)
        answer = make_answer(plan, LATEST, [(Decimal("32.55"),)], sql, params)
        self.assertEqual(answer["value"], 32.55)
        self.assertIn("32,55 %", answer["text"])

    def test_missing_recent_data_does_not_show_a_false_zero(self):
        plan = interpret("Сколько заказов с 11.12.2026 по 12.12.2026?", LATEST)
        answer = make_answer(plan, LATEST, [(0,)], "", [])
        self.assertIsNone(answer["value"])
        self.assertIn("Последняя доступная дата", answer["text"])

    def test_partial_recent_range_reports_coverage(self):
        plan = interpret("Средний чек с 10.12.2026 по 12.12.2026", LATEST)
        answer = make_answer(plan, LATEST, [(12880,)], "", [])
        self.assertIn("Запрошено по 12.12.2026", answer["explain"]["coverage"])
        self.assertIn("Учтены данные по 10.12.2026", answer["explain"]["coverage"])
