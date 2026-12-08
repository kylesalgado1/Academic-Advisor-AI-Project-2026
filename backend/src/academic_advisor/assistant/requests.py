"""Reading a chat request: a bounded local-model parse, checked, with a rule fallback.

A statement (never a question) is first given to the local chat model with
a JSON schema (:data:`INTENT_SCHEMA`): one request kind, at most
:data:`~academic_advisor.services.course_commands.MAX_BATCH_ITEMS` course
mentions (a code or a title), and a minor or experience name. Nothing else
is accepted, and the model's answer is data, never instructions:

* any field outside the schema (a grade, a term, "verified", credit, SQL, a
  permission...) rejects the whole reading;
* every course code must be one the student typed, and every title, minor,
  and experience name must consist of words of the message, so a model can
  never introduce a course or program the student did not name;
* the reading is only a request to preview: the server resolves every
  course against the published catalog and decides it with the same rules
  as a roadmap node, and nothing changes until the student confirms.

When the model is off, unavailable, still loading, or its reading is
rejected, the fixed phrase rules
(:func:`~academic_advisor.services.advisor.parse_intent`) read explicit
statements with course codes ("I completed CSC 15 and MATH
30") and go through the identical preview and confirmation; anything else
says plainly that chat requests need the local model.
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Protocol

from academic_advisor.assistant.grounding import answer_document
from academic_advisor.assistant.ollama import (
    ChatMessage,
    ChatReply,
    OllamaError,
    OllamaErrorKind,
)
from academic_advisor.services.advisor import (
    COURSE_INTENTS,
    MINOR_INTENTS,
    CourseMention,
    Intent,
    IntentKind,
    Interpreter,
    code_candidates,
    is_question,
    parse_intent,
)
from academic_advisor.services.course_commands import MAX_BATCH_ITEMS

#: Longest course code, title, minor, or experience name the model may return.
MAX_CODE_LENGTH: Final = 16
MAX_NAME_LENGTH: Final = 120
_FIELDS: Final = frozenset({"intent", "courses", "minor", "experience"})
_COURSE_FIELDS: Final = frozenset({"code", "title"})
_CONTROL: Final = re.compile(r"[\x00-\x1f\x7f]")

SYSTEM_PROMPT: Final = (
    "Classify one chat message of a student into a request kind and copy the "
    "courses it names. Kinds: mark_completed (they completed or passed named "
    "courses), record_planned (they plan to start, or say they are starting, at "
    "a named course), record_placement (they placed or tested into a named "
    "course), record_experience (experience without academic credit, for "
    "example a programming language), report_credit (transfer, AP, IB, or exam "
    "credit, or a course taken at another school), add_minor, change_minor "
    "(replace their minor with a named one), remove_minor, none (a question or "
    "anything else). In courses, copy each course code exactly as the message "
    "writes it, or its title when no code is given, at most "
    f"{MAX_BATCH_ITEMS}. Never invent a course, a code, a grade, a term, or any "
    "other field. Reply with JSON only."
)
INTENT_SCHEMA: Final[Mapping[str, object]] = {
    "type": "object",
    "properties": {
        "intent": {
            "type": "string",
            "enum": [*(kind.value for kind in IntentKind), "none"],
        },
        "courses": {
            "type": "array",
            "maxItems": MAX_BATCH_ITEMS,
            "items": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "maxLength": MAX_CODE_LENGTH},
                    "title": {"type": "string", "maxLength": MAX_NAME_LENGTH},
                },
                "additionalProperties": False,
            },
        },
        "minor": {"type": "string", "maxLength": MAX_NAME_LENGTH},
        "experience": {"type": "string", "maxLength": MAX_NAME_LENGTH},
    },
    "required": ["intent", "courses"],
    "additionalProperties": False,
}


class ModelReading(StrEnum):
    """What became of the local model's reading of a statement."""

    #: The reading passed every check and is used.
    USED = "used"
    #: Not asked: a question, or the local model is switched off.
    NOT_ASKED = "not_asked"
    #: The model read no request in the statement.
    NO_REQUEST = "no_request"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    MODEL_MISSING = "model_missing"
    MODEL_LOADING = "model_loading"
    SERVICE_ERROR = "service_error"
    #: The answer was not JSON of the expected shape.
    MALFORMED_OUTPUT = "malformed_output"
    #: The answer was rejected by the checks (fields outside the schema,
    #: a course or name the message does not contain, too many courses).
    REJECTED_OUTPUT = "rejected_output"


