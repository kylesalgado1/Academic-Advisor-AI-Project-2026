"""Hybrid retrieval with lexical fallback, and the embedding run (no real model).

A SYNTHETIC embedder maps text to fixed 8-dimensional vectors by keyword, so
the tests are deterministic; failures are injected as OllamaError kinds.
"""

import contextlib
import io
import json
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path

from academic_advisor.assistant import (
    EmbeddingIndexer,
    EvidenceRetriever,
    ModelIdentity,
    OllamaError,
    OllamaErrorKind,
    OllamaRequest,
    OllamaResponse,
)
from academic_advisor.assistant.__main__ import main as assistant_main
from academic_advisor.catalog.indexing import PassageIndexer
from academic_advisor.domain import StudentId
from academic_advisor.persistence import Database, migrate_database
from academic_advisor.services.evidence import (
    EvidenceStatus,
    FallbackReason,
    RetrievalMode,
)
from tests.catalog_fixtures import synthetic_manifest
from tests.passage_fixtures import PassageTestCase, unit_vector
from tests.publication_fixtures import MAJOR, MINOR, START, archive_document, page_text


def keyword_vector(text: str) -> tuple[float, ...]:
    lowered = text.lower()
    if "transfer" in lowered or "registrar" in lowered:
        return unit_vector(1)
    if "placement" in lowered or "place" in lowered:
        return unit_vector(2)
    return unit_vector(3)


