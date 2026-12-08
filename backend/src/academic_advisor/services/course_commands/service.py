"""The course-command service: one preview, confirmation, and commit path.

A click, tap, or key press on a roadmap node (source ``node``) and a request
interpreted from chat (source ``chat``) reach the same three steps and the
same deterministic rules; the source only labels the records it creates.

1. :meth:`CourseCommandService.preview` resolves the course reference against
   the published catalog, decides the command (mark completed, reverse a
   completion, record a planned starting course, or attach placement
   evidence), and evaluates its effect on every status through the shared
   evaluation pipeline. It writes no academic record and does not change the
   progress version. When the change can be confirmed, it stores a
   ``proposed`` action request (the structured change, the preview's codes,
   the progress version, an expiry, and the SHA-256 digest of a one-time
   token) and returns the token once.
2. :meth:`CourseCommandService.confirm` takes that token, an idempotency key,
   the previewed progress version, and the consent to every other course the
   change touches. It runs as one transaction: the student (never the
   assistant) confirms, through the same source; the token is unused and
   unexpired; the progress version is unchanged; the change is decided again
   on current data and must match the preview exactly; then the proposal is
   applied, every record is written with its own applied request, the plan
   is evaluated again, checked, and its audit stored. The command itself is
   read from the stored proposal, never from the confirming request.
   Repeating a confirmation with the same key replays it without writing.
3. :meth:`CourseCommandService.cancel` records that the student declined.

A confirmation that is refused because the data moved on (stale progress,
an expired token, a change that no longer matches the preview) records the
proposal's final decision (``rejected`` or ``expired``) and writes nothing
else, so the token can never be used later.

Several courses in one request (a chat message such as "I completed CSC 15
and MATH 30") use the same steps through :meth:`~CourseCommandService.preview_batch`,
:meth:`~CourseCommandService.confirm_batch`, and
:meth:`~CourseCommandService.cancel_batch`: every course is decided exactly
as its node would decide it on the roadmap as shown, the ready changes are
evaluated in order and stored as one proposal each under one token, and the
confirmation applies all of them in one transaction, or none.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from academic_advisor.audit import plan_progress
from academic_advisor.domain import (
    ActionRequest,
    ActionRequestId,
    ActionStatus,
    AdvisorError,
    AuditRunSummary,
    ConflictError,
    Course,
    CourseAttempt,
    CourseCode,
    CourseId,
    DegreePlanSpec,
    EligibilityEvidence,
    EligibilityEvidenceKind,
    EvidenceSource,
    InvalidInputError,
    JsonValue,
    NewActionRequest,
    NewEligibilityEvidence,
    NotFoundError,
    ProposedBy,
    StaleVersionError,
    StartingCoursePreference,
    StudentId,
    checks,
)
from academic_advisor.domain.actions import MAX_PROGRESS_VERSION
from academic_advisor.persistence import Database, UnitOfWork
from academic_advisor.roadmap import (
    PlannedCompletion,
    RecordDecision,
    StatusChange,
    TransitionDecision,
    Verdict,
    decide_eligibility_evidence,
    decide_starting_course,
    evidence_description,
    hypothetical_record,
    hypothetical_record_with,
    record_problems,
    status_changes,
)
from academic_advisor.services.course_commands import tokens
from academic_advisor.services.course_commands.commands import (
    Actor,
    ClaimType,
    CommandSource,
    CourseCommand,
    CourseOperation,
)
from academic_advisor.services.course_commands.errors import (
    CascadeConsentError,
    ConfirmationClosedError,
    ConfirmationNotPermittedError,
    IdempotencyConflictError,
    PreviewOutdatedError,
)
from academic_advisor.services.course_commands.proposals import (
    COMMAND_KINDS,
    MAX_BATCH_ITEMS,
    StoredBatch,
    StoredProposal,
    batch_preview,
    batch_request,
    change_signature,
    find_batch,
    find_proposal,
    linked_batch,
    linked_proposal,
    proposal_preview,
    proposal_request,
    status_signature,
    term_json,
)
from academic_advisor.services.course_commands.resolution import (
    CourseResolution,
    resolve_course,
)
from academic_advisor.services.course_commands.views import (
    BatchConfirmation,
    BatchItem,
    BatchItemStatus,
    BatchOutcomeItem,
    ChangeKind,
    CommandBatchOutcome,
    CommandBatchPreview,
    CommandDecision,
    CommandOutcome,
    CommandPreview,
    Confirmation,
    PlannedChange,
    ProposalState,
)
from academic_advisor.services.course_transitions import (
    CourseTransitionCommand,
    MarkCourseCompleted,
    ReverseCourseCompletion,
    TransitionConsistencyError,
    TransitionState,
    WriteAuthorization,
    authorize_writes,
    course_states,
    decide_transition,
    evaluate_hypothetical,
    execute_transition,
    hypothetical_state,
    load_transition_state,
    preview_status_changes,
    require_plan_course,
    save_snapshot,
)
from academic_advisor.services.degree_plan.commands import row_id
from academic_advisor.services.degree_plan.commands import (
    student_id as checked_student,
)

#: How long a preview's confirmation stays usable by default.
CONFIRMATION_LIFETIME: Final = timedelta(minutes=10)
MIN_CONFIRMATION_LIFETIME: Final = timedelta(minutes=1)
MAX_CONFIRMATION_LIFETIME: Final = timedelta(hours=1)
#: More consent ids than any plan has courses are refused early.
MAX_CONSENT: Final = 200
_TRANSITIONS: Final = frozenset(
    {CourseOperation.MARK_COMPLETED, CourseOperation.REVERSE_COMPLETION}
)


@dataclass(frozen=True, slots=True)
class _Evaluated:
    """A command decided in an open unit, with its hypothetical effect."""

    decision: CommandDecision
    status_changes: tuple[StatusChange, ...]
    #: The course-transition command decided (mark and reverse only).
    transition: CourseTransitionCommand | None


@dataclass(frozen=True, slots=True)
class _Written:
    request_ids: tuple[ActionRequestId, ...]
    recorded: tuple[CourseAttempt, ...]
    retracted: tuple[CourseAttempt, ...]
    starting_course: StartingCoursePreference | None
    evidence: EligibilityEvidence | None
    status_changes: tuple[StatusChange, ...]
    snapshot: AuditRunSummary
    after: TransitionState


@dataclass(frozen=True, slots=True)
class _Refused:
    """An error to raise after the unit stored the proposal's final decision."""

    error: AdvisorError


