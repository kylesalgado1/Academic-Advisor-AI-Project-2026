"""The course-transition service: the one backend path for course-state changes.

Every completion change made in the planner, whether from a click, a tap, a
key press, or a confirmed chat request, goes through
:meth:`CourseTransitionService.apply`, which uses the pure rules of
:mod:`academic_advisor.roadmap.transitions`. No other module writes roadmap
or chat completions (``tests/test_services_course_transitions.py`` checks
this statically), so a locked course cannot be marked completed through any
backend path.

Every method is one ``persistence`` unit of work over the shared evaluation
pipeline (:mod:`academic_advisor.services.evaluation`):

* :meth:`~CourseTransitionService.list_courses` returns every roadmap
  course with its status, what its completion rests on, and the
  interactions it offers;
* :meth:`~CourseTransitionService.get_course` decides both transitions of
  one course in full (for a locked course: what is missing; for a
  completion: which completed courses rely on it);
* :meth:`~CourseTransitionService.preview` decides a command and evaluates
  its effect on every status hypothetically, writing nothing;
* :meth:`~CourseTransitionService.apply` checks the progress version,
  decides again on fresh data, records one applied action request per
  record it writes, writes the self-reported completions or retractions,
  re-evaluates, checks the result against the decision, and stores an audit
  snapshot, all in one transaction: any refusal or failure writes nothing.

The same steps are available to other services inside their own unit of
work (:func:`load_transition_state`, :func:`decide_transition`,
:func:`preview_status_changes`, :func:`execute_transition`, and
:func:`authorize_writes`). The confirmation workflow of
:mod:`academic_advisor.services.course_commands` (preview, one-time token,
idempotent confirmation) applies transitions only through them, so a click and
a chat request still reach one decision path and one writer.

Planner data is self-reported. Completions recorded here are always
``self_reported`` with the channel as their origin, never verified, and
never transfer or exam credit; verified records cannot be changed here.
"""

import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from types import MappingProxyType
from typing import Final

from academic_advisor.audit import plan_progress
from academic_advisor.domain import (
    AcademicRecord,
    ActionChannel,
    ActionKind,
    ActionRequest,
    ActionStatus,
    AttemptOutcome,
    AuditPurpose,
    AuditRunSummary,
    Course,
    CourseAttempt,
    CourseId,
    EvidenceOrigin,
    EvidenceSource,
    InvalidInputError,
    JsonValue,
    NewActionRequest,
    NewCourseAttempt,
    NotFoundError,
    ProposedBy,
    RequirementGraph,
    StudentId,
    StudentPlan,
    checks,
)
from academic_advisor.domain.actions import MAX_PROGRESS_VERSION
from academic_advisor.persistence import Database, UnitOfWork
from academic_advisor.roadmap import (
    CourseAction,
    CourseNode,
    RoadmapGraph,
    StatusChange,
    TransitionContext,
    TransitionDecision,
    available_actions,
    consistency_problems,
    decide_completion,
    decide_reversal,
    hypothetical_record,
    status_changes,
)
from academic_advisor.services.course_transitions.commands import (
    CourseTransitionCommand,
    MarkCourseCompleted,
    ReverseCourseCompletion,
)
from academic_advisor.services.course_transitions.errors import (
    TransitionConsistencyError,
    transition_error,
)
from academic_advisor.services.course_transitions.views import (
    CourseDetail,
    CourseState,
    CourseStates,
    TransitionOutcome,
    TransitionPreview,
)
from academic_advisor.services.degree_plan.commands import row_id
from academic_advisor.services.degree_plan.commands import (
    student_id as checked_student,
)
from academic_advisor.services.evaluation import (
    PlanEvaluation,
    current_plan,
    evaluate_plan,
)

#: The channels a course transition can come from.
TRANSITION_CHANNELS: Final = frozenset({ActionChannel.ROADMAP, ActionChannel.CHAT})
#: An action request created here is decided at once; it never waits.
_REQUEST_LIFETIME: Final = timedelta(minutes=5)
#: The action-request kind of each transition (the only place naming them).
TRANSITION_KINDS: Final[Mapping[CourseAction, ActionKind]] = MappingProxyType(
    {
        CourseAction.MARK_COMPLETED: ActionKind.MARK_COURSE_COMPLETED,
        CourseAction.REVERSE_COMPLETION: ActionKind.REVERSE_COURSE_COMPLETION,
    }
)


