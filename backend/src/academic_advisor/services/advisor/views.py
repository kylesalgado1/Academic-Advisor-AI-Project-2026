"""What the advisor grounding returns: verified facts, open questions, proposals.

Everything here is computed by deterministic code from the roadmap, the
prerequisite evaluation, the degree audit, and plan previews. A fact is a
statement those engines verified, with the source citations of the official
catalog statements behind it; an open question is something they cannot
decide (missing or unreviewed rules, self-reported records, policies that
need review). A language model may later word an explanation from them, but
it never adds facts, and nothing here is written to the database.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from academic_advisor.domain import (
    CourseId,
    ProgramEditionId,
    SourceCitationId,
    StudentId,
)
from academic_advisor.services.course_commands.commands import (
    CourseOperation,
    CourseReference,
)
from academic_advisor.services.degree_plan.commands import MinorChangeCommand


class AdvisorTopic(StrEnum):
    """What a question is about, decided by deterministic rules."""

    #: A course named by its code (or chosen on the roadmap).
    COURSE = "course"
    #: Switching the major to another program of the catalog year.
    MAJOR_SWITCH = "major_switch"
    #: Adding, changing, or understanding a minor.
    MINOR = "minor"
    #: Anything else: the plan as a whole.
    GENERAL = "general"


class FactKind(StrEnum):
    PLAN = "plan"
    COURSE_STATUS = "course_status"
    PREREQUISITE = "prerequisite"
    COMPLETION = "completion"
    REQUIREMENT = "requirement"
    PLAN_CHANGE = "plan_change"
    MINOR = "minor"
    PROGRESS = "progress"


@dataclass(frozen=True, slots=True, kw_only=True)
class FactCitation:
    """The official catalog statement behind a fact (a stored source citation)."""

    source_citation_id: SourceCitationId
    url: str
    #: The catalog edition exactly as the page states it, if it does.
    stated_catalog_edition: str | None
    #: The exact official text the citation quotes (shortened for display).
    excerpt: str


@dataclass(frozen=True, slots=True, kw_only=True)
class AdvisorFact:
    """A statement verified by the deterministic engines."""

    #: ``F1``, ``F2``, ... (stable within one answer).
    key: str
    kind: FactKind
    text: str
    #: Course codes the fact is about, as the catalog writes them.
    course_codes: tuple[str, ...] = ()
    citations: tuple[FactCitation, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class OpenQuestion:
    """Something the verified rules and records cannot decide."""

    #: ``U1``, ``U2``, ...
    key: str
    code: str
    text: str
    course_codes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class KnownCourse:
    """A course's deterministic states, used to check worded explanations.

    ``statuses`` holds the roadmap display status codes the course has under
    the current plan and, for a previewed plan change, under the proposed
    plan; ``completed`` whether the student has a completion of it.
    """

    course_code: str
    statuses: frozenset[str]
    completed: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class Grounding:
    """The verified basis of one answer; nothing is written to compute it."""

    student_id: StudentId
    #: The student's progress version the facts were computed at (None when
    #: the student has no catalog year yet).
    progress_version: int | None
    #: The question as analyzed (trimmed, single-spaced).
    question: str
    topic: AdvisorTopic
    #: Courses the question is about, by code.
    subjects: tuple[str, ...]
    #: The program a switch or minor question names (its title), if any.
    target_program: str | None
    #: A one-paragraph answer made only of verified facts.
    answer: str
    facts: tuple[AdvisorFact, ...]
    open_questions: tuple[OpenQuestion, ...]
    #: Every roadmap course (current plan, and the proposed plan of a
    #: previewed change) by course code.
    known_courses: Mapping[str, KnownCourse] = field(default_factory=dict)

    def fact_keys(self) -> frozenset[str]:
        return frozenset(fact.key for fact in self.facts)

    def open_keys(self) -> frozenset[str]:
        return frozenset(item.key for item in self.open_questions)


class IntentKind(StrEnum):
    """Chat requests the advisor can turn into an uncommitted proposal."""

    #: "I completed CSC 15 and MATH 30": self-reported completions of
    #: available courses.
    MARK_COMPLETED = "mark_completed"
    #: "I am starting at MATH 31": a planned starting course (never credit).
    RECORD_PLANNED = "record_planned"
    #: "I placed into MATH 31": a self-reported placement (never credit; it
    #: can satisfy a prerequisite only where the course's own rule allows).
    RECORD_PLACEMENT = "record_placement"
    #: "I have Python experience": experience without academic credit.
    RECORD_EXPERIENCE = "record_experience"
    #: "I have AP credit for CSC 15": transfer, AP, IB, or exam credit, which
    #: is recorded with its institution or exam in the history form only.
    REPORT_CREDIT = "report_credit"
    #: "Add a math minor": add a minor to the plan.
    ADD_MINOR = "add_minor"
    #: "Change my minor to statistics": replace the selected minor.
    CHANGE_MINOR = "change_minor"
    #: "Remove my minor": remove the selected minor.
    REMOVE_MINOR = "remove_minor"


#: Requests about courses (each names one or more courses).
COURSE_INTENTS: frozenset[IntentKind] = frozenset(
    {
        IntentKind.MARK_COMPLETED,
        IntentKind.RECORD_PLANNED,
        IntentKind.RECORD_PLACEMENT,
        IntentKind.REPORT_CREDIT,
    }
)
#: Requests about the optional minor.
MINOR_INTENTS: frozenset[IntentKind] = frozenset(
    {IntentKind.ADD_MINOR, IntentKind.CHANGE_MINOR, IntentKind.REMOVE_MINOR}
)


class Interpreter(StrEnum):
    """Who read the request: fixed phrase rules, or the local model."""

    RULES = "rules"
    MODEL = "model"


@dataclass(frozen=True, slots=True, kw_only=True)
class CourseMention:
    """A course as the message names it: a code (normalized) or a title."""

    code: str | None = None
    title: str | None = None

    @property
    def text(self) -> str:
        """The mention as shown back to the student."""
        return self.code or self.title or ""


@dataclass(frozen=True, slots=True, kw_only=True)
class Intent:
    """A request as interpreted, before any validation.

    Nothing here is trusted: course mentions are resolved only against the
    published catalog, and a model's interpretation is kept only when every
    name it extracted appears in the message.
    """

    kind: IntentKind
    interpreted_by: Interpreter
    #: The courses named, in message order (course requests only).
    courses: tuple[CourseMention, ...] = ()
    #: The minor as the student named it ("math").
    minor: str | None = None
    #: The experience as the student named it ("Python").
    experience: str | None = None

    @property
    def course_code(self) -> str | None:
        """The first course's code (single-course requests)."""
        return self.courses[0].code if self.courses else None

    @property
    def course_title(self) -> str | None:
        """The first course's title (single-course requests)."""
        return self.courses[0].title if self.courses else None


