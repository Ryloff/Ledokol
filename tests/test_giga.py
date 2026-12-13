import json
import time
import unittest
from datetime import date
from unittest.mock import Mock

from app import resolve_plan
from giga import AUTH_URL, CHAT_URL, GigaChat, GigaChatBudgetError, GigaChatError, ReportIntent
from quota import TokenBudgetUnavailable, TokenLimitReached

LATEST = date(2026, 12, 10)
QUESTION = "Сколько денег принесли продажи по городам в ноябре?"
NOVEMBER = {
    "issue": "", "metric_id": "revenue", "dimension": "region", "start": "2026-11-01", "end": "2026-11-30",
    "regions": [], "categories": [], "managers": [], "limit": 0,
}


def chat_response(intent):
    return {"choices": [{"message": {"content": json.dumps(intent)}}]}


class GigaChatTests(unittest.TestCase):
    def setUp(self):
        self.budget = Mock()
        self.client = GigaChat("mock-authorization-key", "GIGACHAT_API_PERS", "GigaChat-2", budget=self.budget)

    def test_oauth_structured_output_and_token_reuse(self):
        response = chat_response(NOVEMBER)
        self.client._post = Mock(side_effect=[
            {"access_token": "mock-access-token", "expires_at": int((time.time() + 1800) * 1000)},
            response, response,
        ])
        for _ in range(2):
            plan, parser, notice = resolve_plan(QUESTION, LATEST, None, self.client)
            self.assertEqual((plan.metric, plan.dimension, parser, notice), ("revenue", "region", "gigachat", None))
        oauth, chat, repeated_chat = [call.args for call in self.client._post.call_args_list]
        self.assertEqual([oauth[0], chat[0], repeated_chat[0]], [AUTH_URL, CHAT_URL, CHAT_URL])
        self.assertEqual(oauth[1]["Authorization"], "Basic mock-authorization-key")
        self.assertEqual(oauth[2], b"scope=GIGACHAT_API_PERS")
        self.assertEqual(chat[1]["Authorization"], "Bearer mock-access-token")
        body = json.loads(chat[2])
        self.assertEqual(body["model"], "GigaChat-2")
        self.assertEqual(body["response_format"]["type"], "json_schema")
        self.assertEqual(json.loads(body["messages"][1]["content"])["question"], QUESTION)

    def test_invalid_plan_falls_back_to_local_parser(self):
        self.client._post = Mock(side_effect=[
            {"access_token": "mock-access-token"},
            chat_response({**NOVEMBER, "regions": ["Неизвестный регион"]}),
        ])
        plan, parser, notice = resolve_plan("Выручка за ноябрь", LATEST, None, self.client)
        self.assertEqual((plan.metric, parser), ("revenue", "local"))
        self.assertIn("не прошёл проверку", notice)

    def test_explicit_period_ambiguity_is_preserved(self):
        self.client._post = Mock()
        plan, parser, _ = resolve_plan("Выручка за ноябрь и декабрь", LATEST, "revenue", self.client)
        self.assertEqual((plan["reason"], parser), ("period", "local"))
        self.client._post.assert_not_called()

    def test_missing_authorization_response_does_not_expose_key(self):
        self.client._post = Mock(return_value={})
        with self.assertRaisesRegex(GigaChatError, "не вернул токен"):
            self.client.interpret(QUESTION, LATEST)

    def test_serialized_plan_can_be_restored_to_the_same_dates(self):
        plan, _, _ = resolve_plan("Выручка", LATEST, None, None)
        intent = ReportIntent.from_plan(plan).model_dump()
        restored = ReportIntent.model_validate(intent).to_plan(date(2026, 12, 17))
        self.assertEqual((restored.start, restored.end), (plan.start, plan.end))

    def test_limit_stops_generation_before_any_provider_request(self):
        self.client._post = Mock()
        for error in (TokenLimitReached, TokenBudgetUnavailable):
            with self.subTest(error=error):
                self.budget.reserve.side_effect = error
                with self.assertRaises(GigaChatBudgetError):
                    self.client.chat("Привет", [])
        self.client._post.assert_not_called()

    def test_provider_usage_is_recorded_even_if_the_response_has_no_text(self):
        self.client._post = Mock(side_effect=[
            {"access_token": "mock-access-token"}, {"usage": {"total_tokens": 912}, "choices": []},
        ])
        with self.assertRaises(GigaChatError):
            self.client.chat("Привет", [])
        reservation = self.budget.reserve.return_value
        self.budget.reserve.assert_called_once_with(130_200)
        self.budget.settle.assert_called_once_with(reservation, 912)

    def test_generation_timeout_keeps_reservation(self):
        self.client._post = Mock(side_effect=[
            {"access_token": "mock-access-token"}, GigaChatError("Timeout"),
        ])
        with self.assertRaises(GigaChatError):
            self.client.chat("Привет", [])
        self.budget.settle.assert_not_called()
