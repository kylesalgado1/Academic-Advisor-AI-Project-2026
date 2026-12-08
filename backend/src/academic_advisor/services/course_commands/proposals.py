"""The stored form of a course-command proposal: one schema, one place.

A preview that can be confirmed is stored as a ``proposed`` action request
of the student. Its ``request_json`` is the structured change a
confirmation applies (schema ``course_command/1``):

=================  ========================================================
``operation``      the :class:`~.commands.CourseOperation`
``claim``          the exact :class:`~.commands.ClaimType` it records
``source``         ``node`` or ``chat`` (the request's channel matches)
``course_id``      the official course, and its ``course_code``
``matched_by``     which parts of the reference named it (never the text)
``grade``,         the student's own claim, as stated: grade and term
``term``           (completions), evidence kind, placement code, and term
``evidence_kind``, (placement evidence)
``placement_code``
``consent``        the other courses the change touches (sorted ids)
``changes``        every record it writes (kind, course, claim details)
``plan``           the catalog edition, major, and minor it was decided for
=================  ========================================================

``preview_json`` keeps what the student was shown, as codes: the decision's
code, verdict, and status, every status change, and the completions kept.
Neither ever contains a typed title, chat text, or the token (only its
SHA-256 digest is stored, in its own column). A confirmation rebuilds the
command from here, never from the confirming request, and compares the
change decided again on current data with ``changes`` and the status
changes with ``status_changes``.

A multi-course request (schema ``course_command_batch/1``) stores one such
proposal per ready change, in request order, each with the same fields plus
``batch`` (``id``, ``item`` = its 1-based position among the stored
changes, ``items`` = how many there are) and the idempotency key
``batch-<id>-<item>``. Only the first holds the token's digest; its
``preview_json`` also keeps the combined ``batch_status_changes``. Every
change's ``status_changes`` is its effect after the earlier changes of the
request, so a confirmation that applies them in order reproduces each one.
A batch token is never accepted as a single confirmation, and the reverse.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from academic_advisor.domain import (
    ActionKind,
    ActionRequest,
    ConflictError,
    CourseCode,
    CourseId,
    DegreePlanSpec,
    EligibilityEvidenceKind,
    Grade,
    InvalidInputError,
    JsonValue,
    NotFoundError,
    SelectionRole,
    StudentId,
    Term,
    TermSeason,
)
from academic_advisor.persistence import UnitOfWork
from academic_advisor.roadmap import CourseAction, StatusChange
from academic_advisor.services.course_commands import tokens
from academic_advisor.services.course_commands.commands import (
    CommandSource,
    CourseCommand,
    CourseOperation,
    CourseReference,
)
from academic_advisor.services.course_commands.resolution import CourseResolution
from academic_advisor.services.course_commands.views import (
    CommandDecision,
    PlannedChange,
)
from academic_advisor.services.course_transitions import TRANSITION_KINDS
from academic_advisor.services.degree_plan.commands import row_id

#: Marks the stored request of a course-command proposal (and its version).
PROPOSAL_SCHEMA: Final = "course_command/1"
#: Marks each stored proposal of a multi-course request (and its version).
BATCH_SCHEMA: Final = "course_command_batch/1"
#: The action-request kind of each operation.
COMMAND_KINDS: Final[Mapping[CourseOperation, ActionKind]] = MappingProxyType(
    {
        CourseOperation.MARK_COMPLETED: TRANSITION_KINDS[CourseAction.MARK_COMPLETED],
        CourseOperation.REVERSE_COMPLETION: TRANSITION_KINDS[
            CourseAction.REVERSE_COMPLETION
        ],
        CourseOperation.RECORD_PLANNED: ActionKind.SET_STARTING_COURSE,
        CourseOperation.ATTACH_PLACEMENT_EVIDENCE: (
            ActionKind.RECORD_ELIGIBILITY_EVIDENCE
        ),
    }
)


#: Most changes one multi-course request may hold.
MAX_BATCH_ITEMS: Final = 5
_BATCH_ID: Final = re.compile(r"[0-9a-f]{16}")


@dataclass(frozen=True, slots=True)
class StoredProposal:
    """A course-command proposal, read back from its action request."""

    proposal: ActionRequest
    source: CommandSource
    #: Rebuilt from the stored request; its course is referenced by id.
    command: CourseCommand
    course_id: CourseId
    course_code: CourseCode
    consent: frozenset[CourseId]
    #: The stored signatures the confirmation must reproduce.
    changes: JsonValue
    status_changes: JsonValue


def proposal_request(
    origin: CommandSource,
    command: CourseCommand,
    resolution: CourseResolution,
    decision: CommandDecision,
    spec: DegreePlanSpec,
) -> dict[str, JsonValue]:
    """The structured change a proposal stores (and a confirmation applies)."""
    return {
        "schema": PROPOSAL_SCHEMA,
        "operation": command.operation.value,
        "claim": command.claim.value,
        "source": origin.value,
        "course_id": decision.course_id,
        "course_code": str(decision.course_code),
        "matched_by": [item.value for item in resolution.matched_by],
        "grade": None if command.grade is None else command.grade.value,
        "term": term_json(command.term),
        "evidence_kind": (
            None if command.evidence_kind is None else command.evidence_kind.value
        ),
        "placement_code": command.placement_code,
        "consent": sorted(decision.consent),
        "changes": change_signature(decision.changes),
        "plan": plan_json(spec),
    }


def proposal_preview(
    decision: CommandDecision, changes: Iterable[StatusChange]
) -> dict[str, JsonValue]:
    """What the student was shown, as codes and statuses only."""
    return {
        "code": decision.code.value,
        "verdict": decision.verdict.value,
        "status": None if decision.status is None else decision.status.value,
        "status_changes": status_signature(changes),
        "kept": [str(item.course_code) for item in decision.kept],
    }


def find_proposal(unit: UnitOfWork, student: StudentId, digest: str) -> StoredProposal:
    """The student's course-command proposal with this token digest.

    A token of another student, or of a proposal that is not a course
    command (a plan change, for example), is reported as not found.
    """
    proposal = unit.actions.find_by_token_hash(digest)
    if (
        proposal is None
        or proposal.student_id != student
        or proposal.kind not in COMMAND_KINDS.values()
        or proposal.request().get("schema") != PROPOSAL_SCHEMA
    ):
        raise NotFoundError(
            "confirmation",
            "token",
            code="confirmation_not_found",
            message=(
                "No course change of this student is waiting for this "
                "confirmation; preview the change again."
            ),
        )
    return read_proposal(proposal)


def read_proposal(proposal: ActionRequest) -> StoredProposal:
    """Rebuild a proposal's command from what it stored (never from a client).

    Anything inconsistent raises ``ConflictError`` (``confirmation_unreadable``),
    so a damaged proposal can never be applied.
    """
    data = proposal.request()
    try:
        source = CommandSource(_text(data, "source"))
        if source.channel is not proposal.channel:
            raise ValueError("The stored source does not match the channel.")
        course_id = CourseId(row_id(data.get("course_id"), field="course_id"))
        if course_id != proposal.course_id:
            raise ValueError("The stored course does not match the request.")
        grade = _optional_text(data, "grade")
        kind = _optional_text(data, "evidence_kind")
        command = CourseCommand(
            operation=CourseOperation(_text(data, "operation")),
            course=CourseReference.of(course_id),
            grade=None if grade is None else Grade(grade),
            term=_term(data.get("term")),
            evidence_kind=None if kind is None else EligibilityEvidenceKind(kind),
            placement_code=_optional_text(data, "placement_code"),
        )
        if COMMAND_KINDS[command.operation] is not proposal.kind:
            raise ValueError("The stored operation does not match the kind.")
        consent = data.get("consent")
        if not isinstance(consent, list):
            raise TypeError("The stored consent is not a list.")
        return StoredProposal(
            proposal=proposal,
            source=source,
            command=command,
            course_id=course_id,
            course_code=CourseCode.parse(_text(data, "course_code")),
            consent=frozenset(
                CourseId(row_id(item, field="consent")) for item in consent
            ),
            changes=data.get("changes"),
            status_changes=proposal.preview().get("status_changes"),
        )
    except (InvalidInputError, ValueError, TypeError) as error:
        raise ConflictError(
            f"Action request {proposal.action_request_id} cannot be read as a "
            "course change; preview the change again.",
            code="confirmation_unreadable",
        ) from error


@dataclass(frozen=True, slots=True)
class StoredBatch:
    """The proposals of one multi-course request, read back in request order."""

    batch: str
    items: tuple[StoredProposal, ...]
    #: The combined status changes the confirmation must reproduce.
    status_changes: JsonValue

    @property
    def head(self) -> ActionRequest:
        """The first proposal: it holds the token's digest and the decision."""
        return self.items[0].proposal

    @property
    def consent(self) -> frozenset[CourseId]:
        """Every other course the changes touch (the union of their consents)."""
        return frozenset(c for item in self.items for c in item.consent)


