import unittest
from datetime import date
from unittest.mock import patch

from pydantic import ValidationError

from app import ExploreRequest, Question, ask, explore
from bi import drill_targets, interpret, period
from diagnosis import analysis_questions, comparison_period, verified_analysis
from explore import follow_up
from giga import ReportIntent

LATEST = date(2026, 12, 10)


class ExploreTests(unittest.TestCase):
    def setUp(self):
        self.plan = interpret("Выручка за ноябрь 2025 по регионам", LATEST)

    def test_follow_up_chain_and_reset(self):
        plan = self.plan
        for edit in ("А в Москве?", "А по неделям?", "А за октябрь?", "А теперь средний чек?"):
            plan = follow_up(edit, plan, LATEST)
        self.assertEqual((plan.dimension, plan.metric), ("week", "avg_check"))
        self.assertEqual(plan.filters, {"region": ["Москва"]})
        self.assertEqual(plan.start, date(2025, 10, 1))
        self.assertEqual(follow_up("только СПБ", plan, LATEST).filters, {"region": ["Санкт-Петербург"]})
        self.assertEqual(follow_up("без фильтров", plan, LATEST).filters, {})
        self.assertIsNone(follow_up("Итого", plan, LATEST).dimension)

    def test_standalone_questions_do_not_inherit_filters(self):
        for question in ("Что такое средний чек?", "Выручка в Москве", "А почему упали продажи?", "Заказы за ноябрь"):
            self.assertIsNone(follow_up(question, self.plan, LATEST))

    def test_short_edit_and_drill_skip_gigachat(self):
        intent = ReportIntent.from_plan(self.plan)
        with patch("app.data_date", return_value=LATEST), patch("app.report_for") as report, patch("app.load_client") as load:
            ask(Question(question="А по категориям?", previous_plan=intent))
            self.assertEqual(report.call_args.args[1].dimension, "category")
            ask(Question(question="А почему?", previous_plan=intent, prefer_local=True))
            self.assertTrue(report.call_args.kwargs["detailed"])
            self.assertEqual(report.call_args.args[1], self.plan)
            explore(ExploreRequest(plan=intent))
            self.assertEqual(report.call_args.args[1], self.plan)
            load.assert_not_called()

    def test_only_validated_plans_can_be_explored(self):
        body = ReportIntent.from_plan(self.plan).model_dump()
        for change in ({"regions": ["Неизвестный"]}, {"dimension": "unknown"}, {"start": "0001-01-01"},
                       {"end": "2025-01-01"}, {"limit": -5}, {"metric_id": "custom"}):
            with self.assertRaises(ValidationError):
                ExploreRequest(plan={**body, **change})

    def test_group_and_clipped_week_drill(self):
        self.assertEqual(list(drill_targets(self.plan, [("Казань", 20)])), [{"regions": ["Казань"]}])
        plan = interpret("Выручка по неделям за ноябрь 2026", LATEST)
        rows = [(date(2026, 10, 26), 5), (date(2026, 11, 30), 10)]
        targets = list(drill_targets(plan, rows))
        self.assertEqual(targets[0], {"start": "2026-11-01", "end": "2026-11-01"})
        self.assertEqual(targets[1], {"start": "2026-11-30", "end": "2026-11-30"})

    def test_dated_ranges(self):
        for query, first, last in (
            ("с 1 по 10 декабря", "2026-12-01", "2026-12-10"),
            ("за 5–12 ноября 2025", "2025-11-05", "2025-11-12"),
            ("с 30 декабря по 2 января 2026", "2025-12-30", "2026-01-02"),
            ("за 02.11.2025", "2025-11-02", "2025-11-02"),
            ("за 2 ноября 2025", "2025-11-02", "2025-11-02"),
        ):
            self.assertEqual(period(query, LATEST), (date.fromisoformat(first), date.fromisoformat(last), False))
        for query in ("с 5 по 1 ноября", "за 31.02.2026", "с 29 февраля по 1 марта 2025"):
            with self.assertRaises(ValueError):
                period(query, LATEST)

    def test_comparison_order_and_shared_year(self):
        for query in ("Сравни выручку за октябрь и ноябрь 2025", "Сравни выручку за ноябрь 2025 с октябрём",
                      "Выручка за ноябрь 2025 по сравнению с октябрём"):
            current, baseline = analysis_questions(query)
            plan = interpret(current, LATEST)
            self.assertEqual(plan.start, date(2025, 11, 1))
            self.assertEqual(comparison_period(plan, LATEST, baseline), (date(2025, 10, 1), date(2025, 10, 31)))

    def test_overview_matches_postgres_rounding_and_missing_baseline(self):
        rows = [("current", 7, None, 205, 2, 5, 150)]
        overview = verified_analysis(self.plan, (date(2025, 10, 1), date(2025, 10, 31)), rows)
        facts = {f["metric"]: f for f in overview["facts"]}
        self.assertEqual(facts["avg_check"]["current"], 103)
        self.assertEqual(facts["gross_profit"]["current"], 55)
        self.assertEqual(facts["gross_margin"]["current"], 26.83)
        self.assertIsNone(facts["orders"]["delta"])

    def test_top_groups(self):
        plan = interpret("Топ-3 города по выручке за ноябрь", LATEST)
        self.assertEqual((plan.dimension, plan.limit), ("region", 3))
