"""Degree-plan service with an optional minor, over the real database.

The catalog is SYNTHETIC (no Sacramento State data): ``SYN`` stands in for
a computing major, ``SYNH`` for a health major, ``SYNM`` for a mathematics
minor (``SYNM 30``/``SYNM 31`` only mirror the shape of MATH 30/MATH 31),
``SYNG`` for general education and graduation, ``SYNE`` for an elective.

Catalog year 2091 (published)::

    computing major    all of SYN 20, SYNM 30
    health major       all of SYNH 10
    math minor         all of SYNM 30, SYNM 31; choose 1 of SYNM 40, SYNM 41
    stats minor        all of SYNM 40
    pending minor      all of SYNM 31 (set and group pending review)
    empty minor        published without requirement rules
    general education  all of SYNG 1        graduation  all of SYNG 2
    requisites         SYN 20 <- SYN 10; SYNM 31 <- SYNM 30; SYNM 40 <- SYN 20;
                       SYNM 41 <- SYNM 40; none for SYN 10, SYNM 30, SYNG 1, SYNG 2

Catalog year 2092 (published) has another edition of the math minor; 2093
is a draft. The student follows 2091 with the computing major and completed
SYN 10, SYN 20, SYNM 30, SYNM 31, SYNG 1, and SYNE 1.
"""

import unittest
from typing import Final

from academic_advisor.audit import PlanIssueCode, UseKind
from academic_advisor.domain import (
    Applicability,
    AttemptOutcome,
    CatalogEditionId,
    ConflictError,
    CourseCode,
    CourseId,
    EligibilityEvidenceKind,
    Grade,
    InvalidInputError,
    MinorSupport,
    NewCourseAttempt,
    NewEligibilityEvidence,
    NewExperience,
    NotFoundError,
    PlanChangeKind,
    PlanChangeOrigin,
    ProgramEditionId,
    RequirementResultStatus,
    RequirementScope,
    SelectionRole,
    StaleVersionError,
    StudentId,
    Term,
    TermSeason,
    UniversityId,
)
from academic_advisor.persistence import Database
from academic_advisor.roadmap import DisplayStatus, RoadmapFilter
from academic_advisor.services.degree_plan import (
    AddMinor,
    ChangeMajor,
    ChangeMinor,
    DegreePlanService,
    PlanChangeCommand,
    PlanChangeOutcome,
    PlanChangePreview,
    PlanConflictError,
    RemoveMinor,
)
from tests.repository_fixtures import (
    FORM,
    ONBOARDING_PLAN,
    PROFILE,
    TRANSCRIPT_TABLES,
    Clock,
    present,
)
from tests.synthetic_catalog import (
    SyntheticCatalog,
    migrated_database,
    rows,
    stored_tables,
)

COUNTS = Applicability.COUNTS
NOT = Applicability.DOES_NOT_COUNT
UNKNOWN = Applicability.UNDETERMINED
SAT = RequirementResultStatus.SATISFIED
UND = RequirementResultStatus.UNDETERMINED
UNMET = RequirementResultStatus.NOT_SATISFIED
MAJOR = RequirementScope.MAJOR
MINOR = RequirementScope.MINOR
GE = RequirementScope.GENERAL_EDUCATION
GRADUATION = RequirementScope.GRADUATION
COURSES: Final = (
    "SYN 10",
    "SYN 20",
    "SYNH 10",
    "SYNM 30",
    "SYNM 31",
    "SYNM 40",
    "SYNM 41",
    "SYNG 1",
    "SYNG 2",
    "SYNE 1",
)
COMPLETED: Final = ("SYN 10", "SYN 20", "SYNM 30", "SYNM 31", "SYNG 1", "SYNE 1")
STATE_TABLES: Final = (
    *TRANSCRIPT_TABLES,
    "student",
    "student_plan",
    "student_program_selection",
    "plan_change",
    "audit_run",
    "audit_course_result",
    "requirement_allocation",
)


class MinorPlanTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.connection = migrated_database()
        self.addCleanup(self.connection.close)
        self.catalog = SyntheticCatalog(self.connection, key="minor-plan-synthetic")
        self.university = UniversityId(self.catalog.university_id)
        self.e91 = self.catalog.edition(2091)
        self.e92 = self.catalog.edition(2092)
        self.e93 = self.catalog.edition(2093, status="draft")
        self.courses: dict[str, CourseId] = {}
        self.versions: dict[tuple[int, str], int] = {}
        for text in COURSES:
            self._course(text, self.e91)
        for edition in (self.e92, self.e93):
            self.versions[(edition, "SYNM 31")] = self.catalog.course_version(
                self.courses["SYNM 31"], edition
            )
        self.computing_program, computing = self.catalog.program_with_edition(
            self.e91, "major", key="synthetic-computing"
        )
        self.health_program, health = self.catalog.program_with_edition(
            self.e91, "major", key="synthetic-health"
        )
        math_program, math = self.catalog.program_with_edition(
            self.e91, "minor", key="synthetic-math-minor"
        )
        self.computing = ProgramEditionId(computing)
        self.health = ProgramEditionId(health)
        self.math = ProgramEditionId(math)
        self.math_92 = ProgramEditionId(
            self.catalog.program_edition(math_program, self.e92, "minor")
        )
        self.stats = self._minor("synthetic-stats-minor", self.e91)
        self.pending = self._minor("synthetic-pending-minor", self.e91)
        self.empty = self._minor("synthetic-empty-minor", self.e91)
        self.draft_minor = self._minor("synthetic-draft-minor", self.e93)
        self._set(self.e91, "major", [("all_of", ["SYN 20", "SYNM 30"])], computing)
        self._set(self.e91, "major", [("all_of", ["SYNH 10"])], health)
        self.math_set = self._set(
            self.e91,
            "minor",
            [
                ("all_of", ["SYNM 30", "SYNM 31"]),
                ("choose_count", ["SYNM 40", "SYNM 41"]),
            ],
            math,
        )
        self._set(self.e92, "minor", [("all_of", ["SYNM 31"])], self.math_92)
        self._set(self.e91, "minor", [("all_of", ["SYNM 40"])], self.stats)
        self._set(
            self.e91,
            "minor",
            [("all_of", ["SYNM 31"])],
            self.pending,
            status="needs_review",
        )
        self._set(self.e93, "minor", [("all_of", ["SYNM 31"])], self.draft_minor)
        self._set(self.e91, "general_education", [("all_of", ["SYNG 1"])])
        self._set(self.e91, "graduation", [("all_of", ["SYNG 2"])])
        self._requires("SYN 20", "SYN 10")
        self._requires("SYNM 31", "SYNM 30")
        self._requires("SYNM 40", "SYN 20")
        self._requires("SYNM 41", "SYNM 40")
        for text in ("SYN 10", "SYNM 30", "SYNG 1", "SYNG 2"):
            self.catalog.requisite_rule(
                self.versions[(self.e91, text)], self.e91, structure="none"
            )
        self.clock = Clock()
        self.database = Database.from_connection(self.connection, clock=self.clock)
        self.service = DegreePlanService(self.database)
        self.student = self._student(major=True)

    # -- catalog helpers --------------------------------------------------------

    def _course(self, text: str, edition: int) -> None:
        code = CourseCode.parse(text)
        course_id = self.catalog.course(code.number, code.subject)
        self.courses[text] = CourseId(course_id)
        self.versions[(edition, text)] = self.catalog.course_version(course_id, edition)

    def _minor(self, key: str, edition: int) -> ProgramEditionId:
        _, program_edition = self.catalog.program_with_edition(
            edition, "minor", key=key
        )
        return ProgramEditionId(program_edition)

    def _set(
        self,
        edition: int,
        scope: str,
        groups: list[tuple[str, list[str]]],
        program: int | None = None,
        *,
        status: str = "verified",
    ) -> int:
        set_id = self.catalog.requirement_set(
            edition, scope, program_edition_id=program, status=status
        )
        for position, (kind, codes) in enumerate(groups):
            group = self.catalog.requirement_group(
                set_id,
                edition,
                rule_kind=kind,
                position=position,
                min_count=1 if kind == "choose_count" else None,
                status=status,
            )
            for index, text in enumerate(codes):
                self.catalog.course_option(
                    group, edition, self.versions[(edition, text)], index
                )
        return set_id

    def _requires(self, text: str, prerequisite: str) -> None:
        rule = self.catalog.requisite_rule(self.versions[(self.e91, text)], self.e91)
        self.catalog.requisite_node(
            rule,
            self.e91,
            "course",
            course_version_id=self.versions[(self.e91, prerequisite)],
        )

    def _policy(self, **values: object) -> int:
        return self.catalog.overlap_policy(
            self.e91,
            subject_set_id=self.math_set,
            **values,  # type: ignore[arg-type]
        )

    # -- student helpers --------------------------------------------------------

    def _attempt(self, student: StudentId, text: str) -> NewCourseAttempt:
        return NewCourseAttempt(
            student_id=student,
            university_id=self.university,
            reported_code=CourseCode.parse(text),
            course_id=self.courses[text],
            outcome=AttemptOutcome.COMPLETED,
            grade=Grade.B,
            term=Term(TermSeason.FALL, 2090),
            source=FORM,
        )

    def _student(self, *, major: bool) -> StudentId:
        with self.database.write() as unit:
            student = unit.students.create().student_id
            unit.plans.start(student, self.university)
            unit.plans.set_catalog_edition(
                student, CatalogEditionId(self.e91), source=ONBOARDING_PLAN
            )
            if not major:
                return student
            unit.plans.select_program(
                student, SelectionRole.MAJOR, self.computing, source=ONBOARDING_PLAN
            )
            for text in COMPLETED:
                unit.evidence.record_course_attempt(self._attempt(student, text))
            unit.evidence.record_eligibility_evidence(
                NewEligibilityEvidence(
                    student_id=student,
                    university_id=self.university,
                    kind=EligibilityEvidenceKind.PLACEMENT,
                    course_id=self.courses["SYNM 41"],
                    description="SYNTHETIC placement",
                    source=PROFILE,
                )
            )
            unit.evidence.set_starting_course(
                student,
                course_id=self.courses["SYNM 40"],
                context_catalog_edition_id=CatalogEditionId(self.e91),
                source=FORM,
            )
            unit.evidence.record_experience(
                NewExperience(
                    student_id=student,
                    description="SYNTHETIC self-taught statistics",
                    subject_code="SYNM",
                    source=FORM,
                )
            )
        return student

    # -- assertions -------------------------------------------------------------

    def state(self) -> dict[str, list[tuple[object, ...]]]:
        return {
            table: rows(self.connection, f"SELECT * FROM {table} ORDER BY rowid")  # noqa: S608
            for table in STATE_TABLES
        }

    def transcript(self) -> dict[str, list[tuple[object, ...]]]:
        return {
            table: rows(self.connection, f"SELECT * FROM {table} ORDER BY rowid")  # noqa: S608
            for table in TRANSCRIPT_TABLES
        }

    def verdicts(self, *texts: str) -> list[Applicability | None]:
        audit = self.service.get_audit(self.student)
        return [audit.applicability(self.courses[text]) for text in texts]

    def apply(self, change: PlanChangeCommand) -> PlanChangeOutcome:
        preview = self.service.preview_plan_change(self.student, change)
        return self.service.apply_plan_change(
            self.student, change, expected_progress_version=preview.progress_version
        )

    def preview(self, change: PlanChangeCommand) -> PlanChangePreview:
        return self.service.preview_plan_change(self.student, change)