def batch_request(
    origin: CommandSource,
    command: CourseCommand,
    resolution: CourseResolution,
    decision: CommandDecision,
    spec: DegreePlanSpec,
    *,
    batch: str,
    item: int,
    items: int,
) -> dict[str, JsonValue]:
    """The stored change of one proposal of a multi-course request."""
    request = proposal_request(origin, command, resolution, decision, spec)
    request["schema"] = BATCH_SCHEMA
    request["batch"] = {"id": batch, "item": item, "items": items}
    return request


def batch_preview(
    decision: CommandDecision,
    changes: Iterable[StatusChange],
    combined: Iterable[StatusChange] | None,
) -> dict[str, JsonValue]:
    """What the student was shown for one change (the first keeps the total)."""
    preview = proposal_preview(decision, changes)
    if combined is not None:
        preview["batch_status_changes"] = status_signature(combined)
    return preview


def find_batch(unit: UnitOfWork, student: StudentId, digest: str) -> StoredBatch:
    """The student's multi-course request whose first proposal has this digest.

    A token of another student, of a single course change, or of anything
    else is reported as not found.
    """
    head = unit.actions.find_by_token_hash(digest)
    if (
        head is None
        or head.student_id != student
        or head.kind not in COMMAND_KINDS.values()
        or head.request().get("schema") != BATCH_SCHEMA
    ):
        raise NotFoundError(
            "confirmation",
            "token",
            code="confirmation_not_found",
            message=(
                "No multi-course change of this student is waiting for this "
                "confirmation; preview the change again."
            ),
        )
    return _read_batch(unit, student, head)


