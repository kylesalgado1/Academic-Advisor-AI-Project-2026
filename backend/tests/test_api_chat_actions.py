"""Chat-driven course and minor changes, end to end through the HTTP API.

SYNTHETIC minor-selector catalog (see :mod:`tests.minor_selector_fixtures`)
in a temporary database file; the local model is a scripted stand-in or
absent, so no model or network is used. The student follows the computing
major without a minor: SYNC 20 and SYNG 2 are available, SYNC 30 is locked
behind SYNC 20, SYNR 31 and SYNE 5 are completed but not applied.

The flow: ``POST .../advisor/messages`` reads the message and returns an
uncommitted proposal with a structured ``action``; the client previews that
action with the same services a roadmap node (``course-commands/batch``)
or the minor selector (``plan/changes``) use; only the student's explicit
confirmation of that preview changes anything.
"""

from typing import Any

from academic_advisor.assistant import OllamaError, OllamaErrorKind
from tests.advisor_fixtures import FakeChat
from tests.minor_selector_fixtures import MinorSelectorApiCase


def items_of(action: Any) -> list[dict[str, object]]:
    """The batch-preview items of a proposal's course action."""
    return [
        {
            "operation": action["operation"],
            "course": {k: v for k, v in course.items() if v is not None},
        }
        for course in action["courses"]
    ]


class ChatActionCase(MinorSelectorApiCase):
    def setUp(self) -> None:
        super().setUp()
        state = self.client.app.state  # type: ignore[attr-defined]
        state.embedder = None
        state.chat_model = None

    def use(self, chat: object) -> None:
        self.client.app.state.chat_model = chat  # type: ignore[attr-defined]

    def say(self, message: str) -> Any:
        return self.ok("POST", f"{self.base}/advisor/messages", {"message": message})

    def propose(self, message: str) -> Any:
        reply = self.say(message)
        self.assertEqual(reply["kind"], "proposal", reply)
        proposal = reply["proposal"]
        self.assertFalse(proposal["committed"])
        return proposal

    def preview_batch(self, items: list[dict[str, object]], **extra: object) -> Any:
        return self.ok(
            "POST",
            f"{self.base}/course-commands/batch/preview",
            {"items": items, "source": "chat", **extra},
        )

    def confirm_batch(
        self, preview: Any, *, key: str | None = None, **extra: object
    ) -> Any:
        return self.ok(
            "POST",
            f"{self.base}/course-commands/batch/confirm",
            self.confirmation(preview, key=key, **extra),
        )

    def confirmation(
        self, preview: Any, *, key: str | None = None, **extra: object
    ) -> dict[str, object]:
        confirmation = preview["confirmation"]
        return {
            "token": confirmation["token"],
            "idempotency_key": self.idempotency_key() if key is None else key,
            "expected_progress_version": confirmation["progress_version"],
            "consent": confirmation["consent"],
            "source": "chat",
            **extra,
        }

    def confirm_plan(self, proposal: Any, *, key: str | None = None) -> Any:
        preview = self.preview_change(proposal["action"]["change"])
        self.assertTrue(preview["can_apply"], preview)
        return self.ok(
            "POST",
            f"{self.base}/plan/changes/confirm",
            {
                "change": preview["change"],
                "expected_progress_version": preview["progress_version"],
                "idempotency_key": self.idempotency_key() if key is None else key,
                "source": "chat",
            },
        )

    def academic(self) -> tuple[Any, ...]:
        """Records, plan, and statuses: what only a confirmation may change."""
        counts = tuple(
            self.connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # noqa: S608
            for table in (
                "course_attempt",
                "eligibility_evidence",
                "starting_course_preference",
                "experience_record",
                "external_credit",
                "plan_change",
            )
        )
        roadmap = self.selector_roadmap()
        return counts, roadmap["progress_version"], self.selector_statuses()

    def request_rows(self, *ids: int) -> list[tuple[str, str, str]]:
        found = []
        for request_id in ids:
            row = self.connection.execute(
                "SELECT channel, proposed_by, status FROM action_request "
                "WHERE action_request_id = ?",
                (request_id,),
            ).fetchone()
            found.append((row[0], row[1], row[2]))
        return found


