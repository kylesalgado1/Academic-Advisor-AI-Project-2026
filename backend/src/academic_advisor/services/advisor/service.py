"""Verified facts for explanations, and validation of chat-request proposals.

:class:`AdvisorService` answers two read-only use cases:

* :meth:`AdvisorService.ground` turns a question into the verified facts and
  open questions an answer may use: the course's roadmap status and what its
  prerequisite evaluation says is missing, a previewed major switch or minor
  change, or general roadmap progress. Facts carry the source citations of
  the official statements behind them.
* :meth:`AdvisorService.propose` validates an interpreted chat request
  (completed course, planned starting course, experience, add a minor)
  against the same engines the roadmap uses and returns an uncommitted
  proposal: never a write. Confirming one is the job of the course-command
  and plan-change services, after explicit student confirmation.

Both reuse the public services (degree plan, course transitions) so the
answer always matches what the roadmap shows.
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Final

from academic_advisor.domain import (
    Applicability,
    ConflictError,
    CourseCode,
    CourseId,
    EligibilityEvidenceKind,
    InvalidInputError,
    NotFoundError,
    ProgramEdition,
    ProgramKind,
    ReviewStatus,
    SourceCitation,
    SourceCitationId,
    StudentId,
)
from academic_advisor.eligibility import EligibilityStatus
from academic_advisor.persistence import Database, UnitOfWork
from academic_advisor.roadmap import (
    CourseNode,
    DisplayStatus,
    RequirementLink,
    Verdict,
    decide_completion,
    decide_eligibility_evidence,
    decide_starting_course,
)
from academic_advisor.services.advisor.questions import (
    code_candidates,
    joined,
    match_titles,
    mentions_major,
    mentions_minor,
    mentions_switch,
    normalize_message,
)
from academic_advisor.services.advisor.views import (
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
    KnownCourse,
    OpenQuestion,
    ProposalCourse,
    ProposalItem,
    ProposalProgram,
    ProposalStatus,
    ProposedAction,
)
from academic_advisor.services.course_commands.commands import (
    CourseOperation,
    CourseReference,
)
from academic_advisor.services.course_commands.proposals import MAX_BATCH_ITEMS
from academic_advisor.services.course_commands.resolution import (
    CourseCandidate,
    resolve_course,
)
from academic_advisor.services.course_transitions import (
    CourseTransitionService,
    TransitionState,
    load_transition_state,
)
from academic_advisor.services.degree_plan import (
    AddMinor,
    ChangeMajor,
    ChangeMinor,
    CombinedPlan,
    CombinedPlanSnapshot,
    DegreePlanService,
    MinorOption,
    PlanChangePreview,
    RemoveMinor,
)
from academic_advisor.services.degree_plan.commands import row_id
from academic_advisor.services.degree_plan.commands import (
    student_id as checked_student,
)
from academic_advisor.services.evaluation import current_plan, evaluate_plan

MAX_FACTS: Final = 16
MAX_OPEN_QUESTIONS: Final = 8
MAX_SUBJECT_COURSES: Final = 2
_MAX_EXCERPT: Final = 300
_MAX_LIST: Final = 6
_APPLICABILITY: Final[Mapping[Applicability, str]] = {
    Applicability.COUNTS: "counts toward your plan (green)",
    Applicability.DOES_NOT_COUNT: "is completed but no requirement applies (orange)",
    Applicability.UNDETERMINED: "needs review",
}
_SUPPORT_LABELS: Final[Mapping[str, str]] = {
    "supported": "published and verified",
    "pending_review": "published, rules pending review",
    "unavailable": "not available to add",
}
_LOCKED_HELP: Final = (
    " A locked (red) course cannot be marked complete from the roadmap or chat. "
    "If you completed it earlier or elsewhere, add it to your history under "
    "'Edit starting point & history'."
)


class _Book:
    """Facts and open questions in order, each once, with stable keys."""

    def __init__(self) -> None:
        self._facts: list[
            tuple[FactKind, str, tuple[str, ...], tuple[SourceCitationId, ...]]
        ] = []
        self._open: list[tuple[str, str, tuple[str, ...]]] = []

    def fact(
        self,
        kind: FactKind,
        text: str,
        *,
        codes: Iterable[str] = (),
        cite: Iterable[SourceCitationId | None] = (),
    ) -> None:
        text = " ".join(text.split())
        if len(self._facts) >= MAX_FACTS or any(f[1] == text for f in self._facts):
            return
        citations = tuple(dict.fromkeys(c for c in cite if c is not None))
        self._facts.append((kind, text, tuple(dict.fromkeys(codes)), citations))

    def unknown(self, code: str, text: str, *, codes: Iterable[str] = ()) -> None:
        text = " ".join(text.split())
        if len(self._open) >= MAX_OPEN_QUESTIONS or any(
            o[1] == text for o in self._open
        ):
            return
        self._open.append((code, text, tuple(dict.fromkeys(codes))))

    def citation_ids(self) -> set[SourceCitationId]:
        return {c for fact in self._facts for c in fact[3]}

    def build(
        self, citations: Mapping[SourceCitationId, SourceCitation]
    ) -> tuple[tuple[AdvisorFact, ...], tuple[OpenQuestion, ...]]:
        facts = tuple(
            AdvisorFact(
                key=f"F{index}",
                kind=kind,
                text=text,
                course_codes=codes,
                citations=tuple(
                    _fact_citation(citations[c]) for c in cited if c in citations
                ),
            )
            for index, (kind, text, codes, cited) in enumerate(self._facts, start=1)
        )
        questions = tuple(
            OpenQuestion(key=f"U{index}", code=code, text=text, course_codes=codes)
            for index, (code, text, codes) in enumerate(self._open, start=1)
        )
        return facts, questions


def _fact_citation(citation: SourceCitation) -> FactCitation:
    excerpt = " ".join(citation.excerpt.split())
    if len(excerpt) > _MAX_EXCERPT:
        excerpt = excerpt[: _MAX_EXCERPT - 1].rstrip() + "…"
    return FactCitation(
        source_citation_id=citation.source_citation_id,
        url=citation.retrieval.final_url,
        stated_catalog_edition=citation.retrieval.stated_catalog_edition,
        excerpt=excerpt,
    )


def _known(
    nodes: Iterable[CourseNode], into: dict[str, KnownCourse] | None = None
) -> dict[str, KnownCourse]:
    known = {} if into is None else into
    for node in nodes:
        code = str(node.course_code)
        before = known.get(code)
        statuses = {node.status.value}
        completed = node.completed
        if before is not None:
            statuses |= before.statuses
            completed = completed or before.completed
        known[code] = KnownCourse(
            course_code=code, statuses=frozenset(statuses), completed=completed
        )
    return known


def _plan_text(plan: CombinedPlan) -> str:
    edition = plan.catalog_edition.label
    if plan.major is None:
        text = f"Your plan has no major selected yet (catalog year {edition})."
    else:
        text = f"Your plan: the {plan.major.title} major, catalog year {edition}"
        text += (
            f", with the {plan.minor.title}."
            if plan.minor is not None
            else ", no minor."
        )
    return f"{text} {plan.university.name}."


def _answer(facts: tuple[AdvisorFact, ...], questions: tuple[OpenQuestion, ...]) -> str:
    chosen = [fact.text for fact in facts[1:3]] or [fact.text for fact in facts[:1]]
    if questions:
        chosen.append(f"Not verified: {questions[0].text}")
    return " ".join(chosen)


def _link_text(link: RequirementLink) -> str:
    scope = link.scope.value.replace("_", " ")
    option = " (one of several options)" if link.alternative else ""
    return f"{link.title}{option} [{scope}]"


def _candidate(item: CourseCandidate) -> ProposalCourse:
    return ProposalCourse(
        course_id=item.course_id,
        course_code=str(item.course_code),
        title=item.titles[0] if item.titles else None,
        status=None if item.status is None else item.status.value,
        status_label=None if item.status is None else item.status.label,
    )


def _proposal_course(node: CourseNode) -> ProposalCourse:
    return ProposalCourse(
        course_id=node.course_id,
        course_code=str(node.course_code),
        title=node.title,
        status=node.status.value,
        status_label=node.label,
    )


class AdvisorService:
    """Read-only grounding for explanations and validation of chat proposals."""

    __slots__ = ("_courses", "_database", "_plans")

    def __init__(self, database: Database) -> None:
        if not isinstance(database, Database):
            raise TypeError(
                "database must be an academic_advisor.persistence.Database."
            )
        self._database = database
        self._plans = DegreePlanService(database)
        self._courses = CourseTransitionService(database)

    # -- explanations -------------------------------------------------------------

    def ground(
        self,
        student_id: StudentId,
        question: object,
        *,
        course_id: CourseId | None = None,
    ) -> Grounding:
        """The verified facts and open questions for one question."""
        student = checked_student(student_id)
        text = normalize_message(question)
        chosen = (
            None
            if course_id is None
            else CourseId(row_id(course_id, field="course_id"))
        )
        book = _Book()
        snapshot = self._snapshot(student)
        if snapshot is None:
            book.unknown(
                "catalog_year_required",
                "No catalog year is chosen yet, so nothing about your roadmap can be "
                "verified. Finish setting up your plan first.",
            )
            facts, questions = book.build({})
            return Grounding(
                student_id=student,
                progress_version=None,
                question=text,
                topic=AdvisorTopic.GENERAL,
                subjects=(),
                target_program=None,
                answer=_answer(facts, questions),
                facts=facts,
                open_questions=questions,
            )
        plan = snapshot.plan
        known = _known(snapshot.roadmap.nodes)
        subjects, majors, unknown = self._read_question(snapshot, text, chosen)
        book.fact(
            FactKind.PLAN,
            _plan_text(plan),
            cite=[
                None if plan.major is None else plan.major.provenance_id,
                None if plan.minor is None else plan.minor.provenance_id,
            ],
        )
        others = [
            m
            for m in majors
            if plan.major is None
            or m.program_edition_id != plan.major.program_edition_id
        ]
        topic = AdvisorTopic.GENERAL
        target: ProgramEdition | None = None
        if mentions_switch(text) and (
            mentions_major(text) or match_titles(text, [m.title for m in others])
        ):
            topic = AdvisorTopic.MAJOR_SWITCH
            target = self._switch_facts(
                book, student, snapshot, text, majors, others, known
            )
        elif mentions_minor(text):
            topic = AdvisorTopic.MINOR
            target = self._minor_facts(book, student, snapshot, text)
        elif subjects:
            topic = AdvisorTopic.COURSE
        for course, code in subjects[:MAX_SUBJECT_COURSES]:
            self._course_facts(book, student, course, code)
        for code in unknown[:MAX_SUBJECT_COURSES]:
            book.unknown(
                "course_not_published",
                f"{code} is not in the published catalog data of your university, so "
                "nothing about it can be verified yet; catalog quotes may mention it.",
                codes=(code,),
            )
        if topic is AdvisorTopic.GENERAL:
            self._general_facts(book, snapshot)
        facts, questions = self._finish(book)
        return Grounding(
            student_id=student,
            progress_version=snapshot.progress_version,
            question=text,
            topic=topic,
            subjects=tuple(code for _, code in subjects),
            target_program=None if target is None else target.title,
            answer=_answer(facts, questions),
            facts=facts,
            open_questions=questions,
            known_courses=known,
        )

    # -- proposals ----------------------------------------------------------------

    def propose(self, student_id: StudentId, intent: Intent) -> ProposedAction:
        """Validate an interpreted request; nothing is written or applied.

        A course request is checked course by course with the same pure
        rules the course-command service decides with, on the roadmap as
        shown; a minor request is previewed with the same plan-change
        preview as the minor selector. A proposal that can be confirmed
        carries the structured ``action`` to preview; experience and
        transfer or exam credit are never recorded from chat
        (``form_required``).
        """
        student = checked_student(student_id)
        if not isinstance(intent, Intent):
            raise InvalidInputError("intent must be an Intent.", field="intent")
        if intent.kind is IntentKind.RECORD_EXPERIENCE:
            return self._experience(intent)
        if intent.kind is IntentKind.REPORT_CREDIT:
            return self._credit(intent)
        snapshot = self._snapshot(student)
        if snapshot is None:
            return ProposedAction(
                intent=intent,
                status=ProposalStatus.REFUSED,
                summary="Nothing can be proposed yet.",
                message=(
                    "Choose a university and catalog year first; requests are checked "
                    "against your plan's published catalog."
                ),
            )
        if intent.kind is IntentKind.REMOVE_MINOR:
            return self._remove_minor(student, snapshot, intent)
        if intent.kind in MINOR_INTENTS:
            return self._minor_proposal(student, snapshot, intent)
        return self._course_proposal(student, snapshot, intent)

    # -- internals ----------------------------------------------------------------

    def _snapshot(self, student: StudentId) -> CombinedPlanSnapshot | None:
        try:
            return self._plans.get_combined_plan(student)
        except ConflictError as exc:
            if exc.code != "catalog_year_required":
                raise
            return None

    def _finish(
        self, book: _Book
    ) -> tuple[tuple[AdvisorFact, ...], tuple[OpenQuestion, ...]]:
        wanted = book.citation_ids()
        citations: Mapping[SourceCitationId, SourceCitation] = {}
        if wanted:
            with self._database.read() as unit:
                citations = unit.provenance.get_citations(wanted)
        return book.build(citations)

    def _read_question(
        self, snapshot: CombinedPlanSnapshot, text: str, chosen: CourseId | None
    ) -> tuple[list[tuple[CourseId, str]], list[ProgramEdition], list[str]]:
        """Catalog-confirmed courses, the year's majors, and unknown codes."""
        university = snapshot.plan.university.university_id
        subjects: list[tuple[CourseId, str]] = []
        unknown: list[str] = []
        with self._database.read() as unit:
            if chosen is not None:
                course = unit.catalog.get_course(chosen)
                if course.university_id != university:
                    raise InvalidInputError(
                        "The course belongs to another university than the plan's.",
                        field="course_id",
                        code="course_other_university",
                    )
                subjects.append((course.course_id, str(course.code)))
            for candidate in code_candidates(text):
                try:
                    code = CourseCode.parse(candidate)
                except InvalidInputError:
                    continue
                found = unit.catalog.find_course(university, code)
                if found is None:
                    unknown.append(str(code))
                elif all(found.course_id != c for c, _ in subjects):
                    subjects.append((found.course_id, str(found.code)))
            majors = [
                offering.program_edition
                for offering in unit.catalog.list_program_offerings(
                    snapshot.plan.catalog_edition.catalog_edition_id,
                    kind=ProgramKind.MAJOR,
                )
            ]
        return subjects, majors, unknown

    def _course_facts(
        self, book: _Book, student: StudentId, course: CourseId, code: str
    ) -> None:
        try:
            detail = self._courses.get_course(student, course)
        except NotFoundError:
            book.unknown(
                "course_not_on_roadmap",
                f"{code} is in the catalog but not on your current roadmap, so its "
                "status is not verified for your plan.",
                codes=(code,),
            )
            return
        node = detail.course.node
        named = f"{code} ({node.title})" if node.title else code
        book.fact(
            FactKind.COURSE_STATUS,
            f"{named} is shown as “{node.label}” on your roadmap. {node.message}",
            codes=(code,),
            cite=(node.provenance_id,),
        )
        if node.completed:
            self._completion_facts(book, node, code, detail.course.completion)
            return
        result = node.eligibility_result
        if result is None:
            book.unknown(
                "no_requisite_data",
                "Your plan's catalog data does not describe the prerequisites of "
                f"{code}.",
                codes=(code,),
            )
        else:
            if result.status is EligibilityStatus.BLOCKED:
                for missing in result.missing[:4]:
                    needed = [
                        str(n.course_code)
                        for n in missing.walk()
                        if n.course_code is not None
                    ]
                    book.fact(
                        FactKind.PREREQUISITE,
                        f"Not met for {code}: {missing.message}",
                        codes=(code, *needed),
                        cite=(result.provenance_id,),
                    )
            elif result.status is EligibilityStatus.ELIGIBLE:
                book.fact(
                    FactKind.PREREQUISITE,
                    f"Every prerequisite of {code} is met. {result.message}",
                    codes=(code,),
                    cite=(result.provenance_id,),
                )
                if result.relies_on_self_reported:
                    book.unknown(
                        "relies_on_self_reported",
                        f"Your eligibility for {code} relies on self-reported "
                        "coursework that has not been checked against an official "
                        "transcript.",
                        codes=(code,),
                    )
            else:
                book.unknown(
                    "eligibility_unknown",
                    f"Whether you may take {code} cannot be decided from verified "
                    f"rules: {result.message}",
                    codes=(code,),
                )
            if result.rule_source_text:
                quoted = " ".join(result.rule_source_text.split())
                if result.rule_review_status is ReviewStatus.VERIFIED:
                    book.fact(
                        FactKind.PREREQUISITE,
                        f"The published requisite text of {code} reads: “{quoted}”",
                        codes=(code,),
                        cite=(result.provenance_id,),
                    )
                else:
                    book.unknown(
                        "rule_not_verified",
                        f"The requisite text of {code} (“{quoted}”) has not been "
                        "verified, so it decides nothing yet.",
                        codes=(code,),
                    )
            partners = [
                str(n.course_code) for n in result.co_enrollment if n.course_code
            ]
            if partners:
                book.fact(
                    FactKind.PREREQUISITE,
                    f"{code} must be taken in the same term as {joined(partners)}.",
                    codes=(code, *partners),
                    cite=(result.provenance_id,),
                )
        listed = [link for link in node.links if link.listed and not link.excluded]
        if listed:
            book.fact(
                FactKind.REQUIREMENT,
                f"{code} is listed in: {joined(_link_text(link) for link in listed)}.",
                codes=(code,),
                cite=[link.provenance_id for link in listed[:_MAX_LIST]],
            )
        decision = detail.mark_completed
        help_text = _LOCKED_HELP if node.status is DisplayStatus.LOCKED else ""
        book.fact(
            FactKind.COURSE_STATUS,
            f"Marking {code} completed from the roadmap or chat: {decision.message}"
            f"{help_text}",
            codes=(code,),
        )

    def _completion_facts(
        self, book: _Book, node: CourseNode, code: str, completion: object
    ) -> None:
        label = getattr(completion, "label", None)
        if isinstance(label, str):
            book.fact(
                FactKind.COMPLETION,
                f"{code} is recorded as completed ({label}).",
                codes=(code,),
            )
        if node.self_reported:
            book.unknown(
                "self_reported",
                f"The completion of {code} is self-reported and has not been checked "
                "against an official transcript.",
                codes=(code,),
            )
        used = [link for link in node.links if link.use is not None]
        if node.applicability is Applicability.COUNTS and used:
            book.fact(
                FactKind.REQUIREMENT,
                f"{code} counts toward: {joined(_link_text(link) for link in used)}.",
                codes=(code,),
                cite=[link.provenance_id for link in used[:_MAX_LIST]],
            )
        elif node.applicability is Applicability.DOES_NOT_COUNT:
            book.fact(
                FactKind.REQUIREMENT,
                f"No requirement of your verified plan applies to {code}, so it is "
                "shown as completed but not counting (orange).",
                codes=(code,),
            )
        elif node.applicability is Applicability.UNDETERMINED:
            book.unknown(
                "applicability_needs_review",
                f"Whether {code} counts toward your plan needs review: {node.message}",
                codes=(code,),
            )

    def _switch_facts(
        self,
        book: _Book,
        student: StudentId,
        snapshot: CombinedPlanSnapshot,
        text: str,
        majors: list[ProgramEdition],
        others: list[ProgramEdition],
        known: dict[str, KnownCourse],
    ) -> ProgramEdition | None:
        current = snapshot.plan.major
        named = [majors[i] for i in match_titles(text, [m.title for m in majors])]
        targets = [m for m in named if m in others]
        if not targets and len(others) == 1 and (not named or named == [current]):
            targets = others
        if len(targets) != 1:
            if not others:
                book.unknown(
                    "no_other_major",
                    "No other major is published for your catalog year, so a switch "
                    "cannot be previewed.",
                )
            else:
                book.unknown(
                    "major_not_identified",
                    "Which major do you mean? Majors published for your catalog year: "
                    f"{joined(m.title for m in others)}.",
                )
            return None
        (target,) = targets
        preview = self._plans.preview_plan_change(
            student, ChangeMajor(program_edition_id=target.program_edition_id)
        )
        self._add_proposed_statuses(student, target, known)
        kept = preview.preserved
        origin = "your current major" if current is None else f"the {current.title}"
        book.fact(
            FactKind.PLAN_CHANGE,
            f"Switching from {origin} to the {target.title} keeps every record "
            f"unchanged: {kept.course_attempts} course records, "
            f"{kept.external_credits} transfer or exam credits, "
            f"{kept.eligibility_evidence} placement or permission records, "
            f"{kept.starting_courses} planned starting courses, and "
            f"{kept.experiences} experience entries. Coursework is never tied to a "
            "major.",
            cite=(target.provenance_id,),
        )
        for change in preview.course_changes[:8]:
            code = (
                "A completed course"
                if change.course_code is None
                else str(change.course_code)
            )
            book.fact(
                FactKind.PLAN_CHANGE,
                f"{code} {_APPLICABILITY[change.before]} now and "
                f"{_APPLICABILITY[change.after]} after the switch. {change.message}",
                codes=() if change.course_code is None else (str(change.course_code),),
            )
        if not preview.course_changes:
            book.fact(
                FactKind.PLAN_CHANGE,
                "None of your completed courses changes between counting and not "
                "counting with this switch.",
            )
        self._preview_facts(book, preview, target.title)
        return target

    def _add_proposed_statuses(
        self, student: StudentId, target: ProgramEdition, known: dict[str, KnownCourse]
    ) -> None:
        with self._database.read() as unit:
            plan, spec = current_plan(unit, student)
            proposed = replace(spec, major_program_edition_id=target.program_edition_id)
            roadmap = evaluate_plan(unit, student, plan, proposed).roadmap()
        _known(roadmap.nodes, known)

    def _preview_facts(
        self, book: _Book, preview: PlanChangePreview, title: str
    ) -> None:
        added = preview.requirements_added
        uncovered = preview.uncovered_requirements
        if added:
            book.fact(
                FactKind.REQUIREMENT,
                f"The {title} adds {len(added)} top-level requirements; "
                f"{len(uncovered)} of them are not yet met by your completed courses"
                + (f": {joined(r.title for r in uncovered)}." if uncovered else "."),
                cite=[r.provenance_id for r in (uncovered or added)[:_MAX_LIST]],
            )
        for issue in preview.conflicts:
            book.fact(
                FactKind.PLAN_CHANGE,
                f"This change cannot be applied as published: {issue.message}",
            )
        for issue in preview.unresolved:
            book.unknown("plan_needs_review", issue.message)
        for notice in preview.notices[:3]:
            book.fact(FactKind.PLAN_CHANGE, notice)

    def _minor_facts(
        self,
        book: _Book,
        student: StudentId,
        snapshot: CombinedPlanSnapshot,
        text: str,
    ) -> ProgramEdition | None:
        options = self._plans.list_minor_options(student)
        if not options:
            book.unknown(
                "no_minor_published", "No minor is published for your catalog year."
            )
            return None
        found = match_titles(text, [o.program_edition.title for o in options])
        if len(found) != 1:
            book.fact(
                FactKind.MINOR,
                "Minors published for your catalog year: "
                + joined(
                    f"{o.program_edition.title} "
                    f"({_SUPPORT_LABELS.get(o.support.support.value, 'see details')})"
                    for o in options
                )
                + ".",
                cite=[o.program_edition.provenance_id for o in options[:_MAX_LIST]],
            )
            if found:
                book.unknown(
                    "minor_not_identified",
                    "Which minor do you mean? Name it as the catalog does.",
                )
            return None
        option = options[found[0]]
        self._minor_option_facts(book, student, snapshot, option)
        return option.program_edition

    def _minor_option_facts(
        self,
        book: _Book,
        student: StudentId,
        snapshot: CombinedPlanSnapshot,
        option: MinorOption,
    ) -> PlanChangePreview | None:
        minor = option.program_edition
        support = option.support
        book.fact(
            FactKind.MINOR,
            f"The {minor.title} ({option.catalog_edition.label}) is "
            f"{_SUPPORT_LABELS.get(support.support.value, support.support.value)}.",
            cite=(minor.provenance_id,),
        )
        for line in support.guidance[:3]:
            book.fact(FactKind.MINOR, line)
        if not support.definitive_audit:
            book.unknown(
                "minor_rules_pending",
                f"The {minor.title}'s published rules are pending review, so progress "
                "toward it can only be shown as tentative.",
            )
        if option.selected:
            book.fact(
                FactKind.MINOR, f"The {minor.title} is already part of your plan."
            )
            return None
        if not option.selectable:
            reasons = [issue.message for issue in option.check.conflicts]
            book.fact(
                FactKind.MINOR,
                f"The {minor.title} cannot be added to your current plan"
                + (f": {' '.join(reasons)}" if reasons else "."),
            )
            return None
        current = snapshot.plan.minor
        change = (
            AddMinor(program_edition_id=minor.program_edition_id)
            if current is None
            else ChangeMinor(
                program_edition_id=minor.program_edition_id,
                replaces=current.program_edition_id,
            )
        )
        preview = self._plans.preview_plan_change(student, change)
        self._preview_facts(book, preview, minor.title)
        shared = [
            str(item.course_code)
            for item in preview.shared_credits
            if item.course_code is not None and len(item.counted_in) > 1
        ]
        if shared:
            book.fact(
                FactKind.MINOR,
                "Completed courses that would count in both the major and the minor "
                f"under a verified sharing policy: {joined(shared)}. Their units are "
                "counted once.",
                codes=shared,
            )
        return preview

    def _general_facts(self, book: _Book, snapshot: CombinedPlanSnapshot) -> None:
        nodes = snapshot.roadmap.nodes
        counts = Counter(node.status for node in nodes)
        book.fact(
            FactKind.PROGRESS,
            f"Your roadmap shows {counts[DisplayStatus.COUNTS]} completed courses that "
            f"count (green), {counts[DisplayStatus.NOT_APPLICABLE]} completed courses "
            "without an applicable requirement (orange), "
            f"{counts[DisplayStatus.AVAILABLE]} available courses (yellow), "
            f"{counts[DisplayStatus.LOCKED]} locked courses (red), and "
            f"{counts[DisplayStatus.NEEDS_REVIEW]} that need verification.",
        )
        ready = [
            str(node.course_code)
            for node in nodes
            if node.status is DisplayStatus.AVAILABLE and node.outstanding
        ]
        if ready:
            book.fact(
                FactKind.PROGRESS,
                "Courses you may take now that a requirement of your plan still needs: "
                f"{joined(ready)}.",
                codes=ready[:8],
            )
        for issue in snapshot.check.unresolved[:3]:
            book.unknown("plan_needs_review", issue.message)
        book.unknown(
            "question_not_specific",
            "The question names no course or program of your plan, so only general "
            "roadmap facts are verified; catalog quotes are context, not rules.",
        )

    # -- proposals ------------------------------------------------------------------

    def _experience(self, intent: Intent) -> ProposedAction:
        named = (intent.experience or "").strip()
        summary = (
            f"“{named}” experience without academic credit."
            if named
            else "Experience without academic credit."
        )
        return ProposedAction(
            intent=intent,
            status=ProposalStatus.FORM_REQUIRED,
            summary=summary,
            message=(
                "Experience never completes a course, satisfies a prerequisite, or "
                "counts toward a degree, so chat does not record it. If you want it "
                "kept with your history as context, add it under 'Edit starting "
                "point & history'."
            ),
            effects=(
                "No course status changes: experience is not academic credit.",
                "To start further along, tell me your planned starting course (for "
                "example 'I am starting at CSC 20'), or record a documented "
                "placement.",
            ),
        )

    def _credit(self, intent: Intent) -> ProposedAction:
        codes = [mention.text for mention in intent.courses if mention.text]
        return ProposedAction(
            intent=intent,
            status=ProposalStatus.FORM_REQUIRED,
            summary=(
                "Transfer, AP, IB, or exam credit"
                + (f" for {joined(codes)}." if codes else ".")
            ),
            message=(
                "Transfer and exam credit is recorded with its institution or exam "
                "in your academic history, where it stays a claim until it is "
                "verified. Chat never records it, and it is never recorded as a "
                "course you completed here."
            ),
            effects=(
                "Nothing is recorded from chat.",
                "In 'Edit starting point & history', add it as transfer or exam "
                "credit with the institution or exam, the term, and the course it "
                "is equivalent to.",
            ),
        )

    def _course_proposal(
        self, student: StudentId, snapshot: CombinedPlanSnapshot, intent: Intent
    ) -> ProposedAction:
        """Check every named course with the rules a node uses; nothing is written."""
        operation = _COURSE_OPERATIONS[intent.kind]
        verb = _COURSE_VERBS[intent.kind]
        mentions = intent.courses
        if not mentions or len(mentions) > MAX_BATCH_ITEMS:
            return ProposedAction(
                intent=intent,
                status=ProposalStatus.NEEDS_CLARIFICATION,
                summary=f"{verb}.",
                message=(
                    f"Name at most {MAX_BATCH_ITEMS} courses in one request."
                    if mentions
                    else "Which course do you mean? Name it by its course code, "
                    "for example 'CSC 15'."
                ),
                progress_version=snapshot.progress_version,
            )
        with self._database.read() as unit:
            state = load_transition_state(unit, student)
            checked: list[_CheckedCourse] = []
            for position, mention in enumerate(mentions, start=1):
                checked.append(
                    _check_course(
                        unit,
                        state,
                        intent.kind,
                        position,
                        mention,
                        seen={c.course_id for c in checked if c.course_id is not None},
                    )
                )
        items = tuple(item.item for item in checked)
        confirmable = [
            item
            for item in checked
            if item.item.status in {ProposalStatus.READY, ProposalStatus.TENTATIVE}
        ]
        action = (
            ChatAction(
                kind=ChatActionKind.COURSE_COMMANDS,
                operation=operation,
                courses=tuple(
                    item.reference for item in checked if item.reference is not None
                ),
            )
            if confirmable
            else None
        )
        subjects = [
            (item.course_id, item.item.reference)
            for item in checked
            if item.course_id is not None
        ]
        book = _Book()
        for course_id, code in subjects[:MAX_SUBJECT_COURSES]:
            self._course_facts(book, student, course_id, code)
        facts, questions = self._finish(book)
        if len(checked) == 1:
            single = checked[0]
            return ProposedAction(
                intent=intent,
                status=single.item.status,
                summary=single.summary,
                message=single.item.message,
                course=single.item.course,
                candidates=single.item.candidates,
                effects=single.effects if action is not None else (),
                facts=facts,
                open_questions=questions,
                progress_version=snapshot.progress_version,
                items=items,
                action=action,
            )
        counts = Counter(item.item.status for item in checked)
        statuses = [item.item.status for item in confirmable]
        status = (
            ProposalStatus.NEEDS_CLARIFICATION
            if not statuses and counts[ProposalStatus.NEEDS_CLARIFICATION]
            else ProposalStatus.REFUSED
            if not statuses
            else ProposalStatus.TENTATIVE
            if ProposalStatus.TENTATIVE in statuses
            else ProposalStatus.READY
        )
        named = [item.item.reference for item in checked]
        parts = [
            f"{len(confirmable)} of {len(checked)} can be {_PARTICIPLES[intent.kind]}"
        ]
        if counts[ProposalStatus.REFUSED]:
            parts.append(f"{counts[ProposalStatus.REFUSED]} cannot")
        if counts[ProposalStatus.NEEDS_CLARIFICATION]:
            parts.append(
                f"{counts[ProposalStatus.NEEDS_CLARIFICATION]} need you to say which "
                "course you mean"
            )
        effects: list[str] = [item.effects[0] for item in confirmable if item.effects]
        if action is not None:
            effects.append(
                "The changes are previewed together and applied together, or not "
                "at all."
            )
            effects.append("Nothing changes until you confirm.")
        return ProposedAction(
            intent=intent,
            status=status,
            summary=f"{verb}: {joined(named)}.",
            message="Of the courses you named, " + "; ".join(parts) + ".",
            effects=tuple(effects),
            facts=facts,
            open_questions=questions,
            progress_version=snapshot.progress_version,
            items=items,
            action=action,
        )

    def _minor_proposal(
        self, student: StudentId, snapshot: CombinedPlanSnapshot, intent: Intent
    ) -> ProposedAction:
        named = intent.minor or ""
        options = self._plans.list_minor_options(student)
        found = match_titles(
            f"{named} minor", [o.program_edition.title for o in options]
        )
        current = snapshot.plan.minor
        changing = intent.kind is IntentKind.CHANGE_MINOR and current is not None
        summary = "Change your minor." if changing else "Add a minor to your plan."
        if len(found) != 1:
            offered = joined(o.program_edition.title for o in options) or "none"
            return ProposedAction(
                intent=intent,
                status=ProposalStatus.NEEDS_CLARIFICATION,
                summary=summary,
                message=(
                    "Which minor do you mean? "
                    if found
                    else "No minor with that name is published for your catalog year. "
                )
                + f"Minors offered: {offered}.",
                progress_version=snapshot.progress_version,
            )
        option = options[found[0]]
        minor = option.program_edition
        program = ProposalProgram(
            program_edition_id=minor.program_edition_id,
            title=minor.title,
            kind=minor.kind.value,
        )
        summary = (
            f"Change your minor to the {minor.title}."
            if changing
            else f"Add the {minor.title} to your plan."
        )
        book = _Book()
        preview = self._minor_option_facts(book, student, snapshot, option)
        facts, questions = self._finish(book)
        status = ProposalStatus.READY
        if option.selected:
            status, message = (
                ProposalStatus.REFUSED,
                f"The {minor.title} is already part of your plan.",
            )
        elif current is not None and not changing:
            status = ProposalStatus.REFUSED
            message = (
                f"Your plan already has the {current.title}; a plan has at most one "
                "minor. Ask to change your minor instead, or use “Change minor” in "
                "the plan bar."
            )
        elif preview is None or not preview.can_apply:
            status = ProposalStatus.REFUSED
            reasons = [issue.message for issue in option.check.conflicts]
            if preview is not None:
                reasons += [
                    i.message for i in preview.conflicts if i.message not in reasons
                ]
            if not option.support.selectable:
                reasons += list(option.support.guidance[:1])
            message = f"The {minor.title} cannot be added to your current plan" + (
                f": {' '.join(reasons)}" if reasons else "."
            )
        elif not option.support.definitive_audit or preview.unresolved:
            status = ProposalStatus.TENTATIVE
            message = (
                f"The {minor.title} can be added, but some of its rules or sharing "
                "policies need review, so progress toward it is tentative."
            )
        else:
            message = (
                f"The {minor.title} can be added: its published rules are verified "
                "and the combination with your major is allowed."
            )
        effects: tuple[str, ...] = ()
        action: ChatAction | None = None
        if preview is not None and status is not ProposalStatus.REFUSED:
            replaced = (
                f"Replaces the {current.title}; "
                if changing and current is not None
                else "Adds it to your plan; "
            )
            effects = (
                f"{replaced}the {minor.title} ({option.catalog_edition.label}) "
                "becomes your minor and your coursework stays exactly as it is.",
                f"{len(preview.requirements_added)} minor requirements are added; "
                f"{len(preview.uncovered_requirements)} are not yet met.",
                "Course colors are recalculated across major, minor, general "
                "education, and electives; earned units are counted once.",
                "The minor can be changed or removed again later.",
                "Nothing changes until you confirm.",
            )
            change: AddMinor | ChangeMinor = (
                ChangeMinor(
                    program_edition_id=minor.program_edition_id,
                    replaces=current.program_edition_id,
                )
                if changing and current is not None
                else AddMinor(program_edition_id=minor.program_edition_id)
            )
            action = ChatAction(kind=ChatActionKind.PLAN_CHANGE, change=change)
        return ProposedAction(
            intent=intent,
            status=status,
            summary=summary,
            message=message,
            program=program,
            effects=effects,
            facts=facts,
            open_questions=questions,
            progress_version=snapshot.progress_version,
            action=action,
        )

    def _remove_minor(
        self, student: StudentId, snapshot: CombinedPlanSnapshot, intent: Intent
    ) -> ProposedAction:
        current = snapshot.plan.minor
        if current is None:
            return ProposedAction(
                intent=intent,
                status=ProposalStatus.REFUSED,
                summary="Remove your minor.",
                message="Your plan has no minor to remove.",
                progress_version=snapshot.progress_version,
            )
        program = ProposalProgram(
            program_edition_id=current.program_edition_id,
            title=current.title,
            kind=current.kind.value,
        )
        summary = f"Remove the {current.title} from your plan."
        if intent.minor and not match_titles(f"{intent.minor} minor", [current.title]):
            return ProposedAction(
                intent=intent,
                status=ProposalStatus.NEEDS_CLARIFICATION,
                summary=summary,
                message=(
                    f"Your minor is the {current.title}, which does not match the "
                    "minor you named. Ask again naming your current minor."
                ),
                program=program,
                progress_version=snapshot.progress_version,
            )
        change = RemoveMinor(program_edition_id=current.program_edition_id)
        preview = self._plans.preview_plan_change(student, change)
        book = _Book()
        book.fact(
            FactKind.MINOR,
            f"Your plan has the {current.title}.",
            cite=(current.provenance_id,),
        )
        self._preview_facts(book, preview, current.title)
        changed = [
            str(item.course_code)
            for item in preview.course_changes
            if item.course_code is not None
        ]
        if changed:
            book.fact(
                FactKind.PLAN_CHANGE,
                "Completed courses whose applicability would change: "
                f"{joined(changed)}.",
                codes=changed,
            )
        facts, questions = self._finish(book)
        return ProposedAction(
            intent=intent,
            status=ProposalStatus.READY,
            summary=summary,
            message=(
                f"The {current.title} can be removed; your coursework stays exactly "
                "as it is, and only what it counts toward is recalculated."
            ),
            program=program,
            effects=(
                f"{len(preview.requirements_removed)} minor requirements are removed "
                "from your plan.",
                "Courses that counted only toward the minor may then show as not "
                "applied or needing review; adding the minor again restores them.",
                "Nothing changes until you confirm.",
            ),
            facts=facts,
            open_questions=questions,
            progress_version=snapshot.progress_version,
            action=ChatAction(kind=ChatActionKind.PLAN_CHANGE, change=change),
        )