def _read_batch(
    unit: UnitOfWork, student: StudentId, head: ActionRequest
) -> StoredBatch:
    """Every proposal of the batch, checked to belong together.

    Anything missing or inconsistent raises ``ConflictError``
    (``confirmation_unreadable``), so a damaged batch is never applied.
    """
    try:
        batch, item, count = _batch_info(head)
        if item != 1 or not 1 <= count <= MAX_BATCH_ITEMS:
            raise ValueError("The token does not belong to a batch's first change.")
        items = [read_proposal(head)]
        for position in range(2, count + 1):
            row = unit.actions.find_by_idempotency_key(
                student, tokens.batch_key(batch, position)
            )
            if (
                row is None
                or row.request().get("schema") != BATCH_SCHEMA
                or _batch_info(row) != (batch, position, count)
                or row.confirmation_token_sha256 is not None
                or row.kind not in COMMAND_KINDS.values()
                or (row.channel, row.proposed_by, row.status)
                != (head.channel, head.proposed_by, head.status)
                or (row.expected_progress_version, row.expires_at)
                != (head.expected_progress_version, head.expires_at)
            ):
                raise ValueError(f"Change {position} of the batch is missing.")
            items.append(read_proposal(row))
        combined = head.preview().get("batch_status_changes")
        if not isinstance(combined, list):
            raise TypeError("The batch's combined status changes are missing.")
    except (ValueError, TypeError) as error:
        raise ConflictError(
            f"Action request {head.action_request_id} cannot be read as a "
            "multi-course change; preview the change again.",
            code="confirmation_unreadable",
        ) from error
    return StoredBatch(batch=batch, items=tuple(items), status_changes=combined)


