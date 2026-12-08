"""Optional local explanations and chat-request proposals (Ollama only).

:class:`Advisor` answers one chat message:

* A request ("I completed CSC 15 and MATH 30", "I am starting at MATH 31",
  "I have Python experience", "Add a math minor") becomes an uncommitted
  :class:`~academic_advisor.services.advisor.ProposedAction`, validated by
  the deterministic services. The local chat model reads a statement first
  with a bounded JSON schema, checked by
  :func:`~academic_advisor.assistant.requests.interpret_request` (every
  course and name must appear in the message); the fixed phrase rules read
  explicit statements when the model is off, unavailable, or rejected.
  Nothing is ever applied here: a proposal's ``action`` goes to the same
  preview and confirmation services as a roadmap node or the minor
  selector, and only the student's confirmation changes anything.
* A question becomes an :class:`Explanation`: the verified facts and open
  questions from ``services.advisor``, cited catalog passages from the
  evidence retriever (within a passage and character budget), and, when the
  local chat model answers in time with statements that pass
  :func:`~academic_advisor.assistant.grounding.check_answer`, its wording.
  Otherwise ``narrative_status`` says why (off, unavailable, timeout, model
  missing, still loading, empty, malformed, uncited, ungrounded, or
  contradicting) and the verified facts stand alone.

The model never decides eligibility, completion, or what counts, never
writes anything, and is never a hosted service.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Protocol

from academic_advisor.assistant.grounding import (
    Statement,
    check_answer,
)
from academic_advisor.assistant.ollama import (
    ChatMessage,
    ChatReply,
    OllamaClient,
    OllamaError,
    OllamaErrorKind,
)
from academic_advisor.assistant.requests import Interpretation, interpret_request
from academic_advisor.assistant.retrieval import EvidenceRetriever
from academic_advisor.config import (
    DEFAULT_EXPLANATION_CHARACTERS,
    DEFAULT_EXPLANATION_PASSAGES,
    Settings,
)
from academic_advisor.domain import CourseId, StudentId
from academic_advisor.services.advisor import (
    AdvisorFact,
    AdvisorService,
    AdvisorTopic,
    Grounding,
    OpenQuestion,
    ProposedAction,
    normalize_message,
)
from academic_advisor.services.evidence import (
    EvidenceHit,
    EvidenceStatus,
    FallbackReason,
    Notice,
    RetrievalMode,
)

#: Passage text below this is not worth sending when the budget runs out.
_MIN_EXCERPT: Final = 200
ADVISOR_NOTICE: Final = Notice(
    code="advisor_decides_nothing",
    text=(
        "Verified facts come from the roadmap's deterministic checks of published "
        "catalog rules and your records. The optional local model only words an "
        "explanation from them and from the quoted catalog text; it decides "
        "nothing and changes nothing."
    ),
)
_SYSTEM_EXPLAIN: Final = (
    "You explain a student's degree roadmap. Use ONLY the JSON context: "
    '"facts" were verified by the roadmap\'s deterministic rules, "not_verified" '
    'lists open questions nobody has decided, and "quotes" are official catalog '
    "text that explains but never decides eligibility, completion, or what "
    "counts.\nRules:\n"
    "- Answer the question in at most 5 short statements of plain language.\n"
    '- Each statement lists the ids it relies on in "sources", for example '
    '["F2", "S1"]. Use only ids from the context.\n'
    "- Say that a course is available, eligible, locked, completed, or counts only "
    "when a fact (an F id) says so, and cite that fact.\n"
    "- When the context does not settle something, say it is not verified and "
    "cite the U id. Never guess. Never invent courses, grades, rules, or "
    "policies.\n"
    "- Do not tell the student that anything was changed.\n"
    "Reply with JSON only."
)
ANSWER_SCHEMA: Final[Mapping[str, object]] = {
    "type": "object",
    "properties": {
        "statements": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "sources": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["text", "sources"],
            },
        }
    },
    "required": ["statements"],
}


class ChatModel(Protocol):
    """A local chat model (Ollama by default; tests use stand-ins)."""

    @property
    def name(self) -> str: ...

    def complete(
        self, messages: Sequence[ChatMessage], *, schema: Mapping[str, object]
    ) -> ChatReply:
        """One answer; raises OllamaError when the model cannot answer."""
        ...


class OllamaChatModel:
    """The configured chat model on the local Ollama service."""

    def __init__(self, client: OllamaClient, model: str) -> None:
        self._client = client
        self._model = model

    @property
    def name(self) -> str:
        return self._model

    def complete(
        self, messages: Sequence[ChatMessage], *, schema: Mapping[str, object]
    ) -> ChatReply:
        return self._client.chat(self._model, messages, schema=schema)


class NarrativeStatus(StrEnum):
    """Whether the explanation includes the local model's checked wording."""

    #: The model's statements passed every check and are shown.
    CHECKED = "checked"
    #: Explanations are switched off (``ADVISOR_EXPLANATIONS=off``).
    OFF = "off"
    #: Nothing was verified to explain (for example no catalog year yet).
    SKIPPED = "skipped"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    MODEL_MISSING = "model_missing"
    #: The model was still loading (warmup); asking again usually works.
    MODEL_LOADING = "model_loading"
    SERVICE_ERROR = "service_error"
    EMPTY_OUTPUT = "empty_output"
    MALFORMED_OUTPUT = "malformed_output"
    INVALID_CITATION = "invalid_citation"
    UNCITED_STATEMENT = "uncited_statement"
    UNGROUNDED_CLAIM = "ungrounded_claim"
    CONTRADICTS_FACTS = "contradicts_facts"