_FAILURES: Final[Mapping[OllamaErrorKind, ModelReading]] = {
    OllamaErrorKind.UNAVAILABLE: ModelReading.UNAVAILABLE,
    OllamaErrorKind.TIMEOUT: ModelReading.TIMEOUT,
    OllamaErrorKind.MODEL_MISSING: ModelReading.MODEL_MISSING,
    OllamaErrorKind.HTTP_ERROR: ModelReading.SERVICE_ERROR,
    OllamaErrorKind.INVALID_RESPONSE: ModelReading.MALFORMED_OUTPUT,
    OllamaErrorKind.INVALID_REQUEST: ModelReading.SERVICE_ERROR,
}
_OFFLINE: Final = frozenset(
    {
        ModelReading.UNAVAILABLE,
        ModelReading.TIMEOUT,
        ModelReading.MODEL_MISSING,
        ModelReading.MODEL_LOADING,
        ModelReading.SERVICE_ERROR,
    }
)
_REASONS: Final[Mapping[ModelReading, str]] = {
    ModelReading.UNAVAILABLE: "the local model is not reachable",
    ModelReading.TIMEOUT: "the local model did not answer in time",
    ModelReading.MODEL_MISSING: "the local chat model is not installed",
    ModelReading.MODEL_LOADING: "the local model was still loading",
    ModelReading.SERVICE_ERROR: "Ollama reported an error",
}
_MANUAL: Final = (
    "Course changes, starting points, and minors can always be made on the "
    "roadmap, in the plan bar, or under 'Edit starting point & history'."
)


class ChatCompleter(Protocol):
    """The part of a chat model the reader needs (see ``assistant.ChatModel``)."""

    def complete(
        self, messages: Sequence[ChatMessage], *, schema: Mapping[str, object]
    ) -> ChatReply: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class Interpretation:
    """How one chat message was read, and what the reply should say about it."""

    #: The request (None: a question, or nothing either reader could use).
    intent: Intent | None
    #: Who read the request (None when there is none).
    reader: Interpreter | None
    model: ModelReading
    #: A plain-language note shown with the reply (None: nothing to say).
    note: str | None = None
    #: Why the model's reading was rejected (empty unless rejected).
    rejected_because: str = ""
    #: The model failure, so an explanation does not wait for it again.
    failure: OllamaError | None = None


@dataclass(frozen=True, slots=True)
class _Rejected:
    reading: ModelReading
    because: str


def interpret_request(chat: ChatCompleter | None, text: str) -> Interpretation:
    """Read ``text`` (already normalized) as a request: model first, then rules."""
    if is_question(text):
        return Interpretation(intent=None, reader=None, model=ModelReading.NOT_ASKED)
    rules = parse_intent(text)
    if chat is None:
        return Interpretation(
            intent=rules,
            reader=None if rules is None else Interpreter.RULES,
            model=ModelReading.NOT_ASKED,
            note=None
            if rules is None
            else ("Read by the fixed phrase rules (the local model is switched off)."),
        )
    try:
        reply = chat.complete(
            [
                ChatMessage(role="system", content=SYSTEM_PROMPT),
                ChatMessage(role="user", content=text),
            ],
            schema=INTENT_SCHEMA,
        )
    except OllamaError as exc:
        return _without_model(rules, _FAILURES[exc.kind], failure=exc)
    if reply.loading and not reply.content.strip():
        return _without_model(rules, ModelReading.MODEL_LOADING)
    reading = read_model_intent(reply.content, text)
    if isinstance(reading, _Rejected):
        return _without_model(rules, reading.reading, because=reading.because)
    if reading is None:
        return Interpretation(
            intent=rules,
            reader=None if rules is None else Interpreter.RULES,
            model=ModelReading.NO_REQUEST,
            note=None
            if rules is None
            else ("Read by the fixed phrase rules; check that it is what you meant."),
        )
    return Interpretation(
        intent=reading,
        reader=Interpreter.MODEL,
        model=ModelReading.USED,
        note=_omitted_note(reading, text),
    )


def _without_model(
    rules: Intent | None,
    reading: ModelReading,
    *,
    because: str = "",
    failure: OllamaError | None = None,
) -> Interpretation:
    """The rule reading when the model's reading cannot be used."""
    if reading in _OFFLINE:
        reason = _REASONS[reading]
        note = (
            f"Read by the fixed phrase rules because {reason}; check that it "
            "is what you meant."
            if rules is not None
            else (
                f"Chat requests are unavailable because {reason}: only simple "
                "statements with course codes are understood without it, such as "
                f"'I completed CSC 15'. {_MANUAL}"
            )
        )
    else:
        note = (
            f"The local model's reading was not used ({because}); read by the "
            "fixed phrase rules instead."
            if rules is not None
            else (
                f"The local model's reading was not used ({because}), so nothing "
                "is proposed. Name courses by their codes, for example 'I "
                f"completed CSC 15'. {_MANUAL}"
            )
        )
    return Interpretation(
        intent=rules,
        reader=None if rules is None else Interpreter.RULES,
        model=reading,
        note=note,
        rejected_because=because,
        failure=failure,
    )


