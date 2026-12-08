"""Deterministic reading of chat messages: requests, questions, names (pure)."""

import unittest

from academic_advisor.domain import InvalidInputError
from academic_advisor.services.advisor import (
    IntentKind,
    Interpreter,
    code_candidates,
    is_question,
    normalize_message,
    parse_intent,
)
from academic_advisor.services.advisor.questions import joined, match_titles


class IntentRuleTests(unittest.TestCase):
    def test_the_brief_phrases(self) -> None:
        cases = {
            "I completed CSC 15": (IntentKind.MARK_COMPLETED, "CSC 15"),
            "I've already passed csc15.": (IntentKind.MARK_COMPLETED, "CSC 15"),
            "Mark MATH 30 as completed": (IntentKind.MARK_COMPLETED, "MATH 30"),
            "I plan to start at MATH 31": (IntentKind.RECORD_PLANNED, "MATH 31"),
            "I want to start with CSC 20!": (IntentKind.RECORD_PLANNED, "CSC 20"),
            "I'd like to start at CSC 10": (IntentKind.RECORD_PLANNED, "CSC 10"),
            "I'm planning to start in MATH 12": (IntentKind.RECORD_PLANNED, "MATH 12"),
            "My starting course is MATH 29": (IntentKind.RECORD_PLANNED, "MATH 29"),
        }
        for text, (kind, code) in cases.items():
            with self.subTest(text):
                intent = parse_intent(normalize_message(text))
                self.assertIsNotNone(intent)
                if intent is not None:
                    self.assertIs(intent.kind, kind)
                    self.assertEqual(intent.course_code, code)
                    self.assertIs(intent.interpreted_by, Interpreter.RULES)

    def test_titles_experience_and_minors(self) -> None:
        intent = parse_intent("I finished Programming Concepts")
        self.assertEqual(
            (None if intent is None else intent.course_title), "Programming Concepts"
        )
        for text in (
            "I have Python experience",
            "I have some Python experience.",
            "I have experience with Python",
            "I've got Python experience",
        ):
            with self.subTest(text):
                intent = parse_intent(text)
                self.assertIsNotNone(intent)
                if intent is not None:
                    self.assertIs(intent.kind, IntentKind.RECORD_EXPERIENCE)
                    self.assertEqual(intent.experience, "Python")
        for text, minor in (
            ("Add a math minor", "math"),
            ("please add the Mathematics minor.", "Mathematics"),
            ("Add a minor in statistics", "statistics"),
        ):
            with self.subTest(text):
                intent = parse_intent(text)
                self.assertIsNotNone(intent)
                if intent is not None:
                    self.assertIs(intent.kind, IntentKind.ADD_MINOR)
                    self.assertEqual(intent.minor, minor)

    def test_questions_and_other_text_are_not_requests(self) -> None:
        for text in (
            "Why is CSC 130 locked?",
            "Can I add a math minor?",
            "What changes if I switch from Computer Science to Health Science?",
            "Did I complete CSC 15",
            "I completed CSC 15?",
            "Add a math minor?",
            "I like computers",
            "I completed",
            "Add a minor",
        ):
            with self.subTest(text):
                self.assertIsNone(parse_intent(text))