class CourseCommandService:
    """The one course-status command service for roadmap nodes and chat."""

    __slots__ = ("_database", "_lifetime")

    def __init__(
        self,
        database: Database,
        *,
        confirmation_lifetime: timedelta = CONFIRMATION_LIFETIME,
    ) -> None:
        if not isinstance(database, Database):
            raise TypeError(
                "database must be an academic_advisor.persistence.Database."
            )
        if not isinstance(confirmation_lifetime, timedelta) or not (
            MIN_CONFIRMATION_LIFETIME
            <= confirmation_lifetime
            <= MAX_CONFIRMATION_LIFETIME
        ):
            raise ValueError(
                "confirmation_lifetime must be a timedelta from one minute to one hour."
            )
        self._database = database
        self._lifetime = confirmation_lifetime

    # -- preview ----------------------------------------------------------------

    def preview(
        self,
        student_id: StudentId,
        command: CourseCommand,
        *,
        actor: Actor,
        source: CommandSource,
        expected_progress_version: int | None = None,
    ) -> CommandPreview:
        """Resolve, decide, and evaluate a command; write no academic record.

        ``expected_progress_version`` (optional) is the version of the
        roadmap the request was made from; a different current version
        raises :class:`~academic_advisor.domain.StaleVersionError` so the
        client refreshes first. A refused command is previewed with its
        explanation (for a locked course: what is missing) and no token.
        """
        student = checked_student(student_id)
        checked = _command(command)
        origin = _source(source)
        proposer = _proposer(actor, student, origin)
        expected = (
            None
            if expected_progress_version is None
            else _version(expected_progress_version)
        )
        with self._database.write() as unit:
            if expected is not None:
                unit.students.require_progress_version(student, expected)
            state = load_transition_state(unit, student)
            version = state.evaluation.record.progress_version
            resolution = resolve_course(unit, state, checked.course)
            decision: CommandDecision | None = None
            changes: tuple[StatusChange, ...] = ()
            confirmation: Confirmation | None = None
            if resolution.course is not None:
                course = require_plan_course(
                    unit, state.evaluation.plan, resolution.course.course_id
                )
                evaluated = _evaluate(
                    unit, student, state, checked, course, origin, consent=None
                )
                decision, changes = evaluated.decision, evaluated.status_changes
                if decision.confirmable:
                    confirmation = self._propose(
                        unit,
                        student,
                        proposer,
                        origin,
                        checked,
                        resolution,
                        evaluated,
                        state.evaluation.spec,
                        version,
                    )
            return CommandPreview(
                student_id=student,
                source=origin,
                proposed_by=proposer,
                command=checked,
                progress_version=version,
                plan=state.evaluation.spec,
                resolution=resolution,
                decision=decision,
                status_changes=changes,
                confirmation=confirmation,
            )

    # -- confirm ----------------------------------------------------------------

    def confirm(
        self,
        student_id: StudentId,
        *,
        actor: Actor,
        source: CommandSource,
        token: str,
        idempotency_key: str,
        expected_progress_version: int,
        consent: Iterable[CourseId] = frozenset(),
    ) -> CommandOutcome:
        """Apply a previewed change exactly as confirmed, once, atomically.

        ``consent`` names every other course the previewed change touches
        (``confirmation.consent``: same-term corequisites, or dependent
        completions to reset); confirming means agreeing to them. Raises,
        writing nothing: ``NotFoundError`` (``confirmation_not_found``) for
        an unknown token or one of another student;
        :class:`~.errors.ConfirmationNotPermittedError` unless the student
        confirms through the preview's source;
        :class:`~.errors.CascadeConsentError` without the exact consent;
        :class:`~.errors.IdempotencyConflictError` for a key used for
        another confirmation; :class:`~.errors.ConfirmationClosedError` for
        a token already used, cancelled, rejected, or expired;
        ``StaleVersionError`` when the student's progress changed since the
        preview; and :class:`~.errors.PreviewOutdatedError` when the change,
        decided again, no longer matches the preview. The last three also
        close the proposal for good. The same key and token again return the
        first outcome's records as a replay.
        """
        student = checked_student(student_id)
        origin = _source(source)
        _confirmer(actor, student)
        secret = tokens.checked(token)
        key = tokens.idempotency_key(idempotency_key)
        expected = _version(expected_progress_version)
        agreed = _consent(consent)
        with self._database.write() as unit:
            result = _commit(unit, student, origin, secret, key, expected, agreed)
        if isinstance(result, _Refused):
            raise result.error
        return result

    # -- cancel -----------------------------------------------------------------

    def cancel(
        self,
        student_id: StudentId,
        *,
        actor: Actor,
        source: CommandSource,
        token: str,
    ) -> ProposalState:
        """Record that the student declined a previewed change.

        Cancelling twice, or a confirmation that already expired or was
        rejected, changes nothing and returns its state; an applied change
        cannot be cancelled (reverse it instead).
        """
        student = checked_student(student_id)
        origin = _source(source)
        _proposer(actor, student, origin)
        secret = tokens.checked(token)
        with self._database.write() as unit:
            stored = find_proposal(unit, student, tokens.digest(secret))
            proposal = stored.proposal
            _same_source(stored, origin)
            if proposal.status is ActionStatus.APPLIED:
                raise ConfirmationClosedError(ActionStatus.APPLIED)
            if proposal.status is ActionStatus.PROPOSED:
                now = unit.now()
                proposal = unit.actions.decide(
                    student,
                    proposal.action_request_id,
                    ActionStatus.EXPIRED
                    if now > proposal.expires_at
                    else ActionStatus.CANCELLED,
                    at=now,
                )
            return ProposalState(
                proposal_id=proposal.action_request_id,
                status=proposal.status,
                rejection_code=proposal.rejection_code,
                expires_at=proposal.expires_at,
                decided_at=proposal.decided_at,
            )

    # -- several courses in one request ------------------------------------------

    def preview_batch(
        self,
        student_id: StudentId,
        commands: Sequence[CourseCommand],
        *,
        actor: Actor,
        source: CommandSource,
        expected_progress_version: int | None = None,
    ) -> CommandBatchPreview:
        """Preview up to five course commands as one request; write no record.

        Each course is resolved and decided exactly as its node would decide
        it on the roadmap as shown now: a locked course is refused even when
        another change of the same request would unlock it. The changes that
        can be made are then decided again in request order, on the record
        as it would be after the earlier ones; a change whose result would
        differ is left out (``dependent``), and a course named twice or
        already written by an earlier change (a same-term corequisite) is
        reported once. Every ready change is stored as a ``proposed``
        request; one one-time token covers them all.
        """
        student = checked_student(student_id)
        checked = _commands(commands)
        origin = _source(source)
        proposer = _proposer(actor, student, origin)
        expected = (
            None
            if expected_progress_version is None
            else _version(expected_progress_version)
        )
        with self._database.write() as unit:
            if expected is not None:
                unit.students.require_progress_version(student, expected)
            state = load_transition_state(unit, student)
            version = state.evaluation.record.progress_version
            planned, final = _plan_batch(unit, student, state, checked, origin)
            ready = [item for item in planned if item.status is BatchItemStatus.READY]
            combined: tuple[StatusChange, ...] = ()
            confirmation: BatchConfirmation | None = None
            ids: dict[int, ActionRequestId] = {}
            if ready:
                combined = status_changes(state.roadmap, final.roadmap)
                confirmation, ids = self._propose_batch(
                    unit,
                    student,
                    proposer,
                    origin,
                    ready,
                    combined,
                    state.evaluation.spec,
                    version,
                )
            return CommandBatchPreview(
                student_id=student,
                source=origin,
                proposed_by=proposer,
                progress_version=version,
                plan=state.evaluation.spec,
                items=tuple(item.view(ids.get(item.position)) for item in planned),
                status_changes=combined,
                confirmation=confirmation,
            )

    def confirm_batch(
        self,
        student_id: StudentId,
        *,
        actor: Actor,
        source: CommandSource,
        token: str,
        idempotency_key: str,
        expected_progress_version: int,
        consent: Iterable[CourseId] = frozenset(),
    ) -> CommandBatchOutcome:
        """Apply every ready change of a previewed request, in one transaction.

        The same checks as :meth:`confirm`, for the request as a whole: the
        student confirms through the preview's source, with its progress
        version, the exact union of the changes' consents, and an
        idempotency key (the same key replays the outcome). Every change is
        decided again, in order, on current data and must reproduce its
        preview, and so must the combined status changes; otherwise all of
        the request's proposals are closed and nothing is written.
        """
        student = checked_student(student_id)
        origin = _source(source)
        _confirmer(actor, student)
        secret = tokens.checked(token)
        key = tokens.idempotency_key(idempotency_key)
        expected = _version(expected_progress_version)
        agreed = _consent(consent)
        with self._database.write() as unit:
            result = _commit_batch(unit, student, origin, secret, key, expected, agreed)
        if isinstance(result, _Refused):
            raise result.error
        return result

    def cancel_batch(
        self,
        student_id: StudentId,
        *,
        actor: Actor,
        source: CommandSource,
        token: str,
    ) -> ProposalState:
        """Record that the student declined a previewed multi-course request.

        Every proposal of the request is closed together; cancelling again
        changes nothing, and an applied request cannot be cancelled.
        """
        student = checked_student(student_id)
        origin = _source(source)
        _proposer(actor, student, origin)
        secret = tokens.checked(token)
        with self._database.write() as unit:
            stored = find_batch(unit, student, tokens.digest(secret))
            _same_source(stored.items[0], origin)
            head = stored.head
            if head.status is ActionStatus.APPLIED:
                raise ConfirmationClosedError(ActionStatus.APPLIED)
            if head.status is ActionStatus.PROPOSED:
                now = unit.now()
                head = _decide_batch(
                    unit,
                    student,
                    stored,
                    ActionStatus.EXPIRED
                    if now > head.expires_at
                    else ActionStatus.CANCELLED,
                    at=now,
                )
            return ProposalState(
                proposal_id=head.action_request_id,
                status=head.status,
                rejection_code=head.rejection_code,
                expires_at=head.expires_at,
                decided_at=head.decided_at,
            )

    # -- proposals ----------------------------------------------------------------

    def _propose(
        self,
        unit: UnitOfWork,
        student: StudentId,
        proposer: ProposedBy,
        origin: CommandSource,
        command: CourseCommand,
        resolution: CourseResolution,
        evaluated: _Evaluated,
        spec: DegreePlanSpec,
        version: int,
    ) -> Confirmation:
        """Store the proposal with the token's digest; return the token once.

        The stored request holds ids, codes, and the student's own claim
        (grade, term, placement code) only: never a typed title or chat text.
        """
        decision = evaluated.decision
        value, digest = tokens.issue()
        now = unit.now()
        proposal = unit.actions.create(
            NewActionRequest(
                student_id=student,
                channel=origin.channel,
                proposed_by=proposer,
                kind=COMMAND_KINDS[command.operation],
                course_id=decision.course_id,
                request=proposal_request(origin, command, resolution, decision, spec),
                preview=proposal_preview(evaluated.decision, evaluated.status_changes),
                idempotency_key=tokens.proposal_key(),
                confirmation_token_sha256=digest,
                expected_progress_version=version,
                created_at=now,
                expires_at=now + self._lifetime,
            )
        )
        return Confirmation(
            token=value,
            proposal_id=proposal.action_request_id,
            progress_version=version,
            expires_at=proposal.expires_at,
            consent=decision.consent,
        )

    def _propose_batch(
        self,
        unit: UnitOfWork,
        student: StudentId,
        proposer: ProposedBy,
        origin: CommandSource,
        ready: Sequence["_Planned"],
        combined: tuple[StatusChange, ...],
        spec: DegreePlanSpec,
        version: int,
    ) -> tuple[BatchConfirmation, dict[int, ActionRequestId]]:
        """Store one proposal per ready change; the first holds the token's digest."""
        value, digest = tokens.issue()
        batch = tokens.batch_id()
        now = unit.now()
        ids: dict[int, ActionRequestId] = {}
        consent: set[CourseId] = set()
        expires_at = now + self._lifetime
        for index, item in enumerate(ready, start=1):
            evaluated = item.ready()
            decision = evaluated.decision
            proposal = unit.actions.create(
                NewActionRequest(
                    student_id=student,
                    channel=origin.channel,
                    proposed_by=proposer,
                    kind=COMMAND_KINDS[item.command.operation],
                    course_id=decision.course_id,
                    request=batch_request(
                        origin,
                        item.command,
                        item.resolution,
                        decision,
                        spec,
                        batch=batch,
                        item=index,
                        items=len(ready),
                    ),
                    preview=batch_preview(
                        decision,
                        evaluated.status_changes,
                        combined if index == 1 else None,
                    ),
                    idempotency_key=tokens.batch_key(batch, index),
                    confirmation_token_sha256=digest if index == 1 else None,
                    expected_progress_version=version,
                    created_at=now,
                    expires_at=expires_at,
                )
            )
            if index == 1:
                expires_at = proposal.expires_at
            ids[item.position] = proposal.action_request_id
            consent |= decision.consent
        return (
            BatchConfirmation(
                token=value,
                proposal_ids=tuple(ids.values()),
                progress_version=version,
                expires_at=expires_at,
                consent=frozenset(consent),
            ),
            ids,
        )


