"""Cited catalog text for a student's question (optional retrieval layer).

Read-only. The answer quotes archived official pages of the student's own
university, catalog editions, major, and minor, or says why it cannot. It
never decides eligibility, progress, or status, and it keeps working (as a
lexical search, or an explicit ``index_empty`` / ``index_unavailable``
result) when the passage index or the local Ollama service is missing.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Query, Request

from academic_advisor.api.dependencies import Services, StudentIdPath
from academic_advisor.api.errors import error_responses
from academic_advisor.api.schemas.base import project
from academic_advisor.api.schemas.evidence import EvidenceResponse
from academic_advisor.assistant import Embedder, EvidenceRetriever
from academic_advisor.domain import StudentId
from academic_advisor.services.evidence import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    MAX_QUESTION_LENGTH,
)

router = APIRouter(prefix="/students/{student_id}", tags=["evidence"])

_READ: Final = error_responses(404, 422, 503)


def embedder_of(request: Request) -> Embedder | None:
    """The app's optional local embedder (None: lexical retrieval only)."""
    embedder: object = getattr(request.app.state, "embedder", None)
    if embedder is None:
        return None
    identity = getattr(embedder, "identity", None)
    embed = getattr(embedder, "embed", None)
    if not callable(identity) or not callable(embed):
        raise TypeError("app.state.embedder must provide identity() and embed().")
    return embedder  # type: ignore[return-value]


@router.get(
    "/evidence",
    response_model=EvidenceResponse,
    summary="Find cited official catalog text for a question",
    description=(
        "Searches the passage index of archived official catalog pages, limited "
        "to the student's university, the plan's catalog edition (course "
        "descriptions, general education), and the selected major's and minor's "
        "pages in their own editions. Every hit carries its source URL, "
        "retrieval, stated edition, locator, and exact quote. `status` is "
        "`found`, `no_match` (unanswered), `index_empty`, `edition_not_indexed`, "
        "`unsupported_query`, `scope_unavailable` (no catalog year yet), or "
        "`index_unavailable`. `mode` is `hybrid` when local embeddings were "
        "used, else `lexical` with a `fallback_reason`. Quotes are evidence for "
        "explanations, not verified rules; nothing is written."
    ),
    responses=_READ,
)
def search_evidence(
    student_id: StudentIdPath,
    services: Services,
    request: Request,
    q: Annotated[
        str,
        Query(
            min_length=1,
            max_length=MAX_QUESTION_LENGTH,
            description="The question, in plain words.",
        ),
    ],
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
) -> EvidenceResponse:
    retriever = EvidenceRetriever(services.evidence, embedder_of(request))
    result = retriever.search_for_student(StudentId(student_id), q, limit=limit)
    return project(EvidenceResponse, result)
