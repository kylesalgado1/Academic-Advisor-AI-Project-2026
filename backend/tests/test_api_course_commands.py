"""Course-command endpoints: preview -> confirm -> commit (SYNTHETIC data only).

The same workflow serves roadmap nodes (source ``node``) and chat (source
``chat``): only an available course can be marked completed, a locked one
is refused with what is missing, a repeated confirmation replays instead of
writing twice, and stale, expired, cancelled, or outdated confirmations
change nothing academic.
"""

import secrets
import threading
import unittest
from typing import Any

from fastapi.testclient import TestClient

from tests.api_fixtures import API, ApiTestCase, client_for
from tests.synthetic_catalog import rows, scalar

CONFIRM = "/course-commands/confirm"


class CommandApiCase(ApiTestCase):
    def confirm_raw(self, body: dict[str, object]) -> Any:
        return self.client.post(self.student_url(CONFIRM), json=body)

    def confirm_body(
        self, preview: Any, *, key: str | None = None, **overrides: object
    ) -> dict[str, object]:
        confirmation = preview["confirmation"]
        body: dict[str, object] = {
            "token": confirmation["token"],
            "idempotency_key": self.idempotency_key() if key is None else key,
            "expected_progress_version": confirmation["progress_version"],
            "consent": confirmation["consent"],
            "source": preview["source"],
        }
        body.update(overrides)
        return body

    def attempts(self) -> list[tuple[object, ...]]:
        return rows(
            self.connection,
            "SELECT course_id, origin, verification_status, retracted_at IS NOT NULL "
            "FROM course_attempt ORDER BY course_attempt_id",
        )

    def proposal_status(self, preview: Any) -> object:
        return scalar(
            self.connection,
            "SELECT status FROM action_request WHERE action_request_id = ?",
            (preview["confirmation"]["proposal_id"],),
        )


