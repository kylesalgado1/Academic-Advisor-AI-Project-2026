"""The degree-plan service: audits, combined plans, and plan changes.

Every method is one ``persistence`` unit of work:

* :meth:`DegreePlanService.get_audit` reads the plan, its merged
  requirement graph, and the academic record in one snapshot and runs the
  pure audit engine;
* :meth:`DegreePlanService.get_combined_plan` returns, from one snapshot,
  the plan's identity (university, catalog editions, major, optional
  minor), the check of its combination, the audit, separate major / minor /
  general education / graduation / overall progress, and the single
  combined course graph both roadmap views render;
* :meth:`DegreePlanService.list_minor_options` lists the minors of the
  student's catalog year with their publication contract and how each would
  combine with the current major;
* :meth:`DegreePlanService.preview_plan_change` validates a change (major,
  catalog year, or adding, changing, or removing the minor) and evaluates
  the current and the proposed plan side by side, writing nothing;
* :meth:`DegreePlanService.apply_plan_change` checks the progress version
  the preview was computed for, refuses a plan with a blocking conflict,
  writes the plan setting and its history entry, recomputes the audit for
  the new plan, and stores it as an immutable snapshot, all in one
  transaction: any failure rolls all of it back. With an idempotency key,
  the change is authorized by an applied ``plan_settings`` action request
  that its history entry cites, and repeating the same confirmation returns
  the first outcome instead of applying it twice.

A plan change writes only ``student_plan`` / ``student_program_selection``,
``plan_change``, and the audit snapshot. Academic history (coursework,
transfer and exam credit, placement, starting courses, experience) is never
written, so switching the major or adding or removing a minor only changes
what the history counts toward, and every change can be reversed by another.
"""

import hashlib
import re
from dataclasses import replace
from datetime import timedelta
from typing import Final

from academic_advisor.audit import (
    DegreeAudit,
    PlanCheck,
    RequirementSummary,
    check_plan,
    plan_progress,
    top_requirements,
)
from academic_advisor.domain import (
    ActionKind,
    ActionStatus,
    AuditPurpose,
    AuditRunSummary,
    CatalogEditionId,
    ConflictError,
    DegreePlanSpec,
    InvalidInputError,
    JsonValue,
    NewActionRequest,
    PlanChange,
    PlanChangeOrigin,
    PlanChangeSource,
    ProgramEdition,
    ProgramEditionId,
    ProgramKind,
    PublicationStatus,
    RequirementGraph,
    RequirementsAvailability,
    RequirementScope,
    SelectionRole,
    StudentId,
    StudentPlan,
    checks,
    minor_support,
)
from academic_advisor.domain.actions import MAX_PROGRESS_VERSION
from academic_advisor.persistence import Database, UnitOfWork
from academic_advisor.services.degree_plan.commands import (
    AddMinor,
    ChangeCatalogYear,
    ChangeMajor,
    ChangeMinor,
    PlanChangeChannel,
    PlanChangeCommand,
    RemoveMinor,
    command_json,
)
from academic_advisor.services.degree_plan.commands import (
    student_id as checked_student,
)
from academic_advisor.services.degree_plan.errors import PlanConflictError
from academic_advisor.services.degree_plan.views import (
    ApplicabilityChange,
    CombinedPlan,
    CombinedPlanSnapshot,
    MinorOption,
    PlanChangeOutcome,
    PlanChangePreview,
    RecordSummary,
)
from academic_advisor.services.evaluation import (
    PlanEvaluation,
    current_plan,
    evaluate_plan,
)

#: Plan changes made here are direct settings input from the student.
_SOURCE: Final = PlanChangeSource(origin=PlanChangeOrigin.PLAN_SETTINGS)
#: The schema of the request stored with a confirmed plan change.
PLAN_CHANGE_SCHEMA: Final = "plan_change/1"
#: The action request authorizing a confirmed change is decided at once.
_REQUEST_LIFETIME: Final = timedelta(minutes=5)
_KEY_TEXT: Final = re.compile(r"[A-Za-z0-9._:-]{8,128}")
_COMMANDS: Final = (ChangeMajor, ChangeCatalogYear, AddMinor, ChangeMinor, RemoveMinor)
_PRESERVED_NOTICE: Final = (
    "Your recorded coursework, transfer and exam credit, placement, starting "
    "courses, and experience stay exactly as they are; only what they count "
    "toward is recalculated."
)
_UNITS_ONCE_NOTICE: Final = (
    "Each course's units count once toward your degree total, even when it "
    "counts toward both the major and the minor; a course counts toward both "
    "only where a verified university policy allows it."
)
_REMOVE_MINOR_NOTICE: Final = (
    "Courses that counted only toward the minor may then show as not applied "
    "or needs review; adding the minor again restores them."
)


