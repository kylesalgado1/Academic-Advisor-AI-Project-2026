"""``GET /api/v1/health/assistant`` and the startup check, over HTTP.

The API must always answer (200) with a truthful state, and the degree
planner must keep working while the advisor is unavailable. Ollama is the
SYNTHETIC loopback stand-in of :mod:`tests.ollama_fixtures` or a closed
port; no model or network is needed.
"""

import logging
from datetime import UTC, datetime
from typing import Any, Final

from fastapi.testclient import TestClient

from academic_advisor.api.app import create_app
from academic_advisor.assistant import (
    AssistantMonitor,
    OllamaChatModel,
    OllamaClient,
)
from academic_advisor.config import Settings
from tests.advisor_fixtures import closed_port
from tests.api_fixtures import API, BASE_URL, ApiTestCase
from tests.ollama_fixtures import FakeOllama

STATUS: Final = f"{API}/health/assistant"
NOW: Final = datetime(2091, 3, 4, 5, 6, 7, tzinfo=UTC)


class AssistantStatusApiTests(ApiTestCase):
    def use(
        self, base_url: str, *, command: str | None = None, **settings: Any
    ) -> None:
        state = self.client.app.state  # type: ignore[attr-defined]
        state.assistant_monitor = AssistantMonitor.from_settings(
            Settings(ollama_base_url=base_url, **settings),
            locate=lambda name: command,
            now=lambda: NOW,
        )

    def fake(self) -> FakeOllama:
        fake = FakeOllama().start()
        self.addCleanup(fake.stop)
        return fake

    def test_an_unreachable_ollama_is_a_truthful_200_state(self) -> None:
        url = f"http://127.0.0.1:{closed_port()}"
        self.use(url)
        body = self.ok("GET", STATUS)
        self.assertEqual(body["state"], "unavailable")
        self.assertEqual(body["ollama"], "not_installed")
        self.assertEqual(body["base_url"], url)
        self.assertTrue(body["message"].startswith("AI advisor unavailable: "))
        self.assertIsNone(body["version"])
        self.assertIn("not reachable", body["detail"])
        self.assertEqual(
            body["chat_model"],
            {
                "name": "qwen3:8b",
                "state": "unknown",
                "pull_command": "ollama pull qwen3:8b",
            },
        )
        self.assertEqual(body["embedding_model"]["state"], "unknown")
        self.assertEqual(body["checked_at"], "2091-03-04T05:06:07Z")
        self.use(url, command="/usr/local/bin/ollama")
        self.assertEqual(self.ok("GET", STATUS)["ollama"], "not_running")

    def test_a_reachable_ollama_with_its_models_is_available(self) -> None:
        fake = self.fake()
        self.use(fake.base_url)
        body = self.ok("GET", STATUS)
        self.assertEqual(body["state"], "available", body["message"])
        self.assertEqual(body["ollama"], "reachable")
        self.assertEqual(body["version"], "0.0.0-synthetic")
        self.assertEqual(body["chat_model"]["state"], "installed")
        self.assertEqual(body["embedding_model"]["state"], "installed")
        self.assertIsNone(body["detail"])
        fake.installed = ["embeddinggemma"]
        missing = self.ok("GET", f"{STATUS}?refresh=true")
        self.assertEqual(missing["state"], "unavailable")
        self.assertEqual(missing["chat_model"]["state"], "missing")
        self.assertIn("ollama pull qwen3:8b", missing["message"])

    def test_answers_are_reused_unless_refreshed(self) -> None:
        fake = self.fake()
        self.use(fake.base_url)
        self.ok("GET", STATUS)
        self.ok("GET", STATUS)
        self.assertEqual(len(fake.requests), 2)
        self.ok("GET", f"{STATUS}?refresh=true")
        self.assertEqual(len(fake.requests), 4)
        # Only the two cheap questions: no model is loaded or downloaded.
        self.assertEqual(fake.paths(), {("GET", "/api/version"), ("GET", "/api/tags")})
        self.fails("GET", f"{STATUS}?refresh=maybe", status=422, code="invalid_request")

    def test_switched_off_explanations_are_reported_as_off(self) -> None:
        fake = self.fake()
        self.use(fake.base_url, explanations="off", retrieval_embeddings="off")
        body = self.ok("GET", STATUS)
        self.assertEqual((body["state"], body["ollama"]), ("off", "not_checked"))
        self.assertEqual(fake.requests, [])

    def test_the_planner_works_while_the_advisor_is_unavailable(self) -> None:
        url = f"http://127.0.0.1:{closed_port()}"
        self.use(url)
        state = self.client.app.state  # type: ignore[attr-defined]
        state.chat_model = OllamaChatModel(
            OllamaClient(url, timeout_seconds=2), "qwen3:8b"
        )
        state.embedder = None
        self.assertEqual(self.ok("GET", STATUS)["state"], "unavailable")
        before = self.statuses_json()
        preview = self.preview_course("mark_completed", "SYN 10", grade="B")
        outcome = self.confirm_course(preview)
        self.assertFalse(outcome["replayed"])
        after = self.statuses_json()
        self.assertNotEqual(after, before)
        self.assertEqual(after["SYN 10"], "counts")
        reply = self.ok(
            "POST",
            self.student_url("/advisor/messages"),
            {"message": "Why is SYN 20 locked?"},
        )
        self.assertEqual(reply["explanation"]["narrative_status"], "unavailable")
        self.assertEqual(self.statuses_json(), after)


class StartupCheckTests(ApiTestCase):
    def test_startup_checks_ollama_in_the_background_and_logs_it(self) -> None:
        fake = FakeOllama().start()
        self.addCleanup(fake.stop)
        app = create_app(
            Settings(database_path=self.path, ollama_base_url=fake.base_url),
            runtime=self.runtime,
        )
        with (
            self.assertLogs("academic_advisor.assistant", logging.INFO) as logs,
            TestClient(app, base_url=BASE_URL) as client,
        ):
            app.state.assistant_startup_check.join(timeout=10)
            body = client.get(STATUS).json()
        self.assertEqual(body["state"], "available")
        self.assertEqual(len(logs.records), 1)
        self.assertIn("The local AI advisor is available", logs.output[0])
        # The status endpoint reused the startup answer.
        self.assertEqual(len(fake.requests), 2)

    def test_a_missing_ollama_never_stops_or_delays_startup(self) -> None:
        url = f"http://127.0.0.1:{closed_port()}"
        app = create_app(
            Settings(database_path=self.path, ollama_base_url=url),
            runtime=self.runtime,
        )
        with (
            self.assertLogs("academic_advisor.assistant", logging.WARNING) as logs,
            TestClient(app, base_url=BASE_URL) as client,
        ):
            app.state.assistant_startup_check.join(timeout=10)
            self.assertEqual(client.get(f"{API}/health").status_code, 200)
            self.assertEqual(client.get(f"{API}/health/ready").status_code, 200)
            roadmap = client.get(f"{API}/students/{self.student}/roadmap")
            self.assertEqual(roadmap.status_code, 200)
        self.assertIn("AI advisor unavailable", logs.output[0])
        self.assertIn("The degree planner works without it", logs.output[0])
