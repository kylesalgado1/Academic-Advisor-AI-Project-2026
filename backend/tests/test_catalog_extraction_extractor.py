"""Extraction from archived retrievals, and the ``extract`` command.

Pages are SYNTHETIC, NONAUTHORITATIVE fixtures archived through the real
archiver over a scripted transport; nothing touches the network.
"""

import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from academic_advisor.catalog.__main__ import main
from academic_advisor.catalog.extraction import (
    CandidateExtractor,
    CandidateStatus,
    CourseListingExtraction,
    ExtractionError,
    RequirementsExtraction,
    SourceUnavailable,
    extraction_json,
)
from academic_advisor.domain.catalog import NewUniversity
from academic_advisor.domain.identifiers import SourceRetrievalId
from academic_advisor.domain.provenance import NewSourceRetrieval
from academic_advisor.persistence import migrate_database
from tests.catalog_fixtures import (
    FIXTURES,
    MAJOR_KEY,
    MAJOR_URL,
    SYN_LISTING_URL,
    SYNM_LISTING_URL,
    ArchiveTestCase,
    FakeTime,
    FakeTransport,
    fixture_bytes,
    page,
    status,
)
from tests.extraction_fixtures import describe
from tests.onboarding_fixtures import instance_of
from tests.repository_fixtures import present
from tests.synthetic_catalog import stored_tables

MANIFEST = str(FIXTURES / "synthetic_manifest.json")


