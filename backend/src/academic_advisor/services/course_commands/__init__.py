"""The shared course-update command service: preview, confirmation, commit.

:class:`CourseCommandService` is the one application service through which
a roadmap node (a click, tap, or key press) and a chat request change a
student's course records. Both send the same typed :class:`CourseCommand`
(an operation and a :class:`CourseReference`), as an :class:`Actor` (the
student, or the local assistant proposing in chat), and both go through:

1. ``preview``: the reference is resolved to one official course (or the
   ambiguity is returned for clarification), the command is decided by the
   deterministic rules of :mod:`academic_advisor.roadmap` on current data,
   and its effect on every status is evaluated through the shared pipeline.
   No academic record is written. A change that can be made is stored as a
   ``proposed`` action request with a one-time token's digest; the token is
   returned once, in a :class:`Confirmation`.
2. ``confirm``: the student confirms with the token, an idempotency key, the
   previewed progress version, and consent to every other course the change
   touches. One transaction checks the token (unused, unexpired, the same
   student and source), the progress version, and that the change decided
   again equals the preview, then writes the records, each with its own
   applied action request, re-evaluates, verifies, and stores an audit
   snapshot. The same key replays the outcome without writing again.
3. ``cancel``: the student declines.

Several courses named in one chat request go through the same steps as one
request (``preview_batch``, ``confirm_batch``, ``cancel_batch``): each course
is decided as its node would decide it, and the ready changes are applied
together, in order, in one transaction, or not at all.

Operations: mark an available course completed, reverse a self-reported
completion (resetting dependent completions only with consent), record the
planned starting course of a subject, and attach a self-reported placement,
waiver, or permission. Each records its exact :class:`ClaimType`; all are
self-reported, never verified transcript entries, and only a completion is
(self-reported) credit. A locked course is refused with its unmet
prerequisites from any source.
"""

from academic_advisor.services.course_commands.commands import (
    Actor,
    ClaimType,
    CommandSource,
    CourseCommand,
    CourseOperation,
    CourseReference,
    normalized_title,
)
from academic_advisor.services.course_commands.errors import (
    CascadeConsentError,
    ConfirmationClosedError,
    ConfirmationNotPermittedError,
    IdempotencyConflictError,
    PreviewOutdatedError,
)
from academic_advisor.services.course_commands.proposals import (
    BATCH_SCHEMA,
    COMMAND_KINDS,
    MAX_BATCH_ITEMS,
    PROPOSAL_SCHEMA,
)
from academic_advisor.services.course_commands.resolution import (
    CourseCandidate,
    CourseResolution,
    MatchedBy,
    ResolutionStatus,
)
from academic_advisor.services.course_commands.service import (
    CONFIRMATION_LIFETIME,
    CourseCommandService,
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

__all__ = [
    "BATCH_SCHEMA",
    "COMMAND_KINDS",
    "CONFIRMATION_LIFETIME",
    "MAX_BATCH_ITEMS",
    "PROPOSAL_SCHEMA",
    "Actor",
    "BatchConfirmation",
    "BatchItem",
    "BatchItemStatus",
    "BatchOutcomeItem",
    "CascadeConsentError",
    "ChangeKind",
    "ClaimType",
    "CommandBatchOutcome",
    "CommandBatchPreview",
    "CommandDecision",
    "CommandOutcome",
    "CommandPreview",
    "CommandSource",
    "Confirmation",
    "ConfirmationClosedError",
    "ConfirmationNotPermittedError",
    "CourseCandidate",
    "CourseCommand",
    "CourseCommandService",
    "CourseOperation",
    "CourseReference",
    "CourseResolution",
    "IdempotencyConflictError",
    "MatchedBy",
    "PlannedChange",
    "PreviewOutdatedError",
    "ProposalState",
    "ResolutionStatus",
    "normalized_title",
]