class MarkCompletedTests(CommandApiCase):
    def test_a_preview_writes_no_academic_record(self) -> None:
        before, version = self.transcript(), self.version()
        preview = self.preview_course("mark_completed", "SYN 10", grade="B")
        self.assertEqual((self.transcript(), self.version()), (before, version))
        decision = preview["decision"]
        self.assertEqual(
            (decision["verdict"], decision["code"]), ("allowed", "allowed")
        )
        self.assertEqual(decision["claim"], "self_reported_completion")
        self.assertIn("not verified", decision["claim_label"])
        self.assertEqual(
            [(c["kind"], c["course_code"], c["grade"]) for c in decision["changes"]],
            [("record_completion", "SYN 10", "B")],
        )
        self.assertTrue(preview["can_confirm"])
        self.assertFalse(preview["requires_consent"])
        confirmation = preview["confirmation"]
        self.assertEqual(len(confirmation["token"]), 43)
        self.assertEqual(confirmation["consent"], [])
        self.assertEqual(confirmation["progress_version"], version)
        self.assertIn(
            ("SYN 10", "available", "counts"),
            {
                (c["course_code"], c["before"], c["after"])
                for c in preview["status_changes"]
            },
        )
        self.assertEqual(self.proposal_status(preview), "proposed")
        self.assertNotIn(
            confirmation["token"],
            str(rows(self.connection, "SELECT * FROM action_request")),
        )

    def test_confirming_records_a_self_reported_completion(self) -> None:
        preview = self.preview_course(
            "mark_completed", "SYN 10", grade="B", term={"season": "fall", "year": 2090}
        )
        outcome = self.confirm_course(preview)
        self.assertFalse(outcome["replayed"])
        (record,) = outcome["recorded"]
        self.assertEqual(record["reported_code"], "SYN 10")
        self.assertEqual(record["verification_status"], "self_reported")
        self.assertEqual(record["source"]["origin"], "roadmap")
        self.assertEqual(record["term"], {"season": "fall", "year": 2090})
        self.assertEqual(len(outcome["action_request_ids"]), 1)
        self.assertEqual(outcome["progress_version"], self.version())
        self.assertIsNotNone(outcome["snapshot"])
        nodes = {n["course_code"]: n for n in outcome["roadmap"]["nodes"]}
        self.assertEqual(nodes["SYN 10"]["status"], "counts")
        self.assertEqual(nodes["SYN 20"]["status"], "available")
        self.assertEqual(self.statuses_json()["SYN 10"], "counts")
        self.assertEqual(self.proposal_status(preview), "applied")

    def test_a_repeated_confirmation_replays_and_writes_nothing(self) -> None:
        preview = self.preview_course("mark_completed", "SYN 10", grade="B")
        body = self.confirm_body(preview, key="command-replay-key")
        first = self.ok("POST", self.student_url(CONFIRM), body)
        state = self.state()
        again = self.ok("POST", self.student_url(CONFIRM), body)
        self.assertTrue(again["replayed"])
        self.assertIsNone(again["snapshot"])
        self.assertEqual(again["status_changes"], [])
        self.assertEqual(again["recorded"], first["recorded"])
        self.assertEqual(again["action_request_ids"], first["action_request_ids"])
        self.assertEqual(self.state(), state)
        self.fails(
            "POST",
            self.student_url(CONFIRM),
            self.confirm_body(preview),
            status=409,
            code="confirmation_already_used",
        )
        self.assertEqual(len(self.attempts()), 1)

    def test_a_locked_course_cannot_be_completed(self) -> None:
        requests = scalar(self.connection, "SELECT count(*) FROM action_request")
        preview = self.preview_course("mark_completed", "SYN 30")
        decision = preview["decision"]
        self.assertEqual(
            (decision["verdict"], decision["code"]), ("refused", "course_locked")
        )
        self.assertEqual(decision["changes"], [])
        self.assertIsNone(preview["confirmation"])
        self.assertFalse(preview["can_confirm"])
        self.assertEqual(decision["eligibility"]["status"], "blocked")
        self.assertIn("SYN 20", decision["message"])
        self.assertEqual(
            scalar(self.connection, "SELECT count(*) FROM action_request"), requests
        )
        unknown = self.preview_course("mark_completed", "SYN 40")["decision"]
        self.assertEqual(unknown["code"], "eligibility_unknown")
        self.assertEqual(self.attempts(), [])

    def test_there_is_no_direct_write_endpoint(self) -> None:
        schema = self.ok("GET", "/openapi.json")
        writes = sorted(
            path
            for path, operations in schema["paths"].items()
            if "course" in path and {"post", "put", "delete", "patch"} & set(operations)
        )
        self.assertEqual(
            writes,
            [
                f"{API}/students/{{student_id}}/course-commands/batch/cancel",
                f"{API}/students/{{student_id}}/course-commands/batch/confirm",
                f"{API}/students/{{student_id}}/course-commands/batch/preview",
                f"{API}/students/{{student_id}}/course-commands/cancel",
                f"{API}/students/{{student_id}}/course-commands/confirm",
                f"{API}/students/{{student_id}}/course-commands/preview",
                f"{API}/students/{{student_id}}/onboarding/history/coursework",
            ],
        )
        for method in ("POST", "PUT", "PATCH"):
            response = self.client.request(
                method, self.student_url(f"/courses/{self.courses['SYN 10']}")
            )
            self.assertEqual(response.status_code, 405)