class ProposalStatus(StrEnum):
    #: Validated by the deterministic rules; it still needs the student's
    #: explicit confirmation before anything changes.
    READY = "ready"
    #: Allowed, but the rules behind it are pending review: tentative.
    TENTATIVE = "tentative"
    #: The course or minor could not be identified exactly; ask which.
    NEEDS_CLARIFICATION = "needs_clarification"
    #: The deterministic rules refuse it (for example a locked course).
    REFUSED = "refused"
    #: Chat never records it: it belongs in the academic history form (for
    #: example experience, or transfer and exam credit with its source).
    FORM_REQUIRED = "form_required"


class ChatActionKind(StrEnum):
    """Which confirmation flow a chat proposal goes through."""

    #: The course-command preview and confirmation (the same as a node).
    COURSE_COMMANDS = "course_commands"
    #: The plan-change preview and confirmation (the same as the minor selector).
    PLAN_CHANGE = "plan_change"


@dataclass(frozen=True, slots=True, kw_only=True)
class ChatAction:
    """What a proposal asks the confirmation flow to preview: ids and codes only.

    It is never applied as is. The client sends it to the same preview
    endpoints a roadmap node or the minor selector use, the server resolves
    and decides it again on current data, and only the student's explicit
    confirmation of that preview changes anything.
    """

    kind: ChatActionKind
    #: The course operation (course commands only).
    operation: CourseOperation | None = None
    #: The courses in request order: a resolved course by id, otherwise the
    #: code or title to clarify (course commands only).
    courses: tuple[CourseReference, ...] = ()
    #: The plan change (plan changes only).
    change: MinorChangeCommand | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ProposalCourse:
    course_id: CourseId
    course_code: str
    title: str | None
    #: Its roadmap status code and label (None when it is not on the roadmap).
    status: str | None
    status_label: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ProposalItem:
    """One course of a request, as validated on the roadmap as shown."""

    #: 1-based position in the request.
    position: int
    #: The course as the request named it (a normalized code or a title).
    reference: str
    status: ProposalStatus
    message: str
    course: "ProposalCourse | None" = None
    #: Courses to choose from when the reference was ambiguous or unknown.
    candidates: tuple["ProposalCourse", ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class ProposalProgram:
    program_edition_id: ProgramEditionId
    title: str
    kind: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ProposedAction:
    """A chat request turned into a proposal. It is never applied here.

    ``committed`` is always False: confirming a proposal goes through the
    same preview and confirmation services as the roadmap, and only after
    the student explicitly confirms it.
    """

    intent: Intent
    status: ProposalStatus
    #: What would be done, in plain words.
    summary: str
    #: Why the status is what it is (deterministic wording).
    message: str
    course: ProposalCourse | None = None
    #: Courses to choose from when the reference was ambiguous or unknown.
    candidates: tuple[ProposalCourse, ...] = ()
    program: ProposalProgram | None = None
    #: What confirming would and would not change.
    effects: tuple[str, ...] = ()
    #: Verified facts and open questions behind the validation.
    facts: tuple[AdvisorFact, ...] = ()
    open_questions: tuple[OpenQuestion, ...] = ()
    #: The student's progress version the proposal was validated at.
    progress_version: int | None = None
    #: Every course of a course request, in request order.
    items: tuple[ProposalItem, ...] = ()
    #: What the confirmation flow previews (None: nothing to confirm in chat).
    action: ChatAction | None = None
    committed: bool = False
    requires_confirmation: bool = True
