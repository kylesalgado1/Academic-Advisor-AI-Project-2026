"""Course state transitions: marking courses completed and reversing completions.

:class:`CourseTransitionService` is the one backend use case for changing a
course's completion in the planner. Node clicks, taps, and key presses (the
``roadmap`` channel) and confirmed chat requests (the ``chat`` channel) all
reach the same deterministic rules of :mod:`academic_advisor.roadmap.transitions`:
only an available (yellow) course can be marked completed; a locked (red)
course is refused with its unmet prerequisites; a course whose eligibility
needs verification is refused with what cannot be confirmed; and reversing a
completion that other recorded completions rely on resets them only with the
student's explicit confirmation of exactly that set, atomically.

Everything recorded here is self-reported planning data: never verified,
never transfer or exam credit, and never an official transcript.

The HTTP API and the assistant change course states only through the
confirmation workflow of :mod:`academic_advisor.services.course_commands`
(preview with a one-time token, then an idempotent confirmation), which
applies transitions with this package's engine functions
(:func:`load_transition_state`, :func:`decide_transition`,
:func:`execute_transition`, ...) inside its own unit of work.
"""

from academic_advisor.services.course_transitions.commands import (
    COMPLETION_GRADES,
    CourseTransitionCommand,
    MarkCourseCompleted,
    ReverseCourseCompletion,
)
from academic_advisor.services.course_transitions.errors import (
    CourseTransitionConfirmationError,
    CourseTransitionRefusedError,
    TransitionConsistencyError,
)
from academic_advisor.services.course_transitions.service import (
    TRANSITION_CHANNELS,
    TRANSITION_KINDS,
    CourseTransitionService,
    TransitionState,
    WriteAuthorization,
    authorize_writes,
    course_state,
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
from academic_advisor.services.course_transitions.views import (
    CourseDetail,
    CourseState,
    CourseStates,
    TransitionOutcome,
    TransitionPreview,
)

__all__ = [
    "COMPLETION_GRADES",
    "TRANSITION_CHANNELS",
    "TRANSITION_KINDS",
    "CourseDetail",
    "CourseState",
    "CourseStates",
    "CourseTransitionCommand",
    "CourseTransitionConfirmationError",
    "CourseTransitionRefusedError",
    "CourseTransitionService",
    "MarkCourseCompleted",
    "ReverseCourseCompletion",
    "TransitionConsistencyError",
    "TransitionOutcome",
    "TransitionPreview",
    "TransitionState",
    "WriteAuthorization",
    "authorize_writes",
    "course_state",
    "course_states",
    "decide_transition",
    "evaluate_hypothetical",
    "execute_transition",
    "hypothetical_state",
    "load_transition_state",
    "preview_status_changes",
    "require_plan_course",
    "save_snapshot",
]