@dataclass(frozen=True, slots=True)
class TransitionState:
    """One plan evaluated in an open unit, with its roadmap and context."""

    evaluation: PlanEvaluation
    roadmap: RoadmapGraph
    context: TransitionContext


@dataclass(frozen=True, slots=True, kw_only=True)
class WriteAuthorization:
    """How the action requests that authorize a transition's writes are made.

    Each written record cites its own applied request. By default (a direct
    :meth:`CourseTransitionService.apply`) they are proposed by the student
    and keyed by a random transition id. A confirmation workflow passes the
    proposer of the confirmed proposal, a ``link`` stored in every request
    (for example the proposal's id), and a ``key_prefix`` derived from the
    confirmation's idempotency key, so a repeated confirmation is detected.
    """

    proposed_by: ProposedBy = ProposedBy.STUDENT
    link: Mapping[str, JsonValue] = field(default_factory=dict)
    key_prefix: str | None = None

    def __post_init__(self) -> None:
        checks.coerce_member(self, "proposed_by", ProposedBy)


class CourseTransitionService:
    """Course interaction use cases: one decision path for every channel."""

    __slots__ = ("_database",)

    def __init__(self, database: Database) -> None:
        if not isinstance(database, Database):
            raise TypeError(
                "database must be an academic_advisor.persistence.Database."
            )
        self._database = database

    # -- reads ------------------------------------------------------------------

    def list_courses(self, student_id: StudentId) -> CourseStates:
        """Every roadmap course, its status, and the interactions it offers."""
        student = checked_student(student_id)
        with self._database.read() as unit:
            state = load_transition_state(unit, student)
            return CourseStates(
                student_id=student,
                progress_version=state.evaluation.record.progress_version,
                plan=state.evaluation.spec,
                roadmap=state.roadmap,
                courses=course_states(state),
            )

    def get_course(self, student_id: StudentId, course_id: CourseId) -> CourseDetail:
        """One roadmap course with both of its transitions decided in full."""
        student = checked_student(student_id)
        course = CourseId(row_id(course_id, field="course_id"))
        with self._database.read() as unit:
            state = load_transition_state(unit, student)
            catalog_course = require_plan_course(unit, state.evaluation.plan, course)
            node = state.roadmap.find_node(course)
            if node is None:
                raise NotFoundError(
                    "roadmap course",
                    course,
                    code="course_not_on_roadmap",
                    message=(
                        f"{catalog_course.code} is not on the student's current "
                        "roadmap."
                    ),
                )
            return CourseDetail(
                student_id=student,
                progress_version=state.evaluation.record.progress_version,
                plan=state.evaluation.spec,
                course=course_state(state.context, node),
                mark_completed=decide_completion(state.context, course),
                reverse_completion=decide_reversal(state.context, course),
            )

    def preview(
        self, student_id: StudentId, command: CourseTransitionCommand
    ) -> TransitionPreview:
        """Decide a transition and evaluate its effect; nothing is written.

        A refused transition is previewed too: ``decision`` explains it (for
        a locked course, what is missing) and ``status_changes`` is empty.
        """
        student = checked_student(student_id)
        checked = _command(command)
        with self._database.read() as unit:
            state = load_transition_state(unit, student)
            course = require_plan_course(unit, state.evaluation.plan, checked.course_id)
            decision = decide_transition(state.context, checked, course)
            changes = preview_status_changes(unit, student, state, decision)
            return TransitionPreview(
                student_id=student,
                progress_version=state.evaluation.record.progress_version,
                command=checked,
                decision=decision,
                status_changes=changes,
            )

    # -- writes -----------------------------------------------------------------

    def apply(
        self,
        student_id: StudentId,
        command: CourseTransitionCommand,
        *,
        expected_progress_version: int,
        channel: ActionChannel = ActionChannel.ROADMAP,
    ) -> TransitionOutcome:
        """Apply a previewed transition atomically and return the fresh state.

        Raises :class:`~academic_advisor.domain.StaleVersionError` when the
        student's progress or plan changed since the preview,
        :class:`~.errors.CourseTransitionRefusedError` when the planner does
        not allow it (a locked course, a verified record, ...), and
        :class:`~.errors.CourseTransitionConfirmationError` when it would also
        change other courses that the command does not confirm exactly. In
        every one of these cases nothing is written.
        """
        student = checked_student(student_id)
        checked = _command(command)
        source_channel = _channel(channel)
        expected = checks.integer(
            expected_progress_version,
            field="expected_progress_version",
            minimum=0,
            maximum=MAX_PROGRESS_VERSION,
        )
        with self._database.write() as unit:
            unit.students.require_progress_version(student, expected)
            before = load_transition_state(unit, student)
            course = require_plan_course(
                unit, before.evaluation.plan, checked.course_id
            )
            decision = decide_transition(before.context, checked, course)
            outcome, _ = execute_transition(
                unit,
                student,
                before,
                checked,
                decision,
                channel=source_channel,
                expected=expected,
            )
            return outcome


