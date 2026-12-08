"""GET /students/{id}/evidence over HTTP, and the roadmap without the index.

SYNTHETIC catalog and pages in a temporary database file (FastAPI serves sync
handlers from a thread pool, so an in-memory connection cannot be shared).
"""

import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from academic_advisor.assistant import EmbeddingIndexer, OllamaErrorKind
from academic_advisor.catalog.indexing import PassageIndexer
from academic_advisor.catalog.publication import CatalogPublisher, CatalogReviewer
from academic_advisor.config import Settings
from academic_advisor.persistence import Database, connect, migrate_database
from academic_advisor.services.evidence import EmbeddingStore, EvidenceService
from academic_advisor.services.runtime import ServiceRuntime
from tests.api_fixtures import client_for
from tests.passage_fixtures import PassageTestCase
from tests.test_assistant_retrieval import FakeEmbedder


class EvidenceApiTests(PassageTestCase):
    def setUp(self) -> None:
        super().setUp()
        directory = tempfile.TemporaryDirectory(prefix="advisor-evidence-test-")
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "advisor.sqlite3"
        migrate_database(self.path)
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
        self.publish_catalog(self.archive_pages())
        self.sync()
        self.student = self.create_student(minor=True)
        self.client = client_for(Settings(), ServiceRuntime.for_database(self.database))
        self.client.app.state.embedder = None  # type: ignore[attr-defined]

    def get(self, question: str | None, **params: object) -> tuple[int, Any]:
        query: dict[str, object] = dict(params)
        if question is not None:
            query["q"] = question
        response = self.client.get(
            f"/api/v1/students/{self.student}/evidence",
            params=query,  # type: ignore[arg-type]
        )
        body: Any = response.json()
        return response.status_code, body

    def test_cited_passages_with_source_and_catalog_version(self) -> None:
        status, body = self.get("placement score for SYNM 31", limit=2)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "found")
        self.assertEqual(
            (body["mode"], body["fallback_reason"]), ("lexical", "embeddings_off")
        )
        hits = body["hits"]
        self.assertLessEqual(len(hits), 2)
        citation = hits[0]["citation"]
        self.assertEqual(citation["source_key"], "general-education")
        self.assertEqual(citation["catalog_edition"], "2091-2092")
        self.assertEqual(citation["stated_catalog_edition"], "2091-2092 Edition")
        self.assertTrue(
            citation["url"].startswith("https://catalog.synthetic-university.invalid/")
        )
        text = hits[0]["text"]
        self.assertEqual(
            text[citation["quote_start"] : citation["quote_end"]], citation["quote"]
        )
        self.assertIn("placement_not_recorded", [n["code"] for n in body["notices"]])
        scope = body["scope"]
        self.assertEqual(
            sorted((p["role"], p["program_key"]) for p in scope["pages"]),
            [
                ("catalog", None),
                ("catalog", None),
                ("major", "synthetic-studies-bs"),
                ("minor", "synthetic-mathematics-minor"),
            ],
        )

    def test_invalid_requests(self) -> None:
        for params, expected in (
            ({"question": None}, 422),
            ({"question": ""}, 422),
            ({"question": "x" * 501}, 422),
            ({"question": "grade", "limit": 0}, 422),
            ({"question": "grade", "limit": 21}, 422),
        ):
            question = params.pop("question")
            with self.subTest(params=params, question=str(question)[:10]):
                status, _ = self.get(question, **params)  # type: ignore[arg-type]
                self.assertEqual(status, expected)
        response = self.client.get(
            "/api/v1/students/999/evidence", params={"q": "grade"}
        )
        self.assertEqual(response.status_code, 404)
        status, body = self.get("the and of")
        self.assertEqual((status, body["status"]), (200, "unsupported_query"))

    def test_the_roadmap_is_served_when_the_index_is_empty_or_unavailable(self) -> None:
        roadmap = f"/api/v1/students/{self.student}/roadmap"
        before = self.client.get(roadmap)
        self.assertEqual(before.status_code, 200)
        self.connection.execute("DELETE FROM passage")
        self.connection.execute("DELETE FROM passage_source")
        status, body = self.get("prerequisite SYN 20")
        self.assertEqual((status, body["status"]), (200, "index_empty"))
        self.assertEqual(self.client.get(roadmap).json(), before.json())
        self.sync()
        self.connection.execute("DROP TABLE passage_fts")
        status, body = self.get("prerequisite SYN 20")
        self.assertEqual(
            (status, body["status"], body["hits"]), (200, "index_unavailable", [])
        )
        after = self.client.get(roadmap)
        self.assertEqual(after.status_code, 200)
        self.assertEqual(after.json(), before.json())

    def test_hybrid_and_offline_fallback(self) -> None:
        run = EmbeddingIndexer(self.store, FakeEmbedder()).run()
        self.assertIsNone(run.stopped)
        self.client.app.state.embedder = FakeEmbedder()  # type: ignore[attr-defined]
        status, body = self.get("Who evaluates transfer coursework?")
        self.assertEqual(
            (status, body["mode"], body["fallback_reason"]), (200, "hybrid", None)
        )
        self.client.app.state.embedder = FakeEmbedder(fail=OllamaErrorKind.UNAVAILABLE)  # type: ignore[attr-defined]
        status, body = self.get("Who evaluates transfer coursework?")
        self.assertEqual(
            (status, body["status"], body["mode"], body["fallback_reason"]),
            (200, "found", "lexical", "ollama_unavailable"),
        )

    def test_searching_changes_no_student_data(self) -> None:
        tables = ("student", "student_plan", "plan_change", "course_attempt", "passage")
        before = self.snapshot(tables)
        self.get("Can a course count toward both my major and minor?")
        self.assertEqual(self.snapshot(tables), before)
