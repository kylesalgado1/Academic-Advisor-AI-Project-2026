"""Evidence schemas: cited catalog text, never an academic decision.

Each hit quotes an archived official page of the student's own university
and catalog editions, with the page URL, retrieval, stated edition, locator,
and the exact quote (``text[quote_start:quote_end]``). ``notices`` always say
that quotes are not verified catalog rules (nor transfer approvals, recorded
placements, or approved sharing exceptions); ``unanswered`` says plainly
when the indexed sources do not answer.
"""

from datetime import datetime

from pydantic import Field

from academic_advisor.api.schemas.base import ResponseModel
from academic_advisor.services.evidence import (
    EvidenceStatus,
    EvidenceTopic,
    ExclusionReason,
    FallbackReason,
    RetrievalMode,
    ScopeRole,
)


class EvidenceCitationModel(ResponseModel):
    university_key: str
    source_key: str
    source_kind: str
    program_kind: str | None
    program_key: str | None
    subject_code: str | None
    page_heading: str
    url: str = Field(description="The official page the text was retrieved from.")
    retrieval_id: int
    retrieved_at: datetime
    document_sha256: str
    stated_catalog_edition: str = Field(
        description="The catalog edition exactly as the page states it."
    )
    catalog_edition: str = Field(description="The edition's years, YYYY-YYYY.")
    heading_path: list[str]
    locator: str = Field(description="Element path and position in the page.")
    quote: str = Field(description="Exact substring of the passage text.")
    quote_start: int
    quote_end: int


class EvidenceHitModel(ResponseModel):
    rank: int
    passage_key: str = Field(description="Stable chunk id of the passage.")
    text: str
    role: ScopeRole
    citation: EvidenceCitationModel
    matched_terms: list[str]
    lexical_score: float | None
    similarity: float | None


class ExclusionModel(ResponseModel):
    passage_key: str
    reason: ExclusionReason


class NoticeModel(ResponseModel):
    code: str
    text: str


class ScopePageModel(ResponseModel):
    role: ScopeRole
    source_kind: str
    program_key: str | None
    catalog_edition: str


class EvidenceScopeModel(ResponseModel):
    university_key: str
    catalog_edition: str
    pages: list[ScopePageModel]


class EvidenceResponse(ResponseModel):
    """Cited passages of archived official catalog pages, or why there are none."""

    status: EvidenceStatus
    question: str
    mode: RetrievalMode
    fallback_reason: FallbackReason | None
    terms: list[str]
    topics: list[EvidenceTopic]
    scope: EvidenceScopeModel | None
    hits: list[EvidenceHitModel]
    exclusions: list[ExclusionModel]
    notices: list[NoticeModel]
    unanswered: str | None