class CourseActionTests(ChatActionCase):
    def test_two_courses_are_previewed_itemized_and_confirmed_together(self) -> None:
        before = self.academic()
        proposal = self.propose("I completed SYNC 20 and SYNG 2")
        self.assertEqual(proposal["status"], "ready", proposal)
        self.assertEqual(
            [item["reference"] for item in proposal["items"]], ["SYNC 20", "SYNG 2"]
        )
        self.assertEqual(proposal["intent"]["interpreted_by"], "rules")
        action = proposal["action"]
        self.assertEqual(action["kind"], "course_commands")
        self.assertEqual(action["operation"], "mark_completed")
        preview = self.preview_batch(
            items_of(action), expected_progress_version=proposal["progress_version"]
        )
        self.assertEqual(preview["proposed_by"], "assistant")
        self.assertEqual(
            [(i["position"], i["status"]) for i in preview["items"]],
            [(1, "ready"), (2, "ready")],
        )
        self.assertIn(
            ["SYNC 30", "locked", "available"],
            [
                [c["course_code"], c["before"], c["after"]]
                for c in preview["status_changes"]
            ],
        )
        self.assertEqual(self.academic(), before, "nothing changes before confirming")
        outcome = self.confirm_batch(preview)
        self.assertFalse(outcome["replayed"])
        statuses = self.selector_statuses()
        self.assertEqual(
            (statuses["SYNC 20"], statuses["SYNG 2"], statuses["SYNC 30"]),
            ("counts", "counts", "available"),
        )
        for item in outcome["items"]:
            (attempt,) = item["recorded"]
            self.assertEqual(attempt["source"]["origin"], "chat")
            self.assertEqual(attempt["verification_status"], "self_reported")
            self.assertIsNone(attempt["grade"])
            self.assertEqual(
                self.request_rows(*item["action_request_ids"]),
                [("chat", "assistant", "applied")],
            )
        # The confirmed answer is the server's state: both views draw from it.
        roadmap = self.selector_roadmap()
        self.assertEqual(outcome["progress_version"], roadmap["progress_version"])
        self.assertEqual(outcome["roadmap"], roadmap["roadmap"])
        self.assertEqual(outcome["courses"], roadmap["courses"])

    def test_a_locked_course_is_refused_from_chat(self) -> None:
        before = self.academic()
        proposal = self.propose("I completed SYNC 30")
        self.assertEqual(proposal["status"], "refused")
        self.assertIsNone(proposal["action"])
        self.assertIn("locked", proposal["message"])
        # Even a hand-made preview cannot complete it, alone or with SYNC 20.
        syn30 = proposal["course"]["course_id"]
        preview = self.preview_batch(
            [
                {"operation": "mark_completed", "course": {"code": "SYNC 20"}},
                {"operation": "mark_completed", "course": {"course_id": syn30}},
            ]
        )
        self.assertEqual([i["status"] for i in preview["items"]], ["ready", "refused"])
        self.assertEqual(preview["items"][1]["decision"]["code"], "course_locked")
        self.assertEqual(self.academic(), before)

    def test_ambiguous_unknown_and_duplicate_references(self) -> None:
        proposal = self.propose("I finished SYNTHETIC Programming")
        self.assertEqual(proposal["status"], "needs_clarification")
        (item,) = proposal["items"]
        candidates = {c["course_code"]: c["course_id"] for c in item["candidates"]}
        self.assertIn("SYNC 20", candidates)
        self.assertIsNone(proposal["action"])
        # The student chooses a candidate: it is previewed by its id.
        chosen = self.preview_batch(
            [
                {
                    "operation": "mark_completed",
                    "course": {"course_id": candidates["SYNC 20"]},
                }
            ]
        )
        self.assertTrue(chosen["can_confirm"])
        duplicate = self.propose("I completed SYNC 20 and sync20")
        self.assertEqual(
            [i["status"] for i in duplicate["items"]], ["ready", "refused"]
        )
        preview = self.preview_batch(items_of(duplicate["action"]))
        self.assertEqual(
            [i["status"] for i in preview["items"]], ["ready", "duplicate"]
        )
        unknown = self.propose("I completed SYNC 404")
        self.assertEqual(unknown["status"], "needs_clarification")

    def test_a_starting_point_is_never_a_completion(self) -> None:
        proposal = self.propose("I am starting at SYNC 30")
        self.assertEqual(proposal["status"], "ready", proposal)
        self.assertIn("not a completed course", proposal["message"])
        statuses = self.selector_statuses()
        preview = self.preview_batch(items_of(proposal["action"]))
        self.assertEqual(preview["status_changes"], [])
        outcome = self.confirm_batch(preview)
        (item,) = outcome["items"]
        self.assertEqual(item["claim"], "planned_starting_course")
        self.assertEqual(item["recorded"], [])
        self.assertEqual(item["starting_course"]["course_code"], "SYNC 30")
        self.assertEqual(self.selector_statuses(), statuses)
        self.assertEqual(self.selector_statuses()["SYNC 30"], "locked")

    def test_transfer_credit_and_experience_are_never_recorded_from_chat(self) -> None:
        before = self.academic()
        for message in (
            "I have AP credit for SYNC 20",
            "I took SYNC 20 at a community college",
            "I have coding experience",
        ):
            with self.subTest(message):
                proposal = self.propose(message)
                self.assertEqual(proposal["status"], "form_required", proposal)
                self.assertIsNone(proposal["action"])
        self.assertEqual(self.academic(), before)

    def test_cancel_stale_and_replayed_confirmations(self) -> None:
        action = self.propose("I completed SYNC 20 and SYNG 2")["action"]
        cancelled = self.preview_batch(items_of(action))
        state = self.ok(
            "POST",
            f"{self.base}/course-commands/batch/cancel",
            {"token": cancelled["confirmation"]["token"], "source": "chat"},
        )
        self.assertEqual(state["status"], "cancelled")
        self.fails(
            "POST",
            f"{self.base}/course-commands/batch/confirm",
            self.confirmation(cancelled),
            status=409,
            code="confirmation_cancelled",
        )
        stale = self.preview_batch(items_of(action))
        # A node change in between (the same student, the same service).
        syng2 = stale["items"][1]["decision"]["course_id"]
        node = self.ok(
            "POST",
            f"{self.base}/course-commands/preview",
            {"operation": "mark_completed", "course": {"course_id": syng2}},
        )
        self.ok(
            "POST",
            f"{self.base}/course-commands/confirm",
            {
                "token": node["confirmation"]["token"],
                "idempotency_key": self.idempotency_key(),
                "expected_progress_version": node["progress_version"],
                "consent": [],
            },
        )
        before = self.academic()
        self.fails(
            "POST",
            f"{self.base}/course-commands/batch/confirm",
            self.confirmation(stale),
            status=409,
            code="stale_progress_version",
        )
        self.assertEqual(
            self.academic(), before, "a refused confirmation writes nothing"
        )
        fresh = self.preview_batch(items_of(action))
        self.assertEqual([i["status"] for i in fresh["items"]], ["ready", "refused"])
        first = self.confirm_batch(fresh, key="chat-synthetic-key-1")
        again = self.confirm_batch(fresh, key="chat-synthetic-key-1")
        self.assertTrue(again["replayed"])
        self.assertEqual(again["status_changes"], [])
        self.assertEqual(
            [i["action_request_ids"] for i in again["items"]],
            [i["action_request_ids"] for i in first["items"]],
        )
        self.fails(
            "POST",
            f"{self.base}/course-commands/batch/confirm",
            self.confirmation(fresh, key="chat-synthetic-key-2"),
            status=409,
            code="confirmation_already_used",
        )

    def test_the_assistant_cannot_confirm_and_requests_are_bounded(self) -> None:
        self.fails(
            "POST",
            f"{self.base}/course-commands/batch/preview",
            {"items": [], "source": "chat"},
            status=422,
            code="invalid_request",
        )
        six = [{"operation": "mark_completed", "course": {"code": "SYNC 20"}}] * 6
        self.fails(
            "POST",
            f"{self.base}/course-commands/batch/preview",
            {"items": six, "source": "chat"},
            status=422,
            code="invalid_request",
        )
        preview = self.preview_batch(
            [{"operation": "mark_completed", "course": {"code": "SYNC 20"}}]
        )
        self.fails(
            "POST",
            f"{self.base}/course-commands/batch/confirm",
            self.confirmation(preview, source="node"),
            status=409,
            code="confirmation_source_mismatch",
        )
        self.fails(
            "POST",
            f"{self.base}/course-commands/batch/confirm",
            {**self.confirmation(preview), "consent": [1]},
            status=409,
            code="cascade_consent_mismatch",
        )