class CombinedPlanTests(MinorPlanTestCase):
    def test_plan_without_a_minor(self) -> None:
        snapshot = self.service.get_combined_plan(self.student)
        plan = snapshot.plan
        self.assertEqual(plan.university.key, "minor-plan-synthetic")
        self.assertEqual(plan.catalog_edition.catalog_edition_id, self.e91)
        self.assertEqual(present(plan.major).program_edition_id, self.computing)
        self.assertIsNone(plan.minor)
        self.assertEqual(plan.catalog_edition_ids, (self.e91,))
        self.assertEqual(plan.spec, snapshot.audit.plan)
        self.assertEqual(snapshot.check.issues, ())
        self.assertIsNone(snapshot.progress.minor)
        self.assertEqual(
            present(snapshot.progress.major).status, RequirementResultStatus.SATISFIED
        )
        self.assertEqual(snapshot.progress.overall.distinct_units.certain_x100, 900)
        roadmap = snapshot.roadmap
        self.assertEqual(roadmap.progress_version, snapshot.progress_version)
        statuses = {str(n.course_code): n.status for n in roadmap.nodes}
        self.assertEqual(
            statuses,
            {
                "SYN 10": DisplayStatus.NOT_APPLICABLE,
                "SYN 20": DisplayStatus.COUNTS,
                "SYNM 30": DisplayStatus.COUNTS,
                "SYNM 31": DisplayStatus.NOT_APPLICABLE,
                "SYNG 1": DisplayStatus.COUNTS,
                "SYNG 2": DisplayStatus.AVAILABLE,
                "SYNE 1": DisplayStatus.NOT_APPLICABLE,
            },
        )

    def test_reads_need_a_student_with_a_catalog_year(self) -> None:
        with self.database.write() as unit:
            fresh = unit.students.create().student_id
        for call in (self.service.get_combined_plan, self.service.list_minor_options):
            with self.subTest(call=call.__name__):
                with self.assertRaises(InvalidInputError):
                    call(StudentId(0))
                with self.assertRaises(NotFoundError):
                    call(StudentId(9999))
                with self.assertRaises(ConflictError) as raised:
                    call(fresh)
                self.assertEqual(raised.exception.code, "catalog_year_required")


