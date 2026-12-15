import unittest
from datetime import date, datetime, timedelta
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from app import Question, ask, resolve_plan
from bi import FILTERS, interpret, query_for, make_answer, complete_periods
from chat import chat_answer, use_chat
from explore import follow_up
from giga import GigaChat, RateLimited, ReportIntent
from time_windows import MSK

NOW = datetime(2026, 12, 14, 14, 2, tzinfo=MSK)
LATEST = NOW.date()


class AuditRegressionTests(unittest.TestCase):
    def test_worst_week_without_model(self):
        plan = interpret("какая худшая выручка за неделю была", LATEST, now=NOW)
        self.assertEqual((plan.dimension, plan.rank, plan.metric), ("week", "asc", "revenue"))
        self.assertTrue(plan.assumed_period)

    def test_quarter_drill_clips_to_actual_days(self):
        plan = interpret("Выручка за 2026 год по кварталам", LATEST, now=NOW)
        self.assertEqual(plan.dimension, "quarter")
        report = make_answer(plan, LATEST, [(date(2026, 10, 1), 200)], "", [])
        self.assertEqual(report["chart"]["labels"], ["4 кв. 2026"])
        self.assertEqual(report["chart"]["partial"], [True])
        self.assertEqual(report["chart"]["targets"][0]["end"], "2026-12-14")

    def test_quarter_ranking_excludes_unfinished_quarters(self):
        plan = interpret("Лучший квартал по выручке за 2026 год", LATEST, now=NOW)
        plan = complete_periods(plan, date(2026, 1, 25), LATEST, NOW)
        self.assertEqual((plan.start, plan.end), (date(2026, 4, 1), date(2026, 9, 30)))

    def test_owner_case_and_missing_owner(self):
        self.assertEqual(interpret("Заказы у Громовой", LATEST).filters, {"manager": ["Громова"]})
        self.assertEqual(interpret("Заказы у Иванова", LATEST)["reason"], "data")

    def test_top_and_extrema_are_distinct(self):
        self.assertFalse(interpret("Минимальный чек по городам", LATEST).rank)
        self.assertEqual(interpret("Топ-3 городов по минимальному чеку", LATEST).rank, "desc")
        plan = interpret("Максимальный и минимальный чек", LATEST)
        self.assertEqual((plan.metric, plan.more), ("max_order", ("min_order",)))

    def test_date_and_group_follow_up(self):
        first = interpret("Средняя сумма заказа в Москве за ноябрь 2026", LATEST)
        changed = follow_up("А теперь за май 2025 по категориям?", first, LATEST)
        self.assertEqual((changed.metric, changed.dimension, changed.start, changed.filters),
                         ("avg_check", "category", date(2025, 5, 1), {"region": ["Москва"]}))

    def test_calendar_periods(self):
        for phrase, start, end in [
            ("III квартал 2026", "2026-07-01", "2026-09-30"),
            ("IV квартал 2025", "2025-10-01", "2025-12-31"),
            ("первое полугодие 2026", "2026-01-01", "2026-06-30"),
            ("2 полугодие 2025", "2025-07-01", "2025-12-31"),
            ("с начала месяца", "2026-12-01", "2026-12-14"),
            ("с начала квартала", "2026-10-01", "2026-12-14"),
        ]:
            with self.subTest(phrase=phrase):
                plan = interpret("Выручка " + phrase, LATEST, now=NOW)
                self.assertEqual((str(plan.start), str(plan.end)), (start, end))

    def test_quarter_hour_is_not_a_second_window(self):
        for step in ("по 15 минут", "каждые 15 минут", "с шагом в 15 минут"):
            plan = interpret("Выручка за последний час " + step, LATEST, now=NOW)
            self.assertEqual(plan.dimension, "quarter_hour")
            self.assertEqual(plan.window, (NOW - timedelta(hours=1), NOW))

    def test_exclusion_survives_serialization(self):
        for phrase in ("без Москвы", "кроме Москвы", "исключая Москву"):
            plan = interpret("Выручка за ноябрь 2026 " + phrase, LATEST)
            restored = ReportIntent.from_plan(plan).to_plan(LATEST)
            self.assertEqual(set(restored.filters["region"]), set(FILTERS["region"]) - {"Москва"})
            sql, params = query_for(restored)
            self.assertNotIn("Казань", sql)
            self.assertIn(restored.filters["region"], params)

    def test_exclude_two_and_keep_category(self):
        plan = interpret("Выручка от электроники без Москвы и Казани", LATEST)
        self.assertEqual(set(plan.filters["region"]), set(FILTERS["region"]) - {"Москва", "Казань"})
        self.assertEqual(plan.filters["category"], ["Электроника"])

    def test_unknown_cities_are_not_totals(self):
        for phrase in ("в Самаре", "в Твери", "по Омску", "в Москве и Самаре"):
            plan, _, _ = resolve_plan("Выручка " + phrase, LATEST, None, Mock())
            self.assertEqual(plan["reason"], "data")

    def test_unsupported_metrics(self):
        for phrase in ("Сколько уникальных клиентов сделали заказы в ноябре 2026?",
                       "Сколько потратили на рекламу за ноябрь 2026?"):
            self.assertFalse(use_chat(phrase, "auto"))
            with patch("app.data_date", return_value=LATEST), patch("app.load_client", return_value=Mock()):
                reply = ask(Question(question=phrase))
            self.assertEqual(reply["reason"], "data")
            self.assertNotIn("value", reply)

    def test_chained_edits(self):
        plan = interpret("Покажи выручку по городам за ноябрь 2026", LATEST)
        october = follow_up("А теперь только за октябрь 2026", plan, LATEST)
        self.assertEqual(october.dimension, "region")
        categories = follow_up("А по категориям?", october, LATEST)
        self.assertEqual((categories.metric, categories.dimension, categories.start, categories.end),
                         ("revenue", "category", date(2026, 10, 1), date(2026, 10, 31)))

    def test_sales_requires_clarification(self):
        client = Mock()
        result, _, _ = resolve_plan("Покажи продажи за ноябрь 2026", LATEST, None, client)
        self.assertEqual(result["reason"], "metric")
        self.assertIn("revenue", [o["metric_id"] for o in result["options"]])
        client.interpret.assert_not_called()

    def test_verified_examples(self):
        result = chat_answer("Объясни разницу между выручкой и прибылью", [], None)
        self.assertIn("500 × 20 000 ₽ = **10 000 000 ₽**", result["text"])
        result = chat_answer("Как рассчитать точку безубыточности на примере магазина?", [], None)
        self.assertIn("постоянные расходы за период", result["text"])
        self.assertIn("600 штук", result["text"])

    def test_rejected_generation_releases_reservation_once(self):
        budget = Mock()
        client = GigaChat("test", "scope", "GigaChat-2", budget=budget)
        client.opener = Mock()
        client.opener.open.side_effect = HTTPError("https://example.test", 429, "limit", {}, None)
        with patch.object(client, "_access_token", return_value="token"), self.assertRaises(RateLimited):
            client.chat("Пример", [])
        budget.settle.assert_called_once_with(budget.reserve.return_value, 0)
