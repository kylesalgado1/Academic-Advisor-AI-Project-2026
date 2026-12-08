"""Several courses in one chat request: one itemized preview, one confirmation.

Runs over the real database with the SYNTHETIC catalog of
``tests.transition_fixtures`` (titled by ``tests.command_fixtures``); no
Sacramento State data. ``SYN 10`` and ``SYN 11`` are available, ``SYN 20``
needs ``SYN 10`` (C- or better), ``SYN 21`` needs both, ``SYN 40`` has no
recorded rule, ``SYN 50``/``SYN 51`` are same-term corequisites sharing one
title, and ``SYNM 31`` accepts ``SYNM 30`` or a placement.

The batch goes through the same course-command service as a roadmap node:
every course is decided exactly as its node would decide it, and the ready
changes are applied together, in order, in one transaction, or not at all.
"""

import hashlib
from collections.abc import Sequence
from typing import Final

from academic_advisor.domain import (
    ActionChannel,
    ActionStatus,
    ConflictError,
    CourseId,
    EvidenceOrigin,
    InvalidInputError,
    NotFoundError,
    ProgramEditionId,
    ProposedBy,
    StaleVersionError,
    VerificationStatus,
)
from academic_advisor.roadmap import DisplayStatus, RecordCode, TransitionCode
from academic_advisor.services.course_commands import (
    BATCH_SCHEMA,
    MAX_BATCH_ITEMS,
    Actor,
    CascadeConsentError,
    ClaimType,
    CommandBatchOutcome,
    CommandBatchPreview,
    ConfirmationClosedError,
    ConfirmationNotPermittedError,
    CourseCommand,
    CourseReference,
    IdempotencyConflictError,
    PreviewOutdatedError,
    ResolutionStatus,
)
from academic_advisor.services.degree_plan import ChangeMajor
from tests.command_fixtures import (
    ATTACH,
    CHAT,
    MARK,
    NODE,
    PLAN,
    REVERSE,
    CommandTestCase,
)
from tests.repository_fixtures import TRANSCRIPT_TABLES, present
from tests.synthetic_catalog import rows

#: Removes one course leaf from a course's published requisite rule (SYNTHETIC).
DELETE_LEAF: Final = (
    "DELETE FROM requisite_node WHERE course_version_id = ? AND requisite_rule_id = "
    "(SELECT requisite_rule_id FROM requisite_rule WHERE course_version_id = ?)"
)
#: Everything a preview must leave alone (action requests are checked apart).
ACADEMIC_TABLES: Final = (*TRANSCRIPT_TABLES, "audit_run", "plan_change")


class BatchCase(CommandTestCase):
    def batch(
        self,
        *commands: CourseCommand,
        expected: int | None = None,
        source: object = CHAT,
    ) -> CommandBatchPreview:
        """Preview a request as the assistant proposes it in chat."""
        return self.commands.preview_batch(
            self.student,
            list(commands),
            actor=Actor.assistant(self.student),
            source=source,  # type: ignore[arg-type]
            expected_progress_version=expected,
        )

    def accept(
        self,
        preview: CommandBatchPreview,
        *,
        key: str | None = None,
        consent: frozenset[CourseId] | None = None,
        actor: Actor | None = None,
        source: object = None,
    ) -> CommandBatchOutcome:
        """Confirm a request as its student does (each part overridable)."""
        confirmation = present(preview.confirmation)
        return self.commands.confirm_batch(
            preview.student_id,
            actor=Actor.student(preview.student_id) if actor is None else actor,
            source=preview.source if source is None else source,  # type: ignore[arg-type]
            token=confirmation.token,
            idempotency_key=self.key() if key is None else key,
            expected_progress_version=preview.progress_version,
            consent=confirmation.consent if consent is None else consent,
        )

    def by_code(self, text: str) -> CourseCommand:
        return self.command(MARK, ref=CourseReference(code=text))  # type: ignore[arg-type]

    def statuses_of(self, preview: CommandBatchPreview) -> list[tuple[int, str]]:
        return [(item.position, item.status.value) for item in preview.items]

    def academic(self) -> dict[str, object]:
        state: dict[str, object] = {
            table: rows(self.connection, f"SELECT * FROM {table} ORDER BY rowid")  # noqa: S608
            for table in ACADEMIC_TABLES
        }
        state["version"] = self.version()
        return state

    def proposals(
        self, preview: CommandBatchPreview
    ) -> list[tuple[ActionStatus, str | None]]:
        ids = present(preview.confirmation).proposal_ids
        return [(self.request(i).status, self.request(i).rejection_code) for i in ids]

    def completed(self) -> list[str]:
        return sorted(
            code
            for code, status in self.statuses().items()
            if status in {DisplayStatus.COUNTS, DisplayStatus.NOT_APPLICABLE}
        )