class AddMinorTests(MinorPlanTestCase):
    def test_preview_writes_nothing_and_explains_the_effect(self) -> None:
        before = self.state()
        preview = self.preview(AddMinor(program_edition_id=self.math))
        self.assertEqual(self.state(), before)
        self.assertTrue(preview.changes_plan)
        self.assertTrue(preview.can_apply)
        self.assertEqual(preview.conflicts, ())
        self.assertEqual(preview.proposed_plan.minor_program_edition_id, self.math)
        self.assertIsNone(preview.current_combined.minor)
        self.assertEqual(
            present(preview.proposed_combined.minor).program_edition_id, self.math
        )
        self.assertEqual(
            {str(c.course_code): (c.before, c.after) for c in preview.course_changes},
            {"SYNM 31": (NOT, COUNTS)},
        )
        added = preview.requirements_added
        self.assertEqual([r.scope for r in added], [MINOR, MINOR])
        self.assertEqual([r.status for r in added], [UND, UNMET])
        self.assertEqual(preview.requirements_removed, ())
        self.assertEqual(preview.uncovered_requirements, added)
        (shared,) = preview.shared_credits
        self.assertEqual(shared.course_id, self.courses["SYNM 30"])
        self.assertEqual((shared.counted_in, shared.possible_in), ((MAJOR,), (MINOR,)))
        self.assertTrue(shared.sharing_undetermined)
        self.assertEqual(
            [(i.code, i.scope) for i in preview.unresolved],
            [
                (PlanIssueCode.COMBINATION_UNDETERMINED, MINOR),
                (PlanIssueCode.DOUBLE_USE_UNDETERMINED, MAJOR),
                (PlanIssueCode.DOUBLE_USE_UNDETERMINED, GE),
                (PlanIssueCode.DOUBLE_USE_UNDETERMINED, GRADUATION),
            ],
        )
        self.assertIsNone(preview.current_progress.minor)
        # The core is undetermined (SYNM 30's second use) and the choice unmet.
        self.assertEqual(present(preview.proposed_progress.minor).status, UNMET)
        self.assertEqual(
            (
                preview.current_progress.overall.distinct_units.certain_x100,
                preview.proposed_progress.overall.distinct_units.certain_x100,
            ),
            (900, 1200),
        )
        self.assertTrue(any("count once" in n for n in preview.notices))
        self.assertIn("stay exactly as they are", preview.notices[-1])
        self.assertEqual(preview.preserved.course_attempts, len(COMPLETED))
        self.assertEqual(preview.preserved.eligibility_evidence, 1)
        self.assertEqual(preview.preserved.starting_courses, 1)
        self.assertEqual(preview.preserved.experiences, 1)

    def test_adding_then_removing_round_trips_without_touching_history(self) -> None:
        transcript = self.transcript()
        original = self.service.get_combined_plan(self.student)
        added = self.apply(AddMinor(program_edition_id=self.math))
        self.assertEqual(self.transcript(), transcript)
        change = present(added.change)
        self.assertEqual(
            (change.kind, change.role, change.new_program_edition_id),
            (PlanChangeKind.SELECT_PROGRAM, SelectionRole.MINOR, self.math),
        )
        self.assertEqual(change.source.origin, PlanChangeOrigin.PLAN_SETTINGS)
        self.assertEqual(added.plan.minor_program_edition_id, self.math)
        self.assertEqual(added.audit, self.service.get_audit(self.student))
        self.assertEqual(self.verdicts("SYNM 31", "SYN 20"), [COUNTS, COUNTS])
        self.assertGreater(added.progress_version, original.progress_version)
        snapshot = present(added.snapshot)
        self.assertEqual(snapshot.plan, added.plan)
        with self.database.read() as unit:
            run = unit.audits.get_run(self.student, snapshot.audit_run_id)
        self.assertEqual(run.course_results, added.audit.course_results())
        node = added.roadmap.node(self.courses["SYNM 31"])
        self.assertEqual((node.status, node.pathways), (DisplayStatus.COUNTS, (MINOR,)))

        removed = self.apply(RemoveMinor(program_edition_id=self.math))
        self.assertEqual(self.transcript(), transcript)
        change = present(removed.change)
        self.assertEqual(
            (change.kind, change.previous_program_edition_id),
            (PlanChangeKind.REMOVE_PROGRAM, self.math),
        )
        self.assertEqual(removed.audit.courses, original.audit.courses)
        self.assertEqual(removed.audit.sources, original.audit.sources)
        node = removed.roadmap.node(self.courses["SYNM 31"])
        self.assertEqual(
            (node.status, node.completed), (DisplayStatus.NOT_APPLICABLE, True)
        )
        self.assertIsNone(removed.roadmap.find_node(self.courses["SYNM 40"]))
        self.assertIsNone(removed.progress.minor)
        self.assertEqual(len(self.service.list_audit_history(self.student)), 2)

        before = self.state()
        again = self.apply(RemoveMinor())
        self.assertIsNone(again.change)
        self.assertIsNone(again.snapshot)
        self.assertEqual(self.state(), before)

    def test_combined_graph_shows_the_shared_course_once(self) -> None:
        self.apply(AddMinor(program_edition_id=self.math))
        snapshot = self.service.get_combined_plan(self.student)
        roadmap = snapshot.roadmap
        shared = roadmap.node(self.courses["SYNM 30"])
        self.assertTrue(shared.shared)
        self.assertEqual([link.scope for link in shared.links], [MAJOR, MINOR])
        self.assertEqual(
            [str(n.course_code) for n in roadmap.nodes].count("SYNM 30"), 1
        )
        self.assertEqual(
            roadmap.node(self.courses["SYNM 40"]).status, DisplayStatus.AVAILABLE
        )
        self.assertEqual(
            roadmap.node(self.courses["SYNM 41"]).status, DisplayStatus.LOCKED
        )
        view = roadmap.view(RoadmapFilter.MINOR)
        codes = {self.courses[t]: t for t in COURSES}
        self.assertEqual(
            sorted(codes[c] for c in view.members),
            ["SYNM 30", "SYNM 31", "SYNM 40", "SYNM 41"],
        )
        self.assertEqual(sorted(codes[c] for c in view.ancestors), ["SYN 10", "SYN 20"])
        # The minor's core is covered by completed work; its choice is not.
        self.assertEqual(
            [str(n.course_code) for n in roadmap.outstanding(RoadmapFilter.MINOR)],
            ["SYNM 40", "SYNM 41"],
        )
        edge = roadmap.prerequisites_of(self.courses["SYNM 40"])[0]
        self.assertEqual(edge.source, self.courses["SYN 20"])
        self.assertEqual(edge.rule_review_status.value, "verified")
        self.assertIsNotNone(edge.provenance_id)

    def test_verified_double_use_counts_twice_but_units_once(self) -> None:
        policy = self._policy(permission="allowed")
        outcome = self.apply(AddMinor(program_edition_id=self.math))
        shared = outcome.audit.course(self.courses["SYNM 30"])
        self.assertEqual(shared.scopes, (MAJOR, MINOR))
        self.assertEqual(shared.uses[1].overlap_policy_id, policy)
        self.assertEqual(
            [link.use for link in outcome.roadmap.node(self.courses["SYNM 30"]).links],
            [UseKind.PRIMARY, UseKind.SHARED_BY_POLICY],
        )
        overall = outcome.progress.overall
        self.assertEqual(overall.distinct_units.certain_x100, 1200)
        self.assertEqual(overall.requirement_units_x100, 1500)
        self.assertEqual(overall.shared_courses, (self.courses["SYNM 30"],))
        self.assertEqual(present(outcome.progress.minor).tally.satisfied, 1)
        self.assertIn(
            (PlanIssueCode.DOUBLE_USE_ALLOWED, MAJOR),
            {(i.code, i.scope) for i in outcome.check.notes},
        )

    def test_pending_minor_is_selectable_and_turns_unrelated_work_to_review(
        self,
    ) -> None:
        preview = self.preview(AddMinor(program_edition_id=self.pending))
        self.assertTrue(preview.can_apply)
        self.assertEqual(
            preview.unresolved[0].code, PlanIssueCode.MINOR_RULES_PENDING_REVIEW
        )
        self.assertEqual(
            {str(c.course_code): (c.before, c.after) for c in preview.course_changes},
            {
                "SYN 10": (NOT, UNKNOWN),
                "SYNM 31": (NOT, UNKNOWN),
                "SYNE 1": (NOT, UNKNOWN),
            },
        )
        outcome = self.apply(AddMinor(program_edition_id=self.pending))
        self.assertFalse(present(outcome.progress.minor).definitive)
        self.assertEqual(
            outcome.roadmap.node(self.courses["SYNE 1"]).status,
            DisplayStatus.NEEDS_REVIEW,
        )

    def test_minor_of_another_catalog_year_needs_review(self) -> None:
        preview = self.preview(AddMinor(program_edition_id=self.math_92))
        self.assertTrue(preview.can_apply)
        self.assertIn(
            PlanIssueCode.CATALOG_EDITIONS_DIFFER, {i.code for i in preview.unresolved}
        )
        self.assertEqual(
            preview.proposed_combined.catalog_edition_ids, (self.e91, self.e92)
        )


