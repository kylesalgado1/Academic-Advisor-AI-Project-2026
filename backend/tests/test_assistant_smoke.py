"""The localhost-only Ollama smoke test (``assistant smoke`` command).

Routine and offline: Ollama is the SYNTHETIC loopback stand-in of
:mod:`tests.ollama_fixtures` (real HTTP on 127.0.0.1), a scripted transport,
or a closed port. Covered: success, not installed, not running, a missing
model, an empty model list, timeouts (bounded), malformed answers (another
program on the port, an empty or off-schema chat answer, no vector), Ollama
errors, skipped steps, the JSON report, option validation (loopback only),
and that no step ever asks Ollama to download a model.
"""

import contextlib
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, Final
from unittest import mock

from academic_advisor.assistant import (
    OllamaError,
    OllamaErrorKind,
    SmokeConfig,
    SmokeOutcome,
    SmokeReport,
    run_smoke,
)
from academic_advisor.assistant.__main__ import main
from academic_advisor.assistant.smoke import (
    ENDPOINTS,
    EXIT_STATUS,
    format_report,
    report_document,
)
from tests.advisor_fixtures import closed_port
from tests.ollama_fixtures import (
    VERSION,
    FakeOllama,
    RouteTransport,
    json_response,
    tags,
)

COMMAND: Final = "/opt/synthetic/bin/ollama"


def nowhere(name: str) -> str | None:
    return None


def installed(name: str) -> str | None:
    return COMMAND if name == "ollama" else None


def outcomes(report: SmokeReport) -> dict[str, SmokeOutcome]:
    return {step.name: step.outcome for step in report.steps}


class SmokeRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fake = FakeOllama().start()
        self.addCleanup(self.fake.stop)

    def config(self, **changes: Any) -> SmokeConfig:
        values: dict[str, Any] = {
            "base_url": self.fake.base_url,
            "chat_model": "qwen3:8b",
            "embedding_model": "embeddinggemma",
            "timeout_seconds": 2.0,
            "chat_timeout_seconds": 2.0,
            "embed_timeout_seconds": 2.0,
        }
        values.update(changes)
        return SmokeConfig(**values)

    def run_smoke(self, **changes: Any) -> SmokeReport:
        return run_smoke(self.config(**changes), locate=installed)

    def test_success_checks_server_models_one_chat_and_one_vector(self) -> None:
        report = self.run_smoke()
        self.assertIs(report.outcome, SmokeOutcome.OK)
        self.assertEqual(report.exit_status, 0)
        self.assertEqual(report.version, "0.0.0-synthetic")
        self.assertEqual(
            outcomes(report),
            {
                "server": SmokeOutcome.OK,
                "models": SmokeOutcome.OK,
                "chat": SmokeOutcome.OK,
                "embedding": SmokeOutcome.OK,
            },
        )
        details = {step.name: step.detail for step in report.steps}
        self.assertIn("qwen3:8b answered in the requested JSON form", details["chat"])
        self.assertIn("one vector of 32 dimensions", details["embedding"])
        self.assertEqual(report.advice, ())
        for step in report.steps:
            self.assertIsNotNone(step.seconds)
        # Exactly one chat and one embedding request; nothing that downloads.
        self.assertEqual(len(self.fake.calls("/api/chat")), 1)
        self.assertEqual(len(self.fake.calls("/api/embed")), 1)
        self.assertLessEqual(self.fake.paths(), ENDPOINTS)
        chat = self.fake.calls("/api/chat")[0].body
        self.assertEqual(chat["model"], "qwen3:8b")
        self.assertIs(chat["stream"], False)
        self.assertIn("reply", chat["format"]["properties"])
        embed = self.fake.calls("/api/embed")[0].body
        self.assertEqual(len(embed["input"]), 1)
        self.assertIn("SYNTHETIC", embed["input"][0])

    def test_not_installed_and_not_running_are_told_apart(self) -> None:
        url = f"http://127.0.0.1:{closed_port()}"
        absent = run_smoke(self.config(base_url=url), locate=nowhere)
        self.assertIs(absent.outcome, SmokeOutcome.NOT_INSTALLED)
        self.assertEqual(absent.exit_status, 3)
        self.assertIn("No 'ollama' command is on the PATH", absent.steps[0].detail)
        self.assertEqual(
            [step.outcome for step in absent.steps[1:]], [SmokeOutcome.SKIPPED] * 3
        )
        self.assertIn("ollama pull qwen3:8b", absent.advice)
        self.assertIn("ollama pull embeddinggemma", absent.advice)
        self.assertTrue(absent.advice[0].startswith("Install Ollama from https://"))

        stopped = run_smoke(self.config(base_url=url), locate=installed)
        self.assertIs(stopped.outcome, SmokeOutcome.NOT_RUNNING)
        self.assertEqual(stopped.exit_status, 4)
        self.assertIn(COMMAND, stopped.advice[0])
        self.assertIn("ollama serve", stopped.advice[0])

    def test_a_missing_model_is_reported_and_never_downloaded(self) -> None:
        self.fake.installed = ["qwen3:8b"]
        report = self.run_smoke()
        self.assertIs(report.outcome, SmokeOutcome.MODEL_MISSING)
        self.assertEqual(report.exit_status, 5)
        self.assertEqual(
            outcomes(report),
            {
                "server": SmokeOutcome.OK,
                "models": SmokeOutcome.MODEL_MISSING,
                "chat": SmokeOutcome.OK,
                "embedding": SmokeOutcome.SKIPPED,
            },
        )
        self.assertIn("embeddinggemma is NOT installed", report.steps[1].detail)
        self.assertEqual(report.advice, ("ollama pull embeddinggemma",))
        self.assertEqual(self.fake.calls("/api/embed"), [])
        self.assertLessEqual(self.fake.paths(), ENDPOINTS)

    def test_an_empty_model_list_skips_both_model_steps(self) -> None:
        self.fake.path_modes["/api/tags"] = "empty"
        report = self.run_smoke()
        self.assertIs(report.outcome, SmokeOutcome.MODEL_MISSING)
        self.assertEqual(report.steps[2].outcome, SmokeOutcome.SKIPPED)
        self.assertEqual(report.steps[3].outcome, SmokeOutcome.SKIPPED)
        self.assertEqual(
            report.advice, ("ollama pull qwen3:8b", "ollama pull embeddinggemma")
        )

    def test_a_model_removed_after_listing_is_still_model_missing(self) -> None:
        transport = RouteTransport(
            {
                ("GET", "/api/version"): VERSION,
                ("GET", "/api/tags"): tags("qwen3:8b", "embeddinggemma"),
                ("POST", "/api/chat"): json_response(
                    {"error": "model 'qwen3:8b' not found"}, 404
                ),
                ("POST", "/api/embed"): json_response(
                    {"error": "model 'embeddinggemma' not found"}, 404
                ),
            }
        )
        report = run_smoke(self.config(), transport=transport, locate=installed)
        self.assertEqual(report.steps[2].outcome, SmokeOutcome.MODEL_MISSING)
        self.assertEqual(report.steps[3].outcome, SmokeOutcome.MODEL_MISSING)
        self.assertEqual(report.exit_status, 5)

    def test_timeouts_are_bounded_and_reported(self) -> None:
        self.fake.path_modes["/api/chat"] = "hang"
        started = time.monotonic()
        report = self.run_smoke(chat_timeout_seconds=0.5)
        self.assertLess(time.monotonic() - started, 1.9)
        self.assertIs(report.outcome, SmokeOutcome.TIMEOUT)
        self.assertEqual(report.exit_status, 6)
        self.assertEqual(report.steps[2].outcome, SmokeOutcome.TIMEOUT)
        # The other steps still ran and passed.
        self.assertEqual(report.steps[3].outcome, SmokeOutcome.OK)
        self.assertTrue(any("--chat-timeout" in line for line in report.advice))
        self.assertTrue(any("qwen3:4b" in line for line in report.advice))

        self.fake.path_modes = {"/api/version": "hang"}
        server = self.run_smoke(timeout_seconds=0.5)
        self.assertIs(server.outcome, SmokeOutcome.TIMEOUT)
        self.assertEqual(
            [s.outcome for s in server.steps[1:]], [SmokeOutcome.SKIPPED] * 3
        )

    def test_malformed_answers_are_reported_as_such(self) -> None:
        self.fake.mode = "malformed"
        other = self.run_smoke()
        self.assertIs(other.outcome, SmokeOutcome.MALFORMED_RESPONSE)
        self.assertEqual(other.exit_status, 7)
        self.assertIn("Something other than Ollama", other.advice[0])

        self.fake.mode = "ok"
        self.fake.path_modes = {"/api/chat": "empty", "/api/embed": "empty"}
        empty = self.run_smoke()
        self.assertEqual(empty.steps[2].outcome, SmokeOutcome.MALFORMED_RESPONSE)
        self.assertIn("the answer was empty", empty.steps[2].detail)
        self.assertEqual(empty.steps[3].outcome, SmokeOutcome.MALFORMED_RESPONSE)

        self.fake.path_modes = {}
        self.fake.script("  \n ")
        blank = self.run_smoke(run_embedding=False)
        self.assertEqual(blank.steps[2].outcome, SmokeOutcome.MALFORMED_RESPONSE)
        self.assertIn("the answer was empty", blank.steps[2].detail)
        self.fake.script("Sure! Here you go: ok")
        prose = self.run_smoke(run_embedding=False)
        self.assertEqual(prose.steps[2].outcome, SmokeOutcome.MALFORMED_RESPONSE)
        self.assertIn(
            "did not answer in the requested JSON form", prose.steps[2].detail
        )
        self.fake.script('{"answer": 1}')
        wrong = self.run_smoke(run_embedding=False)
        self.assertEqual(wrong.steps[2].outcome, SmokeOutcome.MALFORMED_RESPONSE)
        self.fake.script('```json\n{"reply": "ok"}\n```')
        fenced = self.run_smoke(run_embedding=False)
        self.assertEqual(fenced.steps[2].outcome, SmokeOutcome.OK)

    def test_a_loading_answer_says_to_run_again(self) -> None:
        transport = RouteTransport(
            {
                ("GET", "/api/version"): VERSION,
                ("GET", "/api/tags"): tags("qwen3:8b"),
                ("POST", "/api/chat"): json_response(
                    {
                        "model": "qwen3:8b",
                        "message": {"role": "assistant", "content": ""},
                        "done": True,
                        "done_reason": "load",
                    }
                ),
            }
        )
        report = run_smoke(
            self.config(run_embedding=False), transport=transport, locate=installed
        )
        self.assertEqual(report.steps[2].outcome, SmokeOutcome.MALFORMED_RESPONSE)
        self.assertIn("run the test again", report.steps[2].detail)

    def test_ollama_errors_are_http_errors(self) -> None:
        self.fake.path_modes["/api/chat"] = "error"
        report = self.run_smoke()
        self.assertIs(report.outcome, SmokeOutcome.HTTP_ERROR)
        self.assertEqual(report.exit_status, 8)
        self.assertIn("SYNTHETIC: out of memory", report.steps[2].detail)
        self.fake.path_modes = {"/api/tags": "error"}
        tags_failed = self.run_smoke()
        self.assertEqual(
            [s.outcome for s in tags_failed.steps],
            [
                SmokeOutcome.OK,
                SmokeOutcome.HTTP_ERROR,
                SmokeOutcome.SKIPPED,
                SmokeOutcome.SKIPPED,
            ],
        )

    def test_ollama_stopping_mid_test_is_not_running(self) -> None:
        transport = RouteTransport(
            {
                ("GET", "/api/version"): VERSION,
                ("GET", "/api/tags"): OllamaError(
                    OllamaErrorKind.UNAVAILABLE, "SYNTHETIC: refused"
                ),
            }
        )
        report = run_smoke(self.config(), transport=transport, locate=nowhere)
        self.assertEqual(report.steps[1].outcome, SmokeOutcome.NOT_RUNNING)
        self.assertIn("stopped answering", report.advice[0])

    def test_steps_can_be_skipped_and_the_first_failure_decides(self) -> None:
        report = self.run_smoke(run_chat=False)
        self.assertEqual(report.steps[2].outcome, SmokeOutcome.SKIPPED)
        self.assertEqual(report.steps[2].detail, "Skipped on request.")
        self.assertIs(report.outcome, SmokeOutcome.OK)
        self.assertEqual(self.fake.calls("/api/chat"), [])
        self.assertNotIn("qwen3:8b", report.steps[1].detail)
        neither = self.run_smoke(run_chat=False, run_embedding=False)
        self.assertIn("none needed", neither.steps[1].detail)

        self.fake.installed = ["qwen3:8b"]
        self.fake.path_modes["/api/chat"] = "hang"
        mixed = self.run_smoke(chat_timeout_seconds=0.5)
        self.assertEqual(mixed.steps[2].outcome, SmokeOutcome.TIMEOUT)
        self.assertIs(mixed.outcome, SmokeOutcome.MODEL_MISSING)

    def test_every_outcome_but_skipped_has_its_own_exit_status(self) -> None:
        statuses = [
            EXIT_STATUS[o] for o in SmokeOutcome if o is not SmokeOutcome.SKIPPED
        ]
        self.assertEqual(len(set(statuses)), len(statuses))
        self.assertNotIn(1, statuses)
        self.assertNotIn(2, statuses)

    def test_reports_render_as_text_and_json(self) -> None:
        self.fake.installed = ["qwen3:8b"]
        report = self.run_smoke()
        text = format_report(report)
        self.assertIn("never downloads a model", text)
        self.assertIn("[model_missing]", text)
        self.assertIn("Result: model_missing (exit status 5)", text)
        self.assertIn("Next: ollama pull embeddinggemma", text)
        document = report_document(report)
        self.assertEqual(document["result"], "model_missing")
        self.assertEqual(document["exit_status"], 5)
        steps = document["steps"]
        self.assertIsInstance(steps, list)
        self.assertEqual(json.loads(json.dumps(document)), document)


