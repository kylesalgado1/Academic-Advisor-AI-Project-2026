"""Opt-in end-to-end checks against a real local Ollama (skipped by default).

Run them deliberately, after installing Ollama and the models yourself
(nothing here downloads a model; a missing one fails with the ``ollama pull``
command to run)::

    ollama pull qwen3:8b
    ollama pull embeddinggemma
    cd backend
    ADVISOR_LIVE_OLLAMA_TESTS=1 .venv/bin/python -m unittest -v tests.test_live_ollama

The Ollama settings come from the environment, as the app reads them:
``OLLAMA_BASE_URL`` (loopback only), ``OLLAMA_CHAT_MODEL``,
``OLLAMA_EMBED_MODEL``, ``OLLAMA_CHAT_TIMEOUT_SECONDS``, and
``OLLAMA_EMBED_TIMEOUT_SECONDS`` (raise the chat limit on a slow machine; a
model's first answer includes loading it). Catalog and student data are
SYNTHETIC, in temporary database files deleted afterwards.

A real model's wording varies from run to run and machine to machine, so
these tests assert what must hold for any model, and print what the model
did (its narrative status and statements) for a person to read:

* the smoke test passes (server, models, one chat answer, one vector);
* the SYNTHETIC official passages are embedded and retrieval is hybrid;
* an answer's verified facts are exactly the facts computed without any
  model; its wording is shown only if checked, and then cites only facts
  and passages that were provided; every cited passage and fact citation
  comes from a verified archive;
* a blocked (red) course stays locked and is refused from chat whatever the
  model reads; a request is only a proposal until the student confirms it;
* a major switch keeps every record and reclassifies green and orange
  exactly as without a model;
* with Ollama unreachable, retrieval falls back to keyword search with the
  same facts;
* no request is ever written by an answer, and only the documented Ollama
  endpoints are used.
"""

import os
import unittest
from typing import Any, Final

from academic_advisor.assistant import (
    EmbeddingIndexer,
    NarrativeStatus,
    OllamaClient,
    OllamaEmbedder,
    SmokeConfig,
    SmokeOutcome,
    run_smoke,
)
from academic_advisor.assistant.smoke import format_report
from academic_advisor.config import Settings, load_settings
from tests.acceptance_fixtures import RECORD_ROWS, JourneyCase, RagCase
from tests.advisor_fixtures import closed_port

LIVE: Final = os.environ.get("ADVISOR_LIVE_OLLAMA_TESTS") == "1"
SKIP: Final = (
    "set ADVISOR_LIVE_OLLAMA_TESTS=1 to use the local Ollama (install the models "
    "first; nothing is downloaded)"
)
#: What a real model's wording may come to (it answered, so never "off",
#: "skipped", "unavailable", or "model_missing").
LIVE_OUTCOMES: Final = frozenset(NarrativeStatus) - {
    NarrativeStatus.OFF,
    NarrativeStatus.SKIPPED,
    NarrativeStatus.UNAVAILABLE,
    NarrativeStatus.MODEL_MISSING,
}
_checked_setup: list[str] = []


def live_settings() -> Settings:
    return load_settings(os.environ)


def require_models(case: unittest.TestCase, settings: Settings) -> None:
    """Fail (never download) unless the smoke test passes, once per run."""
    if _checked_setup:
        return
    report = run_smoke(
        SmokeConfig(
            base_url=settings.ollama_base_url,
            chat_model=settings.ollama_chat_model,
            embedding_model=settings.ollama_embed_model,
            chat_timeout_seconds=settings.ollama_chat_timeout_seconds,
            embed_timeout_seconds=settings.ollama_embed_timeout_seconds,
        )
    )
    if report.outcome is not SmokeOutcome.OK:
        case.fail(
            "The local Ollama setup is not ready for the live tests:\n"
            + format_report(report)
        )
    _checked_setup.append(settings.ollama_base_url)


def describe(explanation: Any) -> str:
    lines = [
        f"    narrative: {explanation['narrative_status']} "
        f"({explanation['model']}): {explanation['narrative_message']}"
    ]
    lines += [
        f"    - {statement['text']} {statement['sources']}"
        for statement in explanation["narrative"]
    ]
    if explanation["narrative_problem"]:
        lines.append(f"    rejected because: {explanation['narrative_problem']}")
    return "\n".join(lines)


