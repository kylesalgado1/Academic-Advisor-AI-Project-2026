"""Indexing archived SYNTHETIC pages into the passage index (in-memory DB)."""

import contextlib
import io
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from academic_advisor.catalog.__main__ import main as catalog_main
from academic_advisor.catalog.indexing import IndexChange
from academic_advisor.domain import (
    ConflictError,
    FetchOutcome,
    InvalidInputError,
    NewSourceFetch,
    NewSourceRetrieval,
)
from academic_advisor.domain.passages import (
    NewEmbedding,
    NewPassage,
    NewPassageSource,
    encode_vector,
)
from academic_advisor.persistence import Database, connect, migrate_database
from tests.catalog_fixtures import FIXTURES, synthetic_manifest
from tests.passage_fixtures import (
    FAKE_MODEL,
    NEXT_SPAN,
    SPAN,
    PassageTestCase,
    edition_shifted,
    unit_vector,
)
from tests.publication_fixtures import MAJOR, MINOR, START, archive_document, page_text
from tests.repository_fixtures import present
from tests.synthetic_catalog import rows, scalar

FTS_ROWS = "SELECT count(*) FROM passage_fts WHERE passage_fts MATCH ?"


class SyncTests(PassageTestCase):
    def test_every_verified_page_is_indexed_with_provenance(self) -> None:
        archived = self.archive_pages()
        report = self.sync()
        self.assertEqual(report.count(IndexChange.ADDED), 5)
        self.assertFalse(report.failed)
        self.assertFalse(report.lexical_index_rebuilt)
        with self.database.read() as unit:
            sources = {s.identity.key: s for s in unit.passages.list_sources()}
            minor = sources["synthetic-mathematics-minor"]
            self.assertEqual(minor.source_retrieval_id, archived.minor)
            self.assertEqual(minor.edition, SPAN)
            self.assertEqual(minor.stated_catalog_edition, "2091-2092 Edition")
            self.assertEqual(minor.page_heading, "Minor in Synthetic Mathematics")
            self.assertEqual(minor.identity, MINOR)
            retrieval = unit.provenance.get_retrieval(archived.minor)
            self.assertEqual(minor.document_sha256, retrieval.document.sha256)
            self.assertEqual(minor.url, retrieval.final_url)
            passages = unit.passages.list_passages(minor.passage_source_id)
        self.assertEqual([p.ordinal for p in passages], [1, 2, 3])
        self.assertTrue(all(p.intact for p in passages))
        self.assertTrue(
            all(
                p.passage_key.startswith(
                    "synthetic-university:synthetic-mathematics-minor:2091-2092:"
                )
                for p in passages
            )
        )
        # Two GE sections (one nested) and the minor's overlap section.
        self.assertEqual(scalar(self.connection, FTS_ROWS, ('"overlap"',)), 3)

    def test_rerunning_is_a_no_op_that_writes_nothing(self) -> None:
        self.archive_pages()
        self.sync()
        tables = ("passage_source", "passage", "passage_embedding", "embedding_model")
        before = self.snapshot(tables)
        report = self.sync()
        self.assertEqual(report.count(IndexChange.UNCHANGED), 5)
        self.assertEqual(self.snapshot(tables), before)

    def test_identical_bytes_archived_again_are_not_indexed_again(self) -> None:
        archived = self.archive_pages()
        self.sync()
        again = self.archive(MAJOR, page_text("major.html"))
        self.assertNotEqual(again, archived.major)
        report = self.sync()
        self.assertEqual(report.count(IndexChange.UNCHANGED), 5)
        with self.database.read() as unit:
            source = present(
                unit.passages.find_source(self.university_id, MAJOR.key, SPAN)
            )
        self.assertEqual(source.source_retrieval_id, archived.major)

    def test_a_changed_page_replaces_its_passages_and_vectors(self) -> None:
        self.archive_pages()
        self.sync()
        with self.database.read() as unit:
            old = present(
                unit.passages.find_source(self.university_id, MAJOR.key, SPAN)
            )
            old_passages = unit.passages.list_passages(old.passage_source_id)
        model = self.store.prepare(FAKE_MODEL)
        targets = self.store.pending(model, limit=100)
        self.store.store(
            model, [(t, unit_vector(i % 8)) for i, t in enumerate(targets)]
        )
        changed = (
            page_text("major.html")
            .replace("Grade of &quot;C-&quot;", "Grade of &quot;C&quot;")
            .replace('Grade of "C-"', 'Grade of "C"')
        )
        self.assertNotEqual(changed, page_text("major.html"))
        replacement = self.archive(MAJOR, changed)
        report = self.sync()
        self.assertEqual(report.count(IndexChange.REPLACED), 1)
        with self.database.read() as unit:
            new = present(
                unit.passages.find_source(self.university_id, MAJOR.key, SPAN)
            )
            self.assertEqual(new.source_retrieval_id, replacement)
            new_passages = unit.passages.list_passages(new.passage_source_id)
        old_keys = {p.passage_key for p in old_passages}
        new_keys = {p.passage_key for p in new_passages}
        # Unchanged sections keep their stable keys; the edited one is new.
        self.assertEqual(len(old_keys - new_keys), 1)
        self.assertEqual(len(new_keys - old_keys), 1)
        self.assertEqual(
            scalar(
                self.connection,
                "SELECT count(*) FROM passage_embedding WHERE passage_id IN "
                "(SELECT passage_id FROM passage WHERE passage_source_id = ?)",
                (new.passage_source_id,),
            ),
            0,
        )
        self.assertNotIn('Grade of "C-"', "".join(p.body_text for p in new_passages))
        with self.database.write() as unit:
            self.assertTrue(unit.passages.lexical_index_intact())
        self.assertEqual(
            scalar(self.connection, "SELECT count(*) FROM passage_source"), 5
        )

    def test_each_stated_edition_is_indexed_separately(self) -> None:
        self.archive_pages()
        self.archive(MAJOR, edition_shifted(page_text("major.html")))
        report = self.sync()
        self.assertEqual(report.count(IndexChange.ADDED), 6)
        with self.database.read() as unit:
            editions = {(e.edition, e.sources) for e in unit.passages.list_editions()}
        self.assertEqual(editions, {(SPAN, 5), (NEXT_SPAN, 1)})

    def test_only_retrievals_archived_by_a_verified_fetch_are_indexed(self) -> None:
        self.archive_pages()
        with self.database.write() as unit:
            unit.provenance.archive_retrieval(
                NewSourceRetrieval(
                    university_id=self.university_id,
                    requested_url="https://catalog.synthetic-university.invalid/unlogged/",
                    final_url="https://catalog.synthetic-university.invalid/unlogged/",
                    http_status=200,
                    retrieved_at=self.clock(),
                    media_type="text/html",
                    content=b"<html><body><div id='content'>x</div></body></html>",
                    response_metadata={},
                    stated_catalog_edition="2091-2092 Edition",
                )
            )
        report = self.sync()
        self.assertEqual(len(report.pages), 5)

    def test_a_retrieval_without_a_recognizable_edition_is_skipped(self) -> None:
        self.archive_pages()
        url = (
            "https://catalog.synthetic-university.invalid/colleges/academic-affairs/x/"
        )
        with self.database.write() as unit:
            stored = unit.provenance.archive_retrieval(
                NewSourceRetrieval(
                    university_id=self.university_id,
                    requested_url=url,
                    final_url=url,
                    http_status=200,
                    retrieved_at=self.clock(),
                    media_type="text/html",
                    content=b"<html><body>SYNTHETIC</body></html>",
                    response_metadata={},
                    stated_catalog_edition="Spring Edition",
                )
            )
            unit.provenance.record_fetch(
                NewSourceFetch(
                    university_id=self.university_id,
                    identity=MAJOR,
                    requested_url=url,
                    discovered_from_retrieval_id=None,
                    expected_heading="BS in Synthetic Studies",
                    outcome=FetchOutcome.ARCHIVED,
                    http_status=200,
                    request_count=1,
                    source_retrieval_id=stored.retrieval.source_retrieval_id,
                    observed_heading="BS in Synthetic Studies",
                    observed_edition="Spring Edition",
                    started_at=self.clock(),
                    finished_at=self.clock(),
                )
            )
        report = self.sync()
        self.assertEqual(
            report.skipped_retrievals, (stored.retrieval.source_retrieval_id,)
        )
        self.assertEqual(report.count(IndexChange.ADDED), 5)

    def test_an_unreadable_newer_page_fails_and_keeps_the_indexed_one(self) -> None:
        archived = self.archive_pages()
        self.sync()
        # Archived as 2091-2092 but its main content id is gone.
        broken = page_text("major.html").replace('id="content"', 'id="elsewhere"')
        self.archive(MAJOR, broken)
        report = self.sync()
        self.assertTrue(report.failed)
        (failed,) = [p for p in report.pages if p.change is IndexChange.FAILED]
        self.assertEqual(failed.source_key, MAJOR.key)
        self.assertIn("#content", failed.detail or "")
        with self.database.read() as unit:
            kept = present(
                unit.passages.find_source(self.university_id, MAJOR.key, SPAN)
            )
            superseded = unit.passages.superseded_sources([kept.passage_source_id])
        self.assertEqual(kept.source_retrieval_id, archived.major)
        # The archive now holds newer text, so the kept page is superseded.
        self.assertEqual(len(superseded), 1)

    def test_rebuild_rereads_every_page_with_the_same_keys(self) -> None:
        self.archive_pages()
        self.sync()
        keys = rows(self.connection, "SELECT passage_key FROM passage ORDER BY 1")
        report = self.sync(rebuild=True)
        self.assertEqual(report.count(IndexChange.REPLACED), 5)
        self.assertEqual(
            rows(self.connection, "SELECT passage_key FROM passage ORDER BY 1"), keys
        )

    def test_a_damaged_full_text_index_is_detected_and_rebuilt(self) -> None:
        self.archive_pages()
        self.sync()
        # Remove one passage from the index while its row stays.
        self.connection.execute(
            "INSERT INTO passage_fts (passage_fts, rowid, heading_text, body_text) "
            "SELECT 'delete', passage_id, heading_text, body_text FROM passage "
            "ORDER BY passage_id LIMIT 1"
        )
        with self.database.write() as unit:
            self.assertFalse(unit.passages.lexical_index_intact())
        report = self.sync()
        self.assertTrue(report.lexical_index_rebuilt)
        with self.database.write() as unit:
            self.assertTrue(unit.passages.lexical_index_intact())

    def test_verify_reports_corrupted_and_superseded_passages(self) -> None:
        self.archive_pages()
        self.sync()
        self.assertTrue(self.indexer.verify().healthy)
        self.connection.execute("DROP TRIGGER passage_immutable")
        self.connection.execute(
            "UPDATE passage SET body_text = 'SYNTHETIC tampered text' "
            "WHERE passage_id = (SELECT min(passage_id) FROM passage)"
        )
        self.archive(MINOR, page_text("minor.html").replace("7", "8"))
        verification = self.indexer.verify()
        self.assertFalse(verification.healthy)
        self.assertEqual(len(verification.corrupted_passage_keys), 1)
        self.assertEqual(
            verification.superseded_source_keys,
            ("synthetic-university:synthetic-mathematics-minor:2091-2092",),
        )

    def test_nothing_archived_means_an_empty_report(self) -> None:
        report = self.sync()
        self.assertEqual((report.pages, report.skipped_retrievals), ((), ()))