# ---------------------------------------------------------------------------
# Confirmation, inside one unit of work
# ---------------------------------------------------------------------------


def _commit(
    unit: UnitOfWork,
    student: StudentId,
    origin: CommandSource,
    secret: str,
    key: str,
    expected: int,
    agreed: frozenset[CourseId],
) -> CommandOutcome | _Refused:
    stored = find_proposal(unit, student, tokens.digest(secret))
    proposal = stored.proposal
    proposal_id = proposal.action_request_id
    _same_source(stored, origin)
    if expected != proposal.expected_progress_version:
        raise ConflictError(
            f"This confirmation belongs to the preview at progress version "
            f"{proposal.expected_progress_version}, not {expected}.",
            code="confirmation_version_mismatch",
        )
    if agreed != stored.consent:
        raise CascadeConsentError(stored.consent, agreed)
    first = unit.actions.find_by_idempotency_key(student, tokens.write_key(key, 1))
    if first is not None:
        if linked_proposal(first) == proposal_id:
            return _replay(unit, student, stored, key, first)
        raise IdempotencyConflictError()
    if proposal.status is not ActionStatus.PROPOSED:
        raise ConfirmationClosedError(
            proposal.status, rejection_code=proposal.rejection_code
        )
    now = unit.now()
    if now > proposal.expires_at:
        unit.actions.decide(student, proposal_id, ActionStatus.EXPIRED, at=now)
        return _Refused(ConfirmationClosedError(ActionStatus.EXPIRED))
    current = unit.students.get(student).progress_version
    if current != proposal.expected_progress_version:
        unit.actions.decide(
            student,
            proposal_id,
            ActionStatus.REJECTED,
            rejection_code=StaleVersionError.default_code,
            at=now,
        )
        return _Refused(
            StaleVersionError(
                expected=proposal.expected_progress_version, actual=current
            )
        )
    state = load_transition_state(unit, student)
    course = require_plan_course(unit, state.evaluation.plan, stored.course_id)
    evaluated = _evaluate(
        unit, student, state, stored.command, course, origin, consent=stored.consent
    )
    if not (
        evaluated.decision.allowed
        and change_signature(evaluated.decision.changes) == stored.changes
        and status_signature(evaluated.status_changes) == stored.status_changes
    ):
        unit.actions.decide(
            student,
            proposal_id,
            ActionStatus.REJECTED,
            rejection_code=PreviewOutdatedError.default_code,
            at=now,
        )
        return _Refused(
            PreviewOutdatedError(evaluated.decision, evaluated.status_changes)
        )
    unit.actions.decide(student, proposal_id, ActionStatus.APPLIED, at=now)
    written = _execute(
        unit,
        student,
        state,
        evaluated,
        origin,
        current,
        WriteAuthorization(
            proposed_by=proposal.proposed_by,
            link={"proposal": proposal_id, "claim": stored.command.claim.value},
            key_prefix=tokens.write_prefix(key),
        ),
    )
    if status_signature(written.status_changes) != status_signature(
        evaluated.status_changes
    ):
        raise TransitionConsistencyError(
            (
                "The statuses after the change differ from the ones its preview "
                "computed.",
            )
        )
    after = written.after
    return CommandOutcome(
        student_id=student,
        source=origin,
        operation=stored.command.operation,
        claim=stored.command.claim,
        course_id=course.course_id,
        course_code=course.code,
        proposal_id=proposal_id,
        action_request_ids=written.request_ids,
        replayed=False,
        recorded=written.recorded,
        retracted=written.retracted,
        starting_course=written.starting_course,
        eligibility_evidence=written.evidence,
        status_changes=written.status_changes,
        progress_version=after.evaluation.record.progress_version,
        audit=after.evaluation.audit,
        snapshot=written.snapshot,
        progress=plan_progress(after.evaluation.audit),
        roadmap=after.roadmap,
        courses=course_states(after),
    )


