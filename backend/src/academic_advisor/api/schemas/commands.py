"""Course-command schemas: the one preview -> confirm workflow for nodes and chat.

1. ``preview`` resolves the course reference against the published catalog
   (or returns the ambiguity to ask about), decides the change with the
   same rules for every source, and lists every record it would write and
   every status it would change. Nothing academic is written. A change that
   can be made returns a one-time ``confirmation`` (token, expiry, and the
   other courses the student must consent to).
2. ``confirm`` applies exactly the previewed change, once: the token, the
   previewed ``progress_version``, the exact consent, and a client-chosen
   ``idempotency_key`` (the same key replays the first outcome instead of
   writing again).
3. ``cancel`` records that the student declined.

Tokens travel only in request and response bodies, never in URLs, so they
do not end up in access logs. Everything recorded here is self-reported
planning data, never a verified transcript entry.
"""

from datetime import datetime
from typing import Annotated

from pydantic import Field, StrictStr, computed_field

from academic_advisor.api.schemas.audit import (
    AuditRunSummaryModel,
    DegreePlanSpecModel,
    PlanProgressModel,
)
from academic_advisor.api.schemas.base import (
    CourseCodeText,
    Id,
    IdSet,
    ProgressVersion,
    RequestModel,
    ResponseModel,
    TermModel,
    optional_term,
)
from academic_advisor.api.schemas.plans import IdempotencyKey
from academic_advisor.api.schemas.roadmap import (
    AffectedCompletionModel,
    CourseCompletionModel,
    CourseStateModel,
    EligibilityResultModel,
    RoadmapGraphModel,
)
from academic_advisor.domain import (
    ActionStatus,
    AttemptOutcome,
    CourseCode,
    CourseId,
    EligibilityEvidenceKind,
    EvidenceOrigin,
    Grade,
    ProposedBy,
    VerificationStatus,
)
from academic_advisor.services.course_commands import (
    MAX_BATCH_ITEMS,
    BatchItemStatus,
    ChangeKind,
    ClaimType,
    CommandSource,
    CourseCommand,
    CourseOperation,
    CourseReference,
    MatchedBy,
    ResolutionStatus,
)
from academic_advisor.services.vocabulary import (
    DisplayStatus,
    RecordCode,
    TransitionCode,
    Verdict,
)

ConfirmationToken = Annotated[
    StrictStr,
    Field(
        min_length=43,
        max_length=43,
        description="The one-time token from the preview's confirmation.",
    ),
]

# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


class CourseReferenceModel(RequestModel):
    """How a command names its course; resolved only against published data.

    A roadmap node sends ``course_id``; chat may send a ``code`` (loose
    spellings such as ``csc15`` are accepted) and/or a ``title``. When
    several are given they must name the same course.
    """

    course_id: Id | None = None
    code: Annotated[StrictStr, Field(min_length=1, max_length=40)] | None = None
    title: Annotated[StrictStr, Field(min_length=1, max_length=300)] | None = None

    def to_domain(self) -> CourseReference:
        return CourseReference(
            course_id=None if self.course_id is None else CourseId(self.course_id),
            code=None if self.code is None else CourseCode.parse(self.code),
            title=self.title,
        )


class CourseCommandPreviewRequest(RequestModel):
    """One requested change on one course (``source`` labels the records)."""

    operation: CourseOperation
    course: CourseReferenceModel
    #: ``mark_completed`` only: A through D-, CR, or P (or none).
    grade: Grade | None = None
    #: ``mark_completed`` and ``attach_placement_evidence`` only.
    term: TermModel | None = None
    #: ``attach_placement_evidence`` only (placement by default).
    evidence_kind: EligibilityEvidenceKind | None = None
    #: A placement's result code as printed on the student's documentation.
    placement_code: Annotated[StrictStr, Field(min_length=1, max_length=64)] | None = (
        None
    )
    source: CommandSource = CommandSource.NODE
    #: The roadmap version the request was made from (optional): a newer
    #: current version is refused as stale so the client refreshes first.
    expected_progress_version: ProgressVersion | None = None

    def to_command(self) -> CourseCommand:
        return CourseCommand(
            operation=self.operation,
            course=self.course.to_domain(),
            grade=self.grade,
            term=optional_term(self.term),
            evidence_kind=self.evidence_kind,
            placement_code=self.placement_code,
        )


class CourseCommandConfirmRequest(RequestModel):
    """Confirm a previewed change; only the student confirms."""

    token: ConfirmationToken
    idempotency_key: IdempotencyKey
    #: The ``progress_version`` of the preview.
    expected_progress_version: ProgressVersion
    #: Exactly the course ids of the preview's ``confirmation.consent``.
    consent: Annotated[list[Id], Field(max_length=200, default_factory=list)]
    #: The source the change was previewed from.
    source: CommandSource = CommandSource.NODE


class CourseCommandCancelRequest(RequestModel):
    token: ConfirmationToken
    source: CommandSource = CommandSource.NODE


