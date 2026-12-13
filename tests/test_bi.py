import unittest
from datetime import date

from bi import interpret, make_answer


class PeriodRegressionTests(unittest.TestCase):
    def setUp(self):
        self.latest = date(2026, 12, 10)

    def test_previous_quarter(self):
        plan = interpret("Выручка за прошлый квартал", self.latest)
        self.assertEqual((plan.start, plan.end), (date(2026, 7, 1), date(2026, 9, 30)))

    def test_previous_quarter_crosses_year(self):
        plan = interpret("Выручка за предыдущий квартал", date(2026, 1, 10))
        self.assertEqual((plan.start, plan.end), (date(2025, 10, 1), date(2025, 12, 31)))

    def test_previous_month(self):
        plan = interpret("Выручка за прошлый месяц", self.latest)
        self.assertEqual((plan.start, plan.end), (date(2026, 11, 1), date(2026, 11, 30)))

    def test_request_clarification_for_multiple_periods(self):
        for question in ("Выручка за ноябрь и декабрь", "Выручка за 2025 и 2026 год",
                         "Выручка за 3 и 4 квартал", "Выручка за 15 ноября"):
            with self.subTest(question=question):
                result = interpret(question, self.latest)
                self.assertEqual((result["type"], result["reason"]), ("clarify", "period"))

    def test_count_punctuation(self):
        plan = interpret("Сколько заказов за ноябрь", self.latest)
        result = make_answer(plan, self.latest, [(243,)], "", [])
        self.assertEqual(result["text"], "Количество заказов — 243 шт.")
