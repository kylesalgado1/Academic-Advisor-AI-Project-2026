"""Evidence search over the SYNTHETIC passage index (services.evidence)."""

import unittest
from dataclasses import replace

from academic_advisor.catalog.indexing import PassageIndexer
from academic_advisor.domain import (
    InvalidInputError,
    NotFoundError,
    ProgramKind,
    SourceIdentity,
    SourceKind,
    SourceRetrievalId,
    StudentId,
    UniversityId,
)
from academic_advisor.domain.passages import (
    NewPassage,
    NewPassageSource,
    PassageSource,
)
from academic_advisor.services.evidence import (
    EvidenceStatus,
    EvidenceTopic,
    ExclusionReason,
    FallbackReason,
    QueryVector,
    RetrievalMode,
    ScopeRole,
    analyze,
    scope_for,
)
from academic_advisor.services.evidence.query import (
    choose_quote,
    strip_highlights,
    term_expression,
)
from academic_advisor.services.roadmap_view import RoadmapViewService
from tests.passage_fixtures import (
    FAKE_MODEL,
    NEXT_SPAN,
    SPAN,
    Archived,
    PassageTestCase,
    edition_shifted,
    other_manifest,
    unit_vector,
)
from tests.publication_fixtures import MINOR, START, page_text
from tests.repository_fixtures import present

#: SYNTHETIC relevance set: question -> heading of the passage expected first.
RELEVANCE = (
    ("What is the prerequisite for SYN 20?", "SYN 20. SYNTHETIC Sequel. 3 Units"),
    ("syn30 prerequisites", "SYN 30. SYNTHETIC Advanced Topics. 3 Units"),
    ("placement score needed for SYNM 31", "Placement Into Mathematics"),
    ("How is transfer coursework evaluated?", "Transfer Credit"),
    ("minimum grade required in the major", "Minimum Grade Requirement"),
    ("Can a course count toward both a major and a minor?", "Overlap"),
)


class QuestionAnalysisTests(unittest.TestCase):
    def test_course_codes_are_phrases_and_common_words_are_dropped(self) -> None:
        analyzed = analyze("  What is the prerequisite for csc130 and MATH 30A?  ")
        self.assertIsNone(analyzed.problem)
        self.assertEqual(analyzed.codes, ("CSC 130", "MATH 30A"))
        self.assertEqual(analyzed.words, ("prerequisite",))
        self.assertEqual(
            analyzed.match_expression(), '"csc 130" OR "math 30a" OR "prerequisite"'
        )

    def test_number_phrases_that_are_not_course_codes(self) -> None:
        analyzed = analyze("Do I need 3 units in area 2 to take 2 classes?")
        self.assertEqual(analyzed.codes, ())
        self.assertIn("units", analyzed.words)

    def test_fts_syntax_in_a_question_is_plain_text(self) -> None:
        hostile = 'csc" OR NEAR(a b) title:* -x ^y AND (z) "'
        analyzed = analyze(hostile)
        self.assertIsNone(analyzed.problem)
        for term in analyzed.terms:
            self.assertRegex(term, r"^[^\W_]+( [^\W_]+)?$")
        self.assertEqual(term_expression('a"b'), '"a""b"')

    def test_unsupported_questions(self) -> None:
        for question, problem in (
            ("", "empty"),
            ("   \n\t ", "empty"),
            ("x" * 501, "longer than 500"),
            ("the of and to?", "no searchable words"),
            ("?!.,;", "no searchable words"),
            (None, "must be text"),
            (42, "must be text"),
        ):
            with self.subTest(question=question):
                self.assertIn(problem, analyze(question).problem or "")

    def test_boundaries_of_length_and_terms(self) -> None:
        self.assertIsNone(analyze("a" * 2 + " " + "b" * 497).problem)
        many = " ".join(f"word{i}" for i in range(30))
        self.assertEqual(len(analyze(many).terms), 12)
        self.assertNotIn("x" * 41, analyze("x" * 41 + " grade").terms)

    def test_topics_are_recognized(self) -> None:
        cases = {
            "Will my AP exam credit transfer?": EvidenceTopic.TRANSFER_CREDIT,
            "Can I place into calculus with ALEKS?": EvidenceTopic.PLACEMENT,
            "Can one course double count for my major and minor?": (
                EvidenceTopic.DOUBLE_COUNTING
            ),
            "Which course should I start with?": EvidenceTopic.COURSE_SEQUENCE,
        }
        for question, topic in cases.items():
            with self.subTest(question=question):
                self.assertIn(topic, analyze(question).topics)
        self.assertEqual(analyze("units of SYN 20").topics, ())

    def test_quotes_are_exact_substrings_with_the_most_matches(self) -> None:
        text = "First line about nothing.\nSecond line about the SYN 20 prerequisite."
        highlighted = text.replace("prerequisite", "\x02prerequisite\x03")
        plain, spans = strip_highlights(highlighted)
        self.assertEqual(plain, text)
        quote = choose_quote(text, spans)
        self.assertEqual(text[quote.start : quote.end], quote.text)
        self.assertEqual(quote.text, "Second line about the SYN 20 prerequisite.")
        long_line = "Filler sentence. " * 30 + "The SYN 30 rule. " + "More. " * 20
        spans = [(long_line.index("SYN 30"), long_line.index("SYN 30") + 6)]
        quote = choose_quote(long_line.strip(), spans)
        self.assertEqual(quote.text, "The SYN 30 rule.")


