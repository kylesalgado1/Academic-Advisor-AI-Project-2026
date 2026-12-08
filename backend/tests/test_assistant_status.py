"""The local AI advisor's availability check (``assistant.status``).

No Ollama, model, or network is needed: answers come from a scripted
transport, or from the SYNTHETIC loopback stand-in of
:mod:`tests.ollama_fixtures`. Covered: normal, empty, malformed, error,
timeout, model-missing, not running, not installed, switched off, an
unexpected failure, caching, and the startup check on a background thread.
"""

import logging
import threading
import unittest
from datetime import UTC, datetime
from typing import Final

from academic_advisor.assistant import (
    AssistantMonitor,
    AssistantState,
    AssistantStatus,
    ModelState,
    OllamaClient,
    OllamaError,
    OllamaErrorKind,
    OllamaState,
    OllamaTransport,
    check_assistant,
)
from academic_advisor.assistant.status import log_status
from academic_advisor.config import Settings
from tests.advisor_fixtures import closed_port
from tests.ollama_fixtures import (
    VERSION,
    FakeOllama,
    RouteTransport,
    json_response,
    tags,
)

URL: Final = "http://127.0.0.1:11434"
NOW: Final = datetime(2091, 1, 2, 3, 4, 5, tzinfo=UTC)
TAGS_PATH: Final = ("GET", "/api/tags")
VERSION_PATH: Final = ("GET", "/api/version")


def check(
    transport: OllamaTransport,
    *,
    command: str | None = None,
    chat: bool = True,
    embeddings: bool = True,
) -> AssistantStatus:
    return check_assistant(
        OllamaClient(URL, timeout_seconds=3.0, transport=transport),
        base_url=URL,
        chat_model="qwen3:8b",
        embedding_model="embeddinggemma",
        chat_enabled=chat,
        embeddings_enabled=embeddings,
        locate=lambda name: command if name == "ollama" else None,
        now=lambda: NOW,
    )


def answering(*models: str) -> RouteTransport:
    return RouteTransport({VERSION_PATH: VERSION, TAGS_PATH: tags(*models)})


def failing(error: BaseException) -> RouteTransport:
    return RouteTransport({VERSION_PATH: error, TAGS_PATH: error})