class BatchCommandRequest(RequestModel):
    """One course of a multi-course request (completion, start, or placement)."""

    operation: CourseOperation
    course: CourseReferenceModel

    def to_command(self) -> CourseCommand:
        return CourseCommand(operation=self.operation, course=self.course.to_domain())


class CourseCommandBatchPreviewRequest(RequestModel):
    """Several courses previewed as one request (a chat message naming them).

    Each course is decided exactly as its node would decide it; grades,
    terms, and placement codes are never taken from chat.
    """

    items: Annotated[
        list[BatchCommandRequest],
        Field(min_length=1, max_length=MAX_BATCH_ITEMS),
    ]
    source: CommandSource = CommandSource.CHAT
    #: The roadmap version the request was made from (optional).
    expected_progress_version: ProgressVersion | None = None

    def to_commands(self) -> list[CourseCommand]:
        return [item.to_command() for item in self.items]


class CourseCommandBatchConfirmRequest(RequestModel):
    """Confirm every ready change of a previewed request; only the student confirms."""

    token: ConfirmationToken
    idempotency_key: IdempotencyKey
    expected_progress_version: ProgressVersion
    #: Exactly the course ids of the preview's ``confirmation.consent``.
    consent: Annotated[list[Id], Field(max_length=200, default_factory=list)]
    source: CommandSource = CommandSource.CHAT


class CourseCommandBatchCancelRequest(RequestModel):
    token: ConfirmationToken
    source: CommandSource = CommandSource.CHAT


# ---------------------------------------------------------------------------
# Responses
# ---------------------------------------------------------------------------


class CourseCandidateModel(ResponseModel):
    """An official course a reference may mean."""

    course_id: int
    course_code: CourseCodeText
    titles: list[str]
    on_roadmap: bool
    status: DisplayStatus | None


class CourseResolutionModel(ResponseModel):
    """The official course a reference names, or what to ask the student."""

    status: ResolutionStatus
    message: str
    course: CourseCandidateModel | None
    matched_by: list[MatchedBy]
    #: Courses to choose from when the reference is ambiguous or not found.
    candidates: list[CourseCandidateModel]
    resolved: bool


class PlannedChangeModel(ResponseModel):
    """One record a confirmed command writes."""

    kind: ChangeKind
    course_id: int
    course_code: CourseCodeText
    claim: ClaimType
    #: False for a same-term corequisite or a dependent reset with it.
    requested: bool
    message: str
    grade: Grade | None
    term: TermModel | None
    course_attempt_id: int | None
    evidence_kind: EligibilityEvidenceKind | None
    placement_code: str | None
    replaces: CourseCodeText | None


class CommandDecisionModel(ResponseModel):
    """A command decided by the same rules for every source."""

    operation: CourseOperation
    claim: ClaimType
    course_id: int
    course_code: CourseCodeText
    status: DisplayStatus | None
    verdict: Verdict
    code: TransitionCode | RecordCode
    message: str
    #: For a locked course: its unmet prerequisites.
    eligibility: EligibilityResultModel | None
    completion: CourseCompletionModel | None
    #: Every record the change writes (empty when refused).
    changes: list[PlannedChangeModel]
    #: Other courses the change also changes; the confirmation names them.
    consent: IdSet
    #: Verified or transfer/exam completions downstream, never changed.
    kept: list[AffectedCompletionModel]
    notices: list[str]
    allowed: bool
    confirmable: bool

    @computed_field  # type: ignore[prop-decorator]
    @property
    def claim_label(self) -> str:
        """What kind of record it is, in words (self-reported, never credit...)."""
        return self.claim.label


class StatusChangeModel(ResponseModel):
    course_id: int
    course_code: CourseCodeText
    before: DisplayStatus | None
    after: DisplayStatus | None
    message: str


class ConfirmationModel(ResponseModel):
    """The one-time permission to apply exactly one previewed change."""

    #: Shown once; never log or store it.
    token: str
    proposal_id: int
    progress_version: int
    expires_at: datetime
    #: Confirm by naming exactly these course ids.
    consent: IdSet


class CommandEchoModel(ResponseModel):
    """The command as the server understood it (no free text echoed)."""

    operation: CourseOperation
    claim: ClaimType
    grade: Grade | None
    term: TermModel | None
    evidence_kind: EligibilityEvidenceKind | None
    placement_code: str | None


class CourseCommandPreviewResponse(ResponseModel):
    """A command resolved, decided, and evaluated; nothing academic is written."""

    student_id: int
    source: CommandSource
    proposed_by: ProposedBy
    command: CommandEchoModel
    progress_version: int
    plan: DegreePlanSpecModel
    resolution: CourseResolutionModel
    #: None when the reference did not resolve to one course.
    decision: CommandDecisionModel | None
    status_changes: list[StatusChangeModel]
    #: Set only for a change that can be confirmed.
    confirmation: ConfirmationModel | None
    can_confirm: bool
    requires_consent: bool


class EvidenceSourceModel(ResponseModel):
    origin: EvidenceOrigin
    #: The confirmed action request behind a roadmap or chat record.
    action_request_id: int | None


