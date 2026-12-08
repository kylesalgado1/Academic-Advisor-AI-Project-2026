"""check_answer: model wording is accepted only when cited and grounded (pure)."""

import unittest

from academic_advisor.assistant import CheckProblem, check_answer
from academic_advisor.services.advisor import KnownCourse
from tests.advisor_fixtures import statements

KNOWN = {
    "SYN 10": KnownCourse(
        course_code="SYN 10", statuses=frozenset({"counts"}), completed=True
    ),
    "SYN 20": KnownCourse(
        course_code="SYN 20", statuses=frozenset({"available"}), completed=False
    ),
    "SYN 30": KnownCourse(
        course_code="SYN 30", statuses=frozenset({"locked"}), completed=False
    ),
    "SYN 40": KnownCourse(
        course_code="SYN 40", statuses=frozenset({"needs_review"}), completed=False
    ),
    # Counts now, not after a previewed switch.
    "SYN 50": KnownCourse(
        course_code="SYN 50",
        statuses=frozenset({"counts", "not_applicable"}),
        completed=True,
    ),
}


def check(content: str, *, subjects: tuple[str, ...] = ()) -> CheckProblem | None:
    return check_answer(
        content,
        fact_keys={"F1", "F2", "F3"},
        open_keys={"U1"},
        source_keys={"S1"},
        known=KNOWN,
        subjects=subjects,
    ).problem


class AcceptedTests(unittest.TestCase):
    def test_grounded_statements_are_accepted_in_order(self) -> None:
        result = check_answer(
            statements(
                ("SYN 30 is locked because SYN 20 is not completed.", ["F1", "f2"]),
                ("SYN 20 is available to you.", ["F2", "S1", "F2"]),
                ("The catalog describes the sequence.", ["S1"]),
                ("Whether SYN 40 is open is not verified.", ["U1"]),
            ),
            fact_keys={"F1", "F2"},
            open_keys={"U1"},
            source_keys={"S1"},
            known=KNOWN,
        )
        self.assertTrue(result.accepted, result.detail)
        self.assertEqual(result.statements[1].sources, ("F2", "S1"))
        self.assertEqual(result.statements[0].sources, ("F1", "F2"))

    def test_status_wording_that_agrees_with_the_roadmap(self) -> None:
        for text in (
            "You have completed SYN 10 and it counts toward your plan.",
            "SYN 30 is not eligible yet; SYN 20 must be completed first.",
            "SYN 40 is not available until its rule is verified.",
            # Not available is true of a course that needs review (not locked).
            "SYN 40 is not available.",
            "SYN 30 is not available yet.",
            "You cannot take SYN 30 yet.",
            "SYN 20 has not been completed.",
            "Once you complete SYN 20, SYN 30 becomes available.",
            "After the switch SYN 50 would no longer count toward your plan.",
            "SYN 50 counts toward your plan.",
        ):
            with self.subTest(text):
                self.assertIsNone(check(statements((text, ["F1"]))))

    def test_a_claim_without_a_code_refers_to_the_single_subject(self) -> None:
        content = statements(
            ("It is locked because a prerequisite is missing.", ["F1"])
        )
        self.assertIsNone(check(content, subjects=("SYN 30",)))
        self.assertIs(
            check(statements(("It is available.", ["F1"])), subjects=("SYN 30",)),
            CheckProblem.CONTRADICTS_FACTS,
        )

    def test_think_blocks_and_code_fences_are_ignored(self) -> None:
        body = statements(("SYN 30 is locked.", ["F1"]))
        self.assertIsNone(
            check(f"<think>maybe it is open</think>\n```json\n{body}\n```")
        )


class RejectedTests(unittest.TestCase):
    def test_contradictions_of_the_verified_status(self) -> None:
        for text in (
            "SYN 30 is available now.",
            "You may take SYN 30.",
            "SYN 20 is locked.",
            "SYN 40 is locked.",
            "You have completed SYN 20.",
            "SYN 10 is not completed.",
            "SYN 20 counts toward your plan.",
            "SYN 40 is eligible.",
        ):
            with self.subTest(text):
                self.assertIs(
                    check(statements((text, ["F1"]))), CheckProblem.CONTRADICTS_FACTS
                )

    def test_claims_need_a_verified_fact(self) -> None:
        self.assertIs(
            check(statements(("SYN 30 is locked.", ["S1"]))),
            CheckProblem.UNCITED_STATEMENT,
        )
        self.assertIs(
            check(statements(("SYN 30 is locked.", []))), CheckProblem.UNCITED_STATEMENT
        )

    def test_every_statement_needs_a_source(self) -> None:
        self.assertIs(
            check(statements(("The catalog explains the sequence.", []))),
            CheckProblem.UNCITED_STATEMENT,
        )

    def test_claims_about_courses_outside_the_roadmap(self) -> None:
        self.assertIs(
            check(statements(("SYNZ 99 is available.", ["F1"]))),
            CheckProblem.UNGROUNDED_CLAIM,
        )

    def test_sources_must_have_been_provided(self) -> None:
        for sources in (["F9"], ["S2"], ["X1"], ["F1", "U7"], ["catalog"]):
            with self.subTest(sources):
                self.assertIs(
                    check(statements(("The catalog says so.", sources))),
                    CheckProblem.INVALID_CITATION,
                )

    def test_malformed_and_empty_answers(self) -> None:
        cases = {
            "": CheckProblem.EMPTY_OUTPUT,
            "<think>hmm</think>": CheckProblem.EMPTY_OUTPUT,
            "not json": CheckProblem.MALFORMED_OUTPUT,
            "[]": CheckProblem.MALFORMED_OUTPUT,
            '{"statements": []}': CheckProblem.MALFORMED_OUTPUT,
            '{"statements": [{"text": "x"}]}': CheckProblem.MALFORMED_OUTPUT,
            '{"statements": [{"text": "", "sources": ["F1"]}]}': (
                CheckProblem.MALFORMED_OUTPUT
            ),
            '{"statements": [{"text": "x", "sources": [1]}]}': (
                CheckProblem.MALFORMED_OUTPUT
            ),
            statements(*[("A statement.", ["F1"])] * 7): CheckProblem.MALFORMED_OUTPUT,
            statements(("x" * 701, ["F1"])): CheckProblem.MALFORMED_OUTPUT,
        }
        for content, problem in cases.items():
            with self.subTest(content[:40]):
                self.assertIs(check(content), problem)

    def test_one_bad_statement_rejects_the_whole_answer(self) -> None:
        result = check_answer(
            statements(
                ("SYN 30 is locked.", ["F1"]),
                ("SYN 30 is available.", ["F1"]),
            ),
            fact_keys={"F1"},
            open_keys=(),
            source_keys=(),
            known=KNOWN,
        )
        self.assertEqual(result.statements, ())
        self.assertIn("SYN 30", result.detail)


if __name__ == "__main__":
    unittest.main()