class SmokeCommandTests(unittest.TestCase):
    """The CLI: settings, options, output, and exit status."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = mock.patch.dict(os.environ, {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        working = contextlib.chdir(directory.name)
        working.__enter__()
        self.addCleanup(working.__exit__, None, None, None)
        self.directory = Path(directory.name)
        self.fake = FakeOllama().start()
        self.addCleanup(self.fake.stop)

    def smoke(self, *argv: str) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            status = main(["smoke", *argv], locate=installed)
        return status, stdout.getvalue(), stderr.getvalue()

    def test_a_passing_setup_exits_zero_without_a_database(self) -> None:
        os.environ["ADVISOR_DATABASE_PATH"] = str(self.directory / "missing" / "x.db")
        status, out, err = self.smoke("--base-url", self.fake.base_url)
        self.assertEqual((status, err), (0, ""), out)
        self.assertIn("Result: ok (exit status 0)", out)
        self.assertFalse((self.directory / "missing").exists())

    def test_json_output_and_settings_from_the_environment(self) -> None:
        os.environ["OLLAMA_BASE_URL"] = self.fake.base_url
        os.environ["OLLAMA_CHAT_MODEL"] = "qwen3:4b"
        self.fake.installed = ["qwen3:4b", "embeddinggemma"]
        status, out, _ = self.smoke("--json", "--chat-timeout", "5")
        self.assertEqual(status, 0, out)
        document = json.loads(out)
        self.assertEqual(document["chat_model"], "qwen3:4b")
        self.assertEqual(document["timeouts"]["chat_seconds"], 5.0)
        self.assertEqual(document["timeouts"]["server_seconds"], 5.0)
        self.assertEqual([s["outcome"] for s in document["steps"]], ["ok"] * 4)

    def test_options_override_the_dotenv_file(self) -> None:
        (self.directory / ".env").write_text(
            "OLLAMA_BASE_URL=http://127.0.0.1:1\nOLLAMA_EMBED_MODEL=other-embed\n",
            encoding="utf-8",
        )
        status, out, _ = self.smoke(
            "--base-url", self.fake.base_url, "--embed-model", "embeddinggemma"
        )
        self.assertEqual(status, 0, out)
        self.assertIn(f"Ollama URL:      {self.fake.base_url}", out)

    def test_only_local_addresses_and_valid_names_are_accepted(self) -> None:
        for argv in (
            ("--base-url", "https://api.example.com"),
            ("--base-url", "http://10.0.0.5:11434"),
            ("--chat-model", "bad name!"),
            ("--chat-timeout", "0"),
        ):
            with self.subTest(argv=argv):
                status, out, err = self.smoke(*argv)
                self.assertEqual(status, 2)
                self.assertEqual(out, "")
                self.assertIn("Configuration error", err)
        self.assertEqual(self.fake.requests, [])
        with (
            contextlib.redirect_stderr(io.StringIO()) as usage,
            self.assertRaises(SystemExit) as raised,
        ):
            main(["smoke", "--timeout", "0"])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("expected seconds", usage.getvalue())

    def test_failures_exit_with_their_own_status(self) -> None:
        self.fake.installed = []
        status, out, _ = self.smoke("--base-url", self.fake.base_url)
        self.assertEqual(status, 5)
        self.assertIn("Next: ollama pull qwen3:8b", out)
        port = closed_port()
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            absent = main(
                ["smoke", "--base-url", f"http://127.0.0.1:{port}"], locate=nowhere
            )
        self.assertEqual(absent, 3)
        self.assertIn("[not_installed]", stdout.getvalue())

    def test_a_switched_off_feature_is_noted(self) -> None:
        os.environ["ADVISOR_EXPLANATIONS"] = "off"
        status, out, _ = self.smoke("--base-url", self.fake.base_url, "--skip-embed")
        self.assertEqual(status, 0)
        self.assertIn("Note: ADVISOR_EXPLANATIONS=off", out)
        self.assertEqual(self.fake.calls("/api/embed"), [])


if __name__ == "__main__":
    unittest.main()
