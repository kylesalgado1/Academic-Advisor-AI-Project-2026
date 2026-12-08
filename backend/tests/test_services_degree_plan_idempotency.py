"""Idempotent, confirmed plan changes in DegreePlanService (SYNTHETIC data only).

With an idempotency key, a plan change is authorized by an applied
``plan_settings`` action request that its history entry cites; the same
confirmation again replays the first outcome without writing, and a key
cannot confirm a different change.
"""

import json
import unittest

from academic_advisor.domain import (
    ActionChannel,
    ActionKind,
    ActionStatus,
    CatalogEditionId,
    ConflictError,
    InvalidInputError,
    PlanChangeOrigin,
    ProgramEditionId,
    ProposedBy,
    SelectionRole,
)
from academic_advisor.services.degree_plan import (
    PLAN_CHANGE_SCHEMA,
    AddMinor,
    ChangeCatalogYear,
    ChangeMajor,
    ChangeMinor,
    PlanChangeChannel,
    PlanChangeOutcome,
    PlanCommandKind,
    RemoveMinor,
    command_json,
)
from tests.repository_fixtures import present
from tests.synthetic_catalog import rows
from tests.transition_fixtures import TransitionTestCase


class IdempotentPlanChangeTests(TransitionTestCase):
    def minor(self) -> AddMinor:
        return AddMinor(program_edition_id=ProgramEditionId(self.minor_91))

    def apply(
        self,
        change: object,
        key: str | None = "plan-key-0001",
        version: int | None = None,
    ) -> PlanChangeOutcome:
        return self.plans.apply_plan_change(
            self.student,
            change,  # type: ignore[arg-type]
            expected_progress_version=self.version() if version is None else version,
            idempotency_key=key,
        )

    def plan_requests(self) -> list[tuple[object, ...]]:
        return rows(
            self.connection,
            "SELECT action_request_id, action_kind, status, selection_role, "
            "program_edition_id, catalog_edition_id, proposed_by, request_json, "
            "preview_json, idempotency_key, confirmation_token_sha256 "
            "FROM action_request WHERE channel = 'plan_settings' "
            "ORDER BY action_request_id",
        )

    def test_a_confirmed_change_cites_an_applied_request(self) -> None:
        version = self.version()
        outcome = self.apply(self.minor())
        (
            (
                request_id,
                kind,
                status,
                role,
                program,
                catalog,
                proposer,
                request,
                preview,
                key,
                token,
            ),
        ) = self.plan_requests()
        self.assertEqual(
            (kind, status, role, program, catalog, proposer, token),
            (
                ActionKind.SELECT_PROGRAM.value,
                ActionStatus.APPLIED.value,
                SelectionRole.MINOR.value,
                self.minor_91,
                None,
                ProposedBy.STUDENT.value,
                None,
            ),
        )
        stored = json.loads(str(request))
        self.assertEqual(stored["schema"], PLAN_CHANGE_SCHEMA)
        self.assertEqual(stored["change"], command_json(self.minor()))
        self.assertIsNone(stored["current_plan"]["minor_program_edition_id"])
        self.assertEqual(
            stored["proposed_plan"]["minor_program_edition_id"], self.minor_91
        )
        self.assertIn("double_use_undetermined", json.loads(str(preview))["issues"])
        self.assertTrue(str(key).startswith("plan-"))
        self.assertNotIn("plan-key-0001", str(key))
        change = present(outcome.change)
        self.assertEqual(change.source.action_request_id, request_id)
        self.assertEqual(change.source.origin.value, ActionChannel.PLAN_SETTINGS.value)
        self.assertFalse(outcome.replayed)
        self.assertIsNotNone(outcome.snapshot)
        self.assertGreater(outcome.progress_version, version)

    def test_the_same_confirmation_replays_without_writing(self) -> None:
        version = self.version()
        first = self.apply(self.minor(), version=version)
        state = self.state()
        again = self.apply(self.minor(), version=version)
        self.assertTrue(again.replayed)
        self.assertIsNone(again.snapshot)
        self.assertEqual(again.change, first.change)
        self.assertEqual(again.progress_version, first.progress_version)
        self.assertEqual(again.plan, first.plan)
        self.assertEqual(self.state(), state)

    def test_a_key_confirms_only_one_change(self) -> None:
        version = self.version()
        self.apply(self.minor(), version=version)
        state = self.state()
        for change, at in (
            (RemoveMinor(), version),
            (self.minor(), self.version()),
        ):
            with self.subTest(change=change, version=at):
                with self.assertRaises(ConflictError) as raised:
                    self.apply(change, version=at)
                self.assertEqual(raised.exception.code, "idempotency_key_reused")
        self.assertEqual(self.state(), state)

    def test_without_a_key_nothing_extra_is_stored(self) -> None:
        outcome = self.apply(self.minor(), key=None)
        self.assertEqual(self.plan_requests(), [])
        self.assertIsNone(present(outcome.change).source.action_request_id)

    def test_selecting_the_current_value_stores_no_request(self) -> None:
        self.apply(self.minor(), key="plan-key-first")
        state = self.state()
        outcome = self.apply(self.minor(), key="plan-key-second")
        self.assertIsNone(outcome.change)
        self.assertFalse(outcome.replayed)
        self.assertEqual(self.state(), state)

    def test_each_kind_of_change_names_its_own_targets(self) -> None:
        _, other_minor = self.catalog.program_with_edition(
            self.e91, "minor", key="synthetic-idempotency-minor"
        )
        self._set(self.e91, "minor", ("SYN 10",), other_minor)
        steps = (
            (self.minor(), ("select_program", "minor", self.minor_91, None)),
            (
                ChangeMinor(
                    program_edition_id=ProgramEditionId(other_minor),
                    replaces=ProgramEditionId(self.minor_91),
                ),
                ("select_program", "minor", other_minor, None),
            ),
            (RemoveMinor(), ("remove_program", "minor", None, None)),
            (
                ChangeMajor(program_edition_id=ProgramEditionId(self.health_91)),
                ("select_program", "major", self.health_91, None),
            ),
            (
                ChangeCatalogYear(catalog_edition_id=CatalogEditionId(self.e92)),
                ("set_catalog_edition", None, None, self.e92),
            ),
        )
        for index, (change, _) in enumerate(steps):
            self.apply(change, key=f"plan-step-key-{index}")
        self.assertEqual(
            [request[1:2] + request[3:6] for request in self.plan_requests()],
            [targets for _, targets in steps],
        )
        self.assertEqual(
            [change.kind for change, _ in steps],
            [
                PlanCommandKind.ADD_MINOR,
                PlanCommandKind.CHANGE_MINOR,
                PlanCommandKind.REMOVE_MINOR,
                PlanCommandKind.CHANGE_MAJOR,
                PlanCommandKind.CHANGE_CATALOG_YEAR,
            ],
        )
        history = self.plans.list_plan_changes(self.student)
        cited = [entry.source.action_request_id for entry in history[2:]]
        self.assertEqual(cited, [request[0] for request in self.plan_requests()])

    def test_a_failure_after_the_request_rolls_everything_back(self) -> None:
        self.connection.execute(
            "CREATE TEMP TRIGGER fail_plan_change BEFORE INSERT ON plan_change "
            "BEGIN SELECT RAISE(ABORT, 'SYNTHETIC injected failure'); END"
        )
        state = self.state()
        with self.assertRaises(ConflictError):
            self.apply(self.minor())
        self.assertEqual(self.state(), state)
        self.assertEqual(self.plan_requests(), [])
        self.connection.execute("DROP TRIGGER temp.fail_plan_change")
        retried = self.apply(self.minor())
        self.assertFalse(retried.replayed)

    def test_stale_and_malformed_confirmations(self) -> None:
        with self.assertRaises(ConflictError) as stale:
            self.apply(self.minor(), version=self.version() + 1)
        self.assertEqual(stale.exception.code, "stale_progress_version")
        for key in ("short", "has spaces!", "x" * 129, 12345678):
            with self.subTest(key=key), self.assertRaises(InvalidInputError) as raised:
                self.apply(self.minor(), key=key)  # type: ignore[arg-type]
            self.assertEqual(raised.exception.field, "idempotency_key")
        for version in (-1, True, "3"):
            with self.subTest(version=version), self.assertRaises(InvalidInputError):
                self.apply(self.minor(), version=version)  # type: ignore[arg-type]
        self.assertEqual(self.plan_requests(), [])

    def test_command_json_names_only_ids(self) -> None:
        self.assertEqual(
            command_json(ChangeMinor(program_edition_id=ProgramEditionId(5))),
            {"kind": "change_minor", "program_edition_id": 5, "replaces": None},
        )
        self.assertEqual(
            command_json(ChangeCatalogYear(catalog_edition_id=CatalogEditionId(2))),
            {"kind": "change_catalog_year", "catalog_edition_id": 2},
        )
        self.assertEqual(
            command_json(RemoveMinor()),
            {"kind": "remove_minor", "program_edition_id": None},
        )