_FAILURES: Final[Mapping[OllamaErrorKind, NarrativeStatus]] = {
    OllamaErrorKind.UNAVAILABLE: NarrativeStatus.UNAVAILABLE,
    OllamaErrorKind.TIMEOUT: NarrativeStatus.TIMEOUT,
    OllamaErrorKind.MODEL_MISSING: NarrativeStatus.MODEL_MISSING,
    OllamaErrorKind.HTTP_ERROR: NarrativeStatus.SERVICE_ERROR,
    OllamaErrorKind.INVALID_RESPONSE: NarrativeStatus.MALFORMED_OUTPUT,
    OllamaErrorKind.INVALID_REQUEST: NarrativeStatus.SERVICE_ERROR,
}
_REJECTED: Final = "The local model's wording was not shown: "
_MESSAGES: Final[Mapping[NarrativeStatus, str]] = {
    NarrativeStatus.CHECKED: (
        "Worded by the local model and checked: every statement cites the "
        "verified facts or quoted catalog text, and none contradicts a course "
        "status. Treat it as tentative; the verified facts decide."
    ),
    NarrativeStatus.OFF: (
        "Local explanations are switched off; showing verified facts and catalog "
        "quotes only."
    ),
    NarrativeStatus.SKIPPED: "Nothing verified to explain yet.",
    NarrativeStatus.UNAVAILABLE: (
        "The local model is not reachable (Ollama is not installed or not "
        "running); showing verified facts and catalog quotes only."
    ),
    NarrativeStatus.TIMEOUT: (
        "The local model did not answer in time (it may still be loading); "
        "showing verified facts and catalog quotes only. Try again shortly."
    ),
    NarrativeStatus.MODEL_MISSING: (
        "The local chat model is not installed in Ollama; showing verified facts "
        "and catalog quotes only."
    ),
    NarrativeStatus.MODEL_LOADING: (
        "The local model was still loading; showing verified facts and catalog "
        "quotes only. Ask again in a moment."
    ),
    NarrativeStatus.SERVICE_ERROR: (
        "Ollama reported an error; showing verified facts and catalog quotes only."
    ),
    NarrativeStatus.EMPTY_OUTPUT: _REJECTED + "it was empty.",
    NarrativeStatus.MALFORMED_OUTPUT: _REJECTED + "it was not in the expected form.",
    NarrativeStatus.INVALID_CITATION: (
        _REJECTED + "it cited sources that were not provided."
    ),
    NarrativeStatus.UNCITED_STATEMENT: (
        _REJECTED + "a statement was not backed by a verified fact."
    ),
    NarrativeStatus.UNGROUNDED_CLAIM: (
        _REJECTED + "it made a claim about a course outside your roadmap."
    ),
    NarrativeStatus.CONTRADICTS_FACTS: (
        _REJECTED + "it contradicted a verified course status."
    ),
}


def narrative_message(status: NarrativeStatus) -> str:
    return _MESSAGES[status]