class DegreePlanService:
    """Degree audit, combined plan, and plan-change use cases over one database."""

    __slots__ = ("_database",)

    def __init__(self, database: Database) -> None:
        if not isinstance(database, Database):
            raise TypeError(
                "database must be an academic_advisor.persistence.Database."
            )
        self._database = database

    # -- reads ------------------------------------------------------------------

    def get_audit(self, student_id: StudentId) -> DegreeAudit:
        """Audit the student's earned credit against the current plan."""
        student = checked_student(student_id)
        with self._database.read() as unit:
            plan, spec = current_plan(unit, student)
            return evaluate_plan(unit, student, plan, spec).audit

    def get_combined_plan(self, student_id: StudentId) -> CombinedPlanSnapshot:
        """The current plan, its check, audit, progress, and course graph."""
        student = checked_student(student_id)
        with self._database.read() as unit:
            plan, spec = current_plan(unit, student)
            evaluation = evaluate_plan(unit, student, plan, spec)
            return _snapshot(unit, student, plan, evaluation)

    def list_minor_options(self, student_id: StudentId) -> tuple[MinorOption, ...]:
        """Minors of the student's catalog year and how each would combine.

        Each option carries the minor's publication contract and the check of
        the current plan with that minor, so unavailable or prohibited
        combinations are shown as such rather than hidden or guessed.
        """
        student = checked_student(student_id)
        with self._database.read() as unit:
            _, spec = current_plan(unit, student)
            edition = unit.catalog.get_catalog_edition(spec.catalog_edition_id)
            options: list[MinorOption] = []
            for offering in unit.catalog.list_program_offerings(
                spec.catalog_edition_id, kind=ProgramKind.MINOR
            ):
                program_id = offering.program_edition.program_edition_id
                graph = unit.catalog.load_requirement_graph(
                    replace(spec, minor_program_edition_id=program_id)
                )
                check = check_plan(graph)
                options.append(
                    MinorOption(
                        program_edition=offering.program_edition,
                        catalog_edition=edition,
                        support=(
                            check.minor_support
                            if check.minor_support is not None
                            else minor_support(offering, graph.overlap_policies)
                        ),
                        selected=program_id == spec.minor_program_edition_id,
                        check=check,
                    )
                )
            return tuple(options)

    def list_audit_history(self, student_id: StudentId) -> tuple[AuditRunSummary, ...]:
        """Stored audit snapshots and previews, oldest first."""
        student = checked_student(student_id)
        with self._database.read() as unit:
            return unit.audits.list_runs(student)

    def list_plan_changes(self, student_id: StudentId) -> tuple[PlanChange, ...]:
        """The plan's history, oldest first (every change can be reversed)."""
        student = checked_student(student_id)
        with self._database.read() as unit:
            return unit.plans.list_changes(student)

    def preview_plan_change(
        self, student_id: StudentId, change: PlanChangeCommand
    ) -> PlanChangePreview:
        """The effect of a plan change on the audit and progress; nothing is written.

        Malformed or impossible commands raise (for example adding a second
        minor, or naming a program of another kind or university). A plan the
        published rules refuse is still previewed: its blocking conflicts are
        in ``conflicts`` and ``can_apply`` is False.
        """
        student = checked_student(student_id)
        command = _command(change)
        with self._database.read() as unit:
            plan, spec = current_plan(unit, student)
            proposed_spec = _proposed(unit, plan, spec, command)
            changes = proposed_spec != spec
            current = evaluate_plan(unit, student, plan, spec)
            proposed = (
                evaluate_plan(unit, student, plan, proposed_spec)
                if changes
                else current
            )
            current_check = check_plan(current.graph)
            proposed_check = check_plan(proposed.graph) if changes else current_check
            current_progress = plan_progress(current.audit)
            return PlanChangePreview(
                student_id=student,
                progress_version=current.record.progress_version,
                change=command,
                current_plan=spec,
                proposed_plan=proposed_spec,
                changes_plan=changes,
                current=current.audit,
                proposed=proposed.audit,
                course_changes=_course_changes(current.audit, proposed.audit),
                preserved=RecordSummary.of(current.record),
                notices=_notices(command, proposed.audit, changes=changes),
                current_combined=combined_plan(unit, plan, current.graph),
                proposed_combined=combined_plan(unit, plan, proposed.graph),
                current_check=current_check,
                proposed_check=proposed_check,
                current_progress=current_progress,
                proposed_progress=(
                    plan_progress(proposed.audit) if changes else current_progress
                ),
                requirements_added=_difference(proposed.audit, current.audit),
                requirements_removed=_difference(current.audit, proposed.audit),
            )

    # -- writes -----------------------------------------------------------------

    def apply_plan_change(
        self,
        student_id: StudentId,
        change: PlanChangeCommand,
        *,
        expected_progress_version: int,
        idempotency_key: str | None = None,
        source: PlanChangeChannel = PlanChangeChannel.PLAN_SETTINGS,
    ) -> PlanChangeOutcome:
        """Apply a previewed plan change and re-evaluate, atomically.

        Raises :class:`~academic_advisor.domain.StaleVersionError` when the
        student's progress changed since the preview (preview again), and
        :class:`PlanConflictError` when the new plan has a blocking conflict
        (nothing is written then).

        ``idempotency_key`` (8 to 128 letters, digits, ``.``, ``_``, ``:`` or
        ``-``, a new one for each confirmation the client sends) makes the
        confirmation safe to repeat. A change is then authorized by an applied
        ``plan_settings`` action request, keyed by a digest of the key and
        cited by the history entry. Sending the same change with the same key
        and progress version again returns the first outcome (``replayed``)
        without writing anything; the same key with another change or version
        raises ``ConflictError`` (``idempotency_key_reused``).

        ``source`` labels where the confirmation comes from. A chat
        confirmation (``PlanChangeChannel.CHAT``) may only add, change, or
        remove the minor (``chat_plan_change_not_allowed``) and needs an
        idempotency key (``idempotency_key_required``); its action request is
        stored in the ``chat`` channel, proposed by the assistant, and the
        history entry has origin ``chat``. Everything else is identical.
        """
        student = checked_student(student_id)
        command = _command(change)
        channel = checks.member(source, PlanChangeChannel, field="source")
        if channel is PlanChangeChannel.CHAT:
            if not isinstance(command, AddMinor | ChangeMinor | RemoveMinor):
                raise InvalidInputError(
                    "Chat can only add, change, or remove the minor; change the "
                    "major or catalog year in the plan bar.",
                    field="change",
                    code="chat_plan_change_not_allowed",
                )
            if idempotency_key is None:
                raise InvalidInputError(
                    "A plan change confirmed in chat needs an idempotency key.",
                    field="idempotency_key",
                    code="idempotency_key_required",
                )
        expected = checks.integer(
            expected_progress_version,
            field="expected_progress_version",
            minimum=0,
            maximum=MAX_PROGRESS_VERSION,
        )
        key = None if idempotency_key is None else _idempotency_key(idempotency_key)
        with self._database.write() as unit:
            if key is not None:
                replay = _replay(unit, student, command, key, expected, channel)
                if replay is not None:
                    return replay
            unit.students.require_progress_version(student, expected)
            plan, spec = current_plan(unit, student)
            proposed_spec = _proposed(unit, plan, spec, command)
            recorded_source = _SOURCE
            if proposed_spec != spec:
                check = check_plan(unit.catalog.load_requirement_graph(proposed_spec))
                if not check.can_apply:
                    raise PlanConflictError(check)
                if key is not None:
                    recorded_source = _authorize(
                        unit,
                        student,
                        command,
                        current=spec,
                        proposed=proposed_spec,
                        check=check,
                        key=key,
                        expected=expected,
                        channel=channel,
                    )
            recorded = _write(unit, student, command, recorded_source)
            new_plan, new_spec = current_plan(unit, student)
            evaluation = evaluate_plan(unit, student, new_plan, new_spec)
            snapshot: AuditRunSummary | None = None
            if recorded is not None:
                run = unit.audits.save_run(
                    evaluation.audit.to_new_run(purpose=AuditPurpose.SNAPSHOT)
                )
                snapshot = AuditRunSummary(
                    audit_run_id=run.audit_run_id,
                    student_id=run.student_id,
                    purpose=run.purpose,
                    action_request_id=run.action_request_id,
                    plan=run.plan,
                    progress_version=run.progress_version,
                    engine_version=run.engine_version,
                    computed_at=run.computed_at,
                )
            state = _snapshot(unit, student, new_plan, evaluation)
            return PlanChangeOutcome(
                student_id=student,
                change=recorded,
                plan=new_spec,
                audit=evaluation.audit,
                snapshot=snapshot,
                progress_version=evaluation.record.progress_version,
                preserved=RecordSummary.of(evaluation.record),
                combined=state.plan,
                check=state.check,
                progress=state.progress,
                roadmap=state.roadmap,
            )


