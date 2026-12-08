"""Deterministic grounding for the optional advisor (no model involved).

:class:`AdvisorService` turns a question into verified facts and open
questions (from the roadmap, the prerequisite evaluation, the degree audit,
and plan previews) and validates interpreted chat requests into uncommitted
proposals. :func:`parse_intent` recognizes fixed request phrases. Nothing
here writes to the database, and nothing depends on a language model: the
optional ``assistant`` only words explanations from these facts.
"""

from academic_advisor.services.advisor.questions import (
    MAX_MESSAGE_LENGTH,
    code_candidates,
    course_mentions,
    is_credit_claim,
    is_question,
    normalize_message,
    parse_intent,
)
from academic_advisor.services.advisor.service import AdvisorService
from academic_advisor.services.advisor.views import (
    COURSE_INTENTS,
    MINOR_INTENTS,
    AdvisorFact,
    AdvisorTopic,
    ChatAction,
    ChatActionKind,
    CourseMention,
    FactCitation,
    FactKind,
    Grounding,
    Intent,
    IntentKind,
    Interpreter,
    KnownCourse,
    OpenQuestion,
    ProposalCourse,
    ProposalItem,
    ProposalProgram,
    ProposalStatus,
    ProposedAction,
)

__all__ = [
    "COURSE_INTENTS",
    "MAX_MESSAGE_LENGTH",
    "MINOR_INTENTS",
    "AdvisorFact",
    "AdvisorService",
    "AdvisorTopic",
    "ChatAction",
    "ChatActionKind",
    "CourseMention",
    "FactCitation",
    "FactKind",
    "Grounding",
    "Intent",
    "IntentKind",
    "Interpreter",
    "KnownCourse",
    "OpenQuestion",
    "ProposalCourse",
    "ProposalItem",
    "ProposalProgram",
    "ProposalStatus",
    "ProposedAction",
    "code_candidates",
    "course_mentions",
    "is_credit_claim",
    "is_question",
    "normalize_message",
    "parse_intent",
]