class ModelReadingTests(ChatActionCase):
    def test_the_local_model_reads_the_request_and_the_server_checks_it(self) -> None:
        chat = FakeChat(
            '{"intent": "mark_completed", "courses": [{"code": "SYNC 20"}, '
            '{"code": "SYNG 2"}]}'
        )
        self.use(chat)
        reply = self.say("Put down that I finished SYNC 20 and SYNG 2 this term")
        self.assertEqual(reply["interpretation"]["reader"], "model")
        self.assertEqual(reply["interpretation"]["model"], "used")
        proposal = reply["proposal"]
        self.assertEqual(proposal["intent"]["interpreted_by"], "model")
        self.assertEqual(
            [c["code"] for c in proposal["intent"]["courses"]], ["SYNC 20", "SYNG 2"]
        )
        self.assertEqual(proposal["status"], "ready")
        self.assertEqual(len(chat.calls), 1)

    def test_malicious_or_hallucinated_model_output_changes_nothing(self) -> None:
        before = self.academic()
        malicious = (
            '{"intent": "mark_completed", "courses": [{"code": "SYNC 30"}], '
            '"grade": "A", "verified": true}'
        )
        self.use(FakeChat(malicious))
        reply = self.say("I completed SYNC 20")
        self.assertEqual(reply["interpretation"]["model"], "rejected_output")
        self.assertEqual(reply["interpretation"]["reader"], "rules")
        proposal = reply["proposal"]
        self.assertEqual([i["reference"] for i in proposal["items"]], ["SYNC 20"])
        self.use(
            FakeChat(
                '{"intent": "mark_completed", "courses": [{"code": "SYNC 130"}]}',
                OllamaError(OllamaErrorKind.UNAVAILABLE, "SYNTHETIC offline"),
            )
        )
        reply = self.say("Put down that I wrapped up the data course")
        self.assertEqual(reply["kind"], "explanation")
        self.assertEqual(reply["interpretation"]["model"], "rejected_output")
        self.assertIn("nothing is proposed", reply["interpretation"]["note"])
        self.assertEqual(self.academic(), before)

    def test_a_model_timeout_falls_back_to_the_rules_or_says_chat_is_unavailable(
        self,
    ) -> None:
        chat = FakeChat(OllamaError(OllamaErrorKind.TIMEOUT, "SYNTHETIC slow"))
        self.use(chat)
        reply = self.say("I completed SYNC 20 and SYNG 2")
        self.assertEqual(reply["kind"], "proposal")
        self.assertEqual(reply["interpretation"]["model"], "timeout")
        self.assertEqual(reply["interpretation"]["reader"], "rules")
        self.assertIn("did not answer in time", reply["interpretation"]["note"])
        self.assertEqual(reply["proposal"]["status"], "ready")
        chat = FakeChat(OllamaError(OllamaErrorKind.TIMEOUT, "SYNTHETIC slow"))
        self.use(chat)
        reply = self.say("Put down that I wrapped up SYNC 20")
        self.assertEqual(reply["kind"], "explanation")
        self.assertIn("Chat requests are unavailable", reply["interpretation"]["note"])
        self.assertEqual(reply["explanation"]["narrative_status"], "timeout")
        self.assertEqual(len(chat.calls), 1, "an unreachable model is asked once")