# ---------------------------------------------------------------------------
# The engine, for use inside an open unit of work
# ---------------------------------------------------------------------------


def load_transition_state(
    unit: UnitOfWork,
    student: StudentId,
    *,
    graph: RequirementGraph | None = None,
) -> TransitionState:
    """The student's current plan evaluated in ``unit``, with its roadmap.

    ``graph`` reuses a requirement graph already loaded for the same plan.
    """
    plan, spec = current_plan(unit, student)
    evaluation = evaluate_plan(unit, student, plan, spec, graph=graph)
    roadmap = evaluation.roadmap()
    return TransitionState(
        evaluation=evaluation,
        roadmap=roadmap,
        context=TransitionContext(
            graph=evaluation.graph, record=evaluation.record, roadmap=roadmap
        ),
    )


def evaluate_hypothetical(
    unit: UnitOfWork, student: StudentId, state: TransitionState, record: AcademicRecord
) -> RoadmapGraph:
    """The roadmap of the same plan if the student's record were ``record``."""
    return _evaluate(unit, student, state.evaluation, record=record).roadmap()


def hypothetical_state(
    unit: UnitOfWork, student: StudentId, state: TransitionState, record: AcademicRecord
) -> TransitionState:
    """The whole state of the same plan if the student's record were ``record``.

    Nothing is written: the hypothetical record goes through the same
    evaluation pipeline as stored data, so later decisions on it (for
    example the next change of a multi-course request) use the same rules.
    """
    evaluation = _evaluate(unit, student, state.evaluation, record=record)
    roadmap = evaluation.roadmap()
    return TransitionState(
        evaluation=evaluation,
        roadmap=roadmap,
        context=TransitionContext(
            graph=evaluation.graph, record=evaluation.record, roadmap=roadmap
        ),
    )


def require_plan_course(
    unit: UnitOfWork, plan: StudentPlan, course_id: CourseId
) -> Course:
    """The course exists (NotFoundError) and belongs to the plan's university."""
    course = unit.catalog.get_course(course_id)
    if course.university_id != plan.university_id:
        raise InvalidInputError(
            f"Course {course_id} belongs to another university than the plan's.",
            field="course_id",
            code="course_other_university",
        )
    return course


def decide_transition(
    context: TransitionContext, command: CourseTransitionCommand, course: Course
) -> TransitionDecision:
    """Decide ``command`` with the pure rules of :mod:`academic_advisor.roadmap`."""
    if isinstance(command, MarkCourseCompleted):
        return decide_completion(
            context,
            command.course_id,
            grade=command.grade,
            term=command.term,
            with_corequisites=command.with_corequisites,
            course_code=course.code,
        )
    return decide_reversal(
        context,
        command.course_id,
        reset_dependents=command.reset_dependents,
        course_code=course.code,
    )


def preview_status_changes(
    unit: UnitOfWork,
    student: StudentId,
    state: TransitionState,
    decision: TransitionDecision,
    *,
    origin: EvidenceOrigin = EvidenceOrigin.ROADMAP,
) -> tuple[StatusChange, ...]:
    """Every status the decision's writes would change (none for a refusal).

    The writes are applied to a hypothetical record that goes through the
    same evaluation pipeline as stored data; nothing is written.
    """
    if not decision.writes:
        return ()
    record = hypothetical_record(state.context, decision, at=unit.now(), origin=origin)
    return status_changes(
        state.roadmap, evaluate_hypothetical(unit, student, state, record)
    )


