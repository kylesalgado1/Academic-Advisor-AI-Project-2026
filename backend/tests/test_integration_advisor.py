"""End-to-end checks of completed functionality, with the advisor and without Ollama.

1. ``IngestionToAdvisorTests``: a database file is migrated from scratch;
   SYNTHETIC official pages are archived (source ingestion, no network),
   reviewed, published, and indexed; a student's roadmap, cited evidence
   search, and advisor explanations are served over HTTP. Ollama is offline
   (the real HTTP client against a loopback port nothing listens on), then
   the passage index itself fails (RAG failure): the roadmap and the verified
   facts stay exactly the same.
2. ``MajorSwitchIntegrationTests``: on the SYNTHETIC two-major catalog, a
   node completion, an advisor preview of a major switch, the switch itself,
   preserved coursework, and the switch back, all over HTTP. Both roadmap
   views render this same payload (views are a frontend concern; see the
   frontend's advisor and roadmap tests).

All data is SYNTHETIC; nothing here is Sacramento State data.
"""

import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from academic_advisor.assistant import (
    OllamaChatModel,
    OllamaClient,
    OllamaEmbedder,
)
from academic_advisor.catalog.indexing import PassageIndexer
from academic_advisor.catalog.publication import CatalogPublisher, CatalogReviewer
from academic_advisor.config import Settings
from academic_advisor.persistence import Database, connect, migrate_database
from academic_advisor.services.evidence import EmbeddingStore, EvidenceService
from academic_advisor.services.runtime import ServiceRuntime
from tests.advisor_fixtures import FakeChat, closed_port, statements
from tests.api_fixtures import client_for
from tests.minor_selector_fixtures import MinorSelectorApiCase
from tests.passage_fixtures import PassageTestCase


def offline_client() -> OllamaClient:
    return OllamaClient(f"http://127.0.0.1:{closed_port()}", timeout_seconds=2)