def _execute(
    unit: UnitOfWork,
    student: StudentId,
    state: TransitionState,
    evaluated: _Evaluated,
    origin: CommandSource,
    expected: int,
    authorization: WriteAuthorization,
) -> _Written:
    """Write the decided change with one applied request per record."""
    decision = evaluated.decision
    if evaluated.transition is not None and decision.transition is not None:
        outcome, after = execute_transition(
            unit,
            student,
            state,
            evaluated.transition,
            decision.transition,
            channel=origin.channel,
            expected=expected,
            authorization=authorization,
        )
        return _Written(
            request_ids=outcome.action_request_ids,
            recorded=outcome.recorded,
            retracted=outcome.retracted,
            starting_course=None,
            evidence=None,
            status_changes=outcome.status_changes,
            snapshot=outcome.snapshot,
            after=after,
        )
    record = decision.record
    if record is None or not record.allowed:
        raise ConflictError(
            "Only an allowed change can be written.", code="change_not_allowed"
        )
    (request,) = authorize_writes(
        unit,
        student,
        channel=origin.channel,
        kind=COMMAND_KINDS[decision.operation],
        parts=[(record.course_id, _record_details(record))],
        preview={"code": record.code.value, "status": _status(record)},
        expected=expected,
        authorization=authorization,
    )
    source = EvidenceSource(
        origin=origin.origin, action_request_id=request.action_request_id
    )
    starting: StartingCoursePreference | None = None
    evidence: EligibilityEvidence | None = None
    if record.starting_course is not None:
        planned = record.starting_course
        starting = unit.evidence.set_starting_course(
            student,
            course_id=planned.course_id,
            context_catalog_edition_id=planned.catalog_edition_id,
            source=source,
        )
    elif record.evidence is not None:
        claim = record.evidence
        evidence = unit.evidence.record_eligibility_evidence(
            NewEligibilityEvidence(
                student_id=student,
                university_id=state.evaluation.plan.university_id,
                kind=claim.kind,
                course_id=claim.course_id,
                placement_code=claim.placement_code,
                description=evidence_description(
                    claim.kind, claim.course_code, origin.origin
                ),
                term=claim.term,
                context_catalog_edition_id=claim.catalog_edition_id,
                verification=None,
                source=source,
            )
        )
    after = load_transition_state(unit, student, graph=state.evaluation.graph)
    problems = record_problems(state.context, after.context, record)
    if problems:
        raise TransitionConsistencyError(problems)
    return _Written(
        request_ids=(request.action_request_id,),
        recorded=(),
        retracted=(),
        starting_course=starting,
        evidence=evidence,
        status_changes=status_changes(state.roadmap, after.roadmap),
        snapshot=save_snapshot(unit, after),
        after=after,
    )