# ---------------------------------------------------------------------------
# Course requests: the same pure decisions the course-command service makes
# ---------------------------------------------------------------------------

_COURSE_OPERATIONS: Final[Mapping[IntentKind, CourseOperation]] = {
    IntentKind.MARK_COMPLETED: CourseOperation.MARK_COMPLETED,
    IntentKind.RECORD_PLANNED: CourseOperation.RECORD_PLANNED,
    IntentKind.RECORD_PLACEMENT: CourseOperation.ATTACH_PLACEMENT_EVIDENCE,
}
_COURSE_VERBS: Final[Mapping[IntentKind, str]] = {
    IntentKind.MARK_COMPLETED: "Record completed courses",
    IntentKind.RECORD_PLANNED: "Record a planned starting course",
    IntentKind.RECORD_PLACEMENT: "Record a placement",
}
_PARTICIPLES: Final[Mapping[IntentKind, str]] = {
    IntentKind.MARK_COMPLETED: "recorded as completed",
    IntentKind.RECORD_PLANNED: "recorded as a planned start",
    IntentKind.RECORD_PLACEMENT: "recorded as a placement",
}
_PLANNED_NOTE: Final = (
    " A planned starting course is not a completed course and not a placement: "
    "it changes no status on your roadmap."
)
_PLACEMENT_NOTE: Final = (
    " A placement is never credit: it can satisfy a prerequisite only where the "
    "course's published rule accepts a placement, and it stays labeled "
    "self-reported until it is verified."
)


