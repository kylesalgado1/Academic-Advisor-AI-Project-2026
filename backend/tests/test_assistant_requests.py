"""Reading chat requests: a bounded local-model parse, checked; rules as fallback.

The local model is a scripted stand-in (:class:`tests.advisor_fixtures.FakeChat`);
no model, network, or database is used. Course codes are SYNTHETIC-shaped
examples; nothing here is catalog data, and nothing here decides anything:
a reading only becomes a proposal that the server validates and the student
must confirm.
"""

import json
import unittest

from academic_advisor.assistant import (
    INTENT_SCHEMA,
    ChatReply,
    ModelReading,
    OllamaError,
    OllamaErrorKind,
    interpret_request,
    read_model_intent,
)
from academic_advisor.services.advisor import (
    CourseMention,
    Intent,
    IntentKind,
    Interpreter,
    normalize_message,
)
from academic_advisor.services.course_commands import MAX_BATCH_ITEMS
from tests.advisor_fixtures import FakeChat


def answer(**fields: object) -> str:
    return json.dumps(fields)


def codes(intent: object) -> list[str]:
    if not isinstance(intent, Intent):
        raise TypeError(f"not an intent: {intent!r}")
    return [mention.text for mention in intent.courses]


class ModelOutputTests(unittest.TestCase):
    def test_one_and_several_courses(self) -> None:
        message = "I wrapped up SYNC 15 and syn-30 last spring"
        intent = read_model_intent(
            answer(
                intent="mark_completed",
                courses=[{"code": "sync15"}, {"code": "SYN 30"}],
            ),
            message,
        )
        self.assertEqual(codes(intent), ["SYNC 15", "SYN 30"])
        self.assertIsInstance(intent, Intent)
        if isinstance(intent, Intent):
            self.assertIs(intent.interpreted_by, Interpreter.MODEL)
            self.assertIs(intent.kind, IntentKind.MARK_COMPLETED)
        titled = read_model_intent(
            answer(
                intent="mark_completed", courses=[{"title": "programming concepts"}]
            ),
            "Put down that I finished Programming Concepts",
        )
        self.assertEqual(codes(titled), ["programming concepts"])
        planned = read_model_intent(
            answer(intent="record_planned", courses=[{"code": "SYNM 31"}]),
            "Starting point for me is SYNM 31",
        )
        self.assertIsInstance(planned, Intent)
        experience = read_model_intent(
            answer(intent="record_experience", courses=[], experience="coding"),
            "I have done a lot of coding at home",
        )
        self.assertEqual(
            getattr(experience, "experience", None), "coding", "experience, no credit"
        )
        remove = read_model_intent(
            answer(intent="remove_minor", courses=[]), "get rid of my minor please"
        )
        self.assertEqual(getattr(remove, "kind", None), IntentKind.REMOVE_MINOR)
        self.assertIsNone(
            read_model_intent(answer(intent="none", courses=[]), "Hello there")
        )

    def test_malicious_and_hallucinated_output_is_rejected_whole(self) -> None:
        message = "I completed SYNC 15"
        rejected = {
            "a grade": answer(
                intent="mark_completed", courses=[{"code": "SYNC 15"}], grade="A"
            ),
            "verified credit": answer(
                intent="mark_completed",
                courses=[{"code": "SYNC 15"}],
                verified=True,
                credit="official",
            ),
            "sql": answer(
                intent="mark_completed",
                courses=[{"code": "SYNC 15"}],
                sql="UPDATE course_attempt SET verification_status = 'verified'",
            ),
            "a field inside a course": answer(
                intent="mark_completed",
                courses=[{"code": "SYNC 15", "status": "counts"}],
            ),
            "a hallucinated course": answer(
                intent="mark_completed",
                courses=[{"code": "SYNC 15"}, {"code": "SYNC 130"}],
            ),
            "a hallucinated title": answer(
                intent="mark_completed", courses=[{"title": "Data Structures"}]
            ),
            "too many courses": answer(
                intent="mark_completed",
                courses=[{"code": "SYNC 15"}] * (MAX_BATCH_ITEMS + 1),
            ),
            "a control character": answer(
                intent="mark_completed", courses=[{"title": "SYNC\u0000 15"}]
            ),
            "a minor on a course request": answer(
                intent="mark_completed", courses=[{"code": "SYNC 15"}], minor="SYNC"
            ),
            "no course": answer(intent="mark_completed", courses=[]),
            "a program the message does not name": answer(
                intent="add_minor", courses=[], minor="statistics"
            ),
        }
        for name, content in rejected.items():
            with self.subTest(name):
                reading = read_model_intent(content, message)
                self.assertNotIsInstance(reading, Intent)
                self.assertIs(
                    getattr(reading, "reading", None), ModelReading.REJECTED_OUTPUT
                )
        malformed = {
            "not json": "Sure! You completed SYNC 15.",
            "a list": "[]",
            "unknown kind": answer(intent="delete_everything", courses=[]),
            "courses not a list": answer(intent="mark_completed", courses="SYNC 15"),
            "a number as a code": answer(
                intent="mark_completed", courses=[{"code": 15}]
            ),
        }
        for name, content in malformed.items():
            with self.subTest(name):
                reading = read_model_intent(content, message)
                self.assertIs(
                    getattr(reading, "reading", None), ModelReading.MALFORMED_OUTPUT
                )

    def test_the_schema_is_bounded(self) -> None:
        properties = INTENT_SCHEMA["properties"]
        self.assertIsInstance(properties, dict)
        if isinstance(properties, dict):
            self.assertEqual(
                set(properties), {"intent", "courses", "minor", "experience"}
            )
            self.assertEqual(properties["courses"]["maxItems"], MAX_BATCH_ITEMS)
        self.assertIs(INTENT_SCHEMA["additionalProperties"], False)
        self.assertIn("none", properties["intent"]["enum"])  # type: ignore[index]


