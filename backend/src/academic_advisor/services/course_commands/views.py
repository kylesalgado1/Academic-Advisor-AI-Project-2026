"""Read models returned by the course-command service."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from academic_advisor.audit import DegreeAudit, PlanProgress
from academic_advisor.domain import (
    ActionRequestId,
    ActionStatus,
    AuditRunSummary,
    CourseAttempt,
    CourseAttemptId,
    CourseCode,
    CourseId,
    DegreePlanSpec,
    EligibilityEvidence,
    EligibilityEvidenceKind,
    Grade,
    ProposedBy,
    StartingCoursePreference,
    StudentId,
    Term,
)
from academic_advisor.eligibility import EligibilityResult
from academic_advisor.roadmap import (
    AffectedCompletion,
    CourseCompletion,
    DisplayStatus,
    RecordCode,
    RecordDecision,
    RoadmapGraph,
    StatusChange,
    TransitionCode,
    TransitionDecision,
    Verdict,
)
from academic_advisor.services.course_commands.commands import (
    ClaimType,
    CommandSource,
    CourseCommand,
    CourseOperation,
)
from academic_advisor.services.course_commands.resolution import CourseResolution
from academic_advisor.services.course_transitions import CourseState


class ChangeKind(StrEnum):
    """One kind of record a confirmed command writes."""

    RECORD_COMPLETION = "record_completion"
    RETRACT_COMPLETION = "retract_completion"
    SET_STARTING_COURSE = "set_starting_course"
    RECORD_ELIGIBILITY_EVIDENCE = "record_eligibility_evidence"


@dataclass(frozen=True, slots=True, kw_only=True)
class PlannedChange:
    """One record a confirmed command writes, itemized for the preview."""

    kind: ChangeKind
    course_id: CourseId
    course_code: CourseCode
    claim: ClaimType
    #: True for the course the command names; False for a same-term
    #: corequisite marked with it, or a dependent completion reset with it.
    requested: bool
    message: str
    grade: Grade | None = None
    term: Term | None = None
    #: The completion record a retraction retracts.
    course_attempt_id: CourseAttemptId | None = None
    evidence_kind: EligibilityEvidenceKind | None = None
    placement_code: str | None = None
    #: The planned starting course of the same subject that it replaces.
    replaces: CourseCode | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class CommandDecision:
    """A command decided on one consistent read; the same rules for every source.

    ``changes`` lists every record the command writes, also when the verdict
    is ``confirmation_required`` (the change touches other courses, named
    in ``consent``); it is empty when the command is refused. ``transition``
    or ``record`` is the full decision of the pure rules behind it.
    """

    operation: CourseOperation
    claim: ClaimType
    course_id: CourseId
    course_code: CourseCode
    #: The course's roadmap status (None when it is not on the roadmap).
    status: DisplayStatus | None
    verdict: Verdict
    code: TransitionCode | RecordCode
    message: str
    #: Its prerequisite evaluation: for a locked course, what is missing.
    eligibility: EligibilityResult | None
    #: The records completing the course now (None: not completed).
    completion: CourseCompletion | None
    changes: tuple[PlannedChange, ...]
    #: Other courses the change also changes; a confirmation names them.
    consent: frozenset[CourseId]
    #: Verified or transfer/exam completions downstream that are disclosed
    #: but never changed by a reversal.
    kept: tuple[AffectedCompletion, ...]
    notices: tuple[str, ...]
    transition: TransitionDecision | None = None
    record: RecordDecision | None = None

    @property
    def allowed(self) -> bool:
        return self.verdict is Verdict.ALLOWED

    @property
    def confirmable(self) -> bool:
        """True when a confirmation token can be issued for it."""
        return self.verdict is not Verdict.REFUSED and bool(self.changes)


@dataclass(frozen=True, slots=True, kw_only=True)
class Confirmation:
    """The one-time permission to apply exactly one previewed change.

    The token is shown once, here; the server stores only its SHA-256 digest.
    It expires at ``expires_at``, works for the student and source of the
    preview only, and is consumed by the first successful confirmation.
    """

    #: Never log or store it; it is excluded from ``repr``.
    token: str = field(repr=False)
    proposal_id: ActionRequestId
    #: The progress version the preview was computed for; confirm with it.
    progress_version: int
    expires_at: datetime
    #: The other courses the change also changes. Confirming means agreeing
    #: to them, so the confirmation must name exactly these course ids.
    consent: frozenset[CourseId]


@dataclass(frozen=True, slots=True, kw_only=True)
class CommandPreview:
    """A command resolved, decided, and evaluated; no academic record is written.

    ``decision`` is None when the reference did not resolve to one course
    (``resolution`` then says what to ask the student). ``confirmation`` is
    set only for a change that can be confirmed.
    """

    student_id: StudentId
    source: CommandSource
    #: Who asked for it: the student, or the assistant in chat.
    proposed_by: ProposedBy
    command: CourseCommand
    progress_version: int
    plan: DegreePlanSpec
    resolution: CourseResolution
    decision: CommandDecision | None
    #: Every course whose status would change (empty when nothing is written).
    status_changes: tuple[StatusChange, ...]
    confirmation: Confirmation | None

    @property
    def can_confirm(self) -> bool:
        return self.confirmation is not None

    @property
    def requires_consent(self) -> bool:
        """True when the change also changes other courses (named in consent)."""
        return self.confirmation is not None and bool(self.confirmation.consent)


@dataclass(frozen=True, slots=True, kw_only=True)
class CommandOutcome:
    """A confirmed command applied in one transaction, with the fresh state.

    A replay (the same confirmation repeated with the same idempotency key)
    writes nothing: ``replayed`` is true, ``status_changes`` is empty, the
    records are the ones the first confirmation wrote, and ``snapshot`` is
    None (the first confirmation stored it). The state is always current.
    """

    student_id: StudentId
    source: CommandSource
    operation: CourseOperation
    claim: ClaimType
    course_id: CourseId
    course_code: CourseCode
    #: The confirmed proposal (it holds the preview the student saw).
    proposal_id: ActionRequestId
    #: One applied action request per record written, in write order.
    action_request_ids: tuple[ActionRequestId, ...]
    replayed: bool
    #: Self-reported completions recorded.
    recorded: tuple[CourseAttempt, ...]
    #: Completion records retracted (kept as history).
    retracted: tuple[CourseAttempt, ...]
    starting_course: StartingCoursePreference | None
    eligibility_evidence: EligibilityEvidence | None
    status_changes: tuple[StatusChange, ...]
    progress_version: int
    audit: DegreeAudit
    snapshot: AuditRunSummary | None
    progress: PlanProgress
    #: The rebuilt combined graph, and every course with its status, what
    #: its completion rests on, and the interactions it now offers.
    roadmap: RoadmapGraph
    courses: tuple[CourseState, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class ProposalState:
    """Where a confirmation stands after it was cancelled (or found closed)."""

    proposal_id: ActionRequestId
    status: ActionStatus
    rejection_code: str | None
    expires_at: datetime
    decided_at: datetime | None


# ---------------------------------------------------------------------------
# Several courses in one request (chat): one preview, one confirmation
# ---------------------------------------------------------------------------


class BatchItemStatus(StrEnum):
    """What happens to one course of a multi-course request when it is confirmed."""

    #: Decided exactly as a node would decide it now: it is applied.
    READY = "ready"
    #: Already written by an earlier change of the request (a same-term
    #: corequisite recorded together with it); nothing separate is written.
    COVERED = "covered"
    #: The same course was named earlier in the request.
    DUPLICATE = "duplicate"
    #: Its result would depend on another change of the same request (for
    #: example a second planned start of one subject): not included; ask
    #: about it again after confirming the others.
    DEPENDENT = "dependent"
    #: The rules refuse it on the roadmap as shown (a locked course, unknown
    #: eligibility, already completed, ...): not included.
    REFUSED = "refused"
    #: The reference names no single course; the student chooses.
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True, kw_only=True)
class BatchItem:
    """One course of a multi-course request, itemized for the preview.

    ``decision`` is the course decided on the roadmap the student sees (the
    same decision a node shows); ``status_changes`` is this change's own
    effect, after the earlier changes of the request (ready items only).
    """

    #: 1-based position in the request.
    position: int
    command: CourseCommand
    resolution: CourseResolution
    status: BatchItemStatus
    message: str
    decision: CommandDecision | None
    status_changes: tuple[StatusChange, ...] = ()
    #: The earlier position that covers or duplicates this one.
    related_position: int | None = None
    #: The stored proposal of a ready item.
    proposal_id: ActionRequestId | None = None

    @property
    def included(self) -> bool:
        """True when confirming the request applies this change."""
        return self.status is BatchItemStatus.READY


@dataclass(frozen=True, slots=True, kw_only=True)
class BatchConfirmation:
    """The one-time permission to apply exactly the ready changes of a request.

    One token covers every ready change; the server stores only its digest
    (with the first proposal). Confirming applies all of them in one
    transaction, or none.
    """

    #: Never log or store it; it is excluded from ``repr``.
    token: str = field(repr=False)
    #: The proposal of each ready change, in request order.
    proposal_ids: tuple[ActionRequestId, ...]
    progress_version: int
    expires_at: datetime
    #: Every other course the ready changes also change (union of their
    #: consents); the confirmation must name exactly these course ids.
    consent: frozenset[CourseId]


@dataclass(frozen=True, slots=True, kw_only=True)
class CommandBatchPreview:
    """Several course commands resolved, decided, and evaluated together.

    No academic record is written. ``status_changes`` is the combined
    effect of every ready change; ``confirmation`` is set when at least one
    change is ready.
    """

    student_id: StudentId
    source: CommandSource
    proposed_by: ProposedBy
    progress_version: int
    plan: DegreePlanSpec
    items: tuple[BatchItem, ...]
    status_changes: tuple[StatusChange, ...]
    confirmation: BatchConfirmation | None

    @property
    def can_confirm(self) -> bool:
        return self.confirmation is not None

    @property
    def requires_consent(self) -> bool:
        return self.confirmation is not None and bool(self.confirmation.consent)


@dataclass(frozen=True, slots=True, kw_only=True)
class BatchOutcomeItem:
    """What a confirmed multi-course request wrote for one of its changes."""

    proposal_id: ActionRequestId
    operation: CourseOperation
    claim: ClaimType
    course_id: CourseId
    course_code: CourseCode
    action_request_ids: tuple[ActionRequestId, ...]
    recorded: tuple[CourseAttempt, ...]
    retracted: tuple[CourseAttempt, ...]
    starting_course: StartingCoursePreference | None
    eligibility_evidence: EligibilityEvidence | None


@dataclass(frozen=True, slots=True, kw_only=True)
class CommandBatchOutcome:
    """A confirmed multi-course request applied in one transaction (or replayed).

    ``status_changes`` is the combined effect (empty for a replay, which
    writes nothing); the state (roadmap, course states, progress) is current.
    """

    student_id: StudentId
    source: CommandSource
    proposal_ids: tuple[ActionRequestId, ...]
    items: tuple[BatchOutcomeItem, ...]
    replayed: bool
    status_changes: tuple[StatusChange, ...]
    progress_version: int
    audit: DegreeAudit
    #: The audit snapshot stored after the last change (None for a replay).
    snapshot: AuditRunSummary | None
    progress: PlanProgress
    roadmap: RoadmapGraph
    courses: tuple[CourseState, ...]
