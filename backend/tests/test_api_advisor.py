"""POST /students/{id}/advisor/messages: explanations and uncommitted proposals.

SYNTHETIC minor-selector catalog (computing and health majors, mathematics and
statistics minors) in a temporary database file. The chat model is a scripted
stand-in or the real HTTP client pointed at a loopback port nothing listens
on (Ollama offline); no model or network is used.
"""

from typing import Any, cast

from academic_advisor.assistant import (
    ChatReply,
    OllamaChatModel,
    OllamaClient,
    OllamaError,
    OllamaErrorKind,
)
from tests.advisor_fixtures import FakeChat, closed_port, statements
from tests.minor_selector_fixtures import MinorSelectorApiCase


class AdvisorApiCase(MinorSelectorApiCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.app.state.embedder = None  # type: ignore[attr-defined]
        self.client.app.state.chat_model = None  # type: ignore[attr-defined]

    def use(self, chat: object) -> None:
        self.client.app.state.chat_model = chat  # type: ignore[attr-defined]

    def ask(
        self, message: str, *, status: int = 200, course_id: int | None = None
    ) -> Any:
        body: dict[str, object] = {"message": message}
        if course_id is not None:
            body["course_id"] = course_id
        return self.ok("POST", f"{self.base}/advisor/messages", body, status)

    def explain(self, message: str, *, course_id: int | None = None) -> Any:
        reply = self.ask(message, course_id=course_id)
        self.assertEqual(reply["kind"], "explanation", reply)
        self.assertIsNone(reply["proposal"])
        return reply["explanation"]

    def propose(self, message: str) -> Any:
        reply = self.ask(message)
        self.assertEqual(reply["kind"], "proposal", reply)
        self.assertIsNone(reply["explanation"])
        proposal = reply["proposal"]
        self.assertFalse(proposal["committed"])
        self.assertTrue(proposal["requires_confirmation"])
        return proposal

    def fact(self, explanation: Any, fragment: str) -> Any:
        for fact in explanation["facts"]:
            if fragment in fact["text"]:
                return fact
        self.fail(f"No fact mentions {fragment!r}: {explanation['facts']}")

    def observed(self) -> tuple[Any, ...]:
        """Everything a read-only request must leave exactly as it was."""
        roadmap = self.selector_roadmap()
        rows = self.connection.execute("SELECT count(*) FROM action_request").fetchone()
        plan = self.ok("GET", f"{self.base}/plan")
        return (
            roadmap["progress_version"],
            self.selector_statuses(),
            rows[0],
            plan["plan"],
        )


class ExplanationTests(AdvisorApiCase):
    def test_locked_course_is_explained_from_verified_facts_without_a_model(
        self,
    ) -> None:
        before = self.observed()
        explanation = self.explain("Why is SYNC 30 locked?")
        self.assertEqual(explanation["topic"], "course")
        self.assertEqual(explanation["subjects"], ["SYNC 30"])
        status = self.fact(explanation, "SYNC 30 (SYNTHETIC Data Structures)")
        self.assertIn("Locked", status["text"])
        missing = self.fact(explanation, "Not met for SYNC 30")
        self.assertIn("SYNC 20", missing["course_codes"])
        self.assertTrue(missing["citations"])
        self.assertTrue(missing["citations"][0]["url"].startswith("https://"))
        self.fact(explanation, "cannot be marked complete from the roadmap or chat")
        self.assertEqual([f["key"] for f in explanation["facts"]][:2], ["F1", "F2"])
        self.assertEqual(explanation["narrative_status"], "off")
        self.assertEqual(explanation["narrative"], [])
        self.assertIsNone(explanation["model"])
        self.assertIn("SYNC 30", explanation["answer"])
        codes = [n["code"] for n in explanation["notices"]]
        self.assertIn("advisor_decides_nothing", codes)
        # No passage index for this catalog: an explicit retrieval status.
        self.assertEqual(explanation["retrieval"]["status"], "index_empty")
        self.assertEqual(explanation["sources"], [])
        self.assertEqual(self.observed(), before)

    def test_ollama_offline_returns_the_verified_answer_and_says_why(self) -> None:
        offline = OllamaChatModel(
            OllamaClient(f"http://127.0.0.1:{closed_port()}", timeout_seconds=2),
            "qwen3:8b",
        )
        self.use(offline)
        before = self.observed()
        explanation = self.explain("Why is SYNC 30 locked?")
        self.assertEqual(explanation["narrative_status"], "unavailable")
        self.assertIn("not reachable", explanation["narrative_message"])
        self.assertEqual(explanation["model"], "qwen3:8b")
        self.fact(explanation, "Not met for SYNC 30")
        # A request is still read by the phrase rules and validated.
        proposal = self.propose("I completed SYNC 20")
        self.assertEqual(proposal["status"], "ready")
        self.assertEqual(self.observed(), before)

    def test_checked_wording_is_shown_with_its_sources(self) -> None:
        chat = FakeChat(
            statements(
                ("SYNC 30 is locked because SYNC 20 is not completed.", ["F2", "F3"]),
                ("Whether anything else applies is not verified.", ["F1"]),
            )
        )
        self.use(chat)
        explanation = self.explain("Why is SYNC 30 locked?")
        self.assertEqual(explanation["narrative_status"], "checked", explanation)
        self.assertEqual(
            explanation["narrative"][0],
            {
                "text": "SYNC 30 is locked because SYNC 20 is not completed.",
                "sources": ["F2", "F3"],
            },
        )
        self.assertEqual(explanation["model"], "synthetic-chat:latest")
        context = chat.context()
        self.assertEqual(context["question"], "Why is SYNC 30 locked?")
        sent = cast(list[dict[str, str]], context["facts"])
        self.assertEqual(
            [f["id"] for f in sent], [f["key"] for f in explanation["facts"]]
        )
        _, schema = chat.calls[0]
        self.assertIn("statements", str(schema))

    def test_unsupported_wording_is_rejected_and_facts_remain(self) -> None:
        cases = {
            "contradicts_facts": statements(("SYNC 30 is available now.", ["F2"])),
            "invalid_citation": statements(("SYNC 30 is locked.", ["F2", "S9"])),
            "uncited_statement": statements(("SYNC 30 is locked.", [])),
            "ungrounded_claim": statements(("SYNZ 99 is available.", ["F2"])),
            "malformed_output": "SYNC 30 is locked, trust me.",
            "empty_output": "",
        }
        for status, content in cases.items():
            with self.subTest(status):
                self.use(FakeChat(content))
                explanation = self.explain("Why is SYNC 30 locked?")
                self.assertEqual(explanation["narrative_status"], status)
                self.assertEqual(explanation["narrative"], [])
                self.assertTrue(explanation["narrative_message"])
                self.fact(explanation, "Not met for SYNC 30")

    def test_model_failures_fall_back_to_verified_facts(self) -> None:
        failures: dict[str, ChatReply | OllamaError] = {
            "unavailable": OllamaError(OllamaErrorKind.UNAVAILABLE, "refused"),
            "timeout": OllamaError(OllamaErrorKind.TIMEOUT, "slow"),
            "model_missing": OllamaError(OllamaErrorKind.MODEL_MISSING, "pull it"),
            "service_error": OllamaError(OllamaErrorKind.HTTP_ERROR, "500"),
            "model_loading": ChatReply(
                model="synthetic-chat:latest", content="", done_reason="load"
            ),
        }
        for status, failure in failures.items():
            with self.subTest(status):
                self.use(FakeChat(failure))
                explanation = self.explain("Why is SYNC 30 locked?")
                self.assertEqual(explanation["narrative_status"], status)
                self.fact(explanation, "Not met for SYNC 30")

    def test_major_switch_is_previewed_not_applied(self) -> None:
        before = self.observed()
        explanation = self.explain(
            "What changes if I switch from Computing to Health Science?"
        )
        self.assertEqual(explanation["topic"], "major_switch")
        self.assertEqual(explanation["target_program"], "SYNTHETIC Health Science BS")
        kept = self.fact(explanation, "keeps every record unchanged")
        self.assertIn("5 course records", kept["text"])
        change = self.fact(explanation, "SYNC 10 counts toward your plan (green) now")
        self.assertIn("orange", change["text"])
        self.assertEqual(change["course_codes"], ["SYNC 10"])
        self.fact(explanation, "top-level requirements")
        self.assertEqual(self.observed(), before)

    def test_switch_wording_may_describe_the_previewed_plan(self) -> None:
        self.use(
            FakeChat(
                statements(
                    (
                        "After the switch SYNC 10 would no longer count toward your "
                        "plan.",
                        ["F3"],
                    ),
                    ("Your records stay unchanged.", ["F2"]),
                )
            )
        )
        explanation = self.explain("What changes if I switch to Health Science?")
        self.assertEqual(explanation["narrative_status"], "checked", explanation)

    def test_unidentified_switch_target_is_an_open_question(self) -> None:
        explanation = self.explain("What changes if I change my major?")
        self.assertEqual(explanation["topic"], "major_switch")
        # One other major exists, so it is the one previewed.
        self.assertEqual(explanation["target_program"], "SYNTHETIC Health Science BS")

    def test_minor_question_lists_verified_and_pending_parts(self) -> None:
        explanation = self.explain("Can I add the statistics minor?")
        self.assertEqual(explanation["topic"], "minor")
        self.assertEqual(explanation["target_program"], "SYNTHETIC Statistics minor")
        codes = [q["code"] for q in explanation["open_questions"]]
        self.assertIn("minor_rules_pending", codes)
        overview = self.explain("Which minors can I add?")
        self.fact(overview, "Minors published for your catalog year")

    def test_codes_missing_from_the_published_catalog_are_not_verified(self) -> None:
        explanation = self.explain("Why is SYNZ 999 locked?")
        self.assertEqual(explanation["subjects"], [])
        unpublished = [
            q
            for q in explanation["open_questions"]
            if q["code"] == "course_not_published"
        ]
        self.assertEqual([q["course_codes"] for q in unpublished], [["SYNZ 999"]])

    def test_general_question_lists_progress_and_says_what_is_not_verified(
        self,
    ) -> None:
        explanation = self.explain("How am I doing?")
        self.assertEqual(explanation["topic"], "general")
        self.fact(explanation, "Your roadmap shows")
        codes = [q["code"] for q in explanation["open_questions"]]
        self.assertIn("question_not_specific", codes)

    def test_selected_course_and_self_reported_basis(self) -> None:
        roadmap = self.selector_roadmap()
        ids = {n["course_code"]: n["course_id"] for n in roadmap["roadmap"]["nodes"]}
        explanation = self.explain("Does it count?", course_id=ids["SYNC 10"])
        self.assertEqual(explanation["subjects"], ["SYNC 10"])
        self.fact(explanation, "SYNC 10 counts toward")
        codes = [q["code"] for q in explanation["open_questions"]]
        self.assertIn("self_reported", codes)

    def test_student_without_catalog_year_gets_an_open_question(self) -> None:
        created = self.ok(
            "POST", "/api/v1/students", {"display_name": "SYNTHETIC new"}, 201
        )
        chat = FakeChat()
        self.use(chat)
        reply = self.ok(
            "POST",
            f"/api/v1/students/{created['student_id']}/advisor/messages",
            {"message": "Why is SYNC 30 locked?"},
        )
        explanation = reply["explanation"]
        self.assertEqual(explanation["facts"], [])
        self.assertEqual(
            explanation["open_questions"][0]["code"], "catalog_year_required"
        )
        self.assertEqual(explanation["narrative_status"], "skipped")
        self.assertIsNone(explanation["retrieval"])
        self.assertEqual(chat.calls, [])

    def test_invalid_requests(self) -> None:
        url = f"{self.base}/advisor/messages"
        for body in (
            {"message": ""},
            {"message": "x" * 501},
            {"message": "hi", "x": 1},
        ):
            with self.subTest(body=str(body)[:40]):
                self.fails("POST", url, body, status=422, code="invalid_request")
        self.fails("POST", url, {"message": "   "}, status=422, code="message_empty")
        self.fails(
            "POST",
            "/api/v1/students/999999/advisor/messages",
            {"message": "hi"},
            status=404,
            code="not_found",
        )
        other = self.ok("GET", self.student_url("/roadmap"))["roadmap"]["nodes"][0]
        self.fails(
            "POST",
            url,
            {"message": "Why?", "course_id": other["course_id"]},
            status=422,
            code="course_other_university",
        )


class ProposalTests(AdvisorApiCase):
    def test_completed_available_course_is_ready_but_not_applied(self) -> None:
        before = self.observed()
        proposal = self.propose("I completed SYNC 20")
        self.assertEqual(proposal["status"], "ready", proposal)
        self.assertEqual(proposal["intent"]["kind"], "mark_completed")
        self.assertEqual(proposal["intent"]["interpreted_by"], "rules")
        self.assertEqual(proposal["course"]["course_code"], "SYNC 20")
        self.assertEqual(proposal["course"]["status"], "available")
        self.assertIn("Nothing changes until you confirm.", proposal["effects"])
        self.assertTrue(proposal["facts"])
        self.assertEqual(self.observed(), before)

    def test_locked_course_cannot_be_completed_from_chat(self) -> None:
        proposal = self.propose("I have completed SYNC 30.")
        self.assertEqual(proposal["status"], "refused")
        self.assertIn("locked", proposal["message"].lower())
        self.assertEqual(proposal["effects"], [])

    def test_unknown_course_asks_for_clarification(self) -> None:
        proposal = self.propose("I completed SYNQ 404")
        self.assertEqual(proposal["status"], "needs_clarification")
        proposal = self.propose("I finished Programming")
        self.assertEqual(proposal["status"], "needs_clarification")
        self.assertTrue(proposal["candidates"])

    def test_planned_starting_course_is_never_credit(self) -> None:
        # A locked course on the roadmap can be the planned start: no credit.
        proposal = self.propose("I plan to start at SYNC 30")
        self.assertEqual(proposal["status"], "ready", proposal)
        self.assertEqual(proposal["intent"]["kind"], "record_planned")
        self.assertIn("not a completed course", proposal["message"])
        self.assertEqual(proposal["action"]["operation"], "record_planned")
        # The confirmation would refuse a course off the roadmap, so does chat.
        off = self.propose("I plan to start at SYNR 40")
        self.assertEqual(off["status"], "refused", off)
        self.assertIn("not a completed course", off["message"])
        self.assertIsNone(off["action"])

    def test_experience_is_never_recorded_as_credit(self) -> None:
        before = self.observed()
        proposal = self.propose("I have Python experience")
        self.assertEqual(proposal["status"], "form_required")
        self.assertEqual(proposal["intent"]["experience"], "Python")
        self.assertIsNone(proposal["course"])
        self.assertIsNone(proposal["action"])
        self.assertIn("not academic credit", " ".join(proposal["effects"]))
        self.assertEqual(self.observed(), before)

    def test_add_minor_is_validated_by_the_plan_rules(self) -> None:
        before = self.observed()
        proposal = self.propose("Add a math minor")
        self.assertEqual(proposal["status"], "ready", proposal)
        self.assertEqual(proposal["program"]["title"], "SYNTHETIC Mathematics minor")
        self.assertTrue(proposal["effects"])
        pending = self.propose("Add a statistics minor")
        self.assertEqual(pending["status"], "tentative", pending)
        missing = self.propose("Add a basket weaving minor")
        self.assertEqual(missing["status"], "needs_clarification")
        self.assertIn("SYNTHETIC Mathematics minor", missing["message"])
        self.assertEqual(self.observed(), before)

    def test_a_second_minor_is_refused(self) -> None:
        self.apply_change(self.minor_change("add_minor", "mathematics"))
        proposal = self.propose("Add a statistics minor")
        self.assertEqual(proposal["status"], "refused", proposal)
        self.assertIn("at most one minor", proposal["message"])

    def test_a_refused_minor_says_why(self) -> None:
        self.apply_change(
            {
                "kind": "change_major",
                "program_edition_id": self.selector.programs["health"],
            }
        )
        proposal = self.propose("Add a statistics minor")
        self.assertEqual(proposal["status"], "refused", proposal)
        generic = "The SYNTHETIC Statistics minor cannot be added to your current plan"
        self.assertTrue(proposal["message"].startswith(generic + ": "), proposal)
        self.assertEqual(proposal["effects"], [])

    def test_model_interprets_only_what_the_message_says(self) -> None:
        chat = FakeChat(
            '{"intent": "mark_completed", "courses": [{"code": "SYNC 20"}]}',
        )
        self.use(chat)
        proposal = self.propose("Put down that I wrapped up SYNC 20 last spring")
        self.assertEqual(proposal["intent"]["interpreted_by"], "model")
        self.assertEqual(proposal["status"], "ready")
        # A code the student never wrote is ignored: the message is explained.
        self.use(
            FakeChat(
                '{"intent": "mark_completed", "courses": [{"code": "SYNC 30"}]}',
                statements(("Your roadmap is shown.", ["F1"])),
            )
        )
        reply = self.ask("Put down that I wrapped up the data course")
        self.assertEqual(reply["kind"], "explanation")
        # Questions are never read as requests, so the model is asked once.
        chat = FakeChat(statements(("SYNC 20 is available.", ["F2", "F3"])))
        self.use(chat)
        reply = self.ask("Could I say I completed SYNC 20?")
        self.assertEqual(reply["kind"], "explanation")
        self.assertEqual(len(chat.calls), 1)

    def test_model_unavailable_during_interpretation_is_reported_once(self) -> None:
        chat = FakeChat(OllamaError(OllamaErrorKind.TIMEOUT, "slow"))
        self.use(chat)
        reply = self.ask("Put down that I wrapped up SYNC 20")
        self.assertEqual(reply["kind"], "explanation")
        self.assertEqual(reply["explanation"]["narrative_status"], "timeout")
        self.assertEqual(len(chat.calls), 1)