class ChatActionRuleTests(unittest.TestCase):
    """The deterministic reader used when the local model is off or unavailable."""

    def read(self, text: str) -> tuple[str, list[str], str | None]:
        intent = parse_intent(normalize_message(text))
        if intent is None:
            return ("none", [], None)
        self.assertIs(intent.interpreted_by, Interpreter.RULES)
        named = intent.minor or intent.experience
        return (intent.kind.value, [m.text for m in intent.courses], named)

    def test_several_courses_only_as_a_plain_list_of_codes(self) -> None:
        cases = {
            "I completed CSC 15 and MATH 30": ["CSC 15", "MATH 30"],
            "I completed CSC 15, CSC 20, and MATH 30.": ["CSC 15", "CSC 20", "MATH 30"],
            "I've finished csc15 & math30": ["CSC 15", "MATH 30"],
            "I completed CSC 15 and CSC 15": ["CSC 15", "CSC 15"],
            "I completed CSC 15 last spring": ["CSC 15"],
            "I completed Data Structures and Algorithms": [
                "Data Structures and Algorithms"
            ],
        }
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(self.read(text), ("mark_completed", expected, None))
        for text in (
            "I completed CSC 15 but not MATH 30",
            "I completed CSC 15 and Programming Concepts",
        ):
            with self.subTest(text):
                self.assertEqual(self.read(text)[0], "none")

    def test_starting_points_placements_and_credit_stay_distinct(self) -> None:
        cases: dict[str, tuple[str, list[str], str | None]] = {
            "I am starting at MATH 31": ("record_planned", ["MATH 31"], None),
            "I'm starting with CSC 15": ("record_planned", ["CSC 15"], None),
            "I will start in MATH 30": ("record_planned", ["MATH 30"], None),
            "I placed into MATH 31": ("record_placement", ["MATH 31"], None),
            "I was placed in MATH 31.": ("record_placement", ["MATH 31"], None),
            "I have placement into MATH 31": ("record_placement", ["MATH 31"], None),
            "I have AP credit for CSC 15": ("report_credit", ["CSC 15"], None),
            "I took CSC 15 at a community college": ("report_credit", ["CSC 15"], None),
            "I transferred MATH 30": ("report_credit", ["MATH 30"], None),
            "I passed the AP Calculus exam": ("report_credit", [], None),
            "I have coding experience": ("record_experience", [], "coding"),
        }
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(self.read(text), expected)
        self.assertEqual(self.read("I transferred into Health Science")[0], "none")

    def test_minor_add_change_and_remove(self) -> None:
        cases: dict[str, tuple[str, list[str], str | None]] = {
            "Add a math minor": ("add_minor", [], "math"),
            "Change my minor to statistics": ("change_minor", [], "statistics"),
            "Switch to a statistics minor": ("change_minor", [], "statistics"),
            "Remove my minor": ("remove_minor", [], None),
            "Drop the math minor": ("remove_minor", [], "math"),
            "I don't want a minor anymore": ("remove_minor", [], None),
        }
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(self.read(text), expected)
        self.assertEqual(self.read("Can you remove my minor?")[0], "none")


class ReadingTests(unittest.TestCase):
    def test_messages_are_trimmed_and_bounded(self) -> None:
        self.assertEqual(
            normalize_message("  Why   is\tCSC 130 locked? "), "Why is CSC 130 locked?"
        )
        for bad in ("", "   ", "x" * 501, 5):
            with self.subTest(repr(bad)[:20]), self.assertRaises(InvalidInputError):
                normalize_message(bad)

    def test_code_candidates(self) -> None:
        self.assertEqual(
            code_candidates("csc130 and MATH 31, then Csc-20"),
            ("CSC 130", "MATH 31", "CSC 20"),
        )
        self.assertEqual(code_candidates("no codes here"), ())
        self.assertEqual(len(code_candidates(" ".join(f"AB {n}" for n in range(9)))), 5)

    def test_questions(self) -> None:
        self.assertTrue(is_question("Why is CSC 130 locked"))
        self.assertTrue(is_question("CSC 130 is locked?"))
        self.assertFalse(is_question("I completed CSC 15"))

    def test_program_titles_match_on_distinctive_words(self) -> None:
        titles = ["Computer Science BS", "Health Science BS"]
        self.assertEqual(match_titles("switch to health science", titles), [1])
        self.assertEqual(match_titles("switch from comp sci", titles), [0])
        self.assertEqual(match_titles("switch to biology", titles), [])
        self.assertEqual(match_titles("switch from computer to health", titles), [0, 1])
        self.assertEqual(match_titles("a science degree", titles), [])
        minors = ["Mathematics minor", "Statistics minor"]
        self.assertEqual(match_titles("math minor", minors), [0])
        self.assertEqual(match_titles("ma minor", minors), [])

    def test_joined(self) -> None:
        self.assertEqual(joined([]), "")
        self.assertEqual(joined(["A"]), "A")
        self.assertEqual(joined(["A", "B"]), "A and B")
        self.assertEqual(joined(["A", "B", "C"]), "A, B, and C")
        self.assertEqual(joined(["A", "B", "C"], limit=1), "A and 2 more")


if __name__ == "__main__":
    unittest.main()
