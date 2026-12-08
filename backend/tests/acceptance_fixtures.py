"""SYNTHETIC end-to-end cases for the acceptance tests (routine and live).

:class:`JourneyCase`: a database file created by the migrations, the
minor-selector SYNTHETIC catalog (computing and health majors, a verified
mathematics minor), and a student onboarded from scratch over HTTP with
every kind of academic start; Ollama offline unless a test points the app
elsewhere (:meth:`JourneyCase.use_ollama`).

:class:`RagCase`: archived SYNTHETIC official pages, reviewed, published,
and indexed as passages in a database file, a student with the SYNTHETIC
major and minor, and checks that every cited passage and fact citation
comes from a verified archive.

Used by :mod:`tests.test_acceptance` (stand-in or offline Ollama) and the
opt-in :mod:`tests.test_live_ollama` (a real local Ollama). None of it is
Sacramento State data.
"""

import contextlib
import logging
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final

from fastapi.testclient import TestClient

from academic_advisor.api.app import create_app
from academic_advisor.assistant import (
    AssistantMonitor,
    OllamaChatModel,
    OllamaClient,
    OllamaEmbedder,
)
from academic_advisor.catalog.indexing import PassageIndexer
from academic_advisor.catalog.publication import CatalogPublisher, CatalogReviewer
from academic_advisor.config import (
    DEFAULT_OLLAMA_CHAT_MODEL,
    DEFAULT_OLLAMA_EMBED_MODEL,
    Settings,
)
from academic_advisor.persistence import Database, connect, migrate_database
from academic_advisor.services.evidence import EmbeddingStore, EvidenceService
from academic_advisor.services.runtime import ServiceRuntime
from tests.advisor_fixtures import closed_port
from tests.api_fixtures import API, BASE_URL, ApiTestCase, client_for
from tests.minor_selector_fixtures import (
    PLACEMENT,
    VERIFIED,
    MinorSelectorCatalog,
    build_minor_selector_catalog,
)
from tests.passage_fixtures import PassageTestCase

#: Tables holding academic records and plan history: only a confirmed
#: change may add a row (a reply, preview, status check, or failure never).
RECORD_TABLES: Final = (
    "course_attempt",
    "eligibility_evidence",
    "starting_course_preference",
    "experience_record",
    "external_credit",
    "plan_change",
)
_COUNT: Final = {
    table: f"SELECT count(*) FROM {table}"  # noqa: S608 - fixed table names
    for table in RECORD_TABLES
}
COURSEWORK: Final = (
    {"course_code": "SYNC 10", "grade": "A"},
    {"course_code": "SYNR 30", "grade": "B", "verification": VERIFIED},
    {"course_code": "SYNG 1", "grade": "A"},
    {"course_code": "SYNE 5", "grade": "B"},
)
EXPERIENCE: Final = {
    "description": "SYNTHETIC self-taught Python programming",
    "subject": "SYNC",
    "related_course_code": "SYNC 30",
}
#: Each course's display status right after onboarding (computing, no minor).
ONBOARDED: Final = {
    "SYNC 10": "counts",
    "SYNC 20": "available",
    "SYNC 30": "locked",
    "SYNE 5": "not_applicable",
    "SYNG 1": "counts",
    "SYNG 2": "available",
    "SYNR 30": "counts",
}