class RepositoryRuleTests(PassageTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.archived = self.archive_pages()
        self.sync()

    def page(self, **changes: object) -> NewPassageSource:
        with self.database.read() as unit:
            retrieval = unit.provenance.get_retrieval(self.archived.minor)
        values: dict[str, object] = {
            "university_id": self.university_id,
            "source_retrieval_id": self.archived.minor,
            "identity": MINOR,
            "stated_catalog_edition": "2091-2092 Edition",
            "edition": NEXT_SPAN,
            "page_heading": "Minor in Synthetic Mathematics",
            "document_sha256": retrieval.document.sha256,
            "normalizer_version": "passages-1",
            "passages": (
                NewPassage(
                    passage_key="synthetic-university:x:2092-2093:0123456789abcdef",
                    ordinal=1,
                    heading_path=("Minor in Synthetic Mathematics",),
                    body_text="SYNTHETIC",
                    locator="p[1]",
                ),
            ),
        }
        values.update(changes)
        return NewPassageSource(**values)  # type: ignore[arg-type]

    def test_a_page_must_match_its_retrieval(self) -> None:
        for change in (
            {"document_sha256": "0" * 64},
            {"stated_catalog_edition": "2092-2093 Edition"},
        ):
            page = self.page(**change)
            with (
                self.subTest(change=change),
                self.assertRaises(ConflictError),
                self.database.write() as unit,
            ):
                unit.passages.replace_source(page)

    def test_the_same_bytes_and_normalizer_are_not_written_again(self) -> None:
        with self.database.read() as unit:
            indexed = present(
                unit.passages.find_source(self.university_id, MINOR.key, SPAN)
            )
            passages = unit.passages.list_passages(indexed.passage_source_id)
        page = self.page(
            edition=SPAN,
            passages=tuple(
                NewPassage(
                    passage_key=p.passage_key,
                    ordinal=p.ordinal,
                    heading_path=p.heading_path,
                    body_text=p.body_text,
                    locator=p.locator,
                )
                for p in passages
            ),
        )
        with self.database.write() as unit:
            written = unit.passages.replace_source(page)
        self.assertEqual(written.change, "unchanged")
        self.assertEqual(written.source, indexed)

    def test_page_input_is_validated(self) -> None:
        for change in (
            {"passages": (self.page().passages[0], self.page().passages[0])},
            {"normalizer_version": "Bad Version"},
            {"document_sha256": "XYZ"},
        ):
            with self.subTest(change=change), self.assertRaises(InvalidInputError):
                self.page(**change)

    def test_passages_and_pages_are_immutable(self) -> None:
        for sql in (
            "UPDATE passage SET body_text = 'x'",
            "UPDATE passage_source SET page_heading = 'x'",
        ):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                self.connection.execute(sql)

    def test_vectors_must_fit_their_model_and_passage(self) -> None:
        model = self.store.prepare(FAKE_MODEL)
        (target,) = self.store.pending(model, limit=1)
        with self.database.write() as unit:
            self.assertEqual(
                unit.passages.store_embeddings(
                    model.embedding_model_id,
                    [
                        NewEmbedding(
                            passage_id=target.passage_id,
                            text_sha256="f" * 64,
                            vector=encode_vector(unit_vector(0), dimensions=8),
                        )
                    ],
                ),
                0,
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.connection.execute(
                "INSERT INTO passage_embedding (passage_id, embedding_model_id, "
                "text_sha256, vector, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    target.passage_id,
                    model.embedding_model_id,
                    target.text_sha256,
                    b"\x00" * 16,
                    "2091-04-01T09:00:00.000Z",
                ),
            )
        with self.assertRaises(InvalidInputError):
            encode_vector((0.0,) * 8, dimensions=8)
        with self.assertRaises(InvalidInputError):
            encode_vector((float("nan"),) + (1.0,) * 7, dimensions=8)
        with self.assertRaises(InvalidInputError):
            encode_vector((1.0,) * 7, dimensions=8)

    def test_a_new_model_identity_drops_every_old_vector(self) -> None:
        model = self.store.prepare(FAKE_MODEL)
        targets = self.store.pending(model, limit=5)
        stored = self.store.store(model, [(t, unit_vector(1)) for t in targets])
        self.assertEqual(stored, 5)
        self.assertEqual(self.store.store(model, [(targets[0], unit_vector(1))]), 0)
        other = self.store.prepare(replace(FAKE_MODEL, model_digest="sha256-other"))
        (only,) = self.store.models()
        self.assertEqual(only.embedding_model_id, other.embedding_model_id)
        self.assertEqual(only.embedded_passages, 0)
        self.assertEqual(self.store.clear(), 0)
        self.assertEqual(self.store.models(), ())


class CommandLineTests(unittest.TestCase):
    def test_index_and_status_on_a_database_file(self) -> None:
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
            manifest = str(FIXTURES / "synthetic_manifest.json")

            def run(*args: str) -> tuple[int, str]:
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    code = catalog_main(
                        ["--database", str(path), "--manifest", manifest, *args]
                    )
                return code, out.getvalue()

            code, out = run("index-status")
            self.assertEqual(code, 0)
            self.assertIn("The passage index is empty", out)
            code, out = run("index")
            self.assertEqual(code, 0, out)
            self.assertIn("added     synthetic-studies-bs 2091-2092", out)
            self.assertIn("1 added, 0 replaced, 0 unchanged", out)
            code, out = run("index-status", "--verify")
            self.assertEqual(code, 0, out)
            self.assertIn("synthetic-university 2091-2092: 1 page(s)", out)
            self.assertIn("The index is consistent.", out)
            with contextlib.closing(connect(path)) as connection:
                connection.execute("DROP TRIGGER passage_immutable")
                connection.execute("UPDATE passage SET body_text = 'tampered'")
            code, out = run("index-status", "--verify")
            self.assertEqual(code, 1)
            self.assertIn("corrupted (never served)", out)


if __name__ == "__main__":
    unittest.main()