def changes(items: Sequence[object]) -> list[tuple[str, object, object]]:
    return [
        (str(getattr(c, "course_code")), getattr(c, "before"), getattr(c, "after"))  # noqa: B009
        for c in items
    ]


class PreviewTests(BatchCase):
    def test_several_available_courses_are_itemized_without_writing(self) -> None:
        academic = self.academic()
        preview = self.batch(self.command(MARK, "SYN 10"), self.command(MARK, "SYN 11"))
        self.assertEqual(self.statuses_of(preview), [(1, "ready"), (2, "ready")])
        first, second = preview.items
        self.assertIs(present(first.decision).code, TransitionCode.ALLOWED)
        self.assertEqual(
            present(first.decision).claim, ClaimType.SELF_REPORTED_COMPLETION
        )
        # Each change shows its own effect; the combined effect includes what
        # only both together unlock (SYN 21 needs SYN 10 and SYN 11).
        self.assertEqual(
            changes(first.status_changes),
            [
                ("SYN 10", DisplayStatus.AVAILABLE, DisplayStatus.COUNTS),
                ("SYN 20", DisplayStatus.LOCKED, DisplayStatus.NEEDS_REVIEW),
            ],
        )
        self.assertEqual(
            changes(second.status_changes),
            [
                ("SYN 11", DisplayStatus.AVAILABLE, DisplayStatus.COUNTS),
                ("SYN 21", DisplayStatus.LOCKED, DisplayStatus.AVAILABLE),
            ],
        )
        self.assertEqual(
            [c[0] for c in changes(preview.status_changes)],
            ["SYN 10", "SYN 11", "SYN 20", "SYN 21"],
        )
        self.assertEqual(self.academic(), academic, "a preview writes no record")
        self.assertEqual(preview.proposed_by, ProposedBy.ASSISTANT)
        confirmation = present(preview.confirmation)
        self.assertEqual(confirmation.consent, frozenset())
        stored = [self.request(i) for i in confirmation.proposal_ids]
        self.assertEqual([r.status for r in stored], [ActionStatus.PROPOSED] * 2)
        self.assertEqual({r.channel for r in stored}, {ActionChannel.CHAT})
        self.assertEqual({r.proposed_by for r in stored}, {ProposedBy.ASSISTANT})
        self.assertEqual(
            [r.request()["schema"] for r in stored], [BATCH_SCHEMA, BATCH_SCHEMA]
        )
        digest = hashlib.sha256(confirmation.token.encode("ascii")).hexdigest()
        self.assertEqual([r.confirmation_token_sha256 for r in stored], [digest, None])
        self.assertNotIn(confirmation.token, repr(preview))

    def test_a_locked_course_is_refused_even_when_the_request_unlocks_it(self) -> None:
        preview = self.batch(self.command(MARK, "SYN 10"), self.command(MARK, "SYN 20"))
        self.assertEqual(self.statuses_of(preview), [(1, "ready"), (2, "refused")])
        locked = preview.items[1]
        self.assertIs(present(locked.decision).code, TransitionCode.COURSE_LOCKED)
        self.assertIn("locked", locked.message)
        self.assertEqual(locked.status_changes, ())
        self.assertIsNone(locked.proposal_id)
        self.assertEqual(len(present(preview.confirmation).proposal_ids), 1)
        outcome = self.accept(preview)
        self.assertEqual([str(i.course_code) for i in outcome.items], ["SYN 10"])
        self.assertNotIn("SYN 20", self.completed())

    def test_duplicates_ambiguous_and_unknown_references(self) -> None:
        preview = self.batch(
            self.command(MARK, "SYN 10"),
            self.by_code("syn10"),
            self.command(
                MARK, ref=CourseReference(title="synthetic programming fundamentals")
            ),
            self.command(
                MARK, ref=CourseReference(title="SYNTHETIC Computer Organization")
            ),
            self.by_code("SYN 99"),
        )
        self.assertEqual(
            self.statuses_of(preview),
            [
                (1, "ready"),
                (2, "duplicate"),
                (3, "duplicate"),
                (4, "unresolved"),
                (5, "unresolved"),
            ],
        )
        self.assertEqual(
            [item.related_position for item in preview.items], [None, 1, 1, None, None]
        )
        ambiguous, unknown = preview.items[3], preview.items[4]
        self.assertIs(ambiguous.resolution.status, ResolutionStatus.AMBIGUOUS)
        self.assertEqual(
            sorted(str(c.course_code) for c in ambiguous.resolution.candidates),
            ["SYN 50", "SYN 51"],
        )
        self.assertIs(unknown.resolution.status, ResolutionStatus.NOT_FOUND)
        self.assertNotIn("Computer Organization", ambiguous.message)
        outcome = self.accept(preview)
        self.assertEqual(len(outcome.items), 1)
        self.assertEqual(len(outcome.items[0].recorded), 1, "changed only once")

    def test_nothing_ready_stores_nothing(self) -> None:
        before = len(self.requests())
        preview = self.batch(
            self.command(MARK, "SYN 20"),
            self.command(MARK, "SYN 40"),
            self.by_code("SYN 99"),
        )
        self.assertEqual(
            self.statuses_of(preview),
            [(1, "refused"), (2, "refused"), (3, "unresolved")],
        )
        self.assertIs(
            present(preview.items[1].decision).code, TransitionCode.ELIGIBILITY_UNKNOWN
        )
        self.assertIsNone(preview.confirmation)
        self.assertFalse(preview.can_confirm)
        self.assertEqual(preview.status_changes, ())
        self.assertEqual(len(self.requests()), before)

    def test_same_term_corequisites_are_covered_and_need_consent(self) -> None:
        preview = self.batch(self.command(MARK, "SYN 50"), self.command(MARK, "SYN 51"))
        self.assertEqual(self.statuses_of(preview), [(1, "ready"), (2, "covered")])
        self.assertEqual(preview.items[1].related_position, 1)
        self.assertTrue(preview.requires_consent)
        self.assertEqual(present(preview.confirmation).consent, self.ids("SYN 51"))
        academic = self.academic()
        for wrong in (frozenset(), self.ids("SYN 10")):
            with self.assertRaises(CascadeConsentError):
                self.accept(preview, consent=wrong)
        self.assertEqual(self.academic(), academic)
        outcome = self.accept(preview)
        self.assertEqual(
            [str(a.reported_code) for a in outcome.items[0].recorded],
            ["SYN 50", "SYN 51"],
        )

    def test_changes_that_depend_on_each_other_are_left_out(self) -> None:
        preview = self.batch(self.command(PLAN, "SYN 10"), self.command(PLAN, "SYN 20"))
        self.assertEqual(self.statuses_of(preview), [(1, "ready"), (2, "dependent")])
        self.assertIn("depends on another change", preview.items[1].message)
        outcome = self.accept(preview)
        self.assertEqual(
            str(present(outcome.items[0].starting_course).course_code), "SYN 10"
        )
        # A planned start of a course the same request completes is dependent too.
        again = self.batch(self.command(MARK, "SYN 11"), self.command(PLAN, "SYN 11"))
        self.assertEqual(self.statuses_of(again), [(1, "ready"), (2, "duplicate")])

    def test_arguments_are_checked(self) -> None:
        for commands in ([], [self.command(MARK, "SYN 10")] * (MAX_BATCH_ITEMS + 1)):
            with self.assertRaises(InvalidInputError) as raised:
                self.commands.preview_batch(
                    self.student,
                    commands,
                    actor=Actor.assistant(self.student),
                    source=CHAT,
                )
            self.assertEqual(raised.exception.code, "batch_size")
        with self.assertRaises(InvalidInputError):
            self.commands.preview_batch(
                self.student,
                ["SYN 10"],  # type: ignore[list-item]
                actor=Actor.assistant(self.student),
                source=CHAT,
            )
        with self.assertRaises(InvalidInputError) as raised:
            self.batch(self.command(MARK, "SYN 10"), source=NODE)
        self.assertEqual(raised.exception.code, "assistant_only_in_chat")
        with self.assertRaises(StaleVersionError):
            self.batch(self.command(MARK, "SYN 10"), expected=self.version() + 1)


