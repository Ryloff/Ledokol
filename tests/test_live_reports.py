import unittest
from datetime import date, datetime, timedelta
from unittest.mock import Mock, patch

from pydantic import ValidationError

from app import Question, ask, resolve_plan
from bi import complete_periods, fill_demo_gaps, interpret, make_answer, query_for
from chat import use_chat
from diagnosis import comparison_period, diagnostic_query
from explore import follow_up
from giga import ReportIntent
from time_windows import MSK

NOW = datetime(2026, 12, 14, 0, 25, 30, tzinfo=MSK)
LATEST = NOW.date()
FIRST = date(2021, 1, 1)


def parse(question):
    return interpret(question, LATEST, now=NOW)


class ClockTests(unittest.TestCase):
    def test_last_hour_crosses_midnight_without_city_filter(self):
        plan = parse("Какая выручка была за последний час по мск?")
        self.assertEqual(plan.window, (NOW - timedelta(hours=1), NOW))
        self.assertEqual(plan.filters, {})
        self.assertEqual(plan.start, date(2026, 12, 13))
        sql, params = query_for(plan)
        self.assertIn("sold_at >= %s AND sold_at < %s", sql)
        self.assertEqual(params, list(plan.window))
        ref = comparison_period(plan, LATEST, None)
        self.assertEqual(ref, (NOW - timedelta(hours=2), plan.window[0]))
        detail, args = diagnostic_query(plan, ref)
        self.assertIn("sales.sold_at < periods.end_date", detail)
        self.assertEqual(args, [*plan.window, *ref])

    def test_city_and_timezone_are_distinct(self):
        for phrase in ("в Москве", "в МСК", "в Москве по МСК"):
            self.assertEqual(parse("Выручка за час " + phrase).filters, {"region": ["Москва"]})
        self.assertEqual(parse("Выручка за час по московскому времени").filters, {})
        self.assertEqual(parse("Выручка в Казани за час по МСК").filters, {"region": ["Казань"]})

    def test_previous_hour_vs_last_sixty_minutes(self):
        start = NOW.replace(minute=0, second=0)
        self.assertEqual(parse("Выручка за прошлый час").window, (start - timedelta(hours=1), start))
        self.assertEqual(parse("Средний чек за текущий час").window, (start, NOW))
        for text, minutes in [("последние 15 минут", 15), ("полчаса", 30), ("60 минут", 60),
                              ("два часа", 120), ("последние сутки", 1440)]:
            self.assertEqual(parse("Выручка за " + text).window, (NOW - timedelta(minutes=minutes), NOW))

    def test_ambiguous_sales_ask_for_metric_and_retain_window(self):
        text = "Сколько продали за последний час?"
        self.assertFalse(use_chat(text, "auto"))
        client = Mock()
        answer, _, _ = resolve_plan(text, LATEST, None, client)
        self.assertEqual(answer["reason"], "metric")
        client.interpret.assert_not_called()
        self.assertEqual(interpret(text, LATEST, "revenue", now=NOW).window, (NOW - timedelta(hours=1), NOW))

    @patch("bi.DEMO", True)
    def test_minute_chart_fills_empty_slots_only_for_additive_metrics(self):
        rows = [(datetime(2026, 12, 14, 0, 25), 3)]
        filled = fill_demo_gaps(parse("Выручка по минутам за 5 минут"), rows, NOW)
        self.assertEqual(len(filled), 6)
        self.assertEqual(sum(row[1] for row in filled), 3)
        self.assertEqual(fill_demo_gaps(parse("Средний чек по минутам за 5 минут"), rows, NOW), rows)

    def test_fixed_times_and_serialization(self):
        plan = parse("Выручка вчера с 23:30 до 00:25 по МСК")
        self.assertEqual(plan.window[1], NOW.replace(second=0))
        self.assertEqual(plan.window[1] - plan.window[0], timedelta(minutes=55))
        encoded = ReportIntent.from_plan(plan).model_dump_json()
        self.assertEqual(ReportIntent.model_validate_json(encoded).to_plan(LATEST), plan)
        self.assertIsNone(follow_up("А за ноябрь?", plan, LATEST).window)
        self.assertEqual(follow_up("А по минутам?", plan, LATEST).window, plan.window)

    def test_reject_invalid_ambiguous_time_instead_of_defaulting(self):
        for period in ("за 0 минут", "с 27:00 до 29:00", "за 2000 часов", "за час по UTC", "в 14:30"):
            self.assertEqual(parse("Выручка " + period)["reason"], "period", period)

    def test_partial_hour_drill_respects_parent_window(self):
        plan = parse("Выручка по часам за последний час")
        rows = [(datetime(2026, 12, 13, 23), 11), (datetime(2026, 12, 14), 12)]
        chart = make_answer(plan, LATEST, rows, "", [])["chart"]
        self.assertEqual(chart["partial"], [True, True])
        first, last = chart["targets"]
        self.assertEqual(first["from_time"], plan.window[0].isoformat())
        self.assertEqual(last["until_time"], NOW.isoformat())
        self.assertEqual(first["until_time"], last["from_time"])