@dataclass(frozen=True, slots=True)
class _CheckedCourse:
    """One named course, checked on the roadmap as shown."""

    item: ProposalItem
    summary: str
    effects: tuple[str, ...]
    #: How the confirmation flow names it (None: the mention is not usable).
    reference: CourseReference | None
    course_id: CourseId | None


def _check_course(
    unit: UnitOfWork,
    state: TransitionState,
    kind: IntentKind,
    position: int,
    mention: CourseMention,
    *,
    seen: set[CourseId],
) -> _CheckedCourse:
    text = mention.text
    try:
        reference = (
            CourseReference(code=CourseCode.parse(mention.code))
            if mention.code
            else CourseReference(title=mention.title)
        )
    except InvalidInputError:
        return _CheckedCourse(
            item=ProposalItem(
                position=position,
                reference=text,
                status=ProposalStatus.NEEDS_CLARIFICATION,
                message="Which course do you mean? Name it by its course code, for "
                "example 'CSC 15'.",
            ),
            summary=f"{_COURSE_VERBS[kind]}.",
            effects=(),
            reference=None,
            course_id=None,
        )
    resolution = resolve_course(unit, state, reference)
    found = resolution.course
    if found is None:
        return _CheckedCourse(
            item=ProposalItem(
                position=position,
                reference=text,
                status=ProposalStatus.NEEDS_CLARIFICATION,
                message=resolution.message,
                candidates=tuple(_candidate(c) for c in resolution.candidates),
            ),
            summary=f"{_COURSE_VERBS[kind]}.",
            effects=(),
            reference=reference,
            course_id=None,
        )
    code = found.course_code
    node = state.roadmap.find_node(found.course_id)
    course = _proposal_course(node) if node is not None else _candidate(found)
    by_id = CourseReference.of(found.course_id)
    if found.course_id in seen:
        return _CheckedCourse(
            item=ProposalItem(
                position=position,
                reference=str(code),
                status=ProposalStatus.REFUSED,
                message=f"{code} is named more than once; it is changed only once.",
                course=course,
            ),
            summary=f"{_COURSE_VERBS[kind]}.",
            effects=(),
            reference=by_id,
            course_id=found.course_id,
        )
    if kind is IntentKind.MARK_COMPLETED:
        decision = decide_completion(state.context, found.course_id, course_code=code)
        refused = decision.verdict is Verdict.REFUSED
        message = decision.message
        if refused and node is not None and node.status is DisplayStatus.LOCKED:
            message += _LOCKED_HELP
        summary = f"Record {code} as completed (self-reported)."
        partners = [str(c.course_code) for c in decision.corequisites]
        effects = [
            f"Adds a self-reported completion of {code}; it stays labeled "
            "self-reported until verified against an official transcript.",
            "Courses that need it are checked again; the roadmap shows any that "
            "become available.",
        ]
        if partners:
            effects.append(
                f"Same-term corequisites recorded together: {joined(partners)}."
            )
    elif kind is IntentKind.RECORD_PLANNED:
        record = decide_starting_course(
            state.context, found.course_id, course_code=code
        )
        refused = record.verdict is Verdict.REFUSED
        message = record.message + _PLANNED_NOTE
        summary = f"Record {code} as your planned starting course."
        effects = [
            f"Records {code} as your planned starting course for its subject.",
            "No course is marked completed and no prerequisite is satisfied.",
        ]
    else:
        record = decide_eligibility_evidence(
            state.context,
            found.course_id,
            kind=EligibilityEvidenceKind.PLACEMENT,
            course_code=code,
        )
        refused = record.verdict is Verdict.REFUSED
        message = record.message + _PLACEMENT_NOTE
        summary = f"Record a self-reported placement into {code}."
        effects = [
            f"Records a self-reported placement into {code}: never credit, and "
            "labeled self-reported until verified.",
            "No course is marked completed.",
        ]
    effects.append("Nothing changes until you confirm.")
    return _CheckedCourse(
        item=ProposalItem(
            position=position,
            reference=str(code),
            status=ProposalStatus.REFUSED if refused else ProposalStatus.READY,
            message=message,
            course=course,
        ),
        summary=summary,
        effects=() if refused else tuple(effects),
        reference=by_id,
        course_id=found.course_id,
    )