class ConfirmationLifecycleTests(CommandApiCase):
    def test_unknown_malformed_and_foreign_tokens(self) -> None:
        malformed = "short"
        preview = self.preview_course("mark_completed", "SYN 10", grade="B")
        fake = self.confirm_body(preview, token=secrets.token_urlsafe(32))
        body = self.fails(
            "POST",
            self.student_url(CONFIRM),
            fake,
            status=404,
            code="confirmation_not_found",
        )
        self.assertNotIn(fake["token"], str(body))
        self.fails(
            "POST",
            self.student_url(CONFIRM),
            self.confirm_body(preview, token=malformed),
            status=422,
            code="invalid_request",
        )
        other = self.new_student()
        foreign = self.confirm_body(
            preview, expected_progress_version=self.version(other)
        )
        self.fails(
            "POST",
            self.student_url(CONFIRM, other),
            foreign,
            status=404,
            code="confirmation_not_found",
        )
        self.assertEqual(self.proposal_status(preview), "proposed")

    def test_a_stale_confirmation_is_refused_and_closed(self) -> None:
        first = self.preview_course("mark_completed", "SYN 10", grade="B")
        self.confirm_course(self.preview_course("mark_completed", "SYN 11", grade="A"))
        transcript = self.transcript()
        body = self.fails(
            "POST",
            self.student_url(CONFIRM),
            self.confirm_body(first),
            status=409,
            code="stale_progress_version",
        )
        self.assertEqual(body["current_progress_version"], self.version())
        self.assertEqual(self.transcript(), transcript)
        self.assertEqual(self.proposal_status(first), "rejected")
        closed = self.fails(
            "POST",
            self.student_url(CONFIRM),
            self.confirm_body(first),
            status=409,
            code="confirmation_rejected",
        )
        self.assertEqual(closed["rejection_code"], "stale_progress_version")

    def test_a_preview_from_an_old_roadmap_is_refused(self) -> None:
        old = self.version()
        self.confirm_course(self.preview_course("mark_completed", "SYN 11", grade="A"))
        body = self.fails(
            "POST",
            self.student_url("/course-commands/preview"),
            {
                "operation": "mark_completed",
                "course": {"course_id": self.courses["SYN 10"]},
                "expected_progress_version": old,
            },
            status=409,
            code="stale_progress_version",
        )
        self.assertEqual(body["expected_progress_version"], old)

    def test_an_expired_confirmation_is_refused(self) -> None:
        preview = self.preview_course("mark_completed", "SYN 10", grade="B")
        self.clock.advance(minutes=11)
        self.fails(
            "POST",
            self.student_url(CONFIRM),
            self.confirm_body(preview),
            status=409,
            code="confirmation_expired",
        )
        self.assertEqual(self.attempts(), [])
        self.assertEqual(self.proposal_status(preview), "expired")

    def test_cancelling_a_preview(self) -> None:
        preview = self.preview_course("mark_completed", "SYN 10", grade="B")
        cancel = {"token": preview["confirmation"]["token"], "source": "node"}
        state = self.ok("POST", self.student_url("/course-commands/cancel"), cancel)
        self.assertEqual(state["status"], "cancelled")
        again = self.ok("POST", self.student_url("/course-commands/cancel"), cancel)
        self.assertEqual(again, state)
        self.fails(
            "POST",
            self.student_url(CONFIRM),
            self.confirm_body(preview),
            status=409,
            code="confirmation_cancelled",
        )
        applied = self.preview_course("mark_completed", "SYN 11", grade="B")
        self.confirm_course(applied)
        self.fails(
            "POST",
            self.student_url("/course-commands/cancel"),
            {"token": applied["confirmation"]["token"], "source": "node"},
            status=409,
            code="confirmation_already_used",
        )

    def test_a_confirmation_that_no_longer_matches_the_data_is_refused(self) -> None:
        self.confirm_course(self.preview_course("mark_completed", "SYN 10", grade="B"))
        preview = self.preview_course("mark_completed", "SYN 20", grade="B")
        rule = scalar(
            self.connection,
            "SELECT requisite_rule_id FROM requisite_rule WHERE course_version_id = ?",
            (self.versions[(self.e91, "SYN 20")],),
        )
        root = scalar(
            self.connection,
            "SELECT requisite_node_id FROM requisite_node "
            "WHERE requisite_rule_id = ? AND parent_node_id IS NULL",
            (rule,),
        )
        # SYNTHETIC catalog data changes after the preview: SYN 20 now also
        # requires SYN 11, so the confirmed change would be different.
        self.catalog.requisite_node(
            int(str(rule)),
            self.e91,
            "course",
            parent=int(str(root)),
            position=1,
            course_version_id=self.versions[(self.e91, "SYN 11")],
        )
        transcript = self.transcript()
        body = self.fails(
            "POST",
            self.student_url(CONFIRM),
            self.confirm_body(preview),
            status=409,
            code="preview_outdated",
        )
        self.assertEqual(body["decision"]["code"], "course_locked")
        self.assertEqual(self.transcript(), transcript)