def _replay(
    unit: UnitOfWork,
    student: StudentId,
    stored: StoredProposal,
    key: str,
    first: ActionRequest,
) -> CommandOutcome:
    """The outcome of a confirmation already applied with the same key."""
    ids = _written_requests(unit, student, tokens.write_prefix(key), first)
    state = load_transition_state(unit, student)
    records = _Records.read(unit, student, state)
    wanted = set(ids)
    return CommandOutcome(
        student_id=student,
        source=stored.source,
        operation=stored.command.operation,
        claim=stored.command.claim,
        course_id=stored.course_id,
        course_code=stored.course_code,
        proposal_id=stored.proposal.action_request_id,
        action_request_ids=ids,
        replayed=True,
        recorded=records.recorded(wanted),
        retracted=records.retracted(wanted),
        starting_course=records.starting(wanted),
        eligibility_evidence=records.evidence(wanted),
        status_changes=(),
        progress_version=state.evaluation.record.progress_version,
        audit=state.evaluation.audit,
        snapshot=None,
        progress=plan_progress(state.evaluation.audit),
        roadmap=state.roadmap,
        courses=course_states(state),
    )


def _written_requests(
    unit: UnitOfWork,
    student: StudentId,
    prefix: str,
    first: ActionRequest | None = None,
) -> tuple[ActionRequestId, ...]:
    """The applied requests a confirmation wrote under one key prefix, in order."""
    found = (
        unit.actions.find_by_idempotency_key(student, f"{prefix}-1")
        if first is None
        else first
    )
    if found is None:
        return ()
    parts = found.request().get("parts")
    count = parts if isinstance(parts, int) and not isinstance(parts, bool) else 1
    requests = [found]
    for part in range(2, count + 1):
        later = unit.actions.find_by_idempotency_key(student, f"{prefix}-{part}")
        if later is not None:
            requests.append(later)
    return tuple(request.action_request_id for request in requests)


@dataclass(frozen=True, slots=True)
class _Records:
    """The student's records, to find those a confirmation wrote (replays)."""

    attempts: tuple[CourseAttempt, ...]
    starting_courses: tuple[StartingCoursePreference, ...]
    evidence_rows: tuple[EligibilityEvidence, ...]

    @classmethod
    def read(
        cls, unit: UnitOfWork, student: StudentId, state: TransitionState
    ) -> "_Records":
        return cls(
            attempts=unit.evidence.list_course_attempts(
                student, include_retracted=True
            ),
            starting_courses=state.evaluation.record.starting_courses,
            evidence_rows=unit.evidence.list_eligibility_evidence(
                student, include_retracted=True
            ),
        )

    def recorded(self, wanted: set[ActionRequestId]) -> tuple[CourseAttempt, ...]:
        return tuple(a for a in self.attempts if a.source.action_request_id in wanted)

    def retracted(self, wanted: set[ActionRequestId]) -> tuple[CourseAttempt, ...]:
        return tuple(
            a
            for a in self.attempts
            if a.retraction is not None and a.retraction.action_request_id in wanted
        )

    def starting(self, wanted: set[ActionRequestId]) -> StartingCoursePreference | None:
        return next(
            (
                item
                for item in self.starting_courses
                if item.source.action_request_id in wanted
            ),
            None,
        )

    def evidence(self, wanted: set[ActionRequestId]) -> EligibilityEvidence | None:
        return next(
            (
                item
                for item in self.evidence_rows
                if item.source.action_request_id in wanted
            ),
            None,
        )


# ---------------------------------------------------------------------------
# Several courses in one request, inside one unit of work
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Planned:
    """One command of a multi-course request, classified for its preview."""

    position: int
    command: CourseCommand
    resolution: CourseResolution
    status: BatchItemStatus
    message: str
    #: The course decided on the roadmap as shown (as a node decides it).
    decision: CommandDecision | None = None
    #: A ready change decided after the earlier ones, with its own effect.
    evaluated: _Evaluated | None = None
    related: int | None = None

    def ready(self) -> _Evaluated:
        if self.status is not BatchItemStatus.READY or self.evaluated is None:
            raise ConflictError(
                "Only a ready change of a request is stored.", code="change_not_ready"
            )
        return self.evaluated

    def view(self, proposal: ActionRequestId | None) -> BatchItem:
        return BatchItem(
            position=self.position,
            command=self.command,
            resolution=self.resolution,
            status=self.status,
            message=self.message,
            decision=self.decision,
            status_changes=(
                () if self.evaluated is None else self.evaluated.status_changes
            ),
            related_position=self.related,
            proposal_id=proposal,
        )


def _plan_batch(
    unit: UnitOfWork,
    student: StudentId,
    state: TransitionState,
    commands: Sequence[CourseCommand],
    origin: CommandSource,
) -> tuple[list[_Planned], TransitionState]:
    """Classify every command of a request; return them and the state after all.

    Each command is resolved and decided on ``state`` (the roadmap as
    shown). A change that can be made is decided again on the state after
    the earlier ready changes and kept only when both decisions are the
    same; the state then advances hypothetically (nothing is written).
    """
    current = state
    planned: list[_Planned] = []
    named: dict[CourseId, int] = {}
    #: Course id -> (what an earlier ready change writes, its code, its position).
    written: dict[CourseId, tuple[ChangeKind, CourseCode, int]] = {}
    for position, command in enumerate(commands, start=1):
        resolution = resolve_course(unit, state, command.course)
        found = resolution.course
        if found is None:
            planned.append(
                _Planned(
                    position,
                    command,
                    resolution,
                    BatchItemStatus.UNRESOLVED,
                    resolution.message,
                )
            )
            continue
        code = found.course_code
        if found.course_id in named:
            planned.append(
                _Planned(
                    position,
                    command,
                    resolution,
                    BatchItemStatus.DUPLICATE,
                    f"{code} is already named earlier in this request; it is "
                    "changed only once.",
                    related=named[found.course_id],
                )
            )
            continue
        named[found.course_id] = position
        course = require_plan_course(unit, state.evaluation.plan, found.course_id)
        shown = _evaluate(unit, student, state, command, course, origin, consent=None)
        decision = shown.decision
        if found.course_id in written:
            kind, by, first = written[found.course_id]
            covered = (
                command.operation is CourseOperation.MARK_COMPLETED
                and kind is ChangeKind.RECORD_COMPLETION
            )
            planned.append(
                _Planned(
                    position,
                    command,
                    resolution,
                    BatchItemStatus.COVERED if covered else BatchItemStatus.DEPENDENT,
                    (
                        f"{code} is recorded as completed together with {by}, as its "
                        "same-term corequisite; nothing separate is written."
                        if covered
                        else _dependent_message(code)
                    ),
                    decision=decision,
                    related=first,
                )
            )
            continue
        if not decision.confirmable:
            planned.append(
                _Planned(
                    position,
                    command,
                    resolution,
                    BatchItemStatus.REFUSED,
                    decision.message,
                    decision=decision,
                )
            )
            continue
        chained = (
            shown
            if current is state
            else _evaluate(
                unit, student, current, command, course, origin, consent=None
            )
        )
        if not _same_decision(decision, chained.decision) or any(
            change.course_id in written for change in chained.decision.changes
        ):
            planned.append(
                _Planned(
                    position,
                    command,
                    resolution,
                    BatchItemStatus.DEPENDENT,
                    _dependent_message(code),
                    decision=decision,
                )
            )
            continue
        planned.append(
            _Planned(
                position,
                command,
                resolution,
                BatchItemStatus.READY,
                decision.message,
                decision=decision,
                evaluated=chained,
            )
        )
        for change in chained.decision.changes:
            written.setdefault(
                change.course_id, (change.kind, decision.course_code, position)
            )
        current = _after(unit, student, current, chained, origin)
    return planned, current