@dataclass(frozen=True, slots=True, kw_only=True)
class ExplanationSource:
    """A retrieved catalog passage offered as evidence (``S1``, ``S2``, ...)."""

    key: str
    hit: EvidenceHit
    #: The passage text given to the model (within the character budget).
    excerpt: str

    @property
    def passage_key(self) -> str:
        return self.hit.passage_key

    @property
    def role(self) -> str:
        return self.hit.role.value

    @property
    def text(self) -> str:
        return self.hit.text

    @property
    def citation(self) -> object:
        return self.hit.citation


@dataclass(frozen=True, slots=True, kw_only=True)
class RetrievalSummary:
    status: EvidenceStatus
    mode: RetrievalMode
    fallback_reason: FallbackReason | None
    unanswered: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Explanation:
    """Verified facts, open questions, cited sources, and optional wording."""

    grounding: Grounding
    sources: tuple[ExplanationSource, ...]
    #: None when the retrieval budget is zero (no catalog quotes).
    retrieval: RetrievalSummary | None
    notices: tuple[Notice, ...]
    #: The model's checked statements (empty unless ``checked``).
    narrative: tuple[Statement, ...]
    narrative_status: NarrativeStatus
    narrative_message: str
    #: Why a model answer was rejected (empty when none was).
    narrative_problem: str
    #: The chat model asked, if one was.
    model: str | None

    @property
    def question(self) -> str:
        return self.grounding.question

    @property
    def topic(self) -> AdvisorTopic:
        return self.grounding.topic

    @property
    def subjects(self) -> tuple[str, ...]:
        return self.grounding.subjects

    @property
    def target_program(self) -> str | None:
        return self.grounding.target_program

    @property
    def answer(self) -> str:
        return self.grounding.answer

    @property
    def facts(self) -> tuple[AdvisorFact, ...]:
        return self.grounding.facts

    @property
    def open_questions(self) -> tuple[OpenQuestion, ...]:
        return self.grounding.open_questions

    @property
    def progress_version(self) -> int | None:
        return self.grounding.progress_version


class ReplyKind(StrEnum):
    EXPLANATION = "explanation"
    PROPOSAL = "proposal"


@dataclass(frozen=True, slots=True, kw_only=True)
class AdvisorReply:
    kind: ReplyKind
    #: The message as read (trimmed, single-spaced).
    message: str
    #: How the message was read (model, fixed rules, or neither) and why.
    interpretation: Interpretation
    explanation: Explanation | None = None
    proposal: ProposedAction | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Budget:
    """How much catalog text one explanation retrieves and sends."""

    passages: int = DEFAULT_EXPLANATION_PASSAGES
    characters: int = DEFAULT_EXPLANATION_CHARACTERS

    def __post_init__(self) -> None:
        if not 0 <= self.passages <= 20 or self.characters < 1:
            raise ValueError("Budget needs 0-20 passages and a positive size.")


def chat_model_from_settings(
    settings: Settings, *, client: OllamaClient | None = None
) -> OllamaChatModel | None:
    """The configured local chat model, or None when explanations are off."""
    if settings.explanations == "off":
        return None
    chosen = (
        OllamaClient(
            settings.ollama_base_url,
            timeout_seconds=settings.ollama_chat_timeout_seconds,
        )
        if client is None
        else client
    )
    return OllamaChatModel(chosen, settings.ollama_chat_model)


def budget_from_settings(settings: Settings) -> Budget:
    return Budget(
        passages=settings.explanation_passages,
        characters=settings.explanation_context_characters,
    )


def _appears(value: str, message: str) -> bool:
    words = value.casefold().split()
    folded = message.casefold()
    return bool(words) and all(word in folded for word in words)