def _idempotency_key(value: object) -> str:
    return checks.matches(
        value,
        _KEY_TEXT,
        field="idempotency_key",
        max_length=128,
        min_length=8,
        description="8 to 128 letters, digits, '.', '_', ':' or '-'",
    )


def _request_key(key: str) -> str:
    """The key of the action request a confirmation with ``key`` creates.

    A digest, so the client's key is never stored, in a namespace of its own.
    """
    return "plan-" + hashlib.sha256(key.encode("ascii")).hexdigest()[:40]


def _replay(
    unit: UnitOfWork,
    student: StudentId,
    command: PlanChangeCommand,
    key: str,
    expected: int,
    channel: PlanChangeChannel,
) -> PlanChangeOutcome | None:
    """The outcome of a confirmation already applied with ``key``, if any."""
    stored = unit.actions.find_by_idempotency_key(student, _request_key(key))
    if stored is None:
        return None
    if (
        stored.channel is not channel.channel
        or stored.request().get("change") != command_json(command)
        or stored.expected_progress_version != expected
    ):
        raise ConflictError(
            "This idempotency key was already used to confirm a different plan "
            "change. Use a new key for each confirmation.",
            code="idempotency_key_reused",
        )
    change = next(
        (
            entry
            for entry in unit.plans.list_changes(student)
            if entry.source.action_request_id == stored.action_request_id
        ),
        None,
    )
    plan, spec = current_plan(unit, student)
    evaluation = evaluate_plan(unit, student, plan, spec)
    state = _snapshot(unit, student, plan, evaluation)
    return PlanChangeOutcome(
        student_id=student,
        change=change,
        plan=spec,
        audit=evaluation.audit,
        snapshot=None,
        progress_version=evaluation.record.progress_version,
        preserved=RecordSummary.of(evaluation.record),
        combined=state.plan,
        check=state.check,
        progress=state.progress,
        roadmap=state.roadmap,
        replayed=True,
    )