class ScopeCheckTests(unittest.TestCase):
    """The scope check repeated in Python after the SQL filter."""

    def source(self, **changes: object) -> PassageSource:
        values: dict[str, object] = {
            "passage_source_id": 1,
            "university_id": UniversityId(1),
            "university_key": "synthetic-university",
            "source_retrieval_id": SourceRetrievalId(1),
            "identity": MINOR,
            "stated_catalog_edition": "2091-2092 Edition",
            "edition": SPAN,
            "page_heading": "Minor in Synthetic Mathematics",
            "document_sha256": "0" * 64,
            "normalizer_version": "passages-1",
            "passage_count": 1,
            "indexed_at": START,
            "url": "https://catalog.synthetic-university.invalid/x/",
            "retrieved_at": START,
        }
        values.update(changes)
        return PassageSource(**values)  # type: ignore[arg-type]

    def test_admits_only_the_exact_university_program_and_edition(self) -> None:
        scope = scope_for(
            university_id=UniversityId(1),
            university_key="synthetic-university",
            catalog_edition=SPAN,
            programs=[(ProgramKind.MINOR, "synthetic-mathematics-minor", SPAN)],
        ).passages
        self.assertTrue(scope.admits(self.source()))
        refused = {
            "other university": self.source(university_id=UniversityId(2)),
            "other edition": self.source(edition=NEXT_SPAN),
            "other program": self.source(
                identity=SourceIdentity(
                    key="other-minor",
                    kind=SourceKind.PROGRAM_PAGE,
                    program_kind=ProgramKind.MINOR,
                    program_key="other-minor",
                )
            ),
        }
        for name, source in refused.items():
            with self.subTest(name=name):
                self.assertFalse(scope.admits(source))
        catalog = self.source(
            identity=SourceIdentity(
                key="courses-syn",
                kind=SourceKind.COURSE_DESCRIPTIONS,
                subject_code="SYN",
            )
        )
        self.assertTrue(scope.admits(catalog))
        self.assertFalse(scope.admits(replace(catalog, edition=NEXT_SPAN)))


