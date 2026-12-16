"""HTTP smoke tests against a disposable Compose database."""
import json
import os
import socket
import subprocess
import sys
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


@unittest.skipUnless(os.environ.get("BI_RUN_HTTP_TESTS") == "1", "Requires disposable Compose database")
class HttpIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        cls.base = f"http://127.0.0.1:{port}"
        cls.server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        cls.addClassCleanup(cls.stop_server)
        for _ in range(120):
            if cls.server.poll() is not None:
                raise RuntimeError("API server exited before becoming ready")
            try:
                with urlopen(cls.base + "/api/health", timeout=1) as response:
                    if response.status == 200:
                        return
            except (URLError, TimeoutError):
                time.sleep(0.5)
        raise RuntimeError("API server did not become ready")

    @classmethod
    def stop_server(cls):
        cls.server.terminate()
        try:
            cls.server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.server.kill()
            cls.server.wait()

    def request(self, path, body=None):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = Request(self.base + path, data=data, headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=30) as response:
            return json.load(response)

    def test_health_catalog_and_vector_search(self):
        self.assertIsInstance(self.request("/api/health"), dict)
        self.assertTrue(self.request("/api/catalog"))
        from urllib.parse import quote
        result = self.request("/api/metrics/search?q=" + quote("средняя сумма покупки"))
        self.assertIn("avg_check", [row["id"] for row in result["candidates"]])

    def test_financial_questions_use_database(self):
        for question in ("Выручка за ноябрь 2026", "Средний чек за ноябрь 2026",
                         "Какая неделя была самая прибыльная за 2026 год?"):
            with self.subTest(question=question):
                result = self.request("/api/ask", {"question": question, "mode": "report"})
                self.assertEqual(result["type"], "answer")
                self.assertTrue(result.get("explain"))

    def test_invalid_input_is_rejected(self):
        for body in ({"question": ""}, {"question": "x" * 10000}):
            with self.subTest(length=len(body["question"])):
                with self.assertRaises(HTTPError) as error:
                    self.request("/api/ask", body)
                self.assertEqual(error.exception.code, 422)

    def test_reports_endpoint(self):
        self.assertIsInstance(self.request("/api/reports"), list)