def _dependent_message(code: CourseCode) -> str:
    return (
        f"{code} is not included: its result depends on another change in this "
        f"request. Confirm this request first, then ask about {code} again."
    )


def _same_decision(first: CommandDecision, second: CommandDecision) -> bool:
    """The same verdict, code, consent, and exactly the same records."""
    return (
        first.verdict is second.verdict
        and first.code == second.code
        and first.consent == second.consent
        and change_signature(first.changes) == change_signature(second.changes)
    )


def _after(
    unit: UnitOfWork,
    student: StudentId,
    state: TransitionState,
    evaluated: _Evaluated,
    origin: CommandSource,
) -> TransitionState:
    """The state as it would be after ``evaluated``'s writes (nothing is written)."""
    decision = evaluated.decision
    at = unit.now()
    if decision.transition is not None:
        record = hypothetical_record(
            state.context, decision.transition, at=at, origin=origin.origin
        )
    elif decision.record is not None:
        record = hypothetical_record_with(
            state.context, decision.record, at=at, origin=origin.origin
        )
    else:
        return state
    return hypothetical_state(unit, student, state, record)


def _reproduces(evaluated: _Evaluated, stored: StoredProposal) -> bool:
    """True when a change decided again is exactly the one previewed."""
    return (
        evaluated.decision.allowed
        and change_signature(evaluated.decision.changes) == stored.changes
        and status_signature(evaluated.status_changes) == stored.status_changes
    )


def _decide_batch(
    unit: UnitOfWork,
    student: StudentId,
    stored: StoredBatch,
    status: ActionStatus,
    *,
    at: datetime,
    rejection_code: str | None = None,
) -> ActionRequest:
    """Record one final decision for every proposal of the request."""
    decided = [
        unit.actions.decide(
            student,
            item.proposal.action_request_id,
            status,
            rejection_code=rejection_code,
            at=at,
        )
        for item in stored.items
    ]
    return decided[0]


def _commit_batch(
    unit: UnitOfWork,
    student: StudentId,
    origin: CommandSource,
    secret: str,
    key: str,
    expected: int,
    agreed: frozenset[CourseId],
) -> CommandBatchOutcome | _Refused:
    stored = find_batch(unit, student, tokens.digest(secret))
    head = stored.head
    head_id = head.action_request_id
    _same_source(stored.items[0], origin)
    if expected != head.expected_progress_version:
        raise ConflictError(
            f"This confirmation belongs to the preview at progress version "
            f"{head.expected_progress_version}, not {expected}.",
            code="confirmation_version_mismatch",
        )
    if agreed != stored.consent:
        raise CascadeConsentError(stored.consent, agreed)
    first = unit.actions.find_by_idempotency_key(student, tokens.write_key(key, 1))
    if first is not None:
        if linked_batch(first) == head_id:
            return _replay_batch(unit, student, stored, key)
        raise IdempotencyConflictError()
    if head.status is not ActionStatus.PROPOSED:
        raise ConfirmationClosedError(head.status, rejection_code=head.rejection_code)
    now = unit.now()
    if now > head.expires_at:
        _decide_batch(unit, student, stored, ActionStatus.EXPIRED, at=now)
        return _Refused(ConfirmationClosedError(ActionStatus.EXPIRED))
    current = unit.students.get(student).progress_version
    if current != head.expected_progress_version:
        _decide_batch(
            unit,
            student,
            stored,
            ActionStatus.REJECTED,
            at=now,
            rejection_code=StaleVersionError.default_code,
        )
        return _Refused(
            StaleVersionError(expected=head.expected_progress_version, actual=current)
        )
    initial = load_transition_state(unit, student)
    courses, outdated = _rehearse_batch(unit, student, initial, stored, origin)
    if outdated is not None:
        _decide_batch(
            unit,
            student,
            stored,
            ActionStatus.REJECTED,
            at=now,
            rejection_code=PreviewOutdatedError.default_code,
        )
        return _Refused(outdated)
    _decide_batch(unit, student, stored, ActionStatus.APPLIED, at=now)
    state = initial
    version = current
    items: list[BatchOutcomeItem] = []
    snapshot: AuditRunSummary | None = None
    for index, (item, course) in enumerate(
        zip(stored.items, courses, strict=True), start=1
    ):
        evaluated = _evaluate(
            unit, student, state, item.command, course, origin, consent=item.consent
        )
        if not _reproduces(evaluated, item):
            raise TransitionConsistencyError(
                (
                    "A change of the request differs from its rehearsal on the "
                    "same data.",
                )
            )
        written = _execute(
            unit,
            student,
            state,
            evaluated,
            origin,
            version,
            WriteAuthorization(
                proposed_by=item.proposal.proposed_by,
                link={
                    "proposal": item.proposal.action_request_id,
                    "claim": item.command.claim.value,
                    "batch_proposal": head_id,
                    "item": index,
                },
                key_prefix=tokens.item_prefix(key, index),
            ),
        )
        if status_signature(written.status_changes) != status_signature(
            evaluated.status_changes
        ):
            raise TransitionConsistencyError(
                (
                    "The statuses after a change of the request differ from the "
                    "ones its preview computed.",
                )
            )
        items.append(
            BatchOutcomeItem(
                proposal_id=item.proposal.action_request_id,
                operation=item.command.operation,
                claim=item.command.claim,
                course_id=course.course_id,
                course_code=course.code,
                action_request_ids=written.request_ids,
                recorded=written.recorded,
                retracted=written.retracted,
                starting_course=written.starting_course,
                eligibility_evidence=written.evidence,
            )
        )
        state = written.after
        version = state.evaluation.record.progress_version
        snapshot = written.snapshot
    combined = status_changes(initial.roadmap, state.roadmap)
    if status_signature(combined) != stored.status_changes:
        raise TransitionConsistencyError(
            (
                "The statuses after the request differ from the ones its preview "
                "computed.",
            )
        )
    return CommandBatchOutcome(
        student_id=student,
        source=origin,
        proposal_ids=tuple(item.proposal.action_request_id for item in stored.items),
        items=tuple(items),
        replayed=False,
        status_changes=combined,
        progress_version=version,
        audit=state.evaluation.audit,
        snapshot=snapshot,
        progress=plan_progress(state.evaluation.audit),
        roadmap=state.roadmap,
        courses=course_states(state),
    )