class ConsentTests(CommandApiCase):
    def test_reversing_a_completion_others_rely_on_needs_exact_consent(self) -> None:
        self.confirm_course(self.preview_course("mark_completed", "SYN 10", grade="B"))
        self.confirm_course(self.preview_course("mark_completed", "SYN 20", grade="B"))
        preview = self.preview_course("reverse_completion", "SYN 10")
        decision = preview["decision"]
        self.assertEqual(decision["verdict"], "confirmation_required")
        self.assertTrue(preview["requires_consent"])
        self.assertEqual(preview["confirmation"]["consent"], [self.courses["SYN 20"]])
        body = self.fails(
            "POST",
            self.student_url(CONFIRM),
            self.confirm_body(preview, consent=[]),
            status=409,
            code="cascade_consent_required",
        )
        self.assertEqual(body["required_consent"], [self.courses["SYN 20"]])
        self.fails(
            "POST",
            self.student_url(CONFIRM),
            self.confirm_body(preview, consent=[self.courses["SYN 30"]]),
            status=409,
            code="cascade_consent_mismatch",
        )
        outcome = self.confirm_course(preview)
        self.assertEqual(
            sorted(record["reported_code"] for record in outcome["retracted"]),
            ["SYN 10", "SYN 20"],
        )
        statuses = self.statuses_json()
        self.assertEqual(
            (statuses["SYN 10"], statuses["SYN 20"]), ("available", "locked")
        )

    def test_same_term_corequisites_are_marked_together(self) -> None:
        preview = self.preview_course("mark_completed", "SYN 50", grade="B")
        self.assertEqual(preview["confirmation"]["consent"], [self.courses["SYN 51"]])
        outcome = self.confirm_course(preview)
        self.assertEqual(
            sorted(record["reported_code"] for record in outcome["recorded"]),
            ["SYN 50", "SYN 51"],
        )


class ReferenceAndSourceTests(CommandApiCase):
    def test_chat_requests_use_the_same_path_and_keep_their_origin(self) -> None:
        preview = self.preview_course(
            "mark_completed", course={"code": "syn10"}, source="chat", grade="B"
        )
        self.assertEqual(preview["resolution"]["status"], "resolved")
        self.assertEqual(preview["resolution"]["matched_by"], ["code"])
        self.assertEqual(preview["proposed_by"], "student")
        self.fails(
            "POST",
            self.student_url(CONFIRM),
            self.confirm_body(preview, source="node"),
            status=409,
            code="confirmation_source_mismatch",
        )
        outcome = self.confirm_course(preview)
        self.assertEqual(outcome["source"], "chat")
        self.assertEqual(outcome["recorded"][0]["source"]["origin"], "chat")
        locked = self.preview_course(
            "mark_completed", course={"code": "SYN 30"}, source="chat"
        )
        self.assertEqual(locked["decision"]["code"], "course_locked")
        self.assertIsNone(locked["confirmation"])

    def test_references_that_do_not_name_one_course_ask_instead_of_guessing(
        self,
    ) -> None:
        ambiguous = self.preview_course(
            "mark_completed", course={"title": "synthetic computer organization"}
        )
        self.assertEqual(ambiguous["resolution"]["status"], "ambiguous")
        self.assertEqual(
            [c["course_code"] for c in ambiguous["resolution"]["candidates"]],
            ["SYN 50", "SYN 51"],
        )
        self.assertIsNone(ambiguous["decision"])
        self.assertIsNone(ambiguous["confirmation"])
        mismatch = self.preview_course(
            "mark_completed",
            course={"code": "SYN 10", "title": "SYNTHETIC Data Structures"},
        )
        self.assertEqual(mismatch["resolution"]["status"], "mismatch")
        missing = self.preview_course(
            "mark_completed", course={"title": "SYNTHETIC Underwater Topics"}
        )
        self.assertEqual(missing["resolution"]["status"], "not_found")
        self.assertNotIn("Underwater", missing["resolution"]["message"])
        self.assertEqual(self.attempts(), [])

    def test_malformed_commands_are_refused(self) -> None:
        url = self.student_url("/course-commands/preview")
        cases = (
            (
                {"operation": "mark_completed", "course": {}},
                "course_reference_required",
            ),
            (
                {"operation": "mark_completed", "course": {"code": "C"}},
                "invalid_course_code",
            ),
            (
                {
                    "operation": "reverse_completion",
                    "course": {"course_id": 1},
                    "grade": "A",
                },
                "option_not_allowed",
            ),
            (
                {
                    "operation": "mark_completed",
                    "course": {"course_id": 1},
                    "grade": "F",
                },
                "grade_outcome_mismatch",
            ),
            (
                {
                    "operation": "mark_completed",
                    "course": {"course_id": 1},
                    "placement_code": "SYN-1",
                },
                "option_not_allowed",
            ),
        )
        for body, code in cases:
            with self.subTest(body=body):
                self.fails("POST", url, body, status=422, code=code)
        for body in (
            {"operation": "fly", "course": {"course_id": 1}},
            {"operation": "mark_completed", "course": {"course_id": "1"}},
            {
                "operation": "mark_completed",
                "course": {"course_id": 1},
                "source": "email",
            },
            {
                "operation": "mark_completed",
                "course": {"course_id": 1},
                "actor": "assistant",
            },
        ):
            with self.subTest(body=body):
                self.fails("POST", url, body, status=422, code="invalid_request")
        confirm = {
            "token": "a" * 43,
            "idempotency_key": "valid-key-1",
            "expected_progress_version": 0,
            "consent": list(range(1, 202)),
        }
        self.fails(
            "POST",
            self.student_url(CONFIRM),
            confirm,
            status=422,
            code="invalid_request",
        )