class ChatPlanChangeTests(TransitionTestCase):
    """The same plan-change use case, confirmed in chat (minor changes only)."""

    def chat(
        self, change: object, key: str | None = "chat-plan-key-0001"
    ) -> PlanChangeOutcome:
        return self.plans.apply_plan_change(
            self.student,
            change,  # type: ignore[arg-type]
            expected_progress_version=self.version(),
            idempotency_key=key,
            source=PlanChangeChannel.CHAT,
        )

    def test_a_chat_confirmation_is_labeled_chat_and_proposed_by_the_assistant(
        self,
    ) -> None:
        outcome = self.chat(
            AddMinor(program_edition_id=ProgramEditionId(self.minor_91))
        )
        change = present(outcome.change)
        self.assertIs(change.source.origin, PlanChangeOrigin.CHAT)
        ((channel, proposer, status),) = rows(
            self.connection,
            "SELECT channel, proposed_by, status FROM action_request "
            "WHERE action_request_id = ?",
            (present(change.source.action_request_id),),
        )
        self.assertEqual(
            (channel, proposer, status),
            (
                ActionChannel.CHAT.value,
                ProposedBy.ASSISTANT.value,
                ActionStatus.APPLIED.value,
            ),
        )
        replay = self.plans.apply_plan_change(
            self.student,
            AddMinor(program_edition_id=ProgramEditionId(self.minor_91)),
            expected_progress_version=outcome.progress_version - 1,
            idempotency_key="chat-plan-key-0001",
            source=PlanChangeChannel.CHAT,
        )
        self.assertTrue(replay.replayed)
        # The same key confirmed from the plan bar is another confirmation.
        with self.assertRaises(ConflictError) as raised:
            self.plans.apply_plan_change(
                self.student,
                AddMinor(program_edition_id=ProgramEditionId(self.minor_91)),
                expected_progress_version=outcome.progress_version - 1,
                idempotency_key="chat-plan-key-0001",
            )
        self.assertEqual(raised.exception.code, "idempotency_key_reused")
        removed = self.chat(RemoveMinor(), key="chat-plan-key-0002")
        self.assertIs(present(removed.change).source.origin, PlanChangeOrigin.CHAT)

    def test_chat_changes_only_the_minor_and_always_with_a_key(self) -> None:
        version = self.version()
        for change in (
            ChangeMajor(program_edition_id=ProgramEditionId(self.health_91)),
            ChangeCatalogYear(catalog_edition_id=CatalogEditionId(self.e92)),
        ):
            with self.subTest(change), self.assertRaises(InvalidInputError) as raised:
                self.chat(change)
            self.assertEqual(raised.exception.code, "chat_plan_change_not_allowed")
        with self.assertRaises(InvalidInputError) as raised:
            self.chat(
                AddMinor(program_edition_id=ProgramEditionId(self.minor_91)), key=None
            )
        self.assertEqual(raised.exception.code, "idempotency_key_required")
        with self.assertRaises(InvalidInputError):
            self.plans.apply_plan_change(
                self.student,
                RemoveMinor(),
                expected_progress_version=version,
                source="onboarding",  # type: ignore[arg-type]
            )
        self.assertEqual(self.version(), version)


if __name__ == "__main__":
    unittest.main()