def _rehearse_batch(
    unit: UnitOfWork,
    student: StudentId,
    initial: TransitionState,
    stored: StoredBatch,
    origin: CommandSource,
) -> tuple[list[Course], PreviewOutdatedError | None]:
    """Decide every change again, in order, without writing anything.

    Returns the courses and None when every change and the combined effect
    reproduce the preview, else the error describing the first difference.
    """
    state = initial
    courses: list[Course] = []
    last: _Evaluated | None = None
    for item in stored.items:
        course = require_plan_course(unit, state.evaluation.plan, item.course_id)
        evaluated = _evaluate(
            unit, student, state, item.command, course, origin, consent=item.consent
        )
        if not _reproduces(evaluated, item):
            return courses, PreviewOutdatedError(
                evaluated.decision, evaluated.status_changes
            )
        courses.append(course)
        last = evaluated
        state = _after(unit, student, state, evaluated, origin)
    combined = status_changes(initial.roadmap, state.roadmap)
    if last is not None and status_signature(combined) != stored.status_changes:
        return courses, PreviewOutdatedError(last.decision, combined)
    return courses, None


def _replay_batch(
    unit: UnitOfWork, student: StudentId, stored: StoredBatch, key: str
) -> CommandBatchOutcome:
    """The outcome of a request already confirmed with the same key."""
    state = load_transition_state(unit, student)
    records = _Records.read(unit, student, state)
    items: list[BatchOutcomeItem] = []
    for index, item in enumerate(stored.items, start=1):
        ids = _written_requests(unit, student, tokens.item_prefix(key, index))
        wanted = set(ids)
        items.append(
            BatchOutcomeItem(
                proposal_id=item.proposal.action_request_id,
                operation=item.command.operation,
                claim=item.command.claim,
                course_id=item.course_id,
                course_code=item.course_code,
                action_request_ids=ids,
                recorded=records.recorded(wanted),
                retracted=records.retracted(wanted),
                starting_course=records.starting(wanted),
                eligibility_evidence=records.evidence(wanted),
            )
        )
    return CommandBatchOutcome(
        student_id=student,
        source=stored.items[0].source,
        proposal_ids=tuple(item.proposal.action_request_id for item in stored.items),
        items=tuple(items),
        replayed=True,
        status_changes=(),
        progress_version=state.evaluation.record.progress_version,
        audit=state.evaluation.audit,
        snapshot=None,
        progress=plan_progress(state.evaluation.audit),
        roadmap=state.roadmap,
        courses=course_states(state),
    )


# ---------------------------------------------------------------------------
# Deciding a command (the same for preview and confirmation)
# ---------------------------------------------------------------------------


def _evaluate(
    unit: UnitOfWork,
    student: StudentId,
    state: TransitionState,
    command: CourseCommand,
    course: Course,
    origin: CommandSource,
    *,
    consent: frozenset[CourseId] | None,
) -> _Evaluated:
    """Decide ``command`` on ``state`` and evaluate its effect hypothetically.

    Without ``consent`` (a preview) a change that touches other courses is
    decided as needing confirmation and lists them; with the consent stored
    in a proposal (a confirmation) it must be allowed exactly as previewed.
    """
    agreed = frozenset() if consent is None else consent
    if command.operation in _TRANSITIONS:
        inner: CourseTransitionCommand
        if command.operation is CourseOperation.MARK_COMPLETED:
            inner = MarkCourseCompleted(
                course_id=course.course_id,
                grade=command.grade,
                term=command.term,
                with_corequisites=agreed,
            )
        else:
            inner = ReverseCourseCompletion(
                course_id=course.course_id, reset_dependents=agreed
            )
        transition = decide_transition(state.context, inner, course)
        return _Evaluated(
            decision=_from_transition(command, transition, course),
            status_changes=preview_status_changes(
                unit, student, state, transition, origin=origin.origin
            ),
            transition=inner,
        )
    if command.operation is CourseOperation.RECORD_PLANNED:
        record = decide_starting_course(
            state.context, course.course_id, course_code=course.code
        )
    else:
        record = decide_eligibility_evidence(
            state.context,
            course.course_id,
            kind=command.evidence_kind or EligibilityEvidenceKind.PLACEMENT,
            placement_code=command.placement_code,
            term=command.term,
            course_code=course.code,
        )
    changes: tuple[StatusChange, ...] = ()
    if record.writes:
        after = hypothetical_record_with(
            state.context, record, at=unit.now(), origin=origin.origin
        )
        changes = status_changes(
            state.roadmap, evaluate_hypothetical(unit, student, state, after)
        )
    return _Evaluated(
        decision=_from_record(command, record, course, state),
        status_changes=changes,
        transition=None,
    )


def _from_transition(
    command: CourseCommand, decision: TransitionDecision, course: Course
) -> CommandDecision:
    code = decision.course_code or course.code
    reasons = {item.course_id: item.message for item in decision.dependents}
    changes = [
        PlannedChange(
            kind=ChangeKind.RECORD_COMPLETION,
            course_id=item.course_id,
            course_code=item.course_code,
            claim=ClaimType.SELF_REPORTED_COMPLETION,
            requested=item.requested,
            message=_completion_message(item.course_code, code, item),
            grade=item.grade,
            term=item.term,
        )
        for item in decision.completions
    ]
    changes.extend(
        PlannedChange(
            kind=ChangeKind.RETRACT_COMPLETION,
            course_id=item.course_id,
            course_code=item.course_code,
            claim=ClaimType.COMPLETION_RETRACTION,
            requested=item.requested,
            message=(
                f"Retract the self-reported completion of {item.course_code} (it "
                "stays in your history as retracted)."
                if item.requested
                else reasons.get(
                    item.course_id,
                    f"Reset {item.course_code} together with {code}.",
                )
            ),
            course_attempt_id=item.course_attempt_id,
        )
        for item in decision.retractions
    )
    refused = decision.verdict is Verdict.REFUSED
    return CommandDecision(
        operation=command.operation,
        claim=command.claim,
        course_id=course.course_id,
        course_code=code,
        status=decision.status,
        verdict=decision.verdict,
        code=decision.code,
        message=decision.message,
        eligibility=decision.eligibility,
        completion=decision.completion,
        changes=() if refused else tuple(changes),
        consent=frozenset() if refused else decision.confirmation,
        kept=decision.kept,
        notices=decision.notices,
        transition=decision,
    )