class ChangeMinorTests(MinorPlanTestCase):
    def test_change_and_change_back(self) -> None:
        first = self.apply(AddMinor(program_edition_id=self.math))
        changed = self.apply(
            ChangeMinor(program_edition_id=self.stats, replaces=self.math)
        )
        change = present(changed.change)
        self.assertEqual(
            (
                change.kind,
                change.previous_program_edition_id,
                change.new_program_edition_id,
            ),
            (PlanChangeKind.SELECT_PROGRAM, self.math, self.stats),
        )
        self.assertEqual(self.verdicts("SYNM 31"), [NOT])
        self.assertEqual(changed.audit.course(self.courses["SYNM 30"]).possible, ())
        back = self.apply(ChangeMinor(program_edition_id=self.math))
        self.assertEqual(back.audit.courses, first.audit.courses)
        self.assertEqual(back.roadmap.nodes, first.roadmap.nodes)

    def test_commands_that_do_not_fit_the_plan_are_refused(self) -> None:
        before = self.state()
        cases: list[tuple[PlanChangeCommand, str]] = [
            (ChangeMinor(program_edition_id=self.math), "minor_not_selected"),
            (RemoveMinor(program_edition_id=self.math), "minor_selection_changed"),
        ]
        for change, code in cases:
            with self.subTest(code=code), self.assertRaises(ConflictError) as raised:
                self.preview(change)
            self.assertEqual(raised.exception.code, code)
        self.assertEqual(self.state(), before)
        self.apply(AddMinor(program_edition_id=self.math))
        before = self.state()
        version = self.preview(RemoveMinor()).progress_version
        cases = [
            (AddMinor(program_edition_id=self.stats), "minor_limit_reached"),
            (
                ChangeMinor(program_edition_id=self.stats, replaces=self.stats),
                "minor_selection_changed",
            ),
            (RemoveMinor(program_edition_id=self.stats), "minor_selection_changed"),
        ]
        for change, code in cases:
            for call in (
                lambda: self.preview(change),  # noqa: B023
                lambda: self.service.apply_plan_change(
                    self.student,
                    change,  # noqa: B023
                    expected_progress_version=version,
                ),
            ):
                with (
                    self.subTest(code=code),
                    self.assertRaises(ConflictError) as raised,
                ):
                    call()
                self.assertEqual(raised.exception.code, code)
        same = self.preview(AddMinor(program_edition_id=self.math))
        self.assertFalse(same.changes_plan)
        self.assertEqual(same.course_changes, ())
        self.assertEqual(same.requirements_added, ())
        self.assertEqual(self.state(), before)

    def test_invalid_programs_are_refused_before_writing(self) -> None:
        other = SyntheticCatalog(self.connection, key="other-synthetic")
        _, foreign = other.program_with_edition(other.edition(2091), "minor")
        before = self.state()
        cases: list[tuple[PlanChangeCommand, type[Exception], str | None]] = [
            (
                AddMinor(program_edition_id=self.health),
                InvalidInputError,
                "program_kind_mismatch",
            ),
            (AddMinor(program_edition_id=ProgramEditionId(99999)), NotFoundError, None),
            (
                AddMinor(program_edition_id=self.draft_minor),
                ConflictError,
                "program_edition_not_published",
            ),
            (
                AddMinor(program_edition_id=ProgramEditionId(foreign)),
                InvalidInputError,
                "program_other_university",
            ),
            (
                ChangeMajor(program_edition_id=self.math),
                InvalidInputError,
                "program_kind_mismatch",
            ),
        ]
        for change, error, code in cases:
            with self.subTest(change=change), self.assertRaises(error) as raised:
                self.preview(change)
            if code is not None:
                self.assertEqual(raised.exception.code, code)  # type: ignore[attr-defined]
        for bad in (
            lambda: AddMinor(program_edition_id=ProgramEditionId(0)),
            lambda: ChangeMinor(program_edition_id=self.math, replaces=True),  # type: ignore[arg-type]
            lambda: RemoveMinor(program_edition_id=ProgramEditionId(-1)),
        ):
            with self.assertRaises(InvalidInputError):
                bad()
        with self.assertRaises(InvalidInputError):
            self.service.preview_plan_change(self.student, "add the minor")  # type: ignore[arg-type]
        self.assertEqual(self.state(), before)