class SearchTests(PassageTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.archived: Archived = self.archive_pages()
        self.sync()

    def test_found_hits_carry_source_edition_and_exact_quotes(self) -> None:
        result = self.evidence.search(self.scope(), "prerequisite for SYN 20")
        self.assertIs(result.status, EvidenceStatus.FOUND)
        self.assertIs(result.mode, RetrievalMode.LEXICAL)
        self.assertIsNone(result.unanswered)
        first = result.hits[0]
        citation = first.citation
        self.assertEqual(citation.heading_path[-1], "SYN 20. SYNTHETIC Sequel. 3 Units")
        self.assertEqual(citation.quote, "Prerequisite(s): SYN 10.")
        self.assertEqual(
            first.text[citation.quote_start : citation.quote_end], citation.quote
        )
        self.assertEqual(
            citation.url,
            "https://catalog.synthetic-university.invalid/courses-a-z/syn/",
        )
        self.assertEqual(citation.retrieval_id, self.archived.syn)
        self.assertEqual(citation.stated_catalog_edition, "2091-2092 Edition")
        self.assertEqual(citation.catalog_edition, "2091-2092")
        self.assertEqual(citation.university_key, "synthetic-university")
        self.assertEqual(citation.subject_code, "SYN")
        self.assertIs(first.role, ScopeRole.CATALOG)
        self.assertIn("SYN 20", first.matched_terms)
        self.assertEqual(
            [h.rank for h in result.hits], list(range(1, len(result.hits) + 1))
        )
        self.assertEqual(result.notices[0].code, "source_text_not_verified_rule")

    def test_relevance_of_the_first_hit(self) -> None:
        for question, heading in RELEVANCE:
            with self.subTest(question=question):
                result = self.evidence.search(self.scope(), question, limit=3)
                self.assertIs(result.status, EvidenceStatus.FOUND)
                self.assertIn(heading, result.hits[0].citation.heading_path[-1])

    def test_unanswerable_questions_say_so(self) -> None:
        result = self.evidence.search(self.scope(), "quantum chromodynamics laboratory")
        self.assertIs(result.status, EvidenceStatus.NO_MATCH)
        self.assertEqual(result.hits, ())
        self.assertIn("do not answer this question", result.unanswered or "")
        result = self.evidence.search(self.scope(), "Is SYN 999 offered?")
        self.assertIs(result.status, EvidenceStatus.NO_MATCH)

    def test_a_passage_must_cover_enough_of_the_question(self) -> None:
        # "SYNTHETIC" appears on every page; alone it does not answer this.
        result = self.evidence.search(
            self.scope(), "quantum chromodynamics laboratory synthetic"
        )
        self.assertIs(result.status, EvidenceStatus.NO_MATCH)

    def test_unsupported_questions_fail_safely(self) -> None:
        result = self.evidence.search(self.scope(), "the and of")
        self.assertIs(result.status, EvidenceStatus.UNSUPPORTED_QUERY)
        self.assertEqual((result.hits, result.terms), ((), ()))
        self.assertIn("no searchable words", result.unanswered or "")
        with self.assertRaises(InvalidInputError):
            self.evidence.search(self.scope(), "grade", limit=0)

    def test_another_schools_identical_text_is_never_returned(self) -> None:
        self.archive_other_school(self.clock())
        PassageIndexer(self.database, other_manifest(self.manifest)).sync()
        with self.database.read() as unit:
            universities = {s.university_key for s in unit.passages.list_sources()}
        self.assertEqual(
            universities, {"synthetic-university", "other-synthetic-university"}
        )
        result = self.evidence.search(self.scope(), "minimum grade required major")
        self.assertIs(result.status, EvidenceStatus.FOUND)
        self.assertEqual(
            {h.citation.university_key for h in result.hits}, {"synthetic-university"}
        )
        self.assertTrue(all("other" not in h.citation.url for h in result.hits))

    def test_unselected_programs_and_other_editions_are_out_of_scope(self) -> None:
        self.archive(MINOR, edition_shifted(page_text("minor.html")))
        self.sync()
        major_only = self.scope(programs=((ProgramKind.MAJOR, "synthetic-studies-bs"),))
        result = self.evidence.search(
            major_only, "overlap of courses between major and minor"
        )
        self.assertNotIn(
            "synthetic-mathematics-minor", {h.citation.source_key for h in result.hits}
        )
        both = self.evidence.search(
            self.scope(), "overlap of courses between major and minor"
        )
        minor_hits = [h for h in both.hits if h.role is ScopeRole.MINOR]
        self.assertTrue(minor_hits)
        self.assertEqual({h.citation.catalog_edition for h in both.hits}, {"2091-2092"})

    def test_an_edition_without_indexed_pages_is_not_answered_from_another(
        self,
    ) -> None:
        result = self.evidence.search(
            self.scope(edition=NEXT_SPAN), "prerequisite SYN 20"
        )
        self.assertIs(result.status, EvidenceStatus.EDITION_NOT_INDEXED)
        self.assertEqual(result.hits, ())
        self.assertIn("never used instead", result.unanswered or "")

    def test_an_empty_index(self) -> None:
        with self.database.write() as unit:
            for source in unit.passages.list_sources():
                unit.passages.remove_source(source.passage_source_id)
        result = self.evidence.search(self.scope(), "prerequisite SYN 20")
        self.assertIs(result.status, EvidenceStatus.INDEX_EMPTY)

    def test_corrupted_passages_are_withheld(self) -> None:
        self.connection.execute("DROP TRIGGER passage_immutable")
        self.connection.execute(
            "UPDATE passage SET body_text = 'Prerequisite(s): none (tampered).' "
            "WHERE body_text = ?",
            ("Prerequisite(s): SYN 10.\nSYNTHETIC sequel description.",),
        )
        result = self.evidence.search(self.scope(), "prerequisite for SYN 20")
        withheld = {e.reason for e in result.exclusions}
        self.assertEqual(withheld, {ExclusionReason.CORRUPTED_PASSAGE})
        self.assertTrue(all("tampered" not in h.text for h in result.hits))

    def test_superseded_pages_are_withheld_until_reindexed(self) -> None:
        self.archive(MINOR, page_text("minor.html").replace("restriction", "limit"))
        result = self.evidence.search(self.scope(), "overlap major minor requirements")
        self.assertIn(
            ExclusionReason.SUPERSEDED_SOURCE, {e.reason for e in result.exclusions}
        )
        self.assertNotIn(ScopeRole.MINOR, {h.role for h in result.hits})
        self.sync()
        result = self.evidence.search(self.scope(), "overlap major minor requirements")
        self.assertEqual(result.exclusions, ())
        self.assertIn(ScopeRole.MINOR, {h.role for h in result.hits})

    def test_pages_of_an_older_normalizer_are_withheld(self) -> None:
        with self.database.write() as unit:
            source = present(
                unit.passages.find_source(self.university_id, "general-education", SPAN)
            )
            passages = unit.passages.list_passages(source.passage_source_id)
            retrieval = unit.provenance.get_retrieval(source.source_retrieval_id)
            unit.passages.remove_source(source.passage_source_id)
            unit.passages.replace_source(
                NewPassageSource(
                    university_id=self.university_id,
                    source_retrieval_id=source.source_retrieval_id,
                    identity=source.identity,
                    stated_catalog_edition=source.stated_catalog_edition,
                    edition=source.edition,
                    page_heading=source.page_heading,
                    document_sha256=retrieval.document.sha256,
                    normalizer_version="passages-0",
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
            )
        result = self.evidence.search(self.scope(), "placement score SYNM 31")
        self.assertIn(
            ExclusionReason.OUTDATED_INDEX, {e.reason for e in result.exclusions}
        )
        self.assertNotIn(
            "general-education", {h.citation.source_key for h in result.hits}
        )

    def test_a_damaged_index_reports_unavailable(self) -> None:
        self.connection.execute("DROP TABLE passage_fts")
        result = self.evidence.search(self.scope(), "prerequisite SYN 20")
        self.assertIs(result.status, EvidenceStatus.INDEX_UNAVAILABLE)
        self.assertEqual(result.hits, ())
        self.assertIn("cannot be read", result.unanswered or "")

    def test_topic_notices_and_overlap_text_never_approve_anything(self) -> None:
        result = self.evidence.search(
            self.scope(), "Can a course double count for both my major and minor?"
        )
        codes = [n.code for n in result.notices]
        self.assertEqual(codes[0], "source_text_not_verified_rule")
        self.assertIn("overlap_not_approved", codes)
        transfer = self.evidence.search(self.scope(), "transfer coursework evaluated")
        self.assertIn(
            "transfer_credit_not_approved", [n.code for n in transfer.notices]
        )

    def test_searching_writes_nothing(self) -> None:
        tables = (
            "passage_source",
            "passage",
            "student",
            "course_attempt",
            "plan_change",
        )
        before = self.snapshot(tables)
        self.evidence.search(self.scope(), "prerequisite SYN 20")
        self.assertEqual(self.snapshot(tables), before)

    # -- hybrid ranking with stored vectors (no model involved) -------------------

    def embed_everything(self) -> None:
        model = self.store.prepare(FAKE_MODEL)
        targets = self.store.pending(model, limit=200)
        vectors = []
        for target in targets:
            index = 1 if "Transfer" in target.heading_text else 2
            vectors.append((target, unit_vector(index)))
        self.store.store(model, vectors)

    def test_hybrid_ranking_adds_similar_passages(self) -> None:
        self.embed_everything()
        vector = QueryVector(spec=FAKE_MODEL, values=unit_vector(1))
        result = self.evidence.search(self.scope(), "registrar", query_vector=vector)
        self.assertIs(result.mode, RetrievalMode.HYBRID)
        self.assertIsNone(result.fallback_reason)
        self.assertEqual(result.hits[0].citation.heading_path[-1], "Transfer Credit")
        self.assertIsNotNone(result.hits[0].similarity)
        lexical = self.evidence.search(self.scope(), "evaluated by an invented office")
        self.assertIs(lexical.mode, RetrievalMode.LEXICAL)

    def test_vectors_of_another_model_identity_are_never_compared(self) -> None:
        self.embed_everything()
        cases = {
            FallbackReason.EMBEDDING_MODEL_CHANGED: QueryVector(
                spec=replace(FAKE_MODEL, model_digest="sha256-retrained"),
                values=unit_vector(1),
            ),
            FallbackReason.EMBEDDING_DIMENSION_MISMATCH: QueryVector(
                spec=FAKE_MODEL, values=unit_vector(1, dimensions=9)
            ),
            FallbackReason.INVALID_EMBEDDING_RESPONSE: QueryVector(
                spec=FAKE_MODEL, values=(0.0,) * 8
            ),
        }
        for reason, vector in cases.items():
            with self.subTest(reason=reason):
                result = self.evidence.search(
                    self.scope(), "transfer coursework", query_vector=vector
                )
                self.assertIs(result.mode, RetrievalMode.LEXICAL)
                self.assertIs(result.fallback_reason, reason)
                self.assertTrue(all(h.similarity is None for h in result.hits))

    def test_a_query_vector_without_stored_vectors(self) -> None:
        vector = QueryVector(spec=FAKE_MODEL, values=unit_vector(1))
        result = self.evidence.search(self.scope(), "transfer", query_vector=vector)
        self.assertIs(result.fallback_reason, FallbackReason.NO_EMBEDDINGS)
        self.assertIs(result.status, EvidenceStatus.FOUND)


class StudentScopeTests(PassageTestCase):
    def setUp(self) -> None:
        super().setUp()
        archived = self.archive_pages()
        self.publish_catalog(archived)
        self.sync()

    def test_the_scope_follows_the_plan_major_and_minor(self) -> None:
        with_minor = self.create_student(minor=True)
        resolution = self.evidence.resolve_scope(with_minor)
        scope = resolution.scope
        self.assertIsNotNone(scope)
        if scope is None:
            return
        roles = {(p.role, p.program_key, p.catalog_edition) for p in scope.view.pages}
        self.assertIn((ScopeRole.MAJOR, "synthetic-studies-bs", "2091-2092"), roles)
        self.assertIn(
            (ScopeRole.MINOR, "synthetic-mathematics-minor", "2091-2092"), roles
        )
        result = self.evidence.search_for_student(
            with_minor, "overlap of courses between majors and minors"
        )
        self.assertIn(ScopeRole.MINOR, {h.role for h in result.hits})
        without_minor = self.create_student(minor=False)
        result = self.evidence.search_for_student(
            without_minor, "overlap of courses between majors and minors"
        )
        self.assertNotIn(ScopeRole.MINOR, {h.role for h in result.hits})

    def test_no_catalog_year_means_no_scope(self) -> None:
        student = self.create_student(catalog_year=False)
        result = self.evidence.search_for_student(student, "prerequisite SYN 20")
        self.assertIs(result.status, EvidenceStatus.SCOPE_UNAVAILABLE)
        self.assertIn("Choose a catalog year", result.unanswered or "")

    def test_unknown_students_are_not_found(self) -> None:
        with self.assertRaises(NotFoundError):
            self.evidence.search_for_student(StudentId(999), "prerequisite")

    def test_the_roadmap_works_when_the_index_is_empty_or_unavailable(self) -> None:
        student = self.create_student(minor=True)
        roadmap = RoadmapViewService(self.database)
        before = roadmap.get_roadmap(student)
        with self.database.write() as unit:
            for source in unit.passages.list_sources():
                unit.passages.remove_source(source.passage_source_id)
        self.assertEqual(roadmap.get_roadmap(student), before)
        self.connection.execute("DROP TABLE passage_fts")
        self.assertEqual(roadmap.get_roadmap(student), before)
        result = self.evidence.search_for_student(student, "prerequisite SYN 20")
        self.assertIs(result.status, EvidenceStatus.INDEX_EMPTY)


if __name__ == "__main__":
    unittest.main()