class IngestionToAdvisorTests(PassageTestCase):
    def setUp(self) -> None:
        super().setUp()
        directory = tempfile.TemporaryDirectory(prefix="advisor-integration-")
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "advisor.sqlite3"
        # 1. Migration of an empty database file.
        report = migrate_database(self.path)
        self.assertTrue(report.applied)
        self.connection: sqlite3.Connection = connect(self.path)
        self.addCleanup(self.connection.close)
        self.database = Database.open(self.path, clock=self.clock)
        self.reviewer = CatalogReviewer(self.database, self.manifest)
        self.publisher = CatalogPublisher(
            self.database, self.manifest, clock=self.clock
        )
        self.indexer = PassageIndexer(self.database, self.manifest)
        self.evidence = EvidenceService(self.database)
        self.store = EmbeddingStore(self.database)
        # 2. Source ingestion: archive, review, publish, index.
        self.publish_catalog(self.archive_pages())
        index = self.sync()
        self.assertFalse(index.failed)
        self.assertTrue(index.pages)
        self.student = self.create_student(minor=True)
        self.client = client_for(Settings(), ServiceRuntime.for_database(self.database))
        # 3. Ollama is not running (embeddings and chat).
        state = self.client.app.state  # type: ignore[attr-defined]
        state.embedder = OllamaEmbedder(offline_client(), "embeddinggemma")
        state.chat_model = OllamaChatModel(offline_client(), "qwen3:8b")

    def get(self, path: str) -> Any:
        response = self.client.get(f"/api/v1/students/{self.student}{path}")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def ask(self, message: str) -> Any:
        response = self.client.post(
            f"/api/v1/students/{self.student}/advisor/messages",
            json={"message": message},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def node(self, code: str) -> Any:
        for node in self.get("/roadmap")["roadmap"]["nodes"]:
            if node["course_code"] == code:
                return node
        self.fail(f"{code} is not on the roadmap")

    def test_ingested_catalog_answers_with_real_citations_while_ollama_is_offline(
        self,
    ) -> None:
        roadmap = self.get("/roadmap")
        node = self.node("SYN 20")
        evidence = self.get("/evidence?q=prerequisite%20SYN%2020")
        self.assertEqual(evidence["status"], "found")
        self.assertEqual(evidence["mode"], "lexical")
        self.assertIn(
            evidence["fallback_reason"], {"no_embeddings", "ollama_unavailable"}
        )

        reply = self.ask("Why can't I take SYN 20 yet?")
        explanation = reply["explanation"]
        self.assertEqual(explanation["subjects"], ["SYN 20"])
        self.assertEqual(explanation["narrative_status"], "unavailable")
        status = explanation["facts"][1]
        self.assertIn(node["label"], status["text"])
        self.assertEqual(status["course_codes"], ["SYN 20"])
        # Every fact citation is a stored official statement of an archived page.
        cited = [c for f in explanation["facts"] for c in f["citations"]]
        self.assertTrue(cited)
        for citation in cited:
            row = self.connection.execute(
                "SELECT excerpt FROM source_citation WHERE source_citation_id = ?",
                (citation["source_citation_id"],),
            ).fetchone()
            self.assertIsNotNone(row)
            self.assertTrue(
                citation["url"].startswith(
                    "https://catalog.synthetic-university.invalid/"
                )
            )
        # Every source is an indexed passage, quoted exactly.
        sources = explanation["sources"]
        self.assertTrue(sources)
        self.assertEqual(
            [s["key"] for s in sources], [f"S{i + 1}" for i in range(len(sources))]
        )
        for source in sources:
            stored = self.connection.execute(
                "SELECT body_text FROM passage WHERE passage_key = ?",
                (source["passage_key"],),
            ).fetchone()
            self.assertIsNotNone(stored, source["passage_key"])
            citation = source["citation"]
            self.assertEqual(
                source["text"][citation["quote_start"] : citation["quote_end"]],
                citation["quote"],
            )
            self.assertEqual(citation["catalog_edition"], "2091-2092")
        self.assertEqual(self.get("/roadmap"), roadmap)

    def test_checked_wording_may_cite_retrieved_passages(self) -> None:
        explanation = self.ask("Why can't I take SYN 20 yet?")["explanation"]
        status_key = explanation["facts"][1]["key"]
        self.client.app.state.chat_model = FakeChat(  # type: ignore[attr-defined]
            statements(
                (
                    f"The roadmap shows SYN 20 as {self.node('SYN 20')['label']}.",
                    [status_key],
                ),
                ("The catalog lists its prerequisite.", ["S1"]),
            )
        )
        checked = self.ask("Why can't I take SYN 20 yet?")["explanation"]
        self.assertEqual(checked["narrative_status"], "checked", checked)
        self.assertEqual(checked["narrative"][1]["sources"], ["S1"])

    def test_wording_citing_a_passage_that_was_not_retrieved_is_rejected(
        self,
    ) -> None:
        explanation = self.ask("Why can't I take SYN 20 yet?")["explanation"]
        missing = f"S{len(explanation['sources']) + 1}"
        self.client.app.state.chat_model = FakeChat(  # type: ignore[attr-defined]
            statements(("The catalog lists its prerequisite.", [missing]))
        )
        rejected = self.ask("Why can't I take SYN 20 yet?")["explanation"]
        self.assertEqual(rejected["narrative_status"], "invalid_citation")
        self.assertEqual(rejected["narrative"], [])
        self.assertEqual(rejected["facts"], explanation["facts"])

    def test_rag_failure_keeps_the_roadmap_and_the_verified_facts(self) -> None:
        roadmap = self.get("/roadmap")
        before = self.ask("Why can't I take SYN 20 yet?")["explanation"]
        self.connection.execute("DROP TABLE passage_fts")
        after = self.ask("Why can't I take SYN 20 yet?")["explanation"]
        self.assertEqual(after["retrieval"]["status"], "index_unavailable")
        self.assertEqual(after["sources"], [])
        self.assertEqual(after["facts"], before["facts"])
        self.assertEqual(after["narrative_status"], "unavailable")
        self.assertEqual(self.get("/roadmap"), roadmap)


class MajorSwitchIntegrationTests(MinorSelectorApiCase):
    def setUp(self) -> None:
        super().setUp()
        state = self.client.app.state  # type: ignore[attr-defined]
        state.embedder = None
        state.chat_model = OllamaChatModel(offline_client(), "qwen3:8b")

    def ask(self, message: str) -> Any:
        return self.ok("POST", f"{self.base}/advisor/messages", {"message": message})

    def nodes(self) -> dict[str, Any]:
        return {
            n["course_code"]: n for n in self.selector_roadmap()["roadmap"]["nodes"]
        }

    def complete_on_node(self, code: str) -> None:
        course_id = self.nodes()[code]["course_id"]
        preview = self.ok(
            "POST",
            f"{self.base}/course-commands/preview",
            {"operation": "mark_completed", "course": {"course_id": course_id}},
        )
        self.ok(
            "POST",
            f"{self.base}/course-commands/confirm",
            {
                "token": preview["confirmation"]["token"],
                "idempotency_key": self.idempotency_key(),
                "expected_progress_version": preview["progress_version"],
                "consent": preview["confirmation"]["consent"],
            },
        )

    def test_switch_preserves_coursework_and_the_advisor_never_writes(self) -> None:
        # A node completion through the shared course-command service.
        proposal = self.ask("I completed SYNC 20")["proposal"]
        self.assertEqual(proposal["status"], "ready")
        self.assertFalse(proposal["committed"])
        self.assertFalse(self.nodes()["SYNC 20"]["completed"])
        self.complete_on_node("SYNC 20")
        computing = self.nodes()
        self.assertEqual(computing["SYNC 20"]["status"], "counts")
        self.assertEqual(computing["SYNC 30"]["status"], "available")

        # The advisor previews the switch; nothing changes.
        explanation = self.ask("What changes if I switch to Health Science?")[
            "explanation"
        ]
        self.assertEqual(explanation["topic"], "major_switch")
        self.assertEqual(explanation["narrative_status"], "unavailable")
        changed = [
            f["course_codes"][0]
            for f in explanation["facts"]
            if f["kind"] == "plan_change" and f["course_codes"]
        ]
        self.assertIn("SYNC 20", changed)
        self.assertEqual(self.nodes(), computing)

        # The switch itself (plan service), then back.
        self.apply_change(
            {
                "kind": "change_major",
                "program_edition_id": self.selector.programs["health"],
            }
        )
        health = self.nodes()
        for code in ("SYNC 10", "SYNC 20", "SYNR 30", "SYNR 31", "SYNG 1", "SYNE 5"):
            with self.subTest(code=code):
                self.assertTrue(health[code]["completed"])
        self.assertEqual(health["SYNC 20"]["status"], "not_applicable")
        after = self.ask("Why is SYNC 20 orange?")["explanation"]
        self.assertIn("SYNC 20", after["subjects"])
        self.apply_change(
            {
                "kind": "change_major",
                "program_edition_id": self.selector.programs["computing"],
            }
        )
        restored = self.nodes()
        self.assertEqual(
            {c: n["status"] for c, n in restored.items()},
            {c: n["status"] for c, n in computing.items()},
        )