def course_state(context: TransitionContext, node: CourseNode) -> CourseState:
    """One roadmap course with what its completion rests on and its actions."""
    mark, reverse = available_actions(context, node.course_id)
    return CourseState(
        node=node,
        completion=context.completion(node.course_id),
        mark_completed=mark,
        reverse_completion=reverse,
    )


def course_states(state: TransitionState) -> tuple[CourseState, ...]:
    """Every course of the state's roadmap, in roadmap order."""
    return tuple(course_state(state.context, node) for node in state.roadmap.nodes)


def execute_transition(
    unit: UnitOfWork,
    student: StudentId,
    before: TransitionState,
    command: CourseTransitionCommand,
    decision: TransitionDecision,
    *,
    channel: ActionChannel,
    expected: int,
    authorization: WriteAuthorization | None = None,
) -> tuple[TransitionOutcome, TransitionState]:
    """Write an allowed decision in ``unit`` and return the outcome and new state.

    ``before`` and ``decision`` must come from the same open unit (the
    caller has checked that the progress version is ``expected``). The
    writes are authorized by one applied action request each, then the plan
    is evaluated again, checked against the decision, and its audit stored
    as a snapshot. Raises before writing when the decision does not allow
    the transition, and :class:`TransitionConsistencyError` (rolling the
    unit back) when the result contradicts the decision.
    """
    if not decision.allowed:
        raise transition_error(decision)
    requests = _confirm(
        unit,
        student,
        command,
        decision,
        channel,
        expected,
        WriteAuthorization() if authorization is None else authorization,
    )
    recorded, retracted = _write(
        unit, before.evaluation.plan, decision, requests, channel
    )
    after = load_transition_state(unit, student, graph=before.evaluation.graph)
    problems = consistency_problems(before.context, after.context, decision)
    if problems:
        raise TransitionConsistencyError(problems)
    outcome = TransitionOutcome(
        student_id=student,
        command=command,
        channel=channel,
        decision=decision,
        action_request_ids=tuple(r.action_request_id for r in requests),
        recorded=recorded,
        retracted=retracted,
        status_changes=status_changes(before.roadmap, after.roadmap),
        progress_version=after.evaluation.record.progress_version,
        audit=after.evaluation.audit,
        snapshot=save_snapshot(unit, after),
        progress=plan_progress(after.evaluation.audit),
        roadmap=after.roadmap,
    )
    return outcome, after


def save_snapshot(unit: UnitOfWork, state: TransitionState) -> AuditRunSummary:
    """Store the state's audit as an immutable snapshot and summarize it."""
    run = unit.audits.save_run(
        state.evaluation.audit.to_new_run(purpose=AuditPurpose.SNAPSHOT)
    )
    return AuditRunSummary(
        audit_run_id=run.audit_run_id,
        student_id=run.student_id,
        purpose=run.purpose,
        action_request_id=run.action_request_id,
        plan=run.plan,
        progress_version=run.progress_version,
        engine_version=run.engine_version,
        computed_at=run.computed_at,
    )


