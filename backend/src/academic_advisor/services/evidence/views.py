"""What an evidence search returns: cited quotes, or why there are none.

A result is never an academic decision. Every hit is text quoted from an
archived official page of the student's own university and catalog editions,
with the page, retrieval, stated edition, locator, and the exact quote. The
fixed notices say what the text is not: a verified catalog rule, an
articulation or transfer approval, a recorded placement, or an approved
exception to a sharing (double-use) policy.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final


class EvidenceStatus(StrEnum):
    #: At least one cited passage answers the question's terms.
    FOUND = "found"
    #: The indexed sources of the scope do not answer the question.
    NO_MATCH = "no_match"
    #: Nothing of the university is indexed (index empty or never built).
    INDEX_EMPTY = "index_empty"
    #: The university is indexed, but not the student's catalog edition(s).
    EDITION_NOT_INDEXED = "edition_not_indexed"
    #: The question is empty, too long, or has no searchable words.
    UNSUPPORTED_QUERY = "unsupported_query"
    #: No catalog year is chosen, so no edition can be searched.
    SCOPE_UNAVAILABLE = "scope_unavailable"
    #: The index cannot be read (damaged or unavailable); nothing is guessed.
    INDEX_UNAVAILABLE = "index_unavailable"


class RetrievalMode(StrEnum):
    #: SQLite FTS5 only: deterministic, offline.
    LEXICAL = "lexical"
    #: FTS5 fused with local embedding similarity.
    HYBRID = "hybrid"


class FallbackReason(StrEnum):
    """Why a search used the lexical baseline instead of hybrid retrieval."""

    #: Embeddings are switched off (``ADVISOR_RETRIEVAL_EMBEDDINGS=off``).
    EMBEDDINGS_OFF = "embeddings_off"
    NO_EMBEDDINGS = "no_embeddings"
    EMBEDDING_MODEL_CHANGED = "embedding_model_changed"
    OLLAMA_UNAVAILABLE = "ollama_unavailable"
    EMBEDDING_MODEL_MISSING = "embedding_model_missing"
    OLLAMA_TIMEOUT = "ollama_timeout"
    INVALID_EMBEDDING_RESPONSE = "invalid_embedding_response"
    EMBEDDING_DIMENSION_MISMATCH = "embedding_dimension_mismatch"
    TOO_MANY_VECTORS = "too_many_vectors"


class EvidenceTopic(StrEnum):
    """Question topics that carry a fixed caution."""

    TRANSFER_CREDIT = "transfer_credit"
    PLACEMENT = "placement"
    DOUBLE_COUNTING = "double_counting"
    COURSE_SEQUENCE = "course_sequence"


class ExclusionReason(StrEnum):
    """Why a matching passage was withheld."""

    #: Its stored text no longer has the hash it was indexed with.
    CORRUPTED_PASSAGE = "corrupted_passage"
    #: The archive holds a newer, different retrieval of its page.
    SUPERSEDED_SOURCE = "superseded_source"
    #: It was indexed by another normalizer version; re-index first.
    OUTDATED_INDEX = "outdated_index"
    #: Outside the requested university, programs, or editions.
    OUT_OF_SCOPE = "out_of_scope"


class ScopeRole(StrEnum):
    """Why a page is in the scope."""

    MAJOR = "major"
    MINOR = "minor"
    #: Course descriptions or general education of the catalog edition.
    CATALOG = "catalog"


@dataclass(frozen=True, slots=True, kw_only=True)
class Notice:
    code: str
    text: str


#: Always included: what retrieved text is and is not.
SOURCE_TEXT_NOTICE: Final = Notice(
    code="source_text_not_verified_rule",
    text=(
        "These passages are quoted from archived official catalog pages. They "
        "explain; they do not decide. Eligibility, degree progress, and course "
        "status come only from the published catalog rules checked by the "
        "roadmap, and a passage never replaces them."
    ),
)
TOPIC_NOTICES: Final = {
    EvidenceTopic.TRANSFER_CREDIT: Notice(
        code="transfer_credit_not_approved",
        text=(
            "Transfer, AP, and course-equivalency credit counts only after the "
            "university's official evaluation or articulation. Catalog text is "
            "not an approval of any credit."
        ),
    ),
    EvidenceTopic.PLACEMENT: Notice(
        code="placement_not_recorded",
        text=(
            "Placement, waivers, and permissions count only when documented. A "
            "passage that describes placement criteria does not record one, and "
            "placement never counts as a completed course."
        ),
    ),
    EvidenceTopic.DOUBLE_COUNTING: Notice(
        code="overlap_not_approved",
        text=(
            "Whether one course may count toward both a major and a minor is "
            "decided only by a verified sharing policy or an approved exception. "
            "A retrieved passage alone never approves an overlap."
        ),
    ),
    EvidenceTopic.COURSE_SEQUENCE: Notice(
        code="sequence_is_advisory",
        text=(
            "Sample roadmaps and suggested sequences are advisory. Which course "
            "you may start or take next comes from the roadmap's prerequisite "
            "check, not from a sample plan."
        ),
    ),
}


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceCitation:
    """Where a quote comes from, down to the archived retrieval."""

    university_key: str
    source_key: str
    source_kind: str
    program_kind: str | None
    program_key: str | None
    subject_code: str | None
    page_heading: str
    #: The official page the text was retrieved from.
    url: str
    retrieval_id: int
    retrieved_at: datetime
    document_sha256: str
    #: The edition exactly as the page states it, and its years.
    stated_catalog_edition: str
    catalog_edition: str
    heading_path: tuple[str, ...]
    locator: str
    #: An exact substring of the passage text: text[quote_start:quote_end].
    quote: str
    quote_start: int
    quote_end: int


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceHit:
    #: 1 for the best hit.
    rank: int
    #: The passage's stable chunk id.
    passage_key: str
    #: The full passage text (normalized official text).
    text: str
    role: ScopeRole
    citation: EvidenceCitation
    #: Query terms the passage matches (lexical); empty for similarity-only hits.
    matched_terms: tuple[str, ...]
    #: FTS5 bm25 (lower is better), None when matched by similarity only.
    lexical_score: float | None
    #: Cosine similarity, None in lexical mode.
    similarity: float | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Exclusion:
    passage_key: str
    reason: ExclusionReason


@dataclass(frozen=True, slots=True, kw_only=True)
class ScopePage:
    role: ScopeRole
    source_kind: str
    program_key: str | None
    catalog_edition: str


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceScopeView:
    university_key: str
    #: The plan's catalog edition (YYYY-YYYY).
    catalog_edition: str
    pages: tuple[ScopePage, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceSearch:
    status: EvidenceStatus
    #: The question as searched (trimmed, single-spaced).
    question: str
    mode: RetrievalMode
    fallback_reason: FallbackReason | None
    #: Searched terms; course codes come first, as written in the catalog.
    terms: tuple[str, ...]
    topics: tuple[EvidenceTopic, ...]
    scope: EvidenceScopeView | None
    hits: tuple[EvidenceHit, ...]
    exclusions: tuple[Exclusion, ...]
    notices: tuple[Notice, ...]
    #: Plain-language reason no evidence is offered, when there is none.
    unanswered: str | None

    @property
    def answered(self) -> bool:
        return self.status is EvidenceStatus.FOUND
