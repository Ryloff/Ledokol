import json
import unittest
from unittest.mock import Mock, patch

from app import Question, ask
from chat import ChatTurn, use_chat
from giga import GigaChat, GigaChatError


class RoutingTests(unittest.TestCase):
    def test_auto_routes_ordinary_questions_to_chat(self):
        examples = ("Привет!", "Объясни средний чек на примере", "Что такое выручка?",
                    "Придумай идеи для промо магазина", "А приведи ещё один пример")
        for question in examples:
            with self.subTest(question=question):
                self.assertTrue(use_chat(question, "auto"))

    def test_reports_keep_database_route(self):
        examples = ("Выручка за ноябрь", "Маржа за ноябрь", "Как увеличить продажи?",
                    "Почему падают продажи", "Количество заказов в Москве")
        for question in examples:
            with self.subTest(question=question):
                self.assertFalse(use_chat(question, "auto"))

    def test_mode_override_and_metric_selection(self):
        self.assertTrue(use_chat("Выручка за ноябрь", "chat"))
        self.assertFalse(use_chat("Объясни на примере", "report"))
        self.assertFalse(use_chat("Продажи за ноябрь", "auto", "revenue"))

    def test_ordinary_chat_does_not_read_database(self):
        client = Mock()
        client.chat.return_value = "Давай разберём на примере."
        with patch("app.load_client", return_value=client), patch("app.data_date") as data_date:
            result = ask(Question(question="Привет!"))
        self.assertEqual((result["type"], result["parser"]), ("chat", "gigachat"))
        data_date.assert_not_called()

    def test_provider_error_is_reported_as_chat(self):
        client = Mock()
        client.chat.side_effect = GigaChatError("GigaChat недоступен.")
        with patch("app.load_client", return_value=client):
            result = ask(Question(question="Объясни, что такое Docker"))
        self.assertEqual((result["type"], result["parser"]), ("chat", "local"))
        self.assertIn("недоступен", result["text"])

    def test_provider_request_reuses_conversation_context(self):
        client = GigaChat("mock-key", "GIGACHAT_API_PERS", "GigaChat-2", budget=Mock())
        client._post = Mock(side_effect=[
            {"access_token": "mock-token"},
            {"choices": [{"message": {"content": "Вот ещё пример."}}]},
        ])
        turns = [ChatTurn(question="Объясни средний чек", answer="Это выручка на заказ.")]
        self.assertEqual(client.chat("А теперь пример", turns), "Вот ещё пример.")
        payload = json.loads(client._post.call_args.args[2])
        self.assertEqual(payload["response_format"], {"type": "text"})
        self.assertEqual(payload["messages"][1:], [
            {"role": "user", "content": "Объясни средний чек"},
            {"role": "assistant", "content": "Это выручка на заказ."},
            {"role": "user", "content": "А теперь пример"},
        ])