class PlannedAndPlacementTests(CommandApiCase):
    def test_a_planned_start_changes_no_status(self) -> None:
        before = self.statuses_json()
        self.assertEqual(before["SYNM 31"], "locked")
        preview = self.preview_course("record_planned", "SYNM 31")
        self.assertEqual(preview["status_changes"], [])
        outcome = self.confirm_course(preview)
        self.assertEqual(outcome["starting_course"]["course_code"], "SYNM 31")
        self.assertEqual(outcome["starting_course"]["source"]["origin"], "roadmap")
        self.assertEqual(outcome["recorded"], [])
        self.assertEqual(outcome["status_changes"], [])
        self.assertEqual(self.statuses_json(), before)

    def test_placement_evidence_only_where_the_rule_has_a_condition(self) -> None:
        preview = self.preview_course(
            "attach_placement_evidence", "SYNM 31", placement_code="SYNTHETIC-31"
        )
        self.assertEqual(preview["decision"]["claim"], "self_reported_placement")
        outcome = self.confirm_course(preview)
        evidence = outcome["eligibility_evidence"]
        self.assertEqual(evidence["kind"], "placement")
        self.assertEqual(evidence["verification_status"], "self_reported")
        self.assertEqual(outcome["recorded"], [])
        refused = self.preview_course("attach_placement_evidence", "SYN 20")
        self.assertEqual(refused["decision"]["code"], "evidence_not_applicable")
        self.assertIsNone(refused["confirmation"])


class ConcurrentConfirmationTests(CommandApiCase):
    def race(self, bodies: list[dict[str, object]]) -> list[tuple[int, Any]]:
        clients = [client_for(self.settings, self.runtime) for _ in bodies]
        results: list[tuple[int, Any]] = []
        lock = threading.Lock()

        def send(client: TestClient, body: dict[str, object]) -> None:
            response = client.post(self.student_url(CONFIRM), json=body)
            with lock:
                results.append((response.status_code, response.json()))

        self.connection.execute("BEGIN IMMEDIATE")
        threads = [
            threading.Thread(target=send, args=pair)
            for pair in zip(clients, bodies, strict=True)
        ]
        for thread in threads:
            thread.start()
        threading.Event().wait(0.3)
        self.connection.execute("COMMIT")
        for thread in threads:
            thread.join(timeout=30)
        return sorted(
            results, key=lambda item: (item[0], bool(item[1].get("replayed")))
        )

    def test_duplicated_confirmations_cannot_double_apply(self) -> None:
        preview = self.preview_course(
            "mark_completed", course={"code": "SYN 10"}, source="chat", grade="B"
        )
        body = self.confirm_body(preview, key="duplicated-chat-key")
        results = self.race([body, body])
        self.assertEqual([status for status, _ in results], [200, 200])
        self.assertEqual(sorted(r["replayed"] for _, r in results), [False, True])
        self.assertEqual(len(self.attempts()), 1)

    def test_one_token_confirmed_twice_with_other_keys_applies_once(self) -> None:
        preview = self.preview_course("mark_completed", "SYN 10", grade="B")
        results = self.race(
            [
                self.confirm_body(preview, key="concurrent-key-a"),
                self.confirm_body(preview, key="concurrent-key-b"),
            ]
        )
        self.assertEqual([status for status, _ in results], [200, 409])
        self.assertEqual(results[1][1]["code"], "confirmation_already_used")
        self.assertEqual(len(self.attempts()), 1)


if __name__ == "__main__":
    unittest.main()