class JourneyCase(ApiTestCase):
    """A fresh student on the minor-selector catalog; Ollama offline."""

    base: str
    #: The longest one advisor answer may take (two model calls at most).
    answer_bound_seconds: float = 10.0

    def setUp(self) -> None:
        super().setUp()
        self.selector: MinorSelectorCatalog = build_minor_selector_catalog(
            self.connection
        )
        self.offline = f"http://127.0.0.1:{closed_port()}"
        self.use_ollama(self.offline)
        self.keys = 0

    def use_ollama(
        self,
        url: str,
        *,
        timeout: float = 2.0,
        chat_model: str = DEFAULT_OLLAMA_CHAT_MODEL,
        embed_model: str = DEFAULT_OLLAMA_EMBED_MODEL,
    ) -> None:
        """Point the chat model, embedder, and status check at ``url``."""
        state = self.client.app.state  # type: ignore[attr-defined]
        state.chat_model = OllamaChatModel(
            OllamaClient(url, timeout_seconds=timeout), chat_model
        )
        state.embedder = OllamaEmbedder(
            OllamaClient(url, timeout_seconds=timeout), embed_model
        )
        state.assistant_monitor = AssistantMonitor.from_settings(
            Settings(
                ollama_base_url=url,
                ollama_chat_model=chat_model,
                ollama_embed_model=embed_model,
            ),
            locate=lambda name: None,
        )

    def key(self) -> str:
        self.keys += 1
        return f"acceptance-key-{self.keys:04d}"

    # -- onboarding from scratch ----------------------------------------------------

    def onboard(self) -> str:
        """Create a student and answer onboarding over HTTP; returns its URL."""
        created = self.ok(
            "POST", f"{API}/students", {"display_name": "SYNTHETIC student"}, 201
        )
        self.assertFalse(created["roadmap_ready"])
        self.assertEqual(
            [q["key"] for q in created["missing_required"]],
            ["catalog_year", "major", "academic_history"],
        )
        base = f"{API}/students/{created['student_id']}"
        steps = f"{base}/onboarding"
        self.ok(
            "PUT",
            f"{steps}/catalog-year",
            {
                "university_id": self.selector.university_id,
                "catalog_edition_id": self.selector.catalog_edition_id,
            },
        )
        self.ok(
            "PUT",
            f"{steps}/major",
            {"program_edition_id": self.selector.programs["computing"]},
        )
        self.ok("PUT", f"{steps}/minor", {"answer": "none"})
        # The four kinds of academic start, each recorded as what it is.
        started = self.ok(
            "PUT",
            f"{steps}/starting-points/SYNR",
            {"answer": "provided", "course_code": "SYNR 31"},
        )
        self.assertEqual(started["starting_point"]["classification"], "planned")
        for record in COURSEWORK:
            self.ok("POST", f"{steps}/history/coursework", record, 201)
        self.ok("POST", f"{steps}/history/placements", PLACEMENT, 201)
        self.ok("POST", f"{steps}/history/experiences", EXPERIENCE, 201)
        done = self.ok("POST", f"{steps}/complete")
        self.assertEqual(done["state"], "complete")
        self.assertTrue(done["roadmap_ready"])
        self.base = base
        return base

    # -- reading state ------------------------------------------------------------

    def roadmap(self, student: int | None = None) -> Any:
        return self.ok("GET", f"{self.base}/roadmap")

    def nodes(self) -> dict[str, Any]:
        return {n["course_code"]: n for n in self.roadmap()["roadmap"]["nodes"]}

    def course_statuses(self) -> dict[str, str]:
        return {code: node["status"] for code, node in self.nodes().items()}

    def academic_history(self) -> dict[str, list[tuple[object, ...]]]:
        """The academic profile as (kind, course, classification) rows."""
        profile = self.ok("GET", self.base)["profile"]
        return {
            "starting_points": [
                (e["course_code"], e["classification"])
                for e in profile["starting_points"]
            ],
            "coursework": [
                (e["course_code"], e["grade"], e["classification"])
                for e in profile["coursework"]
            ],
            "placements": [
                (e["kind"], e["course_code"], e["classification"])
                for e in profile["placements"]
            ],
            "experiences": [
                (e["related_course_code"], e["classification"])
                for e in profile["experiences"]
            ],
            "external_credits": [
                (e["kind"], e["classification"]) for e in profile["external_credits"]
            ],
        }

    def records(self) -> tuple[Any, ...]:
        """Rows of every record table, the progress version, and statuses."""
        counts = tuple(
            self.connection.execute(_COUNT[table]).fetchone()[0]
            for table in RECORD_TABLES
        )
        roadmap = self.roadmap()
        statuses = {n["course_code"]: n["status"] for n in roadmap["roadmap"]["nodes"]}
        return counts, roadmap["progress_version"], statuses

    # -- changes ------------------------------------------------------------------

    def change_plan(self, change: dict[str, object]) -> Any:
        preview = self.ok(
            "POST", f"{self.base}/plan/changes/preview", {"change": change}
        )
        self.assertTrue(preview["can_apply"], preview["conflicts"])
        return self.ok(
            "POST",
            f"{self.base}/plan/changes/confirm",
            {
                "change": preview["change"],
                "expected_progress_version": preview["progress_version"],
                "idempotency_key": self.key(),
            },
        )

    def ask(self, message: str) -> Any:
        started = time.monotonic()
        reply = self.ok("POST", f"{self.base}/advisor/messages", {"message": message})
        # Bounded: the offline model answers at once, a hanging one within
        # its time limit (two model calls at most).
        self.assertLess(time.monotonic() - started, self.answer_bound_seconds)
        return reply

    def batch_items(self, action: Any) -> list[dict[str, object]]:
        return [
            {
                "operation": action["operation"],
                "course": {k: v for k, v in course.items() if v is not None},
            }
            for course in action["courses"]
        ]

    def confirmation(self, preview: Any, key: str) -> dict[str, object]:
        confirmation = preview["confirmation"]
        return {
            "token": confirmation["token"],
            "idempotency_key": key,
            "expected_progress_version": confirmation["progress_version"],
            "consent": confirmation["consent"],
            "source": "chat",
        }

    @contextlib.contextmanager
    def reloaded(self) -> Iterator[TestClient]:
        """A new app and runtime on the same database file (a server restart)."""
        app = create_app(
            Settings(database_path=self.path, ollama_base_url=self.offline),
            runtime=ServiceRuntime.for_path(self.path),
        )
        with (
            self.assertLogs("academic_advisor.assistant", logging.WARNING) as logs,
            TestClient(app, base_url=BASE_URL) as client,
        ):
            app.state.assistant_startup_check.join(timeout=10)
            yield client
        self.assertIn("AI advisor unavailable", logs.output[0])


