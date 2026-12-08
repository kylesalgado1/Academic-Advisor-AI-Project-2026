"""SYNTHETIC fixtures for the passage index and evidence retrieval.

Pages are the SYNTHETIC publication fixtures (an invented major, minor, and
two course-description pages of the SYNTHETIC University, catalog year
2091-2092) plus ``fixtures/catalog/passages/general_education.html`` (invented
placement, transfer, and overlap prose). A second invented school, OTHER
SYNTHETIC University, archives the very same major page text so tests can
prove that one school's text never answers another school's student. None of
it is Sacramento State data, and no network is used.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from academic_advisor.catalog import SourceManifest, parse_manifest
from academic_advisor.catalog.indexing import IndexReport, PassageIndexer
from academic_advisor.domain import (
    PlanChangeOrigin,
    PlanChangeSource,
    ProgramKind,
    PublicationOutcome,
    SelectionRole,
    SourceRetrievalId,
    StudentId,
    UniversityId,
)
from academic_advisor.domain.passages import EditionSpan, EmbeddingModelSpec
from academic_advisor.services.evidence import (
    EmbeddingStore,
    EvidenceScope,
    EvidenceService,
    scope_for,
)
from tests.catalog_fixtures import FIXTURES
from tests.publication_fixtures import (
    EDITION,
    GENERAL_EDUCATION,
    MAJOR,
    PUBLISHER,
    PublicationTestCase,
    archive_document,
    page_text,
)

PASSAGE_FIXTURES: Final = FIXTURES / "passages"
SPAN: Final = EditionSpan(EDITION.start_year, EDITION.end_year)
NEXT_SPAN: Final = EditionSpan(EDITION.start_year + 1, EDITION.end_year + 1)
OTHER_HOST: Final = "catalog.other-synthetic-university.invalid"
OTHER_MAJOR_URL: Final = (
    f"https://{OTHER_HOST}/colleges/synthetic/bs-in-synthetic-studies/"
)
ONBOARDING: Final = PlanChangeSource(origin=PlanChangeOrigin.ONBOARDING)
#: A model identity for tests; no real model is involved.
FAKE_MODEL: Final = EmbeddingModelSpec(
    model_name="synthetic-embed:latest",
    model_digest="sha256-synthetic-1",
    dimensions=8,
    input_format="plain/1",
)


def passage_page(name: str) -> str:
    return (PASSAGE_FIXTURES / name).read_text(encoding="utf-8")


def other_manifest(manifest: SourceManifest) -> SourceManifest:
    """The synthetic manifest re-labeled as another invented school."""
    document = json.loads((FIXTURES / "synthetic_manifest.json").read_text("utf-8"))
    document["university"] = {
        "key": "other-synthetic-university",
        "name": "OTHER SYNTHETIC University (test fixture, not a real catalog)",
        "short_name": "OTHER SYNTHETIC U",
    }
    document["allowed_hosts"] = [OTHER_HOST]
    for page in document["program_pages"]:
        page["url"] = page["url"].replace(
            "catalog.synthetic-university.invalid", OTHER_HOST
        )
    return parse_manifest(json.dumps(document), origin="tests/passage_fixtures.py")


def edition_shifted(html: str) -> str:
    """The same page stating the next catalog edition."""
    return html.replace("2091-2092", "2092-2093")


def unit_vector(index: int, *, dimensions: int = 8) -> tuple[float, ...]:
    return tuple(1.0 if i == index else 0.0 for i in range(dimensions))


@dataclass(frozen=True, slots=True)
class Archived:
    major: SourceRetrievalId
    syn: SourceRetrievalId
    synm: SourceRetrievalId
    minor: SourceRetrievalId
    general_education: SourceRetrievalId


class PassageTestCase(PublicationTestCase):
    """In-memory database with archived SYNTHETIC pages, indexer, and services."""

    def setUp(self) -> None:
        super().setUp()
        self.indexer = PassageIndexer(self.database, self.manifest)
        self.evidence = EvidenceService(self.database)
        self.store = EmbeddingStore(self.database)

    def archive_pages(self) -> Archived:
        major, syn, synm, minor = self.archive_standard()
        ge = self.archive(
            GENERAL_EDUCATION,
            passage_page("general_education.html"),
            discovered_from=major,
        )
        self.assertIsNotNone(self.university_id)
        return Archived(
            major=major, syn=syn, synm=synm, minor=minor, general_education=ge
        )

    def sync(self, *, rebuild: bool = False) -> IndexReport:
        return self.indexer.sync(rebuild=rebuild)

    @property
    def university_id(self) -> UniversityId:
        """The SYNTHETIC university (read once; usable inside units of work)."""
        cached: UniversityId | None = getattr(self, "_university_id", None)
        if cached is None:
            with self.database.read() as unit:
                cached = unit.catalog.get_university_by_key(
                    self.manifest.university.key
                ).university_id
            self._university_id = cached
        return cached

    def scope(
        self,
        *,
        edition: EditionSpan = SPAN,
        programs: Sequence[tuple[ProgramKind, str]] = (
            (ProgramKind.MAJOR, "synthetic-studies-bs"),
            (ProgramKind.MINOR, "synthetic-mathematics-minor"),
        ),
    ) -> EvidenceScope:
        return scope_for(
            university_id=self.university_id,
            university_key=self.manifest.university.key,
            catalog_edition=edition,
            programs=[(kind, key, edition) for kind, key in programs],
        )

    def archive_other_school(self, at: datetime) -> SourceRetrievalId:
        """OTHER SYNTHETIC University archives the identical major page text."""
        other = other_manifest(self.manifest)
        return archive_document(
            self.database,
            other,
            identity=MAJOR,
            html=page_text("major.html"),
            at=at,
            url=OTHER_MAJOR_URL,
        )

    # -- a published catalog and a student (for student-scoped searches) -------

    def publish_catalog(self, archived: Archived) -> None:
        self.review_courses(archived.syn, archived.synm)
        self.review_major(archived.major)
        self.review_minor(archived.minor)
        self.clock.advance(minutes=1)
        result = self.publisher.publish(
            EDITION,
            [archived.major, archived.syn, archived.synm, archived.minor],
            requested_by=PUBLISHER,
        )
        if result.outcome is not PublicationOutcome.PUBLISHED:
            raise AssertionError(f"SYNTHETIC publication failed: {result.outcome}")

    def create_student(
        self, *, catalog_year: bool = True, major: bool = True, minor: bool = False
    ) -> StudentId:
        with self.database.write() as unit:
            student = unit.students.create(display_name="SYNTHETIC student")
            university = unit.catalog.get_university_by_key(
                self.manifest.university.key
            )
            unit.plans.start(student.student_id, university.university_id)
            if catalog_year:
                (edition,) = unit.catalog.list_catalog_editions(
                    university.university_id
                )
                unit.plans.set_catalog_edition(
                    student.student_id, edition.catalog_edition_id, source=ONBOARDING
                )
                programs = {
                    p.program_key: p
                    for p in unit.catalog.list_program_editions(
                        edition.catalog_edition_id
                    )
                }
                selections = []
                if major:
                    selections.append((SelectionRole.MAJOR, "synthetic-studies-bs"))
                if minor:
                    selections.append(
                        (SelectionRole.MINOR, "synthetic-mathematics-minor")
                    )
                for role, key in selections:
                    unit.plans.select_program(
                        student.student_id,
                        role,
                        programs[key].program_edition_id,
                        source=ONBOARDING,
                    )
            return student.student_id