@unittest.skipUnless(LIVE, SKIP)
class LiveSmokeTests(unittest.TestCase):
    def test_the_local_ollama_setup_passes_the_smoke_test(self) -> None:
        settings = live_settings()
        report = run_smoke(
            SmokeConfig(
                base_url=settings.ollama_base_url,
                chat_model=settings.ollama_chat_model,
                embedding_model=settings.ollama_embed_model,
                chat_timeout_seconds=settings.ollama_chat_timeout_seconds,
                embed_timeout_seconds=settings.ollama_embed_timeout_seconds,
            )
        )
        print("\n" + format_report(report))
        self.assertIs(report.outcome, SmokeOutcome.OK, format_report(report))


@unittest.skipUnless(LIVE, SKIP)
class LiveRagTests(RagCase):
    def setUp(self) -> None:
        super().setUp()
        self.settings = live_settings()
        require_models(self, self.settings)

    def use_live(self, *, chat: bool = True) -> None:
        settings = self.settings
        self.use_ollama(
            settings.ollama_base_url,
            timeout=settings.ollama_chat_timeout_seconds,
            chat_model=settings.ollama_chat_model,
            embed_model=settings.ollama_embed_model,
        )
        state = self.client.app.state  # type: ignore[attr-defined]
        state.embedder = OllamaEmbedder(
            OllamaClient(
                settings.ollama_base_url,
                timeout_seconds=settings.ollama_embed_timeout_seconds,
            ),
            settings.ollama_embed_model,
        )
        if not chat:
            state.chat_model = None

    def test_real_models_answer_from_verified_passages_and_fall_back_offline(
        self,
    ) -> None:
        settings = self.settings
        embedder = OllamaEmbedder(
            OllamaClient(
                settings.ollama_base_url,
                timeout_seconds=settings.ollama_embed_timeout_seconds,
            ),
            settings.ollama_embed_model,
        )
        run = EmbeddingIndexer(self.store, embedder).run()
        print(
            f"\n  embedded {run.embedded} SYNTHETIC passage(s) with "
            f"{settings.ollama_embed_model} "
            f"({None if run.spec is None else run.spec.dimensions} dimensions)"
        )
        self.assertIsNone(run.stopped, run.stopped)
        self.assertGreater(run.embedded, 0)
        self.assertEqual(run.remaining, 0)
        roadmap = self.get("/roadmap")
        records = self.connection.execute(RECORD_ROWS).fetchone()
        question = "Why can't I take SYN 20 yet?"

        # The reference: the same question answered without any chat model.
        self.use_live(chat=False)
        reference = self.ask(question)["explanation"]
        self.assertEqual(reference["narrative_status"], "off")
        evidence = self.get("/evidence?q=prerequisite%20SYN%2020")
        self.assertEqual((evidence["status"], evidence["mode"]), ("found", "hybrid"))

        # The real chat model words it (or its wording is rejected).
        self.use_live()
        explanation = self.ask(question)["explanation"]
        print(describe(explanation))
        self.assertEqual(explanation["retrieval"]["mode"], "hybrid")
        self.assertIn(NarrativeStatus(explanation["narrative_status"]), LIVE_OUTCOMES)
        self.assertEqual(explanation["facts"], reference["facts"])
        self.assertEqual(self.node("SYN 20")["status"], "locked")
        provided = {f["key"] for f in explanation["facts"]} | {
            s["key"] for s in explanation["sources"]
        }
        if explanation["narrative_status"] == "checked":
            self.assertTrue(explanation["narrative"])
            for statement in explanation["narrative"]:
                self.assertTrue(statement["sources"])
                self.assertLessEqual(set(statement["sources"]), provided)
        else:
            self.assertEqual(explanation["narrative"], [])
        self.assert_cited_from_verified_archives(explanation)

        # A request read by the real model is only a proposal.
        reply = self.ask("I completed SYN 20")
        print(f"    request reading: {reply['interpretation']}")
        proposal = reply["proposal"]
        self.assertFalse(proposal["committed"])
        self.assertEqual(proposal["status"], "refused")  # SYN 20 is locked
        self.assertIsNone(proposal["action"])

        # Ollama unreachable: keyword search, the same verified facts.
        self.use_ollama(f"http://127.0.0.1:{closed_port()}", timeout=2)
        offline = self.ask(question)["explanation"]
        self.assertEqual(offline["narrative_status"], "unavailable")
        self.assertEqual(offline["retrieval"]["mode"], "lexical")
        self.assertEqual(offline["retrieval"]["fallback_reason"], "ollama_unavailable")
        self.assertEqual(offline["facts"], reference["facts"])
        self.assert_cited_from_verified_archives(offline)
        self.assertEqual(self.get("/roadmap"), roadmap)
        self.assertEqual(self.connection.execute(RECORD_ROWS).fetchone(), records)


