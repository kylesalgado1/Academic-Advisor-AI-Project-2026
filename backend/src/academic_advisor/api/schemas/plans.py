"""Degree-plan schemas: the selected major and optional minor, and changes to them.

A plan change is previewed first (nothing is written) and then confirmed
with the previewed ``progress_version`` and a client-chosen
``idempotency_key``: a stale preview is refused, and a repeated confirmation
returns the first outcome instead of applying the change twice. Recorded
coursework is never changed by a plan change.
"""

from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, StrictStr

from academic_advisor.api.schemas.audit import (
    AuditRunSummaryModel,
    DegreePlanSpecModel,
    PlanCheckModel,
    PlanIssueModel,
    PlanProgressModel,
    RequirementSummaryModel,
    SharedCourseModel,
)
from academic_advisor.api.schemas.base import (
    CourseCodeText,
    Id,
    ProgressVersion,
    RequestModel,
    ResponseModel,
)
from academic_advisor.api.schemas.catalog import (
    CatalogEditionModel,
    MinorSupportModel,
    ProgramEditionModel,
)
from academic_advisor.api.schemas.onboarding import PlanChangeModel
from academic_advisor.api.schemas.roadmap import (
    CombinedPlanModel,
    RoadmapGraphModel,
)
from academic_advisor.domain import Applicability, CatalogEditionId, ProgramEditionId
from academic_advisor.services.degree_plan import (
    AddMinor,
    ChangeCatalogYear,
    ChangeMajor,
    ChangeMinor,
    PlanChangeChannel,
    PlanChangeCommand,
    PlanCommandKind,
    RemoveMinor,
    command_json,
)
from academic_advisor.services.vocabulary import AuditReason

IdempotencyKey = Annotated[
    StrictStr,
    Field(
        pattern=r"^[A-Za-z0-9._:-]{8,128}$",
        description=(
            "Chosen by the client, new for each confirmation it sends; sending "
            "the same confirmation again with the same key replays its outcome."
        ),
    ),
]

# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


class PlanResponse(ResponseModel):
    """The current plan, whether its combination is allowed, and progress."""

    student_id: int
    progress_version: int
    plan: CombinedPlanModel
    check: PlanCheckModel
    progress: PlanProgressModel


class MinorOptionModel(ResponseModel):
    """A minor of the student's catalog year and how it would combine."""

    program_edition: ProgramEditionModel
    catalog_edition: CatalogEditionModel
    #: Supported, pending review (selectable with guidance), or unavailable.
    support: MinorSupportModel
    selected: bool
    #: The current plan checked with this minor.
    check: PlanCheckModel
    #: Unavailable or prohibited minors are listed too, never hidden.
    selectable: bool


class MinorOptionListResponse(ResponseModel):
    student_id: int
    minors: list[MinorOptionModel]


class PlanHistoryResponse(ResponseModel):
    #: Oldest first; every change can be reversed by another.
    changes: list[PlanChangeModel]


# ---------------------------------------------------------------------------
# Change requests (one discriminated union, shared by preview and confirm)
# ---------------------------------------------------------------------------


class ChangeMajorRequest(RequestModel):
    kind: Literal[PlanCommandKind.CHANGE_MAJOR]
    program_edition_id: Id

    def to_command(self) -> ChangeMajor:
        return ChangeMajor(program_edition_id=ProgramEditionId(self.program_edition_id))


class ChangeCatalogYearRequest(RequestModel):
    kind: Literal[PlanCommandKind.CHANGE_CATALOG_YEAR]
    catalog_edition_id: Id

    def to_command(self) -> ChangeCatalogYear:
        return ChangeCatalogYear(
            catalog_edition_id=CatalogEditionId(self.catalog_edition_id)
        )


class AddMinorRequest(RequestModel):
    kind: Literal[PlanCommandKind.ADD_MINOR]
    program_edition_id: Id

    def to_command(self) -> AddMinor:
        return AddMinor(program_edition_id=ProgramEditionId(self.program_edition_id))


class ChangeMinorRequest(RequestModel):
    """Replace the selected minor; ``replaces`` names the one the student saw."""

    kind: Literal[PlanCommandKind.CHANGE_MINOR]
    program_edition_id: Id
    replaces: Id | None = None

    def to_command(self) -> ChangeMinor:
        return ChangeMinor(
            program_edition_id=ProgramEditionId(self.program_edition_id),
            replaces=None if self.replaces is None else ProgramEditionId(self.replaces),
        )


