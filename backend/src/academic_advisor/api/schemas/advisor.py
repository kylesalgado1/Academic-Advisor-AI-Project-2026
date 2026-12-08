"""Advisor schemas: verified facts, open questions, cited sources, proposals.

An explanation separates what the deterministic engines verified (``facts``,
each with the official citations behind it) from what nobody has decided
(``open_questions``), lists the retrieved catalog passages it may cite
(``sources``, ids ``S1``...), and includes the local model's wording only
when every statement passed the citation and status checks
(``narrative_status`` = ``checked``). A proposal is never applied:
``committed`` is always false and confirmation is a separate, explicit step:
its ``action`` is sent to the course-command batch preview (the same
service as a roadmap node) or the plan-change preview (the same service as
the minor selector), and only the student's confirmation of that preview
changes anything. ``interpretation`` says who read the request (the local
model or the fixed rules) and why the other reader was not used.
"""

from typing import Annotated

from pydantic import Field, StrictStr

from academic_advisor.api.schemas.base import (
    CourseCodeText,
    Id,
    RequestModel,
    ResponseModel,
)
from academic_advisor.api.schemas.evidence import EvidenceCitationModel, NoticeModel
from academic_advisor.api.schemas.plans import PlanChangeEcho
from academic_advisor.assistant import ModelReading, NarrativeStatus, ReplyKind
from academic_advisor.services.advisor import (
    MAX_MESSAGE_LENGTH,
    AdvisorTopic,
    ChatActionKind,
    FactKind,
    IntentKind,
    Interpreter,
    ProposalStatus,
)
from academic_advisor.services.course_commands import CourseOperation
from academic_advisor.services.evidence import (
    EvidenceStatus,
    FallbackReason,
    RetrievalMode,
    ScopeRole,
)


class AdvisorMessageRequest(RequestModel):
    """A question or a request typed in the advisor pane."""

    message: Annotated[StrictStr, Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)]
    #: The course selected on the roadmap, if the question is about it.
    course_id: Id | None = None


class FactCitationModel(ResponseModel):
    source_citation_id: int
    url: str = Field(description="The official page the statement comes from.")
    stated_catalog_edition: str | None
    excerpt: str = Field(description="The official text the citation quotes.")


class AdvisorFactModel(ResponseModel):
    key: str = Field(description="F1, F2, ...: cited by the model's statements.")
    kind: FactKind
    text: str
    course_codes: list[str]
    citations: list[FactCitationModel]


class OpenQuestionModel(ResponseModel):
    key: str = Field(description="U1, U2, ...")
    code: str
    text: str
    course_codes: list[str]


class ExplanationSourceModel(ResponseModel):
    key: str = Field(description="S1, S2, ...: a retrieved catalog passage.")
    passage_key: str
    role: ScopeRole
    text: str
    citation: EvidenceCitationModel


class RetrievalSummaryModel(ResponseModel):
    status: EvidenceStatus
    mode: RetrievalMode
    fallback_reason: FallbackReason | None
    unanswered: str | None


class StatementModel(ResponseModel):
    text: str
    sources: list[str]


class ExplanationModel(ResponseModel):
    question: str
    topic: AdvisorTopic
    subjects: list[str] = Field(description="Course codes the question is about.")
    target_program: str | None
    answer: str = Field(description="A short answer made only of verified facts.")
    facts: list[AdvisorFactModel]
    open_questions: list[OpenQuestionModel]
    sources: list[ExplanationSourceModel]
    retrieval: RetrievalSummaryModel | None
    notices: list[NoticeModel]
    narrative: list[StatementModel]
    narrative_status: NarrativeStatus
    narrative_message: str
    narrative_problem: str
    model: str | None
    progress_version: int | None


class CourseMentionModel(ResponseModel):
    """A course as the message names it (a normalized code, or a title)."""

    code: str | None
    title: str | None


class IntentModel(ResponseModel):
    kind: IntentKind
    interpreted_by: Interpreter
    #: The first course named (single-course requests).
    course_code: str | None
    course_title: str | None
    #: Every course named, in message order.
    courses: list[CourseMentionModel]
    minor: str | None
    experience: str | None


class ProposalCourseModel(ResponseModel):
    course_id: int
    course_code: str
    title: str | None
    status: str | None
    status_label: str | None


class ProposalItemModel(ResponseModel):
    """One course of a request, checked on the roadmap as shown."""

    position: int
    #: The course as the request named it (a normalized code or a title).
    reference: str
    status: ProposalStatus
    message: str
    course: ProposalCourseModel | None
    candidates: list[ProposalCourseModel]


class ChatCourseModel(ResponseModel):
    """A course of a chat action: an official id, or what to clarify."""

    course_id: int | None
    code: CourseCodeText | None
    title: str | None


class ChatActionModel(ResponseModel):
    """What to preview: never applied as is, and decided again by the server."""

    kind: ChatActionKind
    #: Course commands: the operation for every course.
    operation: CourseOperation | None
    #: Course commands: the courses in request order.
    courses: list[ChatCourseModel]
    #: Plan change: adding, changing, or removing the minor.
    change: PlanChangeEcho | None


class ProposalProgramModel(ResponseModel):
    program_edition_id: int
    title: str
    kind: str


class ProposalModel(ResponseModel):
    """A validated, uncommitted proposal; nothing has been changed."""

    intent: IntentModel
    status: ProposalStatus
    summary: str
    message: str
    course: ProposalCourseModel | None
    candidates: list[ProposalCourseModel]
    program: ProposalProgramModel | None
    effects: list[str]
    facts: list[AdvisorFactModel]
    open_questions: list[OpenQuestionModel]
    progress_version: int | None
    #: Every course of a course request, in request order.
    items: list[ProposalItemModel]
    #: What the confirmation flow previews (None: nothing to confirm in chat).
    action: ChatActionModel | None
    committed: bool = Field(description="Always false: proposals are never applied.")
    requires_confirmation: bool


class InterpretationModel(ResponseModel):
    """Who read the message as a request, and why the other reader was not used."""

    #: ``model`` (the local model's checked reading), ``rules`` (the fixed
    #: phrase rules), or None (no request).
    reader: Interpreter | None
    #: What became of the local model's reading.
    model: ModelReading
    #: A plain-language note to show with the reply.
    note: str | None
    #: Why the model's reading was rejected (empty unless it was).
    rejected_because: str


class AdvisorReplyResponse(ResponseModel):
    """An explanation of a question, or a proposal for a request."""

    kind: ReplyKind
    message: str
    interpretation: InterpretationModel
    explanation: ExplanationModel | None
    proposal: ProposalModel | None
