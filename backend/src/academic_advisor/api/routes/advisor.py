"""The optional advisor pane: explanations and uncommitted chat proposals.

``POST /students/{id}/advisor/messages`` answers one typed message. A request
("I completed CSC 15", "I plan to start at MATH 31", "I have Python
experience", "Add a math minor") returns a proposal validated by the
deterministic services; it is never applied (``committed`` is false). A
question returns verified facts, open questions, cited catalog passages, and,
when the local Ollama chat model answers in time with statements that pass
the citation and status checks, its wording. Without Ollama the answer is the
verified facts and quotes alone, with ``narrative_status`` saying why.
Nothing is written to the database.
"""

from typing import Final

from fastapi import APIRouter, Request

from academic_advisor.api.dependencies import Services, StudentIdPath
from academic_advisor.api.errors import error_responses
from academic_advisor.api.routes.evidence import embedder_of
from academic_advisor.api.schemas.advisor import (
    AdvisorMessageRequest,
    AdvisorReplyResponse,
)
from academic_advisor.api.schemas.base import project
from academic_advisor.assistant import Advisor, Budget, ChatModel, EvidenceRetriever
from academic_advisor.domain import CourseId, StudentId

router = APIRouter(prefix="/students/{student_id}/advisor", tags=["advisor"])

_ERRORS: Final = error_responses(400, 404, 409, 415, 422, 503)


def _chat_model(request: Request) -> ChatModel | None:
    model: object = getattr(request.app.state, "chat_model", None)
    if model is None:
        return None
    if not callable(getattr(model, "complete", None)) or not isinstance(
        getattr(model, "name", None), str
    ):
        raise TypeError("app.state.chat_model must provide name and complete().")
    return model  # type: ignore[return-value]


def _budget(request: Request) -> Budget:
    budget: object = getattr(request.app.state, "advisor_budget", None)
    return budget if isinstance(budget, Budget) else Budget()


@router.post(
    "/messages",
    response_model=AdvisorReplyResponse,
    summary="Ask the advisor a question, or propose a change (never applied)",
    description=(
        "Read-only. A recognized request (`I completed CSC 15`, `I plan to start "
        "at MATH 31`, `I have Python experience`, `Add a math minor`) returns a "
        "`proposal` validated by the same deterministic services as the roadmap: "
        "`ready`, `tentative` (rules pending review), `needs_clarification`, or "
        "`refused` (for example a locked course); `committed` is always false. "
        "Anything else returns an `explanation`: verified `facts` with official "
        "citations, `open_questions` (not verified), retrieved catalog `sources`, "
        "and the local model's `narrative` only when `narrative_status` is "
        "`checked`. Ollama is optional: without it the facts and quotes stand "
        "alone and `narrative_status` says why."
    ),
    responses=_ERRORS,
)
def advisor_message(
    student_id: StudentIdPath,
    body: AdvisorMessageRequest,
    services: Services,
    request: Request,
) -> AdvisorReplyResponse:
    advisor = Advisor(
        services.advisor,
        EvidenceRetriever(services.evidence, embedder_of(request)),
        _chat_model(request),
        budget=_budget(request),
    )
    reply = advisor.reply(
        StudentId(student_id),
        body.message,
        course_id=None if body.course_id is None else CourseId(body.course_id),
    )
    return project(AdvisorReplyResponse, reply)