class MinorActionTests(ChatActionCase):
    def plan_history(self) -> list[Any]:
        changes: list[Any] = self.ok("GET", f"{self.base}/plan/history")["changes"]
        return changes

    def test_add_change_and_remove_the_minor_from_chat(self) -> None:
        add = self.propose("Add a math minor")
        self.assertEqual(add["action"]["kind"], "plan_change")
        self.assertEqual(add["action"]["change"]["kind"], "add_minor")
        added = self.confirm_plan(add)
        self.assertEqual(
            added["combined"]["minor"]["title"], "SYNTHETIC Mathematics minor"
        )
        self.assertEqual(self.selector_statuses()["SYNR 31"], "counts")
        change = self.propose("Change my minor to statistics")
        self.assertEqual(change["action"]["change"]["kind"], "change_minor")
        self.assertEqual(
            change["action"]["change"]["replaces"],
            self.selector.programs["mathematics"],
        )
        changed = self.confirm_plan(change)
        self.assertEqual(
            changed["combined"]["minor"]["title"], "SYNTHETIC Statistics minor"
        )
        remove = self.propose("Remove my minor")
        self.assertEqual(remove["action"]["change"]["kind"], "remove_minor")
        removed = self.confirm_plan(remove)
        self.assertIsNone(removed["combined"]["minor"])
        chat = self.plan_history()[-3:]
        self.assertEqual([c["source"]["origin"] for c in chat], ["chat"] * 3)
        self.assertEqual(
            self.request_rows(*(c["source"]["action_request_id"] for c in chat)),
            [("chat", "assistant", "applied")] * 3,
        )
        self.assertEqual(self.propose("Remove my minor")["status"], "refused")

    def test_chat_cannot_change_the_major_or_bypass_plan_rules(self) -> None:
        major = self.minor_change("change_major", "health")
        preview = self.preview_change(major)
        self.fails(
            "POST",
            f"{self.base}/plan/changes/confirm",
            {
                "change": preview["change"],
                "expected_progress_version": preview["progress_version"],
                "idempotency_key": self.idempotency_key(),
                "source": "chat",
            },
            status=422,
            code="chat_plan_change_not_allowed",
        )
        self.apply_change(major)
        refused = self.propose("Add a statistics minor")
        self.assertEqual(refused["status"], "refused")
        self.assertIsNone(refused["action"])
        before = self.academic()
        stats = self.preview_change(self.minor_change("add_minor", "statistics"))
        self.fails(
            "POST",
            f"{self.base}/plan/changes/confirm",
            {
                "change": stats["change"],
                "expected_progress_version": stats["progress_version"],
                "idempotency_key": self.idempotency_key(),
                "source": "chat",
            },
            status=409,
            code="combination_prohibited",
        )
        self.assertEqual(self.academic(), before)

    def test_chat_changes_survive_major_switches(self) -> None:
        action = self.propose("I completed SYNC 20")["action"]
        self.confirm_batch(self.preview_batch(items_of(action)))
        self.assertEqual(self.selector_statuses()["SYNC 20"], "counts")
        self.apply_change(self.minor_change("change_major", "health"))
        roadmap = self.selector_roadmap()
        nodes = {n["course_code"]: n for n in roadmap["roadmap"]["nodes"]}
        self.assertTrue(nodes["SYNC 20"]["completed"])
        self.assertEqual(nodes["SYNC 20"]["status"], "not_applicable")
        self.apply_change(self.minor_change("change_major", "computing"))
        self.assertEqual(self.selector_statuses()["SYNC 20"], "counts")