class RemoveMinorRequest(RequestModel):
    """Remove the minor; ``program_edition_id`` names the one the student saw."""

    kind: Literal[PlanCommandKind.REMOVE_MINOR]
    program_edition_id: Id | None = None

    def to_command(self) -> RemoveMinor:
        return RemoveMinor(
            program_edition_id=(
                None
                if self.program_edition_id is None
                else ProgramEditionId(self.program_edition_id)
            )
        )


PlanChange = Annotated[
    ChangeMajorRequest
    | ChangeCatalogYearRequest
    | AddMinorRequest
    | ChangeMinorRequest
    | RemoveMinorRequest,
    Field(discriminator="kind"),
]


class PlanChangePreviewRequest(RequestModel):
    change: PlanChange

    def to_command(self) -> PlanChangeCommand:
        return self.change.to_command()


class PlanChangeConfirmRequest(RequestModel):
    """Apply exactly the previewed change, once."""

    change: PlanChange
    #: The ``progress_version`` of the preview.
    expected_progress_version: ProgressVersion
    idempotency_key: IdempotencyKey
    #: Where the student confirmed it: the plan bar or minor selector
    #: (``plan_settings``), or the advisor pane (``chat``: adding, changing,
    #: or removing the minor only). It labels the change, never the rules.
    source: PlanChangeChannel = PlanChangeChannel.PLAN_SETTINGS

    def to_command(self) -> PlanChangeCommand:
        return self.change.to_command()


# ---------------------------------------------------------------------------
# Preview and outcome
# ---------------------------------------------------------------------------


def _command_fields(value: object) -> object:
    if isinstance(
        value, ChangeMajor | ChangeCatalogYear | AddMinor | ChangeMinor | RemoveMinor
    ):
        return command_json(value)
    return value


#: The change as the server understood it, in request form: a client can send
#: it back unchanged to confirm the preview.
PlanChangeEcho = Annotated[PlanChange, BeforeValidator(_command_fields)]


class RecordSummaryModel(ResponseModel):
    """Counts of the student's records; a plan change alters none of them."""

    course_attempts: int
    external_credits: int
    eligibility_evidence: int
    starting_courses: int
    experiences: int


class ApplicabilityChangeModel(ResponseModel):
    """A completed course whose applicability differs under the proposed plan."""

    course_id: int
    course_code: CourseCodeText | None
    before: Applicability
    after: Applicability
    before_reason: AuditReason
    after_reason: AuditReason
    message: str


class PlanChangePreviewResponse(ResponseModel):
    """The effect of a plan change, computed without writing anything."""

    student_id: int
    #: Confirm with this version; any change in between is refused as stale.
    progress_version: int
    change: PlanChangeEcho
    current_plan: DegreePlanSpecModel
    proposed_plan: DegreePlanSpecModel
    changes_plan: bool
    can_apply: bool
    #: Blocking conflicts of the proposed plan.
    conflicts: list[PlanIssueModel]
    #: Policy questions no verified rule decides (shown as needs review).
    unresolved: list[PlanIssueModel]
    course_changes: list[ApplicabilityChangeModel]
    preserved: RecordSummaryModel
    notices: list[str]
    current_combined: CombinedPlanModel
    proposed_combined: CombinedPlanModel
    current_check: PlanCheckModel
    proposed_check: PlanCheckModel
    current_progress: PlanProgressModel
    proposed_progress: PlanProgressModel
    requirements_added: list[RequirementSummaryModel]
    requirements_removed: list[RequirementSummaryModel]
    #: Added requirements that completed coursework does not yet meet.
    uncovered_requirements: list[RequirementSummaryModel]
    #: Completed courses that count, or might count, in several scopes.
    shared_credits: list[SharedCourseModel]


class PlanChangeOutcomeResponse(ResponseModel):
    """A confirmed plan change, applied in one transaction (or replayed)."""

    student_id: int
    #: The history entry; None when the plan already had this setting.
    change: PlanChangeModel | None
    plan: DegreePlanSpecModel
    #: The audit snapshot stored with the change (None for no change or a
    #: replay).
    snapshot: AuditRunSummaryModel | None
    progress_version: int
    preserved: RecordSummaryModel
    combined: CombinedPlanModel
    check: PlanCheckModel
    progress: PlanProgressModel
    roadmap: RoadmapGraphModel
    #: True when an earlier confirmation with the same key was returned.
    replayed: bool