class CheckTests(unittest.TestCase):
    def test_available_when_ollama_answers_with_the_chat_model(self) -> None:
        transport = answering("qwen3:8b", "embeddinggemma:latest")
        status = check(transport)
        self.assertIs(status.state, AssistantState.AVAILABLE)
        self.assertIs(status.ollama, OllamaState.REACHABLE)
        self.assertEqual(status.version, "0.0.0-synthetic")
        self.assertIs(status.chat_model.state, ModelState.INSTALLED)
        self.assertIs(status.embedding_model.state, ModelState.INSTALLED)
        self.assertIsNone(status.detail)
        self.assertEqual(status.checked_at, NOW)
        self.assertEqual(
            status.message,
            "The local AI advisor is available: Ollama 0.0.0-synthetic at "
            "http://127.0.0.1:11434 has the chat model qwen3:8b. The embedding "
            "model embeddinggemma is installed for catalog-text search.",
        )
        # Two cheap questions: nothing is generated, loaded, or downloaded.
        self.assertEqual(transport.paths(), [VERSION_PATH, TAGS_PATH])
        self.assertEqual({r.timeout_seconds for r in transport.requests}, {3.0})

    def test_a_missing_model_is_named_with_its_pull_command(self) -> None:
        no_chat = check(answering("embeddinggemma:latest"))
        self.assertIs(no_chat.state, AssistantState.UNAVAILABLE)
        self.assertIs(no_chat.ollama, OllamaState.REACHABLE)
        self.assertIs(no_chat.chat_model.state, ModelState.MISSING)
        self.assertEqual(no_chat.chat_model.pull_command, "ollama pull qwen3:8b")
        self.assertIn("the chat model qwen3:8b is not installed", no_chat.message)
        self.assertIn("'ollama pull qwen3:8b'", no_chat.message)

        no_embed = check(answering("qwen3:8b"))
        self.assertIs(no_embed.state, AssistantState.AVAILABLE)
        self.assertIs(no_embed.embedding_model.state, ModelState.MISSING)
        self.assertIn("keyword search only", no_embed.message)
        self.assertIn("'ollama pull embeddinggemma'", no_embed.message)

    def test_an_empty_model_list_means_both_models_are_missing(self) -> None:
        status = check(answering())
        self.assertIs(status.state, AssistantState.UNAVAILABLE)
        self.assertEqual(
            (status.chat_model.state, status.embedding_model.state),
            (ModelState.MISSING, ModelState.MISSING),
        )

    def test_default_tags_match_like_ollama(self) -> None:
        status = check(answering("qwen3:8b", "embeddinggemma"))
        self.assertIs(status.embedding_model.state, ModelState.INSTALLED)
        other_tag = check(answering("qwen3:4b", "embeddinggemma:latest"))
        self.assertIs(other_tag.chat_model.state, ModelState.MISSING)

    def test_not_running_and_not_installed_are_told_apart(self) -> None:
        refused = OllamaError(OllamaErrorKind.UNAVAILABLE, "SYNTHETIC: refused")
        running = check(failing(refused), command="/opt/synthetic/bin/ollama")
        self.assertIs(running.state, AssistantState.UNAVAILABLE)
        self.assertIs(running.ollama, OllamaState.NOT_RUNNING)
        self.assertIn("installed but nothing answers", running.message)
        self.assertIn("'ollama serve'", running.message)
        self.assertNotIn("/opt/synthetic", running.message)
        self.assertEqual(running.detail, "SYNTHETIC: refused")

        absent = check(failing(refused), command=None)
        self.assertIs(absent.ollama, OllamaState.NOT_INSTALLED)
        self.assertIn("does not appear to be installed", absent.message)
        self.assertIn("https://ollama.com/download", absent.message)
        for status in (running, absent):
            self.assertIsNone(status.version)
            self.assertIs(status.chat_model.state, ModelState.UNKNOWN)
            self.assertIs(status.embedding_model.state, ModelState.UNKNOWN)

    def test_timeouts_errors_and_malformed_answers_are_states(self) -> None:
        cases: list[tuple[RouteTransport, OllamaState, str]] = [
            (
                failing(OllamaError(OllamaErrorKind.TIMEOUT, "slow")),
                OllamaState.TIMEOUT,
                "did not answer within 3 seconds",
            ),
            (
                RouteTransport(
                    {VERSION_PATH: json_response({"error": "SYNTHETIC: busy"}, 500)}
                ),
                OllamaState.SERVICE_ERROR,
                "SYNTHETIC: busy",
            ),
            (
                RouteTransport(
                    {VERSION_PATH: json_response({"error": "page not found"}, 404)}
                ),
                OllamaState.SERVICE_ERROR,
                "HTTP 404",
            ),
            (
                RouteTransport({VERSION_PATH: json_response("<html>", 200)}),
                OllamaState.INVALID_RESPONSE,
                "does not answer like Ollama",
            ),
            (
                RouteTransport({VERSION_PATH: json_response({"name": "other"})}),
                OllamaState.INVALID_RESPONSE,
                "check OLLAMA_BASE_URL",
            ),
            (
                RouteTransport(
                    {VERSION_PATH: VERSION, TAGS_PATH: json_response({"models": 3})}
                ),
                OllamaState.INVALID_RESPONSE,
                "does not answer like Ollama",
            ),
        ]
        for transport, state, text in cases:
            with self.subTest(state=state, text=text):
                status = check(transport, command="/usr/bin/ollama")
                self.assertIs(status.state, AssistantState.UNAVAILABLE)
                self.assertIs(status.ollama, state)
                self.assertIn(text, status.message + " " + (status.detail or ""))
                self.assertIsNotNone(status.detail)
                self.assertTrue(status.message.startswith("AI advisor unavailable: "))

    def test_an_unexpected_failure_never_escapes(self) -> None:
        with self.assertLogs("academic_advisor.assistant", logging.ERROR) as logs:
            status = check(failing(RuntimeError("SYNTHETIC bug")))
        self.assertIs(status.state, AssistantState.UNAVAILABLE)
        self.assertIs(status.ollama, OllamaState.SERVICE_ERROR)
        self.assertEqual(
            status.detail, "The status check failed unexpectedly (RuntimeError)."
        )
        self.assertIn("failed unexpectedly", logs.output[0])

    def test_switched_off_features_are_not_contacted(self) -> None:
        silent = RouteTransport({})
        off = check(silent, chat=False, embeddings=False)
        self.assertIs(off.state, AssistantState.OFF)
        self.assertIs(off.ollama, OllamaState.NOT_CHECKED)
        self.assertIs(off.chat_model.state, ModelState.OFF)
        self.assertIn("switched off", off.message)
        self.assertEqual(silent.requests, [])

        chat_off = check(answering("qwen3:8b", "embeddinggemma"), chat=False)
        self.assertIs(chat_off.state, AssistantState.OFF)
        self.assertIs(chat_off.chat_model.state, ModelState.OFF)
        self.assertIs(chat_off.embedding_model.state, ModelState.INSTALLED)
        self.assertIn("ADVISOR_EXPLANATIONS=off", chat_off.message)

        chat_off_down = check(
            failing(OllamaError(OllamaErrorKind.UNAVAILABLE, "x")), chat=False
        )
        self.assertIs(chat_off_down.state, AssistantState.OFF)
        self.assertIs(chat_off_down.ollama, OllamaState.NOT_INSTALLED)
        self.assertIn("local embeddings are unavailable", chat_off_down.message)

        embed_off = check(answering("qwen3:8b"), embeddings=False)
        self.assertIs(embed_off.state, AssistantState.AVAILABLE)
        self.assertIs(embed_off.embedding_model.state, ModelState.OFF)
        self.assertIn("ADVISOR_RETRIEVAL_EMBEDDINGS=off", embed_off.message)