class RetractionModel(ResponseModel):
    retracted_at: datetime
    action_request_id: int | None


class CourseAttemptModel(ResponseModel):
    """A course attempt record (planner records are always self-reported)."""

    course_attempt_id: int
    course_id: int | None
    reported_code: CourseCodeText
    context_catalog_edition_id: int | None
    term: TermModel | None
    outcome: AttemptOutcome
    grade: Grade | None
    units_x100: int | None
    verification_status: VerificationStatus
    source: EvidenceSourceModel
    created_at: datetime
    retraction: RetractionModel | None


class StartingCourseModel(ResponseModel):
    """A planned starting course: never a completion, credit, or eligibility."""

    subject_code: str
    course_id: int
    course_code: CourseCodeText
    context_catalog_edition_id: int
    source: EvidenceSourceModel
    created_at: datetime
    updated_at: datetime


class EligibilityEvidenceModel(ResponseModel):
    """Placement, waiver, or permission evidence: never credit."""

    eligibility_evidence_id: int
    kind: EligibilityEvidenceKind
    course_id: int | None
    placement_code: str | None
    description: str
    term: TermModel | None
    context_catalog_edition_id: int | None
    verification_status: VerificationStatus
    source: EvidenceSourceModel
    created_at: datetime
    retraction: RetractionModel | None


class CourseCommandOutcomeResponse(ResponseModel):
    """A confirmed change applied in one transaction (or replayed)."""

    student_id: int
    source: CommandSource
    operation: CourseOperation
    claim: ClaimType
    course_id: int
    course_code: CourseCodeText
    proposal_id: int
    #: One applied action request per record written.
    action_request_ids: list[int]
    #: True when an earlier confirmation with the same key was returned
    #: (nothing was written again).
    replayed: bool
    recorded: list[CourseAttemptModel]
    retracted: list[CourseAttemptModel]
    starting_course: StartingCourseModel | None
    eligibility_evidence: EligibilityEvidenceModel | None
    status_changes: list[StatusChangeModel]
    progress_version: int
    snapshot: AuditRunSummaryModel | None
    progress: PlanProgressModel
    roadmap: RoadmapGraphModel
    courses: list[CourseStateModel]


class ProposalStateModel(ResponseModel):
    """Where a confirmation stands after it was cancelled (or found closed)."""

    proposal_id: int
    status: ActionStatus
    rejection_code: str | None
    expires_at: datetime
    decided_at: datetime | None


# ---------------------------------------------------------------------------
# Several courses in one request
# ---------------------------------------------------------------------------


class BatchItemModel(ResponseModel):
    """One course of a multi-course request, itemized for the preview."""

    position: int
    command: CommandEchoModel
    resolution: CourseResolutionModel
    #: ``ready`` changes are applied by the confirmation; the others are not.
    status: BatchItemStatus
    message: str
    #: The course decided on the roadmap as shown (as its node decides it).
    decision: CommandDecisionModel | None
    #: This change's own effect, after the earlier changes of the request.
    status_changes: list[StatusChangeModel]
    #: The earlier position that covers or duplicates this one.
    related_position: int | None
    proposal_id: int | None
    included: bool


class BatchConfirmationModel(ResponseModel):
    """One one-time token for every ready change of the request."""

    #: Shown once; never log or store it.
    token: str
    proposal_ids: list[int]
    progress_version: int
    expires_at: datetime
    #: Confirm by naming exactly these course ids.
    consent: IdSet


class CourseCommandBatchPreviewResponse(ResponseModel):
    """Several courses resolved, decided, and evaluated; nothing academic is written."""

    student_id: int
    source: CommandSource
    proposed_by: ProposedBy
    progress_version: int
    plan: DegreePlanSpecModel
    items: list[BatchItemModel]
    #: The combined effect of every ready change.
    status_changes: list[StatusChangeModel]
    confirmation: BatchConfirmationModel | None
    can_confirm: bool
    requires_consent: bool


class BatchOutcomeItemModel(ResponseModel):
    """What the confirmation wrote for one change of the request."""

    proposal_id: int
    operation: CourseOperation
    claim: ClaimType
    course_id: int
    course_code: CourseCodeText
    action_request_ids: list[int]
    recorded: list[CourseAttemptModel]
    retracted: list[CourseAttemptModel]
    starting_course: StartingCourseModel | None
    eligibility_evidence: EligibilityEvidenceModel | None


class CourseCommandBatchOutcomeResponse(ResponseModel):
    """A confirmed multi-course request applied in one transaction (or replayed)."""

    student_id: int
    source: CommandSource
    proposal_ids: list[int]
    items: list[BatchOutcomeItemModel]
    replayed: bool
    #: The combined effect (empty for a replay).
    status_changes: list[StatusChangeModel]
    progress_version: int
    snapshot: AuditRunSummaryModel | None
    progress: PlanProgressModel
    roadmap: RoadmapGraphModel
    courses: list[CourseStateModel]