def _authorize(
    unit: UnitOfWork,
    student: StudentId,
    command: PlanChangeCommand,
    *,
    current: DegreePlanSpec,
    proposed: DegreePlanSpec,
    check: PlanCheck,
    key: str,
    expected: int,
    channel: PlanChangeChannel,
) -> PlanChangeSource:
    """Record the student's confirmation as an applied action request.

    It names exactly the targets of the one plan write it authorizes (the
    repository refuses any other write, or a second use), and stores ids and
    issue codes only. A chat confirmation is stored in the ``chat`` channel,
    proposed by the assistant that interpreted the request.
    """
    kind = ActionKind.SELECT_PROGRAM
    role: SelectionRole | None = SelectionRole.MINOR
    program: ProgramEditionId | None = None
    catalog: CatalogEditionId | None = None
    if isinstance(command, ChangeCatalogYear):
        kind, role = ActionKind.SET_CATALOG_EDITION, None
        catalog = command.catalog_edition_id
    elif isinstance(command, RemoveMinor):
        kind = ActionKind.REMOVE_PROGRAM
    else:
        program = command.program_edition_id
        if isinstance(command, ChangeMajor):
            role = SelectionRole.MAJOR
    now = unit.now()
    request = unit.actions.create(
        NewActionRequest(
            student_id=student,
            channel=channel.channel,
            proposed_by=channel.proposed_by,
            kind=kind,
            selection_role=role,
            program_edition_id=program,
            catalog_edition_id=catalog,
            request={
                "schema": PLAN_CHANGE_SCHEMA,
                "change": command_json(command),
                "current_plan": _spec_json(current),
                "proposed_plan": _spec_json(proposed),
            },
            preview={"issues": [issue.code.value for issue in check.issues]},
            idempotency_key=_request_key(key),
            confirmation_token_sha256=None,
            expected_progress_version=expected,
            created_at=now,
            expires_at=now + _REQUEST_LIFETIME,
        )
    )
    applied = unit.actions.decide(
        student, request.action_request_id, ActionStatus.APPLIED, at=now
    )
    return PlanChangeSource(
        origin=channel.origin,
        action_request_id=applied.action_request_id,
    )