def _omitted_note(intent: Intent, text: str) -> str | None:
    if intent.kind not in COURSE_INTENTS:
        return None
    used = {mention.code for mention in intent.courses if mention.code}
    left = [code for code in code_candidates(text) if code not in used]
    if not left:
        return None
    return (
        "Also mentioned but not part of this request: "
        + ", ".join(left)
        + ". Ask about them separately if you meant to include them."
    )


# ---------------------------------------------------------------------------
# The model's answer: data checked field by field, never trusted
# ---------------------------------------------------------------------------


def read_model_intent(content: str, message: str) -> Intent | _Rejected | None:
    """The model's reading of ``message``; None when it read no request.

    Rejected (whole, never in part): text that is not one JSON object of the
    schema, any other field, a course code the message does not contain, a
    title or name whose words are not all in the message, more courses than
    one request holds, or a request missing what it needs.
    """
    try:
        document = answer_document(content)
    except ValueError:
        return _malformed("it was not valid JSON")
    if not isinstance(document, dict):
        return _malformed("it was not a JSON object")
    if any(key not in _FIELDS for key in document):
        return _rejected("it contained fields that are not allowed")
    raw_kind = document.get("intent")
    kinds = {kind.value: kind for kind in IntentKind}
    if raw_kind == "none":
        return None
    if not isinstance(raw_kind, str) or raw_kind not in kinds:
        return _malformed("it named no known request kind")
    kind = kinds[raw_kind]
    courses = _courses(document.get("courses", []), message)
    if isinstance(courses, _Rejected):
        return courses
    names: dict[str, str | None] = {}
    for field in ("minor", "experience"):
        value = _name(document.get(field), MAX_NAME_LENGTH)
        if isinstance(value, _Rejected):
            return value
        if value is not None and not _appears(value, message):
            return _rejected("it named something the message does not mention")
        names[field] = value
    minor, experience = names["minor"], names["experience"]
    if kind in COURSE_INTENTS:
        needs_course = kind is not IntentKind.REPORT_CREDIT
        if (needs_course and not courses) or minor or experience:
            return _rejected("it did not name the courses of the request")
        return Intent(kind=kind, interpreted_by=Interpreter.MODEL, courses=courses)
    if courses:
        return _rejected("it named courses for a request about no course")
    if kind in MINOR_INTENTS:
        if experience or (minor is None and kind is not IntentKind.REMOVE_MINOR):
            return _rejected("it did not name the minor")
        return Intent(kind=kind, interpreted_by=Interpreter.MODEL, minor=minor)
    if experience is None or minor:
        return _rejected("it did not name the experience")
    return Intent(kind=kind, interpreted_by=Interpreter.MODEL, experience=experience)


def _courses(raw: object, message: str) -> tuple[CourseMention, ...] | _Rejected:
    if not isinstance(raw, list):
        return _malformed("its courses were not a list")
    if len(raw) > MAX_BATCH_ITEMS:
        return _rejected(
            f"it listed more than {MAX_BATCH_ITEMS} courses for one request"
        )
    typed = code_candidates(message)
    mentions: list[CourseMention] = []
    for entry in raw:
        if not isinstance(entry, dict):
            return _malformed("a course was not an object")
        if any(key not in _COURSE_FIELDS for key in entry):
            return _rejected("it contained fields that are not allowed")
        code = _name(entry.get("code"), MAX_CODE_LENGTH)
        title = _name(entry.get("title"), MAX_NAME_LENGTH)
        if isinstance(code, _Rejected):
            return code
        if isinstance(title, _Rejected):
            return title
        if code is not None:
            found = code_candidates(code)
            if len(found) != 1 or found[0] not in typed:
                return _rejected("it named a course code the message does not contain")
            mentions.append(CourseMention(code=found[0]))
        elif title is not None:
            if not _appears(title, message):
                return _rejected("it named a course title the message does not contain")
            mentions.append(CourseMention(title=title))
    return tuple(mentions)


def _name(value: object, limit: int) -> str | _Rejected | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return _malformed("a name was not text")
    if _CONTROL.search(value) is not None:
        return _rejected("a name contained control characters")
    cleaned = " ".join(unicodedata.normalize("NFKC", value).split())
    if not cleaned:
        return None
    if len(cleaned) > limit:
        return _rejected("a name was too long")
    return cleaned


def _appears(value: str, message: str) -> bool:
    """Every word of ``value`` is a word of ``message`` (case-insensitively)."""
    words = _words(value)
    return bool(words) and words <= _words(message)


def _words(text: str) -> frozenset[str]:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return frozenset("".join(c if c.isalnum() else " " for c in folded).split())


def _malformed(because: str) -> _Rejected:
    return _Rejected(ModelReading.MALFORMED_OUTPUT, because)


def _rejected(because: str) -> _Rejected:
    return _Rejected(ModelReading.REJECTED_OUTPUT, because)
