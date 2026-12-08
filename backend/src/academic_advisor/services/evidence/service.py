"""Search the passage index within a student's university, editions, and programs.

The scope comes from the student's plan: the major's and the minor's own
program pages, each in the program edition's catalog edition, plus the course
descriptions and the general education page of the plan's catalog edition,
all of the plan's university. Nothing else is ever searched, so an answer
never quotes another school, another program, or another edition.

Every hit is checked before it is returned: it must be inside the scope
(again, in Python), its text must still have the hash it was indexed with,
its page must not have been archived again with other text, and it must have
been indexed by the current normalizer. Withheld passages are listed with
the reason. Failures of the index itself make the search report
``index_unavailable``; they never affect anything else.

Hybrid retrieval: a caller that has a query embedding (see the optional
``assistant``) passes it as :class:`QueryVector`. It is used only when the
index holds vectors of exactly the same model identity and dimensions;
otherwise the search is lexical and says why.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

from academic_advisor.domain.catalog import ProgramKind
from academic_advisor.domain.errors import InvalidInputError
from academic_advisor.domain.identifiers import (
    CatalogEditionId,
    StudentId,
    UniversityId,
)
from academic_advisor.domain.passages import (
    NORMALIZER_VERSION,
    EditionSpan,
    EmbeddingModel,
    EmbeddingModelSpec,
    PassageScope,
    PassageSource,
    ScopeRule,
    StoredPassage,
    decode_vector,
    dot,
    encode_vector,
)
from academic_advisor.domain.provenance import SourceKind
from academic_advisor.persistence import Database, PersistenceError, UnitOfWork
from academic_advisor.services.evidence.query import (
    AnalyzedQuestion,
    analyze,
    choose_quote,
    strip_highlights,
    term_expression,
    topic_cues,
)
from academic_advisor.services.evidence.views import (
    SOURCE_TEXT_NOTICE,
    TOPIC_NOTICES,
    EvidenceCitation,
    EvidenceHit,
    EvidenceScopeView,
    EvidenceSearch,
    EvidenceStatus,
    EvidenceTopic,
    Exclusion,
    ExclusionReason,
    FallbackReason,
    Notice,
    RetrievalMode,
    ScopePage,
    ScopeRole,
)

DEFAULT_LIMIT: Final = 5
MAX_LIMIT: Final = 20
#: Full-text candidates read before filtering.
LEXICAL_CANDIDATES: Final = 50
#: Similarity candidates kept for fusion.
VECTOR_CANDIDATES: Final = 20
#: Vectors compared per search at most; more falls back to lexical.
MAX_VECTOR_PASSAGES: Final = 5000
#: Similarity below which a passage is not offered on similarity alone.
MIN_SIMILARITY: Final = 0.35
#: Reciprocal rank fusion constant.
RRF_K: Final = 60
_CATALOG_KINDS: Final = (SourceKind.COURSE_DESCRIPTIONS, SourceKind.GENERAL_EDUCATION)
#: Topics whose caution applies when a returned passage itself raises them.
_PASSAGE_TOPICS: Final = (EvidenceTopic.TRANSFER_CREDIT, EvidenceTopic.DOUBLE_COUNTING)


@dataclass(frozen=True, slots=True, kw_only=True)
class QueryVector:
    """A question's embedding and the exact model identity that made it."""

    spec: EmbeddingModelSpec
    values: tuple[float, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceScope:
    passages: PassageScope
    view: EvidenceScopeView


@dataclass(frozen=True, slots=True, kw_only=True)
class ScopeResolution:
    scope: EvidenceScope | None
    #: Why there is no scope (no catalog year yet).
    problem: str | None


@dataclass(slots=True)
class _Candidate:
    passage: StoredPassage
    source: PassageSource
    lexical_position: int | None = None
    lexical_score: float | None = None
    highlighted: str | None = None
    similarity: float | None = None
    vector_position: int | None = None
    matched: list[str] = field(default_factory=list)


def scope_for(
    *,
    university_id: UniversityId,
    university_key: str,
    catalog_edition: EditionSpan,
    programs: Sequence[tuple[ProgramKind, str, EditionSpan]] = (),
) -> EvidenceScope:
    """A scope: catalog pages of one edition plus named program pages."""
    rules = [
        ScopeRule(source_kind=kind, edition=catalog_edition) for kind in _CATALOG_KINDS
    ]
    pages = [
        ScopePage(
            role=ScopeRole.CATALOG,
            source_kind=kind.value,
            program_key=None,
            catalog_edition=str(catalog_edition),
        )
        for kind in _CATALOG_KINDS
    ]
    for kind, key, edition in programs:
        rules.append(
            ScopeRule(
                source_kind=SourceKind.PROGRAM_PAGE,
                edition=edition,
                program_kind=kind,
                program_key=key,
            )
        )
        pages.append(
            ScopePage(
                role=ScopeRole(kind.value),
                source_kind=SourceKind.PROGRAM_PAGE.value,
                program_key=key,
                catalog_edition=str(edition),
            )
        )
    return EvidenceScope(
        passages=PassageScope(university_id=university_id, rules=tuple(rules)),
        view=EvidenceScopeView(
            university_key=university_key,
            catalog_edition=str(catalog_edition),
            pages=tuple(pages),
        ),
    )


class EvidenceService:
    """Cited passages for a question; never an academic decision."""

    def __init__(self, database: Database) -> None:
        self._database = database

    def resolve_scope(self, student_id: StudentId) -> ScopeResolution:
        """The student's scope; raises NotFoundError for an unknown student."""
        with self._database.read() as unit:
            unit.students.get(student_id)
            plan = unit.plans.get(student_id)
            if plan is None or plan.catalog_edition_id is None:
                return ScopeResolution(
                    scope=None,
                    problem=(
                        "Choose a catalog year first: catalog text is searched only "
                        "in the edition that applies to you."
                    ),
                )
            university = unit.catalog.get_university(plan.university_id)
            programs: list[tuple[ProgramKind, str, EditionSpan]] = []
            for selection in (plan.major, plan.minor):
                if selection is None:
                    continue
                program = selection.program_edition
                programs.append(
                    (
                        program.kind,
                        program.program_key,
                        _span(unit, program.catalog_edition_id),
                    )
                )
            return ScopeResolution(
                scope=scope_for(
                    university_id=university.university_id,
                    university_key=university.key,
                    catalog_edition=_span(unit, plan.catalog_edition_id),
                    programs=programs,
                ),
                problem=None,
            )

    def search_for_student(
        self,
        student_id: StudentId,
        question: object,
        *,
        limit: int = DEFAULT_LIMIT,
        query_vector: QueryVector | None = None,
        fallback: FallbackReason | None = None,
    ) -> EvidenceSearch:
        resolution = self.resolve_scope(student_id)
        if resolution.scope is None:
            analyzed = analyze(question)
            return _empty(
                EvidenceStatus.SCOPE_UNAVAILABLE,
                analyzed,
                scope=None,
                fallback=fallback,
                unanswered=resolution.problem,
            )
        return self.search(
            resolution.scope,
            question,
            limit=limit,
            query_vector=query_vector,
            fallback=fallback,
        )

    def embedding_models(self) -> tuple[EmbeddingModel, ...]:
        """Stored model identities (empty: no vectors, lexical only)."""
        try:
            with self._database.read() as unit:
                return unit.passages.list_embedding_models()
        except PersistenceError:
            return ()

    def search(
        self,
        scope: EvidenceScope,
        question: object,
        *,
        limit: int = DEFAULT_LIMIT,
        query_vector: QueryVector | None = None,
        fallback: FallbackReason | None = None,
    ) -> EvidenceSearch:
        if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
            raise InvalidInputError(
                f"limit must be between 1 and {MAX_LIMIT}.", field="limit"
            )
        analyzed = analyze(question)
        view = scope.view
        if analyzed.problem is not None:
            return _empty(
                EvidenceStatus.UNSUPPORTED_QUERY,
                analyzed,
                scope=view,
                fallback=fallback,
                unanswered=analyzed.problem,
            )
        try:
            with self._database.read() as unit:
                gathered = self._gather(unit, scope.passages, analyzed, query_vector)
        except PersistenceError:
            return _empty(
                EvidenceStatus.INDEX_UNAVAILABLE,
                analyzed,
                scope=view,
                fallback=fallback,
                unanswered=(
                    "The catalog passage index cannot be read right now, so no "
                    "catalog text is offered. Rebuild it with: python -m "
                    "academic_advisor.catalog index --rebuild"
                ),
            )
        if isinstance(gathered, EvidenceStatus):
            message = (
                "No official catalog pages are indexed for this university yet."
                if gathered is EvidenceStatus.INDEX_EMPTY
                else (
                    "No official catalog pages of your catalog year are indexed, so "
                    "this question cannot be answered from sources. Text of other "
                    "catalog years is never used instead."
                )
            )
            return _empty(
                gathered, analyzed, scope=view, fallback=fallback, unanswered=message
            )
        candidates, superseded, vector_state = gathered
        mode = RetrievalMode.LEXICAL
        reason = fallback
        if query_vector is not None:
            if isinstance(vector_state, FallbackReason):
                reason = vector_state
            else:
                mode, reason = RetrievalMode.HYBRID, None
        kept, exclusions = _screen(scope.passages, analyzed, candidates, superseded)
        ordered = _order(kept, hybrid=mode is RetrievalMode.HYBRID)
        hits: list[EvidenceHit] = []
        seen_text: set[str] = set()
        for candidate in ordered:
            if candidate.passage.text_sha256 in seen_text:
                continue
            seen_text.add(candidate.passage.text_sha256)
            hits.append(_hit(len(hits) + 1, candidate))
            if len(hits) == limit:
                break
        topics = list(analyzed.topics)
        for topic in _PASSAGE_TOPICS:
            cue = topic_cues(topic)
            if topic not in topics and any(cue.search(hit.text) for hit in hits):
                topics.append(topic)
        return EvidenceSearch(
            status=EvidenceStatus.FOUND if hits else EvidenceStatus.NO_MATCH,
            question=analyzed.text,
            mode=mode,
            fallback_reason=reason,
            terms=analyzed.terms,
            topics=tuple(topics),
            scope=view,
            hits=tuple(hits),
            exclusions=tuple(exclusions),
            notices=_notices(topics),
            unanswered=(
                None
                if hits
                else (
                    "The indexed official pages for your university, catalog year, "
                    "and programs do not answer this question. Check the official "
                    "catalog or ask an academic advisor."
                )
            ),
        )

    # -- internals ------------------------------------------------------------

    def _gather(
        self,
        unit: UnitOfWork,
        scope: PassageScope,
        analyzed: AnalyzedQuestion,
        query_vector: QueryVector | None,
    ) -> (
        EvidenceStatus
        | tuple[dict[int, _Candidate], frozenset[int], FallbackReason | None]
    ):
        repository = unit.passages
        if repository.count_passages(scope.university_id) == 0:
            return EvidenceStatus.INDEX_EMPTY
        if repository.count_passages(scope.university_id, scope) == 0:
            return EvidenceStatus.EDITION_NOT_INDEXED
        candidates: dict[int, _Candidate] = {}
        lexical = repository.search(
            scope, analyzed.match_expression(), limit=LEXICAL_CANDIDATES
        )
        for position, hit in enumerate(lexical, start=1):
            candidates[hit.passage.passage_id] = _Candidate(
                passage=hit.passage,
                source=hit.source,
                lexical_position=position,
                lexical_score=hit.rank,
                highlighted=hit.highlighted_body,
            )
        if candidates:
            ids = list(candidates)
            for term in analyzed.terms:
                for passage_id in repository.matching_ids(term_expression(term), ids):
                    candidates[passage_id].matched.append(term)
        vector_state: FallbackReason | None = None
        if query_vector is not None:
            vector_state = self._similar(unit, scope, query_vector, candidates)
        superseded = repository.superseded_sources(
            {c.source.passage_source_id for c in candidates.values()}
        )
        return candidates, superseded, vector_state

    def _similar(
        self,
        unit: UnitOfWork,
        scope: PassageScope,
        query_vector: QueryVector,
        candidates: dict[int, _Candidate],
    ) -> FallbackReason | None:
        repository = unit.passages
        model = repository.find_embedding_model(query_vector.spec)
        if model is None:
            if not repository.list_embedding_models():
                return FallbackReason.NO_EMBEDDINGS
            return FallbackReason.EMBEDDING_MODEL_CHANGED
        dimensions = model.spec.dimensions
        try:
            encoded = encode_vector(query_vector.values, dimensions=dimensions)
        except InvalidInputError as exc:
            if exc.code == "embedding_dimension_mismatch":
                return FallbackReason.EMBEDDING_DIMENSION_MISMATCH
            return FallbackReason.INVALID_EMBEDDING_RESPONSE
        query = decode_vector(encoded, dimensions=dimensions)
        if query is None:
            return FallbackReason.INVALID_EMBEDDING_RESPONSE
        stored = repository.vectors_in_scope(
            model.embedding_model_id, scope, limit=MAX_VECTOR_PASSAGES + 1
        )
        if len(stored) > MAX_VECTOR_PASSAGES:
            return FallbackReason.TOO_MANY_VECTORS
        scored: list[tuple[float, int]] = []
        for item in stored:
            vector = decode_vector(item.vector, dimensions=dimensions)
            if vector is None:
                continue  # A malformed vector is skipped, never compared.
            similarity = dot(query, vector)
            if similarity >= MIN_SIMILARITY:
                scored.append((similarity, item.passage_id))
        scored.sort(key=lambda pair: (-pair[0], pair[1]))
        best = scored[:VECTOR_CANDIDATES]
        missing = [pid for _, pid in best if pid not in candidates]
        passages = {p.passage_id: p for p in repository.get_passages(missing)}
        sources: dict[int, PassageSource] = {}
        for position, (similarity, passage_id) in enumerate(best, start=1):
            candidate = candidates.get(passage_id)
            if candidate is None:
                passage = passages.get(passage_id)
                if passage is None:
                    continue
                source_id = passage.passage_source_id
                if source_id not in sources:
                    sources[source_id] = repository.get_source(source_id)
                candidate = _Candidate(passage=passage, source=sources[source_id])
                candidates[passage_id] = candidate
            candidate.similarity = similarity
            candidate.vector_position = position
        return None


def _span(unit: UnitOfWork, catalog_edition_id: CatalogEditionId) -> EditionSpan:
    edition = unit.catalog.get_catalog_edition(catalog_edition_id)
    return EditionSpan(edition.start_year, edition.end_year)


def _screen(
    scope: PassageScope,
    analyzed: AnalyzedQuestion,
    candidates: dict[int, _Candidate],
    superseded: frozenset[int],
) -> tuple[list[_Candidate], list[Exclusion]]:
    kept: list[_Candidate] = []
    exclusions: list[Exclusion] = []
    minimum = analyzed.minimum_matches()
    codes = set(analyzed.codes)
    for candidate in sorted(candidates.values(), key=lambda c: c.passage.passage_key):
        passage, source = candidate.passage, candidate.source
        reason: ExclusionReason | None = None
        if not scope.admits(source):
            reason = ExclusionReason.OUT_OF_SCOPE
        elif not passage.intact or (
            candidate.highlighted is not None
            and (strip_highlights(candidate.highlighted)[0] != passage.body_text)
        ):
            reason = ExclusionReason.CORRUPTED_PASSAGE
        elif source.passage_source_id in superseded:
            reason = ExclusionReason.SUPERSEDED_SOURCE
        elif source.normalizer_version != NORMALIZER_VERSION:
            reason = ExclusionReason.OUTDATED_INDEX
        if reason is not None:
            exclusions.append(Exclusion(passage_key=passage.passage_key, reason=reason))
            continue
        if candidate.lexical_position is not None and candidate.similarity is None:
            matched_codes = codes.intersection(candidate.matched)
            if not matched_codes and len(candidate.matched) < minimum:
                continue
        kept.append(candidate)
    return kept, exclusions


def _order(candidates: list[_Candidate], *, hybrid: bool) -> list[_Candidate]:
    if hybrid:

        def fused(candidate: _Candidate) -> float:
            score = 0.0
            for position in (candidate.lexical_position, candidate.vector_position):
                if position is not None:
                    score += 1.0 / (RRF_K + position)
            return score

        return sorted(candidates, key=lambda c: (-fused(c), c.passage.passage_key))

    def lexical(candidate: _Candidate) -> tuple[int, float, str]:
        score = candidate.lexical_score
        return (
            -sum(1 for term in candidate.matched if " " in term),
            math.inf if score is None else score,
            candidate.passage.passage_key,
        )

    return sorted(candidates, key=lexical)


def _hit(rank: int, candidate: _Candidate) -> EvidenceHit:
    passage, source = candidate.passage, candidate.source
    spans: list[tuple[int, int]] = []
    if candidate.highlighted is not None:
        spans = strip_highlights(candidate.highlighted)[1]
    quote = choose_quote(passage.body_text, spans)
    identity = source.identity
    if identity.program_kind is ProgramKind.MAJOR:
        role = ScopeRole.MAJOR
    elif identity.program_kind is ProgramKind.MINOR:
        role = ScopeRole.MINOR
    else:
        role = ScopeRole.CATALOG
    return EvidenceHit(
        rank=rank,
        passage_key=passage.passage_key,
        text=passage.body_text,
        role=role,
        citation=EvidenceCitation(
            university_key=source.university_key,
            source_key=identity.key,
            source_kind=identity.kind.value,
            program_kind=(
                None if identity.program_kind is None else identity.program_kind.value
            ),
            program_key=identity.program_key,
            subject_code=identity.subject_code,
            page_heading=source.page_heading,
            url=source.url,
            retrieval_id=source.source_retrieval_id,
            retrieved_at=source.retrieved_at,
            document_sha256=source.document_sha256,
            stated_catalog_edition=source.stated_catalog_edition,
            catalog_edition=str(source.edition),
            heading_path=passage.heading_path,
            locator=passage.locator,
            quote=quote.text,
            quote_start=quote.start,
            quote_end=quote.end,
        ),
        matched_terms=tuple(candidate.matched),
        lexical_score=candidate.lexical_score,
        similarity=candidate.similarity,
    )


def _notices(topics: Sequence[EvidenceTopic]) -> tuple[Notice, ...]:
    return (SOURCE_TEXT_NOTICE, *(TOPIC_NOTICES[topic] for topic in topics))


def _empty(
    status: EvidenceStatus,
    analyzed: AnalyzedQuestion,
    *,
    scope: EvidenceScopeView | None,
    fallback: FallbackReason | None,
    unanswered: str | None,
) -> EvidenceSearch:
    return EvidenceSearch(
        status=status,
        question=analyzed.text,
        mode=RetrievalMode.LEXICAL,
        fallback_reason=fallback,
        terms=analyzed.terms,
        topics=analyzed.topics,
        scope=scope,
        hits=(),
        exclusions=(),
        notices=_notices(analyzed.topics),
        unanswered=unanswered,
    )