class _Counting:
    """A check that counts its calls and can be held until released."""

    def __init__(self, *, hold: bool = False) -> None:
        self.calls = 0
        self.started = threading.Event()
        self.release = threading.Event()
        if not hold:
            self.release.set()

    def __call__(self) -> AssistantStatus:
        self.calls += 1
        self.started.set()
        self.release.wait(timeout=10)
        return check(answering("qwen3:8b"))


class MonitorTests(unittest.TestCase):
    def test_answers_are_reused_until_stale_or_refreshed(self) -> None:
        now = [100.0]
        counting = _Counting()
        monitor = AssistantMonitor(counting, max_age_seconds=15, clock=lambda: now[0])
        first = monitor.status()
        now[0] += 14.0
        self.assertIs(monitor.status(), first)
        self.assertEqual(counting.calls, 1)
        now[0] += 1.0
        monitor.status()
        self.assertEqual(counting.calls, 2)
        monitor.status(refresh=True)
        self.assertEqual(counting.calls, 3)

    def test_a_check_finishing_after_a_request_serves_it(self) -> None:
        counting = _Counting(hold=True)
        monitor = AssistantMonitor(counting)
        results: list[AssistantStatus] = []
        first = threading.Thread(target=lambda: results.append(monitor.status()))
        first.start()
        self.assertTrue(counting.started.wait(timeout=5))
        second = threading.Thread(
            target=lambda: results.append(monitor.status(refresh=True))
        )
        second.start()
        counting.release.set()
        first.join(timeout=5)
        second.join(timeout=5)
        self.assertEqual(counting.calls, 1)
        self.assertEqual(len(results), 2)
        self.assertIs(results[0], results[1])

    def test_settings_choose_the_address_models_and_switches(self) -> None:
        transport = answering("qwen3:4b", "embeddinggemma:latest")
        settings = Settings(
            ollama_base_url="http://127.0.0.1:1",
            ollama_chat_model="qwen3:4b",
            retrieval_embeddings="off",
        )
        status = AssistantMonitor.from_settings(
            settings, transport=transport, now=lambda: NOW
        ).status()
        self.assertIs(status.state, AssistantState.AVAILABLE)
        self.assertEqual(status.base_url, "http://127.0.0.1:1")
        self.assertEqual(status.chat_model.name, "qwen3:4b")
        self.assertIs(status.embedding_model.state, ModelState.OFF)
        self.assertEqual({r.timeout_seconds for r in transport.requests}, {3.0})
        off = AssistantMonitor.from_settings(
            Settings(explanations="off", retrieval_embeddings="off"),
            transport=RouteTransport({}),
        ).status()
        self.assertIs(off.state, AssistantState.OFF)

    def test_the_startup_check_runs_in_the_background_and_logs_once(self) -> None:
        counting = _Counting(hold=True)
        monitor = AssistantMonitor(counting)
        with self.assertLogs("academic_advisor.assistant", logging.INFO) as logs:
            thread = monitor.check_in_background()
            # Startup goes on while Ollama has not answered yet.
            self.assertTrue(counting.started.wait(timeout=5))
            self.assertTrue(thread.is_alive())
            self.assertTrue(thread.daemon)
            counting.release.set()
            thread.join(timeout=5)
        self.assertEqual(len(logs.records), 1)
        self.assertEqual(logs.records[0].levelno, logging.INFO)
        self.assertIn("is available", logs.output[0])

    def test_an_unavailable_advisor_is_a_warning_that_names_what_still_works(
        self,
    ) -> None:
        status = check(failing(OllamaError(OllamaErrorKind.UNAVAILABLE, "down")))
        with self.assertLogs("academic_advisor.assistant", logging.INFO) as logs:
            log_status(status)
        self.assertEqual(logs.records[0].levelno, logging.WARNING)
        self.assertIn("The degree planner works without it", logs.output[0])
        self.assertIn("python -m academic_advisor.assistant smoke", logs.output[0])

    def test_a_broken_check_is_logged_not_raised(self) -> None:
        def broken() -> AssistantStatus:
            raise RuntimeError("SYNTHETIC bug")

        with self.assertLogs("academic_advisor.assistant", logging.ERROR) as logs:
            AssistantMonitor(broken).check_in_background().join(timeout=5)
        self.assertIn("failed unexpectedly", logs.output[0])

    def test_a_real_loopback_round_trip_then_offline(self) -> None:
        fake = FakeOllama().start()
        self.addCleanup(fake.stop)
        settings = Settings(ollama_base_url=fake.base_url)
        monitor = AssistantMonitor.from_settings(
            settings, locate=lambda name: "/usr/bin/ollama"
        )
        status = monitor.status()
        self.assertIs(status.state, AssistantState.AVAILABLE, status.message)
        self.assertEqual(status.version, "0.0.0-synthetic")
        fake.stop()
        down = monitor.status(refresh=True)
        self.assertIs(down.ollama, OllamaState.NOT_RUNNING)
        self.assertIs(down.state, AssistantState.UNAVAILABLE)
        self.assertEqual(fake.paths(), {VERSION_PATH, TAGS_PATH})
        nothing = AssistantMonitor.from_settings(
            Settings(ollama_base_url=f"http://127.0.0.1:{closed_port()}"),
            locate=lambda name: None,
        ).status()
        self.assertIs(nothing.ollama, OllamaState.NOT_INSTALLED)


if __name__ == "__main__":
    unittest.main()