def _spec_json(spec: DegreePlanSpec) -> dict[str, JsonValue]:
    return {
        "catalog_edition_id": spec.catalog_edition_id,
        "major_program_edition_id": spec.major_program_edition_id,
        "minor_program_edition_id": spec.minor_program_edition_id,
    }


def _command(change: object) -> PlanChangeCommand:
    if not isinstance(change, _COMMANDS):
        raise InvalidInputError(
            "change must be a ChangeMajor, ChangeCatalogYear, AddMinor, ChangeMinor, "
            "or RemoveMinor command.",
            field="change",
        )
    return change


def _proposed(
    unit: UnitOfWork,
    plan: StudentPlan,
    spec: DegreePlanSpec,
    command: PlanChangeCommand,
) -> DegreePlanSpec:
    """Validate a change against the plan and catalog; return the proposed plan."""
    if isinstance(command, ChangeMajor):
        program = _program(unit, plan, command.program_edition_id, ProgramKind.MAJOR)
        return replace(spec, major_program_edition_id=program.program_edition_id)
    if isinstance(command, ChangeCatalogYear):
        edition = unit.catalog.get_catalog_edition(command.catalog_edition_id)
        if edition.university_id != plan.university_id:
            raise InvalidInputError(
                f"Catalog edition {edition.catalog_edition_id} belongs to another "
                "university.",
                field="catalog_edition_id",
                code="catalog_edition_other_university",
            )
        _require_published(
            unit, edition.catalog_edition_id, "catalog_edition_not_published"
        )
        return replace(spec, catalog_edition_id=edition.catalog_edition_id)
    selected = spec.minor_program_edition_id
    if isinstance(command, RemoveMinor):
        _require_selected_minor(selected, command.program_edition_id)
        return replace(spec, minor_program_edition_id=None)
    if isinstance(command, AddMinor):
        if selected is not None and selected != command.program_edition_id:
            raise ConflictError(
                f"Minor {selected} is already selected, and a plan has at most one "
                "minor: change or remove it instead.",
                code="minor_limit_reached",
            )
    elif selected is None:
        raise ConflictError(
            "No minor is selected: add one instead of changing it.",
            code="minor_not_selected",
        )
    else:
        _require_selected_minor(selected, command.replaces)
    program = _program(unit, plan, command.program_edition_id, ProgramKind.MINOR)
    return replace(spec, minor_program_edition_id=program.program_edition_id)


def _require_selected_minor(
    selected: ProgramEditionId | None, expected: ProgramEditionId | None
) -> None:
    if expected is not None and expected != selected:
        raise ConflictError(
            f"Minor {expected} is not the selected minor any more; reload the plan "
            "and preview the change again.",
            code="minor_selection_changed",
        )


def _program(
    unit: UnitOfWork,
    plan: StudentPlan,
    program_edition_id: ProgramEditionId,
    kind: ProgramKind,
) -> ProgramEdition:
    program = unit.catalog.get_program_edition(program_edition_id)
    if program.kind is not kind:
        raise InvalidInputError(
            f"Program edition {program.program_edition_id} is a "
            f"{program.kind.value}, not a {kind.value}.",
            field="program_edition_id",
            code="program_kind_mismatch",
        )
    if program.university_id != plan.university_id:
        raise InvalidInputError(
            f"Program edition {program.program_edition_id} belongs to another "
            "university.",
            field="program_edition_id",
            code="program_other_university",
        )
    _require_published(
        unit, program.catalog_edition_id, "program_edition_not_published"
    )
    return program