def _batch_info(request: ActionRequest) -> tuple[str, int, int]:
    info = request.request().get("batch")
    if not isinstance(info, Mapping):
        raise TypeError("The stored batch is not an object.")
    batch, item, count = info.get("id"), info.get("item"), info.get("items")
    if (
        not isinstance(batch, str)
        or _BATCH_ID.fullmatch(batch) is None
        or not isinstance(item, int)
        or isinstance(item, bool)
        or not isinstance(count, int)
        or isinstance(count, bool)
        or not 1 <= item <= count
    ):
        raise TypeError("The stored batch position is malformed.")
    return batch, item, count


def linked_proposal(request: ActionRequest) -> JsonValue:
    """The proposal a confirmation's write request belongs to (if any)."""
    return request.request().get("proposal")


def linked_batch(request: ActionRequest) -> JsonValue:
    """The first proposal of the batch a write request belongs to (if any)."""
    return request.request().get("batch_proposal")


def change_signature(changes: Iterable[PlannedChange]) -> list[JsonValue]:
    """Every planned record, as stored and compared (no messages).

    Absent details are left out, so even a long cascade of reset
    completions fits the request's size limit.
    """
    signature: list[JsonValue] = []
    for item in changes:
        entry: dict[str, JsonValue] = {
            "kind": item.kind.value,
            "course_id": item.course_id,
            "requested": item.requested,
            "grade": None if item.grade is None else item.grade.value,
            "term": term_json(item.term),
            "course_attempt_id": item.course_attempt_id,
            "evidence_kind": (
                None if item.evidence_kind is None else item.evidence_kind.value
            ),
            "placement_code": item.placement_code,
            "replaces": None if item.replaces is None else str(item.replaces),
        }
        signature.append({k: v for k, v in entry.items() if v is not None})
    return signature


def status_signature(changes: Iterable[StatusChange]) -> list[JsonValue]:
    """Every status change, as stored and compared (no messages)."""
    return [
        {
            "course_id": item.course_id,
            "course_code": str(item.course_code),
            "before": None if item.before is None else item.before.value,
            "after": None if item.after is None else item.after.value,
        }
        for item in changes
    ]


def term_json(term: Term | None) -> JsonValue:
    if term is None:
        return None
    return {"season": term.season.value, "year": term.year}


def plan_json(spec: DegreePlanSpec) -> JsonValue:
    return {
        "catalog_edition_id": spec.catalog_edition_id,
        "major": spec.program_edition_id(SelectionRole.MAJOR),
        "minor": spec.program_edition_id(SelectionRole.MINOR),
    }


def _term(value: JsonValue) -> Term | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise TypeError("A stored term is an object.")
    season, year = value.get("season"), value.get("year")
    if not isinstance(season, str) or not isinstance(year, int):
        raise TypeError("A stored term has a season and a year.")
    return Term(TermSeason(season), year)


def _text(data: Mapping[str, JsonValue], name: str) -> str:
    value = data.get(name)
    if not isinstance(value, str):
        raise TypeError(f"The stored {name} is not text.")
    return value


def _optional_text(data: Mapping[str, JsonValue], name: str) -> str | None:
    value = data.get(name)
    if value is not None and not isinstance(value, str):
        raise TypeError(f"The stored {name} is not text.")
    return value