# ---------------------------------------------------------------------------
# Retrieval-augmented answers from verified catalog passages
# ---------------------------------------------------------------------------

#: Every passage a source cites, with how its page was archived.
_PASSAGE_PROVENANCE: Final = (
    "SELECT p.body_text, f.outcome, r.stated_catalog_edition, r.final_url "
    "FROM passage p "
    "JOIN passage_source s ON s.passage_source_id = p.passage_source_id "
    "JOIN source_retrieval r ON r.source_retrieval_id = s.source_retrieval_id "
    "JOIN source_fetch f ON f.source_retrieval_id = r.source_retrieval_id "
    "WHERE p.passage_key = ?"
)
_CITATION_PROVENANCE: Final = (
    "SELECT c.review_decision, f.outcome, r.final_url "
    "FROM source_citation c "
    "JOIN source_retrieval r ON r.source_retrieval_id = c.source_retrieval_id "
    "JOIN source_fetch f ON f.source_retrieval_id = r.source_retrieval_id "
    "WHERE c.source_citation_id = ?"
)
RECORD_ROWS: Final = "SELECT count(*) FROM course_attempt"


class RagCase(PassageTestCase):
    """Archived, reviewed, published, and indexed SYNTHETIC pages over HTTP."""

    def setUp(self) -> None:
        super().setUp()
        directory = tempfile.TemporaryDirectory(prefix="advisor-acceptance-")
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "advisor.sqlite3"
        self.assertTrue(migrate_database(self.path).applied)
        self.connection = connect(self.path)
        self.addCleanup(self.connection.close)
        self.database = Database.open(self.path, clock=self.clock)
        self.rebuild_services()
        self.publish_catalog(self.archive_pages())
        report = self.sync()
        self.assertFalse(report.failed)
        self.student = self.create_student(minor=True)
        self.client = client_for(Settings(), ServiceRuntime.for_database(self.database))

    def rebuild_services(self) -> None:
        """The publication and index services, on the database file."""
        self.reviewer = CatalogReviewer(self.database, self.manifest)
        self.publisher = CatalogPublisher(
            self.database, self.manifest, clock=self.clock
        )
        self.indexer = PassageIndexer(self.database, self.manifest)
        self.evidence = EvidenceService(self.database)
        self.store = EmbeddingStore(self.database)

    def use_ollama(
        self,
        url: str,
        *,
        timeout: float = 5.0,
        chat_model: str = DEFAULT_OLLAMA_CHAT_MODEL,
        embed_model: str = DEFAULT_OLLAMA_EMBED_MODEL,
    ) -> None:
        state = self.client.app.state  # type: ignore[attr-defined]
        state.embedder = OllamaEmbedder(
            OllamaClient(url, timeout_seconds=timeout), embed_model
        )
        state.chat_model = OllamaChatModel(
            OllamaClient(url, timeout_seconds=timeout), chat_model
        )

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

    def assert_cited_from_verified_archives(self, explanation: Any) -> None:
        """Each source is a stored passage of a verified archive; each fact
        citation is an approved statement of a verified archive."""
        edition = "2091-2092"
        for source in explanation["sources"]:
            row = self.connection.execute(
                _PASSAGE_PROVENANCE, (source["passage_key"],)
            ).fetchone()
            self.assertIsNotNone(row, source["passage_key"])
            body, outcome, stated, url = row
            self.assertEqual(outcome, "archived")
            self.assertIn(edition, stated)
            citation = source["citation"]
            self.assertEqual(citation["url"], url)
            self.assertEqual(source["text"], body)
            self.assertEqual(
                body[citation["quote_start"] : citation["quote_end"]],
                citation["quote"],
            )
        cited = [c for fact in explanation["facts"] for c in fact["citations"]]
        self.assertTrue(cited)
        for citation in cited:
            row = self.connection.execute(
                _CITATION_PROVENANCE, (citation["source_citation_id"],)
            ).fetchone()
            self.assertIsNotNone(row)
            decision, outcome, url = row
            self.assertEqual((decision, outcome), ("approved", "archived"))
            self.assertEqual(citation["url"], url)