class ConfirmTests(BatchCase):
    def test_confirming_applies_every_ready_change_once_in_one_transaction(
        self,
    ) -> None:
        version = self.version()
        preview = self.batch(self.command(MARK, "SYN 10"), self.command(MARK, "SYN 11"))
        outcome = self.accept(preview, key="synthetic-batch-key-1")
        self.assertFalse(outcome.replayed)
        self.assertEqual(
            [str(i.course_code) for i in outcome.items], ["SYN 10", "SYN 11"]
        )
        self.assertEqual(outcome.progress_version, version + 2)
        self.assertEqual(
            changes(outcome.status_changes), changes(preview.status_changes)
        )
        self.assertEqual(self.completed(), ["SYN 10", "SYN 11"])
        self.assertEqual(self.statuses()["SYN 21"], DisplayStatus.AVAILABLE)
        for item in outcome.items:
            (attempt,) = item.recorded
            self.assertEqual(attempt.source.origin, EvidenceOrigin.CHAT)
            self.assertIs(attempt.verification_status, VerificationStatus.SELF_REPORTED)
            self.assertIsNone(attempt.grade, "chat never states a grade")
            (write,) = (self.request(i) for i in item.action_request_ids)
            self.assertEqual(write.status, ActionStatus.APPLIED)
            self.assertEqual(write.proposed_by, ProposedBy.ASSISTANT)
            self.assertEqual(write.request()["proposal"], item.proposal_id)
            self.assertEqual(write.request()["batch_proposal"], outcome.proposal_ids[0])
        self.assertEqual(self.proposals(preview), [(ActionStatus.APPLIED, None)] * 2)
        self.assertIsNotNone(outcome.snapshot)
        node = {s.node.course_code: s for s in outcome.courses}
        self.assertEqual(len(node), len(outcome.roadmap.nodes))

    def test_one_course_from_chat_reaches_the_same_outcome_as_its_node(self) -> None:
        other = self.new_student()
        node = self.preview(MARK, "SYN 10", student=other)
        self.confirm(node)
        chat = self.batch(self.command(MARK, "SYN 10"))
        self.assertEqual(
            changes(chat.items[0].status_changes), changes(node.status_changes)
        )
        self.assertEqual(
            present(chat.items[0].decision).message, present(node.decision).message
        )
        self.accept(chat)
        self.assertEqual(self.statuses(), self.statuses(other))

    def test_a_repeated_confirmation_replays_and_keys_are_not_shared(self) -> None:
        preview = self.batch(self.command(MARK, "SYN 10"), self.command(MARK, "SYN 11"))
        first = self.accept(preview, key="synthetic-batch-key-2")
        transcript = self.transcript()
        again = self.accept(preview, key="synthetic-batch-key-2")
        self.assertTrue(again.replayed)
        self.assertEqual(again.status_changes, ())
        self.assertIsNone(again.snapshot)
        self.assertEqual(
            [i.action_request_ids for i in again.items],
            [i.action_request_ids for i in first.items],
        )
        self.assertEqual(
            [[a.course_attempt_id for a in i.recorded] for i in again.items],
            [[a.course_attempt_id for a in i.recorded] for i in first.items],
        )
        self.assertEqual(self.transcript(), transcript)
        with self.assertRaises(ConfirmationClosedError) as raised:
            self.accept(preview, key="synthetic-batch-key-3")
        self.assertEqual(raised.exception.code, "confirmation_already_used")
        # A key used for this request cannot confirm a node change, nor the reverse.
        single = self.preview(MARK, "SYNG 1")
        with self.assertRaises(IdempotencyConflictError):
            self.confirm(single, key="synthetic-batch-key-2")
        self.confirm(single, key="synthetic-single-key-1")
        other = self.batch(self.command(MARK, "SYNG 2"))
        with self.assertRaises(IdempotencyConflictError):
            self.accept(other, key="synthetic-single-key-1")
        self.assertEqual(self.proposals(other), [(ActionStatus.PROPOSED, None)])

    def test_a_cancelled_request_cannot_be_confirmed(self) -> None:
        preview = self.batch(self.command(MARK, "SYN 10"), self.command(MARK, "SYN 11"))
        academic = self.academic()
        token = present(preview.confirmation).token
        for _ in range(2):
            state = self.commands.cancel_batch(
                self.student,
                actor=Actor.student(self.student),
                source=CHAT,
                token=token,
            )
            self.assertIs(state.status, ActionStatus.CANCELLED)
        self.assertEqual(self.proposals(preview), [(ActionStatus.CANCELLED, None)] * 2)
        with self.assertRaises(ConfirmationClosedError) as raised:
            self.accept(preview)
        self.assertEqual(raised.exception.code, "confirmation_cancelled")
        self.assertEqual(self.academic(), academic)
        applied = self.batch(self.command(MARK, "SYN 10"))
        self.accept(applied)
        with self.assertRaises(ConfirmationClosedError):
            self.commands.cancel_batch(
                self.student,
                actor=Actor.student(self.student),
                source=CHAT,
                token=present(applied.confirmation).token,
            )

    def test_a_change_made_elsewhere_makes_the_preview_stale(self) -> None:
        preview = self.batch(self.command(MARK, "SYN 10"), self.command(MARK, "SYN 11"))
        self.confirm(self.preview(MARK, "SYNG 1"))  # a node change in between
        transcript = self.transcript()
        with self.assertRaises(StaleVersionError):
            self.accept(preview)
        self.assertEqual(self.transcript(), transcript)
        self.assertEqual(
            self.proposals(preview),
            [(ActionStatus.REJECTED, "stale_progress_version")] * 2,
        )
        with self.assertRaises(ConfirmationClosedError) as raised:
            self.accept(preview)
        self.assertEqual(raised.exception.code, "confirmation_rejected")

    def test_a_request_expires(self) -> None:
        preview = self.batch(self.command(MARK, "SYN 10"))
        self.clock.advance(minutes=10, milliseconds=1)
        with self.assertRaises(ConfirmationClosedError) as raised:
            self.accept(preview)
        self.assertEqual(raised.exception.code, "confirmation_expired")
        self.assertEqual(self.proposals(preview), [(ActionStatus.EXPIRED, None)])

    def test_new_rules_after_the_preview_close_the_request(self) -> None:
        preview = self.batch(self.command(MARK, "SYN 10"), self.command(MARK, "SYN 11"))
        # SYNTHETIC publication: SYN 40 now requires SYN 11, so the request
        # would also unlock SYN 40, which the student was never shown.
        self._requires(self.e91, "SYN 40", ("SYN 11", "prior", None))
        academic = self.academic()
        with self.assertRaises(PreviewOutdatedError):
            self.accept(preview)
        self.assertEqual(self.academic(), academic)
        self.assertEqual(
            self.proposals(preview), [(ActionStatus.REJECTED, "preview_outdated")] * 2
        )

    def test_a_change_whose_own_effect_moved_is_outdated_even_if_the_total_is_not(
        self,
    ) -> None:
        preview = self.batch(self.command(MARK, "SYN 10"), self.command(MARK, "SYN 11"))
        self.assertIn(
            "SYN 21", [c[0] for c in changes(preview.items[1].status_changes)]
        )
        # SYNTHETIC catalog correction: SYN 21 now needs SYN 10 only. Together the
        # two changes still unlock it, but SYN 10 alone now does, so neither
        # change is the one the student was shown.
        self.connection.execute(
            DELETE_LEAF,
            (self.versions[(self.e91, "SYN 11")], self.versions[(self.e91, "SYN 21")]),
        )
        academic = self.academic()
        with self.assertRaises(PreviewOutdatedError):
            self.accept(preview)
        self.assertEqual(self.academic(), academic)
        self.assertEqual(
            self.proposals(preview), [(ActionStatus.REJECTED, "preview_outdated")] * 2
        )

    def test_a_failure_while_writing_rolls_back_the_whole_request(self) -> None:
        preview = self.batch(self.command(MARK, "SYN 10"), self.command(MARK, "SYN 11"))
        second = self.courses["SYN 11"]
        self.connection.execute(
            "CREATE TEMP TRIGGER fail_second BEFORE INSERT ON course_attempt "
            f"WHEN NEW.course_id = {int(second)} "
            "BEGIN SELECT RAISE(ABORT, 'SYNTHETIC injected failure'); END"
        )
        self.addCleanup(
            self.connection.execute, "DROP TRIGGER IF EXISTS temp.fail_second"
        )
        state = self.state()
        key = self.key()
        with self.assertRaises(ConflictError) as raised:
            self.accept(preview, key=key)
        self.assertIn("SYNTHETIC injected failure", raised.exception.message)
        self.assertEqual(self.state(), state, "the first change is rolled back too")
        self.assertEqual(self.proposals(preview), [(ActionStatus.PROPOSED, None)] * 2)
        self.connection.execute("DROP TRIGGER temp.fail_second")
        outcome = self.accept(preview, key=key)
        self.assertEqual(len(outcome.items), 2)

    def test_only_the_student_confirms_in_the_chat_it_was_proposed_in(self) -> None:
        preview = self.batch(self.command(MARK, "SYN 10"))
        with self.assertRaises(ConfirmationNotPermittedError) as raised:
            self.accept(preview, actor=Actor.assistant(self.student))
        self.assertEqual(raised.exception.code, "student_confirmation_required")
        with self.assertRaises(ConfirmationNotPermittedError) as raised:
            self.accept(preview, source=NODE)
        self.assertEqual(raised.exception.code, "confirmation_source_mismatch")
        other = self.new_student()
        with self.assertRaises(NotFoundError):
            self.commands.confirm_batch(
                other,
                actor=Actor.student(other),
                source=CHAT,
                token=present(preview.confirmation).token,
                idempotency_key=self.key(),
                expected_progress_version=preview.progress_version,
            )
        with self.assertRaises(ConflictError) as mismatch:
            self.commands.confirm_batch(
                self.student,
                actor=Actor.student(self.student),
                source=CHAT,
                token=present(preview.confirmation).token,
                idempotency_key=self.key(),
                expected_progress_version=preview.progress_version + 1,
            )
        self.assertEqual(mismatch.exception.code, "confirmation_version_mismatch")
        self.assertEqual(self.proposals(preview), [(ActionStatus.PROPOSED, None)])

    def test_single_and_batch_tokens_are_not_interchangeable(self) -> None:
        single = self.preview(MARK, "SYN 10", source=CHAT, assistant=True)
        batch = self.batch(self.command(MARK, "SYN 11"))
        with self.assertRaises(NotFoundError) as raised:
            self.commands.confirm_batch(
                self.student,
                actor=Actor.student(self.student),
                source=CHAT,
                token=present(single.confirmation).token,
                idempotency_key=self.key(),
                expected_progress_version=single.progress_version,
            )
        self.assertEqual(raised.exception.code, "confirmation_not_found")
        with self.assertRaises(NotFoundError) as raised:
            self.commands.confirm(
                self.student,
                actor=Actor.student(self.student),
                source=CHAT,
                token=present(batch.confirmation).token,
                idempotency_key=self.key(),
                expected_progress_version=batch.progress_version,
            )
        self.assertEqual(raised.exception.code, "confirmation_not_found")
        with self.assertRaises(NotFoundError):
            self.commands.cancel(
                self.student,
                actor=Actor.student(self.student),
                source=CHAT,
                token=present(batch.confirmation).token,
            )

    def test_a_damaged_request_is_never_applied(self) -> None:
        preview = self.batch(self.command(MARK, "SYN 10"), self.command(MARK, "SYN 11"))
        _, second = present(preview.confirmation).proposal_ids
        self.connection.execute(
            "DELETE FROM action_request WHERE action_request_id = ?", (int(second),)
        )
        academic = self.academic()
        with self.assertRaises(ConflictError) as raised:
            self.accept(preview)
        self.assertEqual(raised.exception.code, "confirmation_unreadable")
        self.assertEqual(self.academic(), academic)