class CandidateExtractorTests(ArchiveTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.transport.add(MAJOR_URL, page("program_major.html"))
        self.archiver.fetch_program_pages([MAJOR_KEY])
        self.transport.add(SYN_LISTING_URL, page("course_listing_syn.html"))
        # The SYNM listing answers with the SYN page: it fails verification.
        self.transport.add(SYNM_LISTING_URL, page("course_listing_syn.html"))
        self.archiver.fetch_discovered(
            SourceRetrievalId(1), ["courses-syn", "courses-synm"]
        )
        self.extractor = CandidateExtractor(self.database, self.manifest)

    def all_tables(self) -> dict[str, list[tuple[object, ...]]]:
        return self.snapshot(stored_tables(self.connection))

    def test_program_page_is_extracted_with_source_and_related_sources(self) -> None:
        before = self.all_tables()
        extraction = instance_of(
            self.extractor.extract_retrieval(SourceRetrievalId(1)),
            RequirementsExtraction,
        )
        self.assertEqual(self.all_tables(), before)  # read-only
        source = extraction.source
        self.assertEqual(
            (source.retrieval_id, source.url, source.stated_edition, source.heading),
            (1, MAJOR_URL, "2091-2092 Edition", "BS in Synthetic Studies"),
        )
        self.assertEqual(source.identity.key, MAJOR_KEY)
        self.assertEqual(len(present(source.sha256)), 64)
        related = {r.subject: r for r in extraction.related_sources}
        self.assertEqual(related["SYN"].retrieval_id, 2)
        self.assertIsNone(related["SYNM"].retrieval_id)
        self.assertEqual(related["SYNM"].latest_outcome, "identity_mismatch")
        self.assertEqual(related["NOLINK"].detail, "Never fetched.")
        unavailable = [
            f.message
            for f in extraction.flags
            if f.code.value == "related_source_unavailable"
        ]
        self.assertEqual(len(unavailable), 2)
        self.assertTrue(extraction.sections)

    def test_course_page_is_extracted_deterministically(self) -> None:
        first = instance_of(
            self.extractor.extract_retrieval(SourceRetrievalId(2)),
            CourseListingExtraction,
        )
        second = self.extractor.extract_retrieval(SourceRetrievalId(2))
        self.assertEqual(first, second)
        self.assertEqual(extraction_json(first), extraction_json(second))
        self.assertEqual(first.subject, "SYN")
        syn20 = first.courses[1]
        self.assertEqual(str(syn20.code), "SYN 20")
        # "SYN 10 (SYNTHETIC)." has a parenthetical remark: flagged, not guessed.
        self.assertEqual(
            describe(syn20.requisites[0].expression),
            "<unparsed: SYN 10 (SYNTHETIC)>",
        )
        self.assertIs(syn20.status, CandidateStatus.PARSED)
        self.assertIs(syn20.overall_status, CandidateStatus.NEEDS_REVIEW)

    def test_latest_archived_source_or_why_there_is_none(self) -> None:
        latest = self.extractor.extract_source("courses-syn")
        self.assertEqual(
            instance_of(latest, CourseListingExtraction).source.retrieval_id, 2
        )
        failed = instance_of(
            self.extractor.extract_source("courses-synm"), SourceUnavailable
        )
        self.assertEqual(failed.latest_outcome, "identity_mismatch")
        never = instance_of(
            self.extractor.extract_source("courses-nolink"), SourceUnavailable
        )
        self.assertIsNone(never.latest_outcome)

    def test_unusable_retrievals_are_refused(self) -> None:
        with self.assertRaisesRegex(ExtractionError, "No archived retrieval 9"):
            self.extractor.extract_retrieval(SourceRetrievalId(9))
        with self.database.write() as unit:
            university = unit.catalog.get_university_by_key("synthetic-university")
            stored = unit.provenance.archive_retrieval(
                NewSourceRetrieval(
                    university_id=university.university_id,
                    requested_url=MAJOR_URL + "copy/",
                    final_url=MAJOR_URL + "copy/",
                    http_status=200,
                    retrieved_at=datetime(2091, 3, 2, tzinfo=UTC),
                    media_type="text/html",
                    content=fixture_bytes("program_major.html"),
                    response_metadata={},
                    stated_catalog_edition="2091-2092 Edition",
                )
            )
        with self.assertRaisesRegex(ExtractionError, "not archived as a verified"):
            self.extractor.extract_retrieval(stored.retrieval.source_retrieval_id)

    def test_nothing_fetched_for_the_university(self) -> None:
        other = CandidateExtractor(
            self.database,
            self.manifest.__class__(
                origin="x",
                notice=None,
                university=NewUniversity(key="synthetic-other", name="SYNTHETIC Other"),
                allowed_hosts=self.manifest.allowed_hosts,
                layout=self.manifest.layout,
                program_pages=self.manifest.program_pages,
            ),
        )
        missing = instance_of(other.extract_source(MAJOR_KEY), SourceUnavailable)
        self.assertIn("Nothing has been fetched", missing.detail)


class ExtractCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "advisor.sqlite3"
        migrate_database(self.database)
        environment = mock.patch.dict(os.environ, {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.time = FakeTime()
        self.transport = FakeTransport(self.time)

    def run_main(self, *argv: str) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = main(
                ["--database", str(self.database), "--manifest", MANIFEST, *argv],
                transport=self.transport,
                clock=self.time.clock,
                monotonic=self.time.monotonic,
                sleep=self.time.sleep,
            )
        return code, stdout.getvalue(), stderr.getvalue()

    def test_extract_prints_candidates_offline(self) -> None:
        self.transport.add(MAJOR_URL, page("program_major.html"))
        self.transport.add(SYN_LISTING_URL, page("course_listing_syn.html"))
        self.run_main("fetch", MAJOR_KEY)
        self.run_main("fetch-discovered", "1", "courses-syn")
        requests = len(self.transport.requests)
        code, out, err = self.run_main("extract", "1")
        self.assertEqual((code, err), (0, ""), out)
        for text in (
            "Retrieval 1:",
            "Candidates are pending review; nothing is published.",
            "Course descriptions SYNM: UNAVAILABLE",
            "Summary:",
        ):
            self.assertIn(text, out)
        code, out, _ = self.run_main("extract", "--source", "courses-syn")
        self.assertEqual(code, 0)
        self.assertIn(
            "prerequisite: <unparsed: SYN 10 (SYNTHETIC)> [needs_review]", out
        )
        code, out, _ = self.run_main("extract", "2", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["type"], "course_descriptions")
        self.assertEqual(data["summary"]["document_status"], "needs_review")
        self.assertEqual(data["courses"][0]["code"], "SYN 10")
        self.assertEqual(len(self.transport.requests), requests)

    def test_extract_failures_and_usage(self) -> None:
        self.transport.add(
            MAJOR_URL, status(503, "Unavailable"), status(503), status(503)
        )
        self.run_main("fetch", MAJOR_KEY)
        code, _, err = self.run_main("extract", "--source", MAJOR_KEY)
        self.assertEqual(code, 1)
        self.assertIn("has no archived retrieval (http_error)", err)
        code, _, err = self.run_main("extract", "4")
        self.assertEqual((code, "No archived retrieval 4" in err), (1, True))
        for argv in (("extract",), ("extract", "1", "--source", MAJOR_KEY)):
            with self.subTest(argv=argv):
                code, _, err = self.run_main(*argv)
                self.assertEqual(code, 2)
                self.assertIn("RETRIEVAL_ID or --source", err)


if __name__ == "__main__":
    unittest.main()