def _from_record(
    command: CourseCommand,
    decision: RecordDecision,
    course: Course,
    state: TransitionState,
) -> CommandDecision:
    code = decision.course_code or course.code
    changes: tuple[PlannedChange, ...] = ()
    if decision.starting_course is not None:
        planned = decision.starting_course
        changes = (
            PlannedChange(
                kind=ChangeKind.SET_STARTING_COURSE,
                course_id=planned.course_id,
                course_code=planned.course_code,
                claim=ClaimType.PLANNED_STARTING_COURSE,
                requested=True,
                message=decision.message,
                replaces=planned.replaces,
            ),
        )
    elif decision.evidence is not None:
        claim = decision.evidence
        changes = (
            PlannedChange(
                kind=ChangeKind.RECORD_ELIGIBILITY_EVIDENCE,
                course_id=claim.course_id,
                course_code=claim.course_code,
                claim=ClaimType.of_evidence(claim.kind),
                requested=True,
                message=decision.message,
                term=claim.term,
                evidence_kind=claim.kind,
                placement_code=claim.placement_code,
            ),
        )
    return CommandDecision(
        operation=command.operation,
        claim=command.claim,
        course_id=course.course_id,
        course_code=code,
        status=decision.status,
        verdict=decision.verdict,
        code=decision.code,
        message=decision.message,
        eligibility=decision.eligibility,
        completion=state.context.completion(course.course_id),
        changes=changes,
        consent=frozenset(),
        kept=(),
        notices=decision.notices,
        record=decision,
    )


def _completion_message(
    course_code: CourseCode, requested_code: CourseCode, item: PlannedCompletion
) -> str:
    if not item.requested:
        return (
            f"Record {course_code} as completed in the same term, as a same-term "
            f"corequisite of {requested_code} (self-reported)."
        )
    parts = [] if item.grade is None else [f"grade {item.grade.value}"]
    if item.term is not None:
        parts.append(str(item.term))
    details = f" ({', '.join(parts)})" if parts else ""
    return (
        f"Record {course_code} as completed{details}, as self-reported planning data."
    )


def _record_details(record: RecordDecision) -> dict[str, JsonValue]:
    details: dict[str, JsonValue] = {
        "operation": record.action.value,
        "course_code": None if record.course_code is None else str(record.course_code),
    }
    if record.starting_course is not None:
        planned = record.starting_course
        details["catalog_edition_id"] = planned.catalog_edition_id
        details["replaces"] = (
            None if planned.replaces is None else str(planned.replaces)
        )
    if record.evidence is not None:
        claim = record.evidence
        details["evidence_kind"] = claim.kind.value
        details["placement_code"] = claim.placement_code
        details["term"] = term_json(claim.term)
        details["catalog_edition_id"] = claim.catalog_edition_id
    return details


def _status(record: RecordDecision) -> str | None:
    return None if record.status is None else record.status.value


# ---------------------------------------------------------------------------
# Arguments and permissions
# ---------------------------------------------------------------------------


def _command(command: object) -> CourseCommand:
    if not isinstance(command, CourseCommand):
        raise InvalidInputError("command must be a CourseCommand.", field="command")
    return command


def _commands(commands: object) -> tuple[CourseCommand, ...]:
    """One to :data:`MAX_BATCH_ITEMS` course commands, in request order."""
    if isinstance(commands, str | bytes) or not isinstance(commands, Sequence):
        raise InvalidInputError(
            "commands must be a list of course commands.", field="commands"
        )
    if not 1 <= len(commands) <= MAX_BATCH_ITEMS:
        raise InvalidInputError(
            f"A request names 1 to {MAX_BATCH_ITEMS} courses.",
            field="commands",
            code="batch_size",
        )
    return tuple(_command(command) for command in commands)


def _source(source: object) -> CommandSource:
    return checks.member(source, CommandSource, field="source")


def _version(value: object) -> int:
    return checks.integer(
        value,
        field="expected_progress_version",
        minimum=0,
        maximum=MAX_PROGRESS_VERSION,
    )


def _consent(values: object) -> frozenset[CourseId]:
    if isinstance(values, str | bytes) or not isinstance(values, Iterable):
        raise InvalidInputError("consent must be a set of course ids.", field="consent")
    items = list(values)
    if len(items) > MAX_CONSENT:
        raise InvalidInputError(
            f"consent names more than {MAX_CONSENT} courses.", field="consent"
        )
    return frozenset(CourseId(row_id(item, field="consent")) for item in items)


def _actor(actor: object, student: StudentId) -> Actor:
    """The actor, who may act only for their own student record."""
    if not isinstance(actor, Actor):
        raise InvalidInputError("actor must be an Actor.", field="actor")
    if actor.student_id != student:
        # Another student's records are reported as absent, never as forbidden.
        raise NotFoundError("student", student)
    return actor


def _proposer(actor: object, student: StudentId, origin: CommandSource) -> ProposedBy:
    """Who proposes: the student anywhere, the assistant only in chat."""
    checked = _actor(actor, student)
    if not checked.is_student and origin is not CommandSource.CHAT:
        raise InvalidInputError(
            "Only chat requests can be proposed by the assistant.",
            field="actor",
            code="assistant_only_in_chat",
        )
    return checked.role


def _confirmer(actor: object, student: StudentId) -> None:
    """Only the student confirms; the assistant can propose but never confirm."""
    if not _actor(actor, student).is_student:
        raise ConfirmationNotPermittedError(
            "Only the student can confirm a change; the assistant can only "
            "propose one.",
            code="student_confirmation_required",
        )


def _same_source(stored: StoredProposal, origin: CommandSource) -> None:
    if stored.source is not origin:
        raise ConfirmationNotPermittedError(
            f"This change was previewed from {stored.source.value} and must be "
            f"confirmed there, not from {origin.value}.",
            code="confirmation_source_mismatch",
        )