class RestrictionTests(MinorPlanTestCase):
    def test_verified_program_restriction_blocks_the_combination(self) -> None:
        policy = self._policy(
            permission="prohibited",
            policy_kind="program_combination",
            counterpart_program_id=self.computing_program,
        )
        preview = self.preview(AddMinor(program_edition_id=self.math))
        self.assertFalse(preview.can_apply)
        conflict = preview.conflicts[0]
        self.assertEqual(conflict.code, PlanIssueCode.COMBINATION_PROHIBITED)
        self.assertEqual(conflict.policy_ids, (policy,))
        before = self.state()
        with self.assertRaises(PlanConflictError) as raised:
            self.service.apply_plan_change(
                self.student,
                AddMinor(program_edition_id=self.math),
                expected_progress_version=preview.progress_version,
            )
        self.assertEqual(raised.exception.code, "combination_prohibited")
        self.assertEqual(raised.exception.issues, preview.conflicts)
        self.assertIsInstance(raised.exception, ConflictError)
        self.assertEqual(self.state(), before)
        options = {
            o.program_edition.program_edition_id: o
            for o in self.service.list_minor_options(self.student)
        }
        self.assertFalse(options[self.math].selectable)
        self.assertTrue(options[self.stats].selectable)

    def test_unpublished_minor_and_minor_without_major_are_refused(self) -> None:
        version = self.preview(AddMinor(program_edition_id=self.empty)).progress_version
        with self.assertRaises(PlanConflictError) as raised:
            self.service.apply_plan_change(
                self.student,
                AddMinor(program_edition_id=self.empty),
                expected_progress_version=version,
            )
        self.assertEqual(raised.exception.code, "minor_unavailable")
        fresh = self._student(major=False)
        preview = self.service.preview_plan_change(
            fresh, AddMinor(program_edition_id=self.math)
        )
        self.assertEqual(
            [i.code for i in preview.conflicts], [PlanIssueCode.MAJOR_REQUIRED]
        )
        with self.assertRaises(PlanConflictError) as raised:
            self.service.apply_plan_change(
                fresh,
                AddMinor(program_edition_id=self.math),
                expected_progress_version=preview.progress_version,
            )
        self.assertEqual(raised.exception.code, "major_required")

    def test_major_change_keeps_the_minor_subject_to_validation(self) -> None:
        self.apply(AddMinor(program_edition_id=self.math))
        transcript = self.transcript()
        preview = self.preview(ChangeMajor(program_edition_id=self.health))
        self.assertEqual(preview.proposed_plan.minor_program_edition_id, self.math)
        self.assertTrue(preview.can_apply)
        self.assertEqual(
            {str(c.course_code): (c.before, c.after) for c in preview.course_changes},
            {"SYN 20": (COUNTS, NOT)},
        )
        outcome = self.service.apply_plan_change(
            self.student,
            ChangeMajor(program_edition_id=self.health),
            expected_progress_version=preview.progress_version,
        )
        self.assertEqual(outcome.plan.minor_program_edition_id, self.math)
        self.assertEqual(self.transcript(), transcript)
        # SYNM 30 is no longer the major's, so the minor uses it directly.
        synm = outcome.audit.course(self.courses["SYNM 30"])
        self.assertEqual((synm.applicability, synm.scopes), (COUNTS, (MINOR,)))
        self.assertEqual(
            present(outcome.progress.minor).status,
            RequirementResultStatus.PARTIALLY_SATISFIED,
        )

        self._policy(
            permission="prohibited",
            policy_kind="program_combination",
            counterpart_program_id=self.computing_program,
        )
        back = ChangeMajor(program_edition_id=self.computing)
        preview = self.preview(back)
        self.assertFalse(preview.can_apply)
        before = self.state()
        with self.assertRaises(PlanConflictError):
            self.service.apply_plan_change(
                self.student, back, expected_progress_version=preview.progress_version
            )
        self.assertEqual(self.state(), before)
        plan = self.service.get_combined_plan(self.student).plan
        self.assertEqual(
            (
                present(plan.major).program_edition_id,
                present(plan.minor).program_edition_id,
            ),
            (self.health, self.math),
        )
        # Removing the minor is always possible and resolves the conflict.
        self.apply(RemoveMinor())
        self.assertTrue(self.apply(back).check.can_apply)

    def test_minor_options_show_support_and_combination(self) -> None:
        options = {
            o.program_edition.program_edition_id: o
            for o in self.service.list_minor_options(self.student)
        }
        self.assertEqual(
            set(options), {self.math, self.stats, self.pending, self.empty}
        )
        self.assertEqual(options[self.math].support.support, MinorSupport.SUPPORTED)
        self.assertTrue(options[self.math].selectable)
        self.assertFalse(options[self.math].selected)
        self.assertEqual(
            options[self.pending].support.support, MinorSupport.PENDING_REVIEW
        )
        self.assertTrue(options[self.pending].selectable)
        self.assertEqual(options[self.empty].support.support, MinorSupport.UNAVAILABLE)
        self.assertFalse(options[self.empty].selectable)
        self.apply(AddMinor(program_edition_id=self.math))
        selected = [
            o.program_edition.program_edition_id
            for o in self.service.list_minor_options(self.student)
            if o.selected
        ]
        self.assertEqual(selected, [self.math])