def _require_published(
    unit: UnitOfWork, edition_id: CatalogEditionId, code: str
) -> None:
    edition = unit.catalog.get_catalog_edition(edition_id)
    if edition.publication_status is not PublicationStatus.PUBLISHED:
        raise ConflictError(
            f"Catalog edition {edition_id} is {edition.publication_status.value}; "
            "only published catalog editions can be chosen.",
            code=code,
        )


def _write(
    unit: UnitOfWork,
    student: StudentId,
    command: PlanChangeCommand,
    source: PlanChangeSource,
) -> PlanChange | None:
    if isinstance(command, ChangeMajor):
        return unit.plans.select_program(
            student, SelectionRole.MAJOR, command.program_edition_id, source=source
        )
    if isinstance(command, AddMinor | ChangeMinor):
        return unit.plans.select_program(
            student, SelectionRole.MINOR, command.program_edition_id, source=source
        )
    if isinstance(command, RemoveMinor):
        return unit.plans.remove_program(student, SelectionRole.MINOR, source=source)
    return unit.plans.set_catalog_edition(
        student, command.catalog_edition_id, source=source
    )


def combined_plan(
    unit: UnitOfWork, plan: StudentPlan, graph: RequirementGraph
) -> CombinedPlan:
    """The plan's identity as evaluated: university, catalog year, programs."""
    major = graph.source(RequirementScope.MAJOR)
    minor = graph.source(RequirementScope.MINOR)
    return CombinedPlan(
        university=unit.catalog.get_university(plan.university_id),
        catalog_edition=unit.catalog.get_catalog_edition(graph.plan.catalog_edition_id),
        major=None if major is None else major.program_edition,
        minor=None if minor is None else minor.program_edition,
    )


def _snapshot(
    unit: UnitOfWork, student: StudentId, plan: StudentPlan, evaluation: PlanEvaluation
) -> CombinedPlanSnapshot:
    return CombinedPlanSnapshot(
        student_id=student,
        progress_version=evaluation.record.progress_version,
        plan=combined_plan(unit, plan, evaluation.graph),
        check=check_plan(evaluation.graph),
        audit=evaluation.audit,
        progress=plan_progress(evaluation.audit),
        roadmap=evaluation.roadmap(),
    )


def _course_changes(
    current: DegreeAudit, proposed: DegreeAudit
) -> tuple[ApplicabilityChange, ...]:
    changes: list[ApplicabilityChange] = []
    for after in proposed.courses:
        before = current.find_course(after.course_id)
        if before is None or before.applicability is after.applicability:
            continue
        changes.append(
            ApplicabilityChange(
                course_id=after.course_id,
                course_code=after.course_code,
                before=before.applicability,
                after=after.applicability,
                before_reason=before.reason,
                after_reason=after.reason,
                message=after.message,
            )
        )
    return tuple(changes)


def _difference(
    audit: DegreeAudit, other: DegreeAudit
) -> tuple[RequirementSummary, ...]:
    """Top-level requirements of ``audit`` that ``other`` does not have."""
    present = {r.requirement_group_id for r in top_requirements(other)}
    return tuple(
        requirement
        for requirement in top_requirements(audit)
        if requirement.requirement_group_id not in present
    )


def _notices(
    command: PlanChangeCommand, proposed: DegreeAudit, *, changes: bool
) -> tuple[str, ...]:
    notices: list[str] = []
    if not changes:
        notices.append("The plan already has this setting; nothing would change.")
    major = proposed.source(RequirementScope.MAJOR)
    if major is not None and major.availability is RequirementsAvailability.MISSING:
        notices.append(
            "No official requirements are published for this major yet, so no "
            "progress toward it can be decided."
        )
    elif (
        major is not None
        and major.availability is not RequirementsAvailability.VERIFIED
    ):
        notices.append(
            "Some of this major's official requirements are still pending review; "
            "anything that depends on them is shown as needs review."
        )
    if isinstance(command, RemoveMinor) and changes:
        notices.append(_REMOVE_MINOR_NOTICE)
    if proposed.plan.minor_program_edition_id is not None:
        notices.append(_UNITS_ONCE_NOTICE)
    if not proposed.rules_complete:
        notices.append(
            "Courses are shown as not counting only when every rule of the plan is "
            "published and verified; until then they are shown as needs review."
        )
    notices.append(_PRESERVED_NOTICE)
    return tuple(notices)
