"""Evidence search: cited passages of archived official catalog pages.

An optional, isolated retrieval layer (RAG). :class:`EvidenceService` searches
the passage index (SQLite FTS5, optionally fused with local embeddings that
the ``assistant`` supplies) strictly within a student's university, catalog
editions, and programs, and returns quotes with their sources, or an explicit
reason why there are none. :class:`EmbeddingStore` keeps embedding vectors.
Nothing here decides eligibility, degree progress, or course status, and no
other service reads the index.
"""

from academic_advisor.services.evidence.embeddings import EmbeddingStore
from academic_advisor.services.evidence.query import (
    MAX_QUESTION_LENGTH,
    AnalyzedQuestion,
    analyze,
)
from academic_advisor.services.evidence.service import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    EvidenceScope,
    EvidenceService,
    QueryVector,
    ScopeResolution,
    scope_for,
)
from academic_advisor.services.evidence.views import (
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

__all__ = [
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "MAX_QUESTION_LENGTH",
    "AnalyzedQuestion",
    "EmbeddingStore",
    "EvidenceCitation",
    "EvidenceHit",
    "EvidenceScope",
    "EvidenceScopeView",
    "EvidenceSearch",
    "EvidenceService",
    "EvidenceStatus",
    "EvidenceTopic",
    "Exclusion",
    "ExclusionReason",
    "FallbackReason",
    "Notice",
    "QueryVector",
    "RetrievalMode",
    "ScopePage",
    "ScopeResolution",
    "ScopeRole",
    "analyze",
    "scope_for",
]