def authorize_writes(
    unit: UnitOfWork,
    student: StudentId,
    *,
    channel: ActionChannel,
    kind: ActionKind,
    parts: Sequence[tuple[CourseId, Mapping[str, JsonValue]]],
    preview: Mapping[str, JsonValue],
    expected: int,
    authorization: WriteAuthorization,
) -> tuple[ActionRequest, ...]:
    """One applied action request per record that is about to be written.

    Each request authorizes exactly one write (the repositories refuse any
    reuse). All of them are decided before the first write, because every
    write advances the progress version they were proposed against. Each
    stores its course, its position (``part`` of ``parts``), a shared
    ``transition`` id, and the authorization's ``link``; never free text.
    """
    now = unit.now()
    transition = secrets.token_hex(8)
    prefix = (
        f"transition-{transition}"
        if authorization.key_prefix is None
        else authorization.key_prefix
    )
    created = [
        unit.actions.create(
            NewActionRequest(
                student_id=student,
                channel=channel,
                proposed_by=authorization.proposed_by,
                kind=kind,
                course_id=course_id,
                request={
                    **details,
                    **authorization.link,
                    "course_id": course_id,
                    "transition": transition,
                    "part": index,
                    "parts": len(parts),
                },
                preview=preview,
                idempotency_key=f"{prefix}-{index}",
                confirmation_token_sha256=None,
                expected_progress_version=expected,
                created_at=now,
                expires_at=now + _REQUEST_LIFETIME,
            )
        )
        for index, (course_id, details) in enumerate(parts, start=1)
    ]
    return tuple(
        unit.actions.decide(
            student, request.action_request_id, ActionStatus.APPLIED, at=now
        )
        for request in created
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _command(command: object) -> CourseTransitionCommand:
    if not isinstance(command, MarkCourseCompleted | ReverseCourseCompletion):
        raise InvalidInputError(
            "command must be a MarkCourseCompleted or ReverseCourseCompletion.",
            field="command",
        )
    return command


def _channel(channel: object) -> ActionChannel:
    value = checks.member(channel, ActionChannel, field="channel")
    if value not in TRANSITION_CHANNELS:
        raise InvalidInputError(
            "Course transitions come from the roadmap or chat, not plan settings.",
            field="channel",
            code="channel_not_allowed",
        )
    return value


def _evaluate(
    unit: UnitOfWork,
    student: StudentId,
    base: PlanEvaluation,
    *,
    record: AcademicRecord | None = None,
    graph: RequirementGraph | None = None,
) -> PlanEvaluation:
    return evaluate_plan(
        unit,
        student,
        base.plan,
        base.spec,
        record=record,
        graph=base.graph if graph is None else graph,
    )


def _confirm(
    unit: UnitOfWork,
    student: StudentId,
    command: CourseTransitionCommand,
    decision: TransitionDecision,
    channel: ActionChannel,
    expected: int,
    authorization: WriteAuthorization,
) -> tuple[ActionRequest, ...]:
    """One applied action request per record the transition writes."""
    confirmed = sorted(decision.confirmation)
    parts: list[tuple[CourseId, dict[str, JsonValue]]] = [
        (
            item.course_id,
            {
                "course_code": str(item.course_code),
                "grade": None if item.grade is None else item.grade.value,
                "term": None if item.term is None else str(item.term),
                "with_corequisites": list(confirmed),
            },
        )
        for item in decision.completions
    ]
    parts.extend(
        (
            item.course_id,
            {
                "course_code": str(item.course_code),
                "course_attempt_id": item.course_attempt_id,
                "reset_dependents": list(confirmed),
            },
        )
        for item in decision.retractions
    )
    return authorize_writes(
        unit,
        student,
        channel=channel,
        kind=TRANSITION_KINDS[decision.action],
        parts=[
            (
                course_id,
                {
                    "operation": decision.action.value,
                    "requested_course_id": command.course_id,
                    **details,
                },
            )
            for course_id, details in parts
        ],
        preview=_preview(decision),
        expected=expected,
        authorization=authorization,
    )


def _preview(decision: TransitionDecision) -> dict[str, JsonValue]:
    """What the student confirmed, as stored with each request (codes only)."""
    return {
        "code": decision.code.value,
        "status": None if decision.status is None else decision.status.value,
        "completions": [str(item.course_code) for item in decision.completions],
        "retractions": [str(item.course_code) for item in decision.retractions],
        "dependents": [str(item.course_code) for item in decision.dependents],
        "kept": [str(item.course_code) for item in decision.kept],
    }


def _write(
    unit: UnitOfWork,
    plan: StudentPlan,
    decision: TransitionDecision,
    requests: tuple[ActionRequest, ...],
    channel: ActionChannel,
) -> tuple[tuple[CourseAttempt, ...], tuple[CourseAttempt, ...]]:
    origin = EvidenceOrigin(channel.value)
    split = len(decision.completions)
    recorded = tuple(
        unit.evidence.record_course_attempt(
            NewCourseAttempt(
                student_id=plan.student_id,
                university_id=plan.university_id,
                reported_code=item.course_code,
                course_id=item.course_id,
                outcome=AttemptOutcome.COMPLETED,
                grade=item.grade,
                term=item.term,
                context_catalog_edition_id=item.catalog_edition_id,
                source=EvidenceSource(
                    origin=origin, action_request_id=request.action_request_id
                ),
            )
        )
        for item, request in zip(decision.completions, requests[:split], strict=True)
    )
    retracted = tuple(
        unit.evidence.retract_course_attempt(
            plan.student_id,
            item.course_attempt_id,
            source=EvidenceSource(
                origin=origin, action_request_id=request.action_request_id
            ),
        )
        for item, request in zip(decision.retractions, requests[split:], strict=True)
    )
    return recorded, retracted