class ConsistencyTests(MinorPlanTestCase):
    def test_stale_preview_is_refused_and_nothing_changes(self) -> None:
        preview = self.preview(AddMinor(program_edition_id=self.math))
        with self.database.write() as unit:
            unit.evidence.record_course_attempt(self._attempt(self.student, "SYNM 40"))
        before = self.state()
        with self.assertRaises(StaleVersionError):
            self.service.apply_plan_change(
                self.student,
                AddMinor(program_edition_id=self.math),
                expected_progress_version=preview.progress_version,
            )
        self.assertEqual(self.state(), before)

    def test_a_failure_while_applying_rolls_everything_back(self) -> None:
        for table in ("plan_change", "audit_run", "requirement_allocation"):
            with self.subTest(table=table):
                preview = self.preview(AddMinor(program_edition_id=self.math))
                self.connection.execute(
                    f"CREATE TEMP TRIGGER fail_write BEFORE INSERT ON {table} "
                    "BEGIN SELECT RAISE(ABORT, 'SYNTHETIC injected failure'); END"
                )
                before = self.state()
                with self.assertRaises(Exception) as raised:
                    self.service.apply_plan_change(
                        self.student,
                        AddMinor(program_edition_id=self.math),
                        expected_progress_version=preview.progress_version,
                    )
                self.assertNotIsInstance(raised.exception, AssertionError)
                self.connection.execute("DROP TRIGGER fail_write")
                self.assertEqual(self.state(), before)
                self.assertIsNone(
                    self.service.get_combined_plan(self.student).plan.minor
                )
        self.assertEqual(self.verdicts("SYNM 31"), [NOT])

    def test_a_minor_change_writes_only_the_plan_history_and_a_snapshot(self) -> None:
        tables = stored_tables(self.connection)

        def everything() -> dict[str, list[tuple[object, ...]]]:
            return {
                table: rows(self.connection, f"SELECT * FROM {table} ORDER BY rowid")  # noqa: S608
                for table in tables
            }

        for change in (
            AddMinor(program_edition_id=self.math),
            ChangeMinor(program_edition_id=self.stats),
            RemoveMinor(),
        ):
            with self.subTest(change=type(change).__name__):
                before = everything()
                self.apply(change)
                after = everything()
                changed = {table for table in tables if before[table] != after[table]}
                # Coursework, credit, placement, starting courses, experience,
                # onboarding answers, and the catalog are never written; the
                # student row changes only by its progress version.
                self.assertLessEqual(
                    changed,
                    {
                        "student",
                        "student_plan",
                        "student_program_selection",
                        "plan_change",
                        "audit_run",
                        "audit_run_program",
                        "audit_course_result",
                        "audit_requirement_result",
                        "requirement_allocation",
                    },
                )
                self.assertLessEqual(
                    {
                        "student",
                        "student_program_selection",
                        "plan_change",
                        "audit_run",
                    },
                    changed,
                )

    def test_eligibility_does_not_depend_on_the_minor(self) -> None:
        without = self.service.get_combined_plan(self.student).roadmap
        outcome = self.apply(AddMinor(program_edition_id=self.math))
        for text in ("SYN 20", "SYNM 30", "SYNG 2"):
            with self.subTest(course=text):
                self.assertEqual(
                    without.node(self.courses[text]).eligibility,
                    outcome.roadmap.node(self.courses[text]).eligibility,
                )
        # Without the minor, SYNM 31 is only completed coursework outside the
        # plan's rules: its status comes from the audit, and its prerequisites
        # are not part of the plan's data, so they are not evaluated.
        outside = without.node(self.courses["SYNM 31"])
        self.assertEqual(
            (outside.status, outside.eligibility, outside.course_version_id),
            (DisplayStatus.NOT_APPLICABLE, None, None),
        )
        self.assertEqual(outside.title, "SYNTHETIC course")
        inside = outcome.roadmap.node(self.courses["SYNM 31"])
        self.assertEqual(inside.status, DisplayStatus.COUNTS)
        self.assertIsNotNone(inside.eligibility)
        # Placement is evidence for eligibility only, never a completion.
        placed = outcome.roadmap.node(self.courses["SYNM 41"])
        self.assertFalse(placed.completed)
        self.assertEqual(placed.status, DisplayStatus.LOCKED)


if __name__ == "__main__":
    unittest.main()