class Advisor:
    """One chat message in, a checked explanation or an uncommitted proposal out."""

    def __init__(
        self,
        advisor: AdvisorService,
        retriever: EvidenceRetriever,
        chat: ChatModel | None,
        *,
        budget: Budget | None = None,
    ) -> None:
        self._advisor = advisor
        self._retriever = retriever
        self._chat = chat
        self._budget = Budget() if budget is None else budget

    def reply(
        self,
        student_id: StudentId,
        message: object,
        *,
        course_id: CourseId | None = None,
    ) -> AdvisorReply:
        text = normalize_message(message)
        reading = self.interpret(text)
        if reading.intent is not None:
            return AdvisorReply(
                kind=ReplyKind.PROPOSAL,
                message=text,
                interpretation=reading,
                proposal=self._advisor.propose(student_id, reading.intent),
            )
        return AdvisorReply(
            kind=ReplyKind.EXPLANATION,
            message=text,
            interpretation=reading,
            explanation=self.explain(
                student_id, text, course_id=course_id, failure=reading.failure
            ),
        )

    def interpret(self, text: str) -> Interpretation:
        """Read a statement as a request: the local model first, then the rules.

        Questions are never requests. The model's failure, if asking it
        failed, is kept so an explanation does not wait for it twice.
        """
        return interpret_request(self._chat, text)

    def explain(
        self,
        student_id: StudentId,
        question: object,
        *,
        course_id: CourseId | None = None,
        failure: OllamaError | None = None,
    ) -> Explanation:
        grounding = self._advisor.ground(student_id, question, course_id=course_id)
        sources, retrieval, notices = self._retrieve(student_id, grounding)
        model = None if self._chat is None else self._chat.name
        status, statements, problem = self._narrate(grounding, sources, failure)
        return Explanation(
            grounding=grounding,
            sources=sources,
            retrieval=retrieval,
            notices=(*notices, ADVISOR_NOTICE),
            narrative=statements,
            narrative_status=status,
            narrative_message=narrative_message(status),
            narrative_problem=problem,
            model=model,
        )

    # -- internals ----------------------------------------------------------------

    def _retrieve(
        self, student_id: StudentId, grounding: Grounding
    ) -> tuple[
        tuple[ExplanationSource, ...], RetrievalSummary | None, tuple[Notice, ...]
    ]:
        if self._budget.passages == 0 or grounding.progress_version is None:
            return (), None, ()
        search = self._retriever.search_for_student(
            student_id, grounding.question, limit=self._budget.passages
        )
        remaining = self._budget.characters
        sources: list[ExplanationSource] = []
        for hit in search.hits:
            if remaining < _MIN_EXCERPT and sources:
                break
            excerpt = hit.text[:remaining] if len(hit.text) > remaining else hit.text
            remaining -= len(excerpt)
            sources.append(
                ExplanationSource(key=f"S{len(sources) + 1}", hit=hit, excerpt=excerpt)
            )
        summary = RetrievalSummary(
            status=search.status,
            mode=search.mode,
            fallback_reason=search.fallback_reason,
            unanswered=search.unanswered,
        )
        return tuple(sources), summary, search.notices

    def _narrate(
        self,
        grounding: Grounding,
        sources: tuple[ExplanationSource, ...],
        failure: OllamaError | None,
    ) -> tuple[NarrativeStatus, tuple[Statement, ...], str]:
        if self._chat is None:
            return NarrativeStatus.OFF, (), ""
        if grounding.progress_version is None or not grounding.facts:
            return NarrativeStatus.SKIPPED, (), ""
        if failure is not None:
            return _FAILURES[failure.kind], (), ""
        context = {
            "question": grounding.question,
            "facts": [{"id": f.key, "text": f.text} for f in grounding.facts],
            "not_verified": [
                {"id": q.key, "text": q.text} for q in grounding.open_questions
            ],
            "quotes": [
                {
                    "id": s.key,
                    "page": s.hit.citation.page_heading,
                    "edition": s.hit.citation.stated_catalog_edition,
                    "text": s.excerpt,
                }
                for s in sources
            ],
        }
        try:
            reply = self._chat.complete(
                [
                    ChatMessage(role="system", content=_SYSTEM_EXPLAIN),
                    ChatMessage(
                        role="user", content=json.dumps(context, ensure_ascii=False)
                    ),
                ],
                schema=ANSWER_SCHEMA,
            )
        except OllamaError as exc:
            return _FAILURES[exc.kind], (), ""
        if reply.loading and not reply.content.strip():
            return NarrativeStatus.MODEL_LOADING, (), ""
        result = check_answer(
            reply.content,
            fact_keys=grounding.fact_keys(),
            open_keys=grounding.open_keys(),
            source_keys={s.key for s in sources},
            known=grounding.known_courses,
            subjects=grounding.subjects,
        )
        if result.problem is not None:
            return NarrativeStatus(result.problem.value), (), result.detail
        return NarrativeStatus.CHECKED, result.statements, ""