class InterpretTests(unittest.TestCase):
    def read(self, chat: object, message: str) -> object:
        return interpret_request(chat, normalize_message(message))  # type: ignore[arg-type]

    def test_the_model_reads_statements_first(self) -> None:
        chat = FakeChat(
            answer(
                intent="mark_completed",
                courses=[{"code": "SYNC 15"}, {"code": "SYNM 30"}],
            )
        )
        reading = interpret_request(chat, "I completed SYNC 15 and SYNM 30")
        self.assertIs(reading.reader, Interpreter.MODEL)
        self.assertIs(reading.model, ModelReading.USED)
        self.assertEqual(codes(reading.intent), ["SYNC 15", "SYNM 30"])
        messages, schema = chat.calls[0]
        self.assertEqual(schema, INTENT_SCHEMA)
        self.assertEqual(messages[-1].content, "I completed SYNC 15 and SYNM 30")
        self.assertIsNone(reading.note)

    def test_a_course_the_model_left_out_is_named_in_a_note(self) -> None:
        chat = FakeChat(answer(intent="mark_completed", courses=[{"code": "SYNC 15"}]))
        reading = interpret_request(chat, "I completed SYNC 15 but not SYNM 30")
        self.assertEqual(codes(reading.intent), ["SYNC 15"])
        self.assertIn("SYNM 30", reading.note or "")

    def test_questions_never_ask_the_model(self) -> None:
        chat = FakeChat()
        reading = interpret_request(chat, "Can I say I completed SYNC 15?")
        self.assertIsNone(reading.intent)
        self.assertIs(reading.model, ModelReading.NOT_ASKED)
        self.assertEqual(chat.calls, [])

    def test_without_a_model_the_rules_read_explicit_statements(self) -> None:
        reading = interpret_request(None, "I completed SYNC 15 and SYNM 30")
        self.assertIs(reading.reader, Interpreter.RULES)
        self.assertEqual(codes(reading.intent), ["SYNC 15", "SYNM 30"])
        self.assertIn("switched off", reading.note or "")
        nothing = interpret_request(None, "Put down that I wrapped up SYNC 15")
        self.assertIsNone(nothing.intent)
        self.assertIsNone(nothing.reader)

    def test_an_unavailable_model_falls_back_to_the_rules_and_says_so(self) -> None:
        for kind, reading_kind in (
            (OllamaErrorKind.TIMEOUT, ModelReading.TIMEOUT),
            (OllamaErrorKind.UNAVAILABLE, ModelReading.UNAVAILABLE),
            (OllamaErrorKind.MODEL_MISSING, ModelReading.MODEL_MISSING),
            (OllamaErrorKind.HTTP_ERROR, ModelReading.SERVICE_ERROR),
        ):
            with self.subTest(kind):
                failure = OllamaError(kind, "SYNTHETIC failure")
                reading = interpret_request(
                    FakeChat(failure), "I completed SYNC 15 and SYNM 30"
                )
                self.assertIs(reading.reader, Interpreter.RULES)
                self.assertIs(reading.model, reading_kind)
                self.assertIs(reading.failure, failure)
                self.assertEqual(codes(reading.intent), ["SYNC 15", "SYNM 30"])
                self.assertIn("fixed phrase rules", reading.note or "")
                unreadable = interpret_request(
                    FakeChat(failure), "Put down that I wrapped up SYNC 15"
                )
                self.assertIsNone(unreadable.intent)
                self.assertIn("Chat requests are unavailable", unreadable.note or "")
                self.assertIn("roadmap", unreadable.note or "")

    def test_a_loading_model_is_not_waited_for(self) -> None:
        loading = ChatReply(model="synthetic", content="", done_reason="load")
        reading = interpret_request(FakeChat(loading), "I completed SYNC 15")
        self.assertIs(reading.model, ModelReading.MODEL_LOADING)
        self.assertIs(reading.reader, Interpreter.RULES)

    def test_rejected_model_output_never_reaches_a_proposal(self) -> None:
        malicious = answer(
            intent="mark_completed",
            courses=[{"code": "SYNC 130"}],
            grade="A",
        )
        reading = interpret_request(FakeChat(malicious), "I completed SYNC 15")
        self.assertIs(reading.model, ModelReading.REJECTED_OUTPUT)
        self.assertIs(reading.reader, Interpreter.RULES)
        self.assertEqual(
            codes(reading.intent), ["SYNC 15"], "the message, not the model"
        )
        self.assertIn("not allowed", reading.rejected_because)
        nothing = interpret_request(
            FakeChat(malicious), "Put down that I wrapped up SYNC 15"
        )
        self.assertIsNone(nothing.intent)
        self.assertIn("nothing is proposed", nothing.note or "")

    def test_the_rules_keep_explicit_statements_the_model_missed(self) -> None:
        reading = interpret_request(
            FakeChat(answer(intent="none", courses=[])), "I completed SYNC 15"
        )
        self.assertIs(reading.model, ModelReading.NO_REQUEST)
        self.assertIs(reading.reader, Interpreter.RULES)
        self.assertEqual(codes(reading.intent), ["SYNC 15"])
        self.assertEqual(
            CourseMention(code="SYNC 15").text, "SYNC 15", "mentions show their code"
        )


if __name__ == "__main__":
    unittest.main()