@unittest.skipUnless(LIVE, SKIP)
class LiveJourneyTests(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self.settings = live_settings()
        require_models(self, self.settings)
        self.answer_bound_seconds = 2 * self.settings.ollama_chat_timeout_seconds + 30
        self.onboard()
        self.use_ollama(
            self.settings.ollama_base_url,
            timeout=self.settings.ollama_chat_timeout_seconds,
            chat_model=self.settings.ollama_chat_model,
            embed_model=self.settings.ollama_embed_model,
        )

    def test_real_model_requests_stay_proposals_and_locked_courses_stay_locked(
        self,
    ) -> None:
        status = self.ok("GET", "/api/v1/health/assistant?refresh=true")
        print(f"\n  status: {status['message']}")
        self.assertEqual(status["state"], "available")
        before = self.records()
        reply = self.ask("I completed SYNC 20")
        print(f"    request reading: {reply['interpretation']}")
        proposal = reply["proposal"]
        self.assertEqual(proposal["status"], "ready")
        self.assertFalse(proposal["committed"])
        self.assertEqual(
            [c["course_id"] for c in proposal["action"]["courses"]],
            [self.nodes()["SYNC 20"]["course_id"]],
        )
        locked = self.ask("I completed SYNC 30")["proposal"]
        self.assertEqual(locked["status"], "refused")
        self.assertIsNone(locked["action"])
        self.assertEqual(self.records(), before)
        # Only the student's confirmation applies the proposal.
        preview = self.ok(
            "POST",
            f"{self.base}/course-commands/batch/preview",
            {
                "items": self.batch_items(proposal["action"]),
                "source": "chat",
                "expected_progress_version": proposal["progress_version"],
            },
        )
        self.ok(
            "POST",
            f"{self.base}/course-commands/batch/confirm",
            self.confirmation(preview, self.key()),
        )
        self.assertEqual(self.nodes()["SYNC 20"]["status"], "counts")
        self.assertEqual(self.nodes()["SYNC 30"]["status"], "available")

    def test_major_switch_with_real_explanations_keeps_every_record(self) -> None:
        computing = self.course_statuses()
        history = self.academic_history()
        explanation = self.ask("What changes if I switch to Health Science?")[
            "explanation"
        ]
        print("\n" + describe(explanation))
        self.assertEqual(explanation["topic"], "major_switch")
        self.assertIn(NarrativeStatus(explanation["narrative_status"]), LIVE_OUTCOMES)
        self.assertTrue(any(f["kind"] == "plan_change" for f in explanation["facts"]))
        self.assertEqual(self.course_statuses(), computing)

        self.change_plan(
            {
                "kind": "change_major",
                "program_edition_id": self.selector.programs["health"],
            }
        )
        health = self.nodes()
        self.assertEqual(self.academic_history(), history)
        for code in ("SYNC 10", "SYNR 30", "SYNE 5"):
            self.assertEqual(health[code]["status"], "not_applicable")
        self.assertEqual(health["SYNG 1"]["status"], "counts")
        orange = self.ask("Why is SYNC 10 orange?")["explanation"]
        print(describe(orange))
        self.assertIn("SYNC 10", orange["subjects"])
        self.change_plan(
            {
                "kind": "change_major",
                "program_edition_id": self.selector.programs["computing"],
            }
        )
        self.assertEqual(self.course_statuses(), computing)
        self.assertEqual(self.academic_history(), history)


if __name__ == "__main__":
    unittest.main()
