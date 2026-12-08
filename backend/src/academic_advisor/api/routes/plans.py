"""The degree plan after onboarding: major, catalog year, and optional minor.

Every change is previewed first (nothing is written), then confirmed with
the preview's ``progress_version`` (optimistic concurrency: anything that
changed in between is refused as stale) and a client-chosen
``idempotency_key`` (a repeated confirmation returns the first outcome, so
a retry or a duplicated chat confirmation never applies a change twice).
The confirmation is one transaction: the plan setting, its history entry,
the confirmed action request, and the re-evaluated audit snapshot are
stored together or not at all. Coursework is never changed.
"""

from typing import Final

from fastapi import APIRouter

from academic_advisor.api.dependencies import Services, StudentIdPath
from academic_advisor.api.errors import error_responses
from academic_advisor.api.schemas.base import project
from academic_advisor.api.schemas.onboarding import PlanChangeModel
from academic_advisor.api.schemas.plans import (
    MinorOptionListResponse,
    MinorOptionModel,
    PlanChangeConfirmRequest,
    PlanChangeOutcomeResponse,
    PlanChangePreviewRequest,
    PlanChangePreviewResponse,
    PlanHistoryResponse,
    PlanResponse,
)
from academic_advisor.domain import StudentId

router = APIRouter(prefix="/students/{student_id}/plan", tags=["plan"])

_READ: Final = error_responses(404, 409, 422, 503)
_BODY: Final = error_responses(400, 404, 409, 415, 422, 503)


@router.get(
    "",
    response_model=PlanResponse,
    summary="Get the plan, its combination check, and separate progress",
    description=(
        "Major, minor, general education, graduation, and overall progress "
        "(each course's units counted once). Refused with "
        "`catalog_year_required` until a catalog year is chosen."
    ),
    responses=_READ,
)
def get_plan(student_id: StudentIdPath, services: Services) -> PlanResponse:
    return project(
        PlanResponse, services.degree_plan.get_combined_plan(StudentId(student_id))
    )


@router.get(
    "/minor-options",
    response_model=MinorOptionListResponse,
    summary="List the minors of the catalog year and how each would combine",
    description=(
        "Each minor carries its publication contract and the check of the "
        "current plan with it; unavailable or prohibited minors are listed with "
        "`selectable: false`, never hidden or guessed."
    ),
    responses=_READ,
)
def list_minor_options(
    student_id: StudentIdPath, services: Services
) -> MinorOptionListResponse:
    student = StudentId(student_id)
    return MinorOptionListResponse(
        student_id=student,
        minors=[
            project(MinorOptionModel, item)
            for item in services.degree_plan.list_minor_options(student)
        ],
    )


@router.get(
    "/history",
    response_model=PlanHistoryResponse,
    summary="List every change of the plan, oldest first",
    responses=error_responses(404, 422, 503),
)
def list_plan_history(
    student_id: StudentIdPath, services: Services
) -> PlanHistoryResponse:
    return PlanHistoryResponse(
        changes=[
            project(PlanChangeModel, item)
            for item in services.degree_plan.list_plan_changes(StudentId(student_id))
        ]
    )


@router.post(
    "/changes/preview",
    response_model=PlanChangePreviewResponse,
    summary="Preview a major, catalog-year, or minor change (writes nothing)",
    description=(
        "Shows the current and proposed plan side by side: requirements added "
        "and removed, added requirements not yet met, completed courses whose "
        "applicability changes, shared credits, distinct units, blocking "
        "conflicts, and unresolved policy questions. A plan the published rules "
        "refuse is previewed too, with `can_apply: false`."
    ),
    responses=_BODY,
)
def preview_plan_change(
    student_id: StudentIdPath, body: PlanChangePreviewRequest, services: Services
) -> PlanChangePreviewResponse:
    return project(
        PlanChangePreviewResponse,
        services.degree_plan.preview_plan_change(
            StudentId(student_id), body.to_command()
        ),
    )


@router.post(
    "/changes/confirm",
    response_model=PlanChangeOutcomeResponse,
    summary="Confirm a previewed plan change (once, atomically)",
    description=(
        "Refused as stale (`stale_progress_version`) when anything changed since "
        "the preview, and with the blocking conflict's code when the published "
        "rules do not allow the plan. The same `idempotency_key` with the same "
        "change returns the first outcome (`replayed: true`) without writing; "
        "with another change it is refused (`idempotency_key_reused`). "
        "`source: chat` labels a minor change confirmed in the advisor pane "
        "(recorded with origin `chat`); chat cannot change the major or catalog "
        "year (`chat_plan_change_not_allowed`)."
    ),
    responses=_BODY,
)
def confirm_plan_change(
    student_id: StudentIdPath, body: PlanChangeConfirmRequest, services: Services
) -> PlanChangeOutcomeResponse:
    return project(
        PlanChangeOutcomeResponse,
        services.degree_plan.apply_plan_change(
            StudentId(student_id),
            body.to_command(),
            expected_progress_version=body.expected_progress_version,
            idempotency_key=body.idempotency_key,
            source=body.source,
        ),
    )