class RankingTests(unittest.TestCase):
    def test_superlative_is_a_database_question(self):
        question = "Какая неделя была самая прибыльная"
        self.assertFalse(use_chat(question, "auto"))
        with patch("app.data_date", return_value=LATEST), patch("app.report_for") as report, patch("app.chat_answer") as chat:
            ask(Question(question=question))
            plan = report.call_args.args[1]
            chat.assert_not_called()
        self.assertEqual((plan.metric, plan.dimension, plan.rank), ("gross_profit", "week", "desc"))
        plan = complete_periods(plan, FIRST, LATEST, NOW)
        self.assertEqual((plan.start, plan.end), (date(2021, 1, 4), date(2026, 12, 13)))
        sql, params = query_for(plan)
        self.assertIn("SUM(amount - cost)", sql)
        self.assertIn("ORDER BY value DESC", sql)
        self.assertEqual(params[-1], 5)

    def test_winner_is_verifiable_and_clickable(self):
        plan = parse("Какая самая прибыльная неделя ноября 2026?")
        rows = [(date(2026, 11, 2), 300, 900, 600, 5), (date(2026, 11, 9), 280, 800, 520, 3)]
        report = make_answer(plan, LATEST, rows, "", [])
        self.assertIn("300 ₽", report["text"])
        self.assertEqual(report["chart"]["leader"]["gap"], 20)
        self.assertEqual(report["chart"]["targets"][0], dict(start="2026-11-02", end="2026-11-08"))

    def test_ascending_ranking_and_missing_data(self):
        plan = parse("Какой месяц худший по выручке в 2025 году?")
        self.assertIn("ORDER BY value ASC", query_for(plan)[0])
        self.assertEqual(parse("Какая неделя лучшая по чистой прибыли?")["reason"], "data")
        self.assertTrue(use_chat("Что такое валовая прибыль?", "auto"))

    def test_order_filters_apply_to_overview_as_well(self):
        plan = parse("Количество заказов от 1000 до 5 000 рублей в выходные за ноябрь")
        for sql, params in (query_for(plan), diagnostic_query(plan, comparison_period(plan, LATEST, None))):
            self.assertIn("amount >= %s", sql)
            self.assertIn("amount <= %s", sql)
            self.assertIn("ISODOW", sql)
            self.assertEqual(params[-2:], [1000, 5000])

    def test_multiple_measures_and_dimensions(self):
        plan = parse("Выручка и средний чек по регионам и категориям за ноябрь")
        self.assertEqual((plan.metric, plan.more, plan.dimension, plan.secondary),
                         ("revenue", ("avg_check",), "region", "category"))
        self.assertEqual(ReportIntent.from_plan(plan).to_plan(LATEST), plan)
        report = make_answer(plan, LATEST, [("Казань", 1800, 900, "Одежда")], "", [])
        self.assertEqual(report["columns"][0]["values"], [900])
        self.assertEqual(report["chart"]["targets"][0], {"regions": ["Казань"], "categories": ["Одежда"]})

    def test_unasked_breakdown_is_removed(self):
        model = Mock()
        model.interpret.return_value = ReportIntent.from_plan(parse("Выручка по регионам и категориям за ноябрь"))
        plan, _, _ = resolve_plan("Сколько денег принесли продажи по городам в ноябре?", LATEST, None, model)
        self.assertEqual((plan.dimension, plan.secondary), ("region", ""))

    def test_untrusted_parameters_are_validated(self):
        payload = ReportIntent.from_plan(parse("Выручка за последний час")).model_dump()
        for overrides in ({"from_time": "2026-12-13T23:10:00"}, {"until_time": ""}, {"rank": "random"},
                          {"more": ["other"]}, {"secondary": "order_id"}, {"min_amount": -1},
                          {"max_amount": 10, "min_amount": 15}, {"start": "2025-01-01"}):
            with self.assertRaises(ValidationError):
                ReportIntent.model_validate({**payload, **overrides})