class FakeEmbedder:
    """Deterministic SYNTHETIC embedder; ``fail`` makes every call raise."""

    def __init__(
        self,
        *,
        digest: str = "sha256-synthetic-1",
        dimensions: int = 8,
        fail: OllamaErrorKind | None = None,
        fail_after: int | None = None,
    ) -> None:
        self.digest = digest
        self.dimensions = dimensions
        self.fail = fail
        self.fail_after = fail_after
        self.calls = 0

    def identity(self) -> ModelIdentity:
        if self.fail is not None and self.fail_after is None:
            raise OllamaError(self.fail, f"SYNTHETIC failure: {self.fail}")
        return ModelIdentity(name="synthetic-embed:latest", digest=self.digest)

    def embed(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        self.calls += 1
        if self.fail is not None and (
            self.fail_after is None or self.calls > self.fail_after
        ):
            raise OllamaError(self.fail, f"SYNTHETIC failure: {self.fail}")
        vectors = []
        for text in texts:
            base = keyword_vector(text)
            vectors.append(
                tuple(base[i] if i < 8 else 0.25 for i in range(self.dimensions))
            )
        return tuple(vectors)


class RetrieverTests(PassageTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.archive_pages()
        self.sync()

    def embed_all(self, embedder: FakeEmbedder) -> None:
        run = EmbeddingIndexer(self.store, embedder, batch_size=4).run()
        self.assertIsNone(run.stopped)

    def test_hybrid_when_vectors_and_model_agree(self) -> None:
        embedder = FakeEmbedder()
        self.embed_all(embedder)
        result = EvidenceRetriever(self.evidence, embedder).search(
            self.scope(), "Who evaluates my transfer coursework?"
        )
        self.assertIs(result.mode, RetrievalMode.HYBRID)
        self.assertIsNone(result.fallback_reason)
        self.assertEqual(result.hits[0].citation.heading_path[-1], "Transfer Credit")
        self.assertTrue(any(h.similarity is not None for h in result.hits))

    def test_every_ollama_failure_falls_back_to_the_same_lexical_answer(self) -> None:
        self.embed_all(FakeEmbedder())
        lexical = self.evidence.search(self.scope(), "transfer coursework evaluated")
        cases = {
            OllamaErrorKind.UNAVAILABLE: FallbackReason.OLLAMA_UNAVAILABLE,
            OllamaErrorKind.TIMEOUT: FallbackReason.OLLAMA_TIMEOUT,
            OllamaErrorKind.MODEL_MISSING: FallbackReason.EMBEDDING_MODEL_MISSING,
            OllamaErrorKind.INVALID_RESPONSE: FallbackReason.INVALID_EMBEDDING_RESPONSE,
            OllamaErrorKind.HTTP_ERROR: FallbackReason.OLLAMA_UNAVAILABLE,
        }
        for kind, reason in cases.items():
            with self.subTest(kind=kind):
                result = EvidenceRetriever(
                    self.evidence, FakeEmbedder(fail=kind)
                ).search(self.scope(), "transfer coursework evaluated")
                self.assertIs(result.mode, RetrievalMode.LEXICAL)
                self.assertIs(result.fallback_reason, reason)
                self.assertEqual(result.hits, lexical.hits)

    def test_a_changed_model_or_dimension_count_is_never_compared(self) -> None:
        self.embed_all(FakeEmbedder())
        changed = EvidenceRetriever(
            self.evidence, FakeEmbedder(digest="sha256-retrained")
        ).search(self.scope(), "transfer coursework")
        self.assertIs(changed.fallback_reason, FallbackReason.EMBEDDING_MODEL_CHANGED)
        wider = EvidenceRetriever(self.evidence, FakeEmbedder(dimensions=16)).search(
            self.scope(), "transfer coursework"
        )
        self.assertIs(wider.fallback_reason, FallbackReason.EMBEDDING_MODEL_CHANGED)
        self.assertIs(wider.mode, RetrievalMode.LEXICAL)

    def test_no_stored_vectors_or_switched_off_never_contacts_the_model(self) -> None:
        embedder = FakeEmbedder()
        result = EvidenceRetriever(self.evidence, embedder).search(
            self.scope(), "transfer"
        )
        self.assertIs(result.fallback_reason, FallbackReason.NO_EMBEDDINGS)
        self.assertEqual(embedder.calls, 0)
        off = EvidenceRetriever(self.evidence, None).search(self.scope(), "transfer")
        self.assertIs(off.fallback_reason, FallbackReason.EMBEDDINGS_OFF)
        self.embed_all(embedder)
        calls = embedder.calls
        unsupported = EvidenceRetriever(self.evidence, embedder).search(
            self.scope(), "the of"
        )
        self.assertIs(unsupported.status, EvidenceStatus.UNSUPPORTED_QUERY)
        self.assertEqual(embedder.calls, calls)

    def test_students_without_a_catalog_year_never_contact_the_model(self) -> None:
        archived_student = self.create_student_without_plan()
        embedder = FakeEmbedder()
        self.embed_all(embedder)
        calls = embedder.calls
        result = EvidenceRetriever(self.evidence, embedder).search_for_student(
            archived_student, "transfer"
        )
        self.assertIs(result.status, EvidenceStatus.SCOPE_UNAVAILABLE)
        self.assertEqual(embedder.calls, calls)

    def create_student_without_plan(self) -> StudentId:
        with self.database.write() as unit:
            return unit.students.create(display_name="SYNTHETIC").student_id


class EmbeddingRunTests(PassageTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.archive_pages()
        self.sync()

    def total(self) -> int:
        with self.database.read() as unit:
            return len(unit.passages.all_passage_ids())

    def test_every_passage_is_embedded_in_bounded_batches(self) -> None:
        embedder = FakeEmbedder()
        run = EmbeddingIndexer(self.store, embedder, batch_size=3).run()
        self.assertEqual(
            (run.embedded, run.remaining, run.stopped), (self.total(), 0, None)
        )
        # One probe, then ceil(total / 3) batches.
        self.assertEqual(embedder.calls, 1 + -(-self.total() // 3))
        again = EmbeddingIndexer(self.store, embedder).run()
        self.assertEqual(again.embedded, 0)

    def test_a_limit_bounds_one_run(self) -> None:
        run = EmbeddingIndexer(
            self.store, FakeEmbedder(), batch_size=2, max_passages=5
        ).run()
        self.assertEqual(run.embedded, 5)
        self.assertEqual(run.remaining, self.total() - 5)

    def test_a_failure_keeps_finished_batches_and_the_next_run_continues(self) -> None:
        failing = FakeEmbedder(fail=OllamaErrorKind.TIMEOUT, fail_after=3)
        run = EmbeddingIndexer(self.store, failing, batch_size=2).run()
        self.assertEqual(run.embedded, 4)
        self.assertIs(run.error_kind, OllamaErrorKind.TIMEOUT)
        self.assertIsNotNone(run.stopped)
        resumed = EmbeddingIndexer(self.store, FakeEmbedder(), batch_size=2).run()
        self.assertEqual(resumed.embedded, self.total() - 4)

    def test_an_offline_model_stores_nothing(self) -> None:
        run = EmbeddingIndexer(
            self.store, FakeEmbedder(fail=OllamaErrorKind.UNAVAILABLE)
        ).run()
        self.assertIsNone(run.spec)
        self.assertIs(run.error_kind, OllamaErrorKind.UNAVAILABLE)
        self.assertEqual(self.store.models(), ())

    def test_a_new_model_version_or_changed_text_is_reembedded(self) -> None:
        EmbeddingIndexer(self.store, FakeEmbedder()).run()
        retrained = EmbeddingIndexer(
            self.store, FakeEmbedder(digest="sha256-retrained")
        ).run()
        self.assertEqual(retrained.embedded, self.total())
        (model,) = self.store.models()
        self.assertEqual(model.spec.model_digest, "sha256-retrained")
        self.archive(MINOR, page_text("minor.html").replace("restriction", "limit"))
        self.sync()
        changed = EmbeddingIndexer(
            self.store, FakeEmbedder(digest="sha256-retrained")
        ).run()
        # The replaced page's passages (all 3) are new rows; other pages keep theirs.
        self.assertEqual(changed.embedded, 3)

    def test_invalid_vectors_stop_the_run(self) -> None:
        class ZeroEmbedder(FakeEmbedder):
            def embed(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
                self.calls += 1
                if self.calls == 1:
                    return (unit_vector(0),)
                return tuple((0.0,) * 8 for _ in texts)

        run = EmbeddingIndexer(self.store, ZeroEmbedder()).run()
        self.assertEqual(run.embedded, 0)
        self.assertIs(run.error_kind, OllamaErrorKind.INVALID_RESPONSE)

    def test_arguments_are_bounded(self) -> None:
        for values in ({"batch_size": 0}, {"batch_size": 65}, {"max_passages": 0}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                EmbeddingIndexer(self.store, FakeEmbedder(), **values)


class FakeOllama:
    """Answers /api/tags and /api/embed like a local Ollama (SYNTHETIC)."""

    def __init__(self, *, down: bool = False) -> None:
        self.down = down

    def __call__(self, request: OllamaRequest) -> OllamaResponse:
        if self.down:
            raise OllamaError(OllamaErrorKind.UNAVAILABLE, "connection refused")
        body: dict[str, object]
        if request.path == "/api/tags":
            body = {"models": [{"name": "embeddinggemma:latest", "digest": "sha256-x"}]}
        else:
            inputs = json.loads(request.body or b"{}")["input"]
            body = {
                "model": "embeddinggemma",
                "embeddings": [list(keyword_vector(text)) for text in inputs],
            }
        return OllamaResponse(status=200, body=json.dumps(body).encode())


class CommandLineTests(unittest.TestCase):
    def test_status_embed_search_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "advisor.sqlite3"
            migrate_database(path)
            database = Database.open(path)
            archive_document(
                database,
                synthetic_manifest(),
                identity=MAJOR,
                html=page_text("major.html"),
                at=START,
            )
            PassageIndexer(database, synthetic_manifest()).sync()
            env = Path(directory) / "test.env"
            env.write_text("ADVISOR_RETRIEVAL_EMBEDDINGS=auto\n", encoding="utf-8")

            def run(*args: str, ollama: FakeOllama | None = None) -> tuple[int, str]:
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    code = assistant_main(
                        ["--database", str(path), "--env-file", str(env), *args],
                        transport=ollama or FakeOllama(),
                    )
                return code, out.getvalue()

            code, out = run("status")
            self.assertEqual(code, 0, out)
            self.assertIn("Stored vectors: none", out)
            self.assertIn("embeddinggemma:latest installed", out)
            code, out = run("embed", "--batch-size", "2")
            self.assertEqual(code, 0, out)
            self.assertIn("embedded 4 passage(s), 0 remaining", out)
            code, out = run("status", ollama=FakeOllama(down=True))
            self.assertEqual(code, 1)
            self.assertIn("unavailable", out)
            code, out = run("embed", ollama=FakeOllama(down=True))
            self.assertEqual(code, 1)
            self.assertIn("Stopped:", out)
            code, out = run("search", "--student", "1", "grade")
            self.assertEqual(code, 1)
            self.assertIn("student", out)
            code, out = run("clear-embeddings")
            self.assertEqual((code, out.strip()), (0, "Deleted 4 stored vector(s)."))
            env.write_text("ADVISOR_RETRIEVAL_EMBEDDINGS=off\n", encoding="utf-8")
            code, out = run("embed")
            self.assertEqual(code, 2)
            self.assertIn("switched off", out)
            env.write_text(
                "OLLAMA_BASE_URL=https://api.example.com\n", encoding="utf-8"
            )
            code, out = run("status")
            self.assertEqual(code, 2)
            self.assertIn("Hosted model services are not supported", out)


if __name__ == "__main__":
    unittest.main()