class RecordKindTests(BatchCase):
    def test_placement_and_planned_starts_are_never_completions(self) -> None:
        preview = self.batch(
            self.command(ATTACH, "SYNM 31"),
            self.command(ATTACH, "SYN 20"),
        )
        self.assertEqual(self.statuses_of(preview), [(1, "ready"), (2, "refused")])
        self.assertIs(
            present(preview.items[1].decision).code, RecordCode.EVIDENCE_NOT_APPLICABLE
        )
        outcome = self.accept(preview)
        evidence = present(outcome.items[0].eligibility_evidence)
        self.assertEqual(evidence.source.origin, EvidenceOrigin.CHAT)
        self.assertIs(evidence.verification_status, VerificationStatus.SELF_REPORTED)
        self.assertEqual(outcome.items[0].recorded, ())
        self.assertEqual(outcome.items[0].claim, ClaimType.SELF_REPORTED_PLACEMENT)
        # A self-reported placement needs verification; it is never credit.
        self.assertEqual(self.statuses()["SYNM 31"], DisplayStatus.NEEDS_REVIEW)
        self.assertNotIn("SYNM 31", self.completed())
        planned = self.batch(self.command(PLAN, "SYN 30"))
        before = self.statuses()
        done = self.accept(planned)
        self.assertEqual(done.status_changes, ())
        self.assertEqual(self.statuses(), before)
        self.assertEqual(done.items[0].claim, ClaimType.PLANNED_STARTING_COURSE)

    def test_chat_completions_survive_major_switches(self) -> None:
        preview = self.batch(self.command(MARK, "SYN 10"), self.command(MARK, "SYN 11"))
        self.accept(preview)
        computing = self.statuses()
        version = self.version()
        self.plans.apply_plan_change(
            self.student,
            ChangeMajor(program_edition_id=ProgramEditionId(self.health_91)),
            expected_progress_version=version,
        )
        health = self.statuses()
        self.assertEqual(health["SYN 10"], DisplayStatus.COUNTS)
        self.assertEqual(health["SYN 11"], DisplayStatus.NOT_APPLICABLE)
        # A chat preview made under the other major is stale after the switch.
        stale = self.batch(self.command(MARK, "SYNH 10"))
        self.plans.apply_plan_change(
            self.student,
            ChangeMajor(program_edition_id=ProgramEditionId(self.computing_91)),
            expected_progress_version=self.version(),
        )
        with self.assertRaises(StaleVersionError):
            self.accept(stale)
        self.assertEqual(self.statuses(), computing)

    def test_records_are_ordinary_planner_data_after_confirmation(self) -> None:
        self.accept(self.batch(self.command(MARK, "SYN 10")))
        # The node reverses what chat recorded: one service, one record.
        outcome = self.confirm(self.preview(REVERSE, "SYN 10"))
        self.assertEqual([str(a.reported_code) for a in outcome.retracted], ["SYN 10"])
        self.assertEqual(self.statuses()["SYN 10"], DisplayStatus.AVAILABLE)
