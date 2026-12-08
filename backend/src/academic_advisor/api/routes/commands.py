"""Course commands: the one preview -> confirm -> commit path for nodes and chat.

A roadmap node (source ``node``) and a chat request (source ``chat``) send
the same typed command to the same service, so they reach the same rules:
an available (yellow) course can be marked completed, a locked (red) course
is refused with its unmet prerequisites, a course whose prerequisites need
verification is refused, and reversing a completion that others rely on
needs consent to exactly those courses. The API acts as the student; the
local assistant can only propose in chat, never confirm. There is no direct
write endpoint: every change needs a preview's one-time token.

``/batch/*`` is the same workflow for several courses named in one chat
request ("I completed CSC 15 and MATH 30"): each course is decided as its
node would decide it, the ready changes share one token, and the
confirmation applies all of them in one transaction, or none. A chat
preview is recorded as proposed by the assistant; only the student confirms.
"""

from typing import Final

from fastapi import APIRouter

from academic_advisor.api.dependencies import Services, StudentIdPath
from academic_advisor.api.errors import error_responses
from academic_advisor.api.schemas.base import project
from academic_advisor.api.schemas.commands import (
    CourseCommandBatchCancelRequest,
    CourseCommandBatchConfirmRequest,
    CourseCommandBatchOutcomeResponse,
    CourseCommandBatchPreviewRequest,
    CourseCommandBatchPreviewResponse,
    CourseCommandCancelRequest,
    CourseCommandConfirmRequest,
    CourseCommandOutcomeResponse,
    CourseCommandPreviewRequest,
    CourseCommandPreviewResponse,
    ProposalStateModel,
)
from academic_advisor.domain import CourseId, StudentId
from academic_advisor.services.course_commands import Actor, CommandSource

router = APIRouter(
    prefix="/students/{student_id}/course-commands", tags=["course commands"]
)

_ERRORS: Final = error_responses(400, 404, 409, 415, 422, 503)


@router.post(
    "/preview",
    response_model=CourseCommandPreviewResponse,
    summary="Preview a course change: resolve, decide, and show its effect",
    description=(
        "Writes no academic record. A refused change (for example a locked "
        "course) is explained and gets no confirmation; an ambiguous reference "
        "returns candidates to ask about. A change that can be made returns a "
        "one-time `confirmation` that expires."
    ),
    responses=_ERRORS,
)
def preview_course_command(
    student_id: StudentIdPath, body: CourseCommandPreviewRequest, services: Services
) -> CourseCommandPreviewResponse:
    student = StudentId(student_id)
    return project(
        CourseCommandPreviewResponse,
        services.course_commands.preview(
            student,
            body.to_command(),
            actor=Actor.student(student),
            source=body.source,
            expected_progress_version=body.expected_progress_version,
        ),
    )


@router.post(
    "/confirm",
    response_model=CourseCommandOutcomeResponse,
    summary="Confirm a previewed course change (once, atomically)",
    description=(
        "Applies exactly the previewed change in one transaction and returns the "
        "fresh roadmap. Refused, writing nothing: an unknown token (404), a "
        "wrong progress version, consent, or source, a used, cancelled, expired, "
        "or outdated confirmation, or a key used for another change (409). The "
        "same `idempotency_key` replays the first outcome (`replayed: true`)."
    ),
    responses=_ERRORS,
)
def confirm_course_command(
    student_id: StudentIdPath, body: CourseCommandConfirmRequest, services: Services
) -> CourseCommandOutcomeResponse:
    student = StudentId(student_id)
    return project(
        CourseCommandOutcomeResponse,
        services.course_commands.confirm(
            student,
            actor=Actor.student(student),
            source=body.source,
            token=body.token,
            idempotency_key=body.idempotency_key,
            expected_progress_version=body.expected_progress_version,
            consent=[CourseId(value) for value in body.consent],
        ),
    )


@router.post(
    "/cancel",
    response_model=ProposalStateModel,
    summary="Decline a previewed course change",
    description=(
        "Cancelling again changes nothing; an applied change is reversed instead."
    ),
    responses=_ERRORS,
)
def cancel_course_command(
    student_id: StudentIdPath, body: CourseCommandCancelRequest, services: Services
) -> ProposalStateModel:
    student = StudentId(student_id)
    return project(
        ProposalStateModel,
        services.course_commands.cancel(
            student, actor=Actor.student(student), source=body.source, token=body.token
        ),
    )


@router.post(
    "/batch/preview",
    response_model=CourseCommandBatchPreviewResponse,
    summary="Preview several course changes named in one chat request",
    description=(
        "Writes no academic record. Every course is resolved and decided exactly "
        "as its roadmap node would decide it now: a locked course is `refused` "
        "even if another course of the request would unlock it. A course named "
        "twice is a `duplicate`, one already written by an earlier change (a "
        "same-term corequisite) is `covered`, one whose result depends on "
        "another change is `dependent`, and an ambiguous or unknown reference "
        "is `unresolved` with candidates. The `ready` changes share one "
        "one-time `confirmation`. From chat the preview is recorded as proposed "
        "by the assistant."
    ),
    responses=_ERRORS,
)
def preview_course_command_batch(
    student_id: StudentIdPath,
    body: CourseCommandBatchPreviewRequest,
    services: Services,
) -> CourseCommandBatchPreviewResponse:
    student = StudentId(student_id)
    actor = (
        Actor.assistant(student)
        if body.source is CommandSource.CHAT
        else Actor.student(student)
    )
    return project(
        CourseCommandBatchPreviewResponse,
        services.course_commands.preview_batch(
            student,
            body.to_commands(),
            actor=actor,
            source=body.source,
            expected_progress_version=body.expected_progress_version,
        ),
    )


@router.post(
    "/batch/confirm",
    response_model=CourseCommandBatchOutcomeResponse,
    summary="Confirm every ready change of a multi-course request (once, atomically)",
    description=(
        "Applies every `ready` change of the preview in one transaction, in "
        "order, or none of them, and returns the fresh roadmap. The same "
        "refusals as a single confirmation (404 unknown token; 409 wrong "
        "version, consent, or source, a used, cancelled, expired, stale, or "
        "outdated confirmation, or a reused key). The same `idempotency_key` "
        "replays the first outcome (`replayed: true`)."
    ),
    responses=_ERRORS,
)
def confirm_course_command_batch(
    student_id: StudentIdPath,
    body: CourseCommandBatchConfirmRequest,
    services: Services,
) -> CourseCommandBatchOutcomeResponse:
    student = StudentId(student_id)
    return project(
        CourseCommandBatchOutcomeResponse,
        services.course_commands.confirm_batch(
            student,
            actor=Actor.student(student),
            source=body.source,
            token=body.token,
            idempotency_key=body.idempotency_key,
            expected_progress_version=body.expected_progress_version,
            consent=[CourseId(value) for value in body.consent],
        ),
    )


@router.post(
    "/batch/cancel",
    response_model=ProposalStateModel,
    summary="Decline a previewed multi-course request",
    description=(
        "Closes every change of the request together; cancelling again changes "
        "nothing, and an applied request is reversed course by course instead."
    ),
    responses=_ERRORS,
)
def cancel_course_command_batch(
    student_id: StudentIdPath,
    body: CourseCommandBatchCancelRequest,
    services: Services,
) -> ProposalStateModel:
    student = StudentId(student_id)
    return project(
        ProposalStateModel,
        services.course_commands.cancel_batch(
            student, actor=Actor.student(student), source=body.source, token=body.token
        ),
    )
