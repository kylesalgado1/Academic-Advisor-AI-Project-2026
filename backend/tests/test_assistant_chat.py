"""OllamaClient.chat: the request it sends and how answers are validated.

Scripted transports only (no Ollama, no network); the refused-connection case
uses the real HTTP transport against a loopback port nothing listens on.
"""

import json
import unittest

from academic_advisor.assistant import ChatMessage, OllamaClient
from academic_advisor.assistant.ollama import (
    MAX_CHAT_CHARACTERS,
    MAX_CHAT_MESSAGES,
    OllamaError,
    OllamaErrorKind,
    OllamaResponse,
)
from tests.advisor_fixtures import closed_port
from tests.test_assistant_ollama import Scripted, client, ok

MODEL = "qwen3:8b"
ASK = (ChatMessage(role="user", content="Why is SYN 20 locked?"),)


def answer(content: str, **extra: object) -> OllamaResponse:
    return ok(
        {
            "model": MODEL,
            "message": {"role": "assistant", "content": content},
            "done": True,
            "done_reason": "stop",
            **extra,
        }
    )


class ChatTests(unittest.TestCase):
    def test_request_is_non_streaming_deterministic_and_schema_bound(self) -> None:
        transport = Scripted(answer('{"statements": []}'))
        reply = client(transport).chat(MODEL, ASK, schema={"type": "object"})
        self.assertEqual(reply.content, '{"statements": []}')
        self.assertEqual(reply.done_reason, "stop")
        self.assertFalse(reply.loading)
        (request,) = transport.requests
        self.assertEqual((request.method, request.path), ("POST", "/api/chat"))
        self.assertEqual(request.timeout_seconds, 2.5)
        sent = json.loads(request.body or b"")
        self.assertEqual(sent["model"], MODEL)
        self.assertIs(sent["stream"], False)
        self.assertIs(sent["think"], False)
        self.assertEqual(sent["options"], {"temperature": 0, "seed": 0})
        self.assertEqual(sent["format"], {"type": "object"})
        self.assertEqual(
            sent["messages"], [{"role": "user", "content": "Why is SYN 20 locked?"}]
        )

    def test_warmup_answer_is_reported_as_loading(self) -> None:
        transport = Scripted(answer("", done_reason="load"))
        reply = client(transport).chat(MODEL, ASK)
        self.assertTrue(reply.loading)
        self.assertEqual(reply.content, "")
        self.assertNotIn("format", json.loads(transport.requests[0].body or b""))

    def test_think_switch_is_dropped_when_ollama_rejects_it(self) -> None:
        transport = Scripted(
            ok({"error": "think value is not supported by this model"}, 400),
            answer("{}"),
        )
        self.assertEqual(client(transport).chat(MODEL, ASK).content, "{}")
        second = json.loads(transport.requests[1].body or b"")
        self.assertNotIn("think", second)

    def test_failures_have_stable_kinds(self) -> None:
        cases = {
            OllamaErrorKind.MODEL_MISSING: ok(
                {"error": f"model '{MODEL}' not found"}, 404
            ),
            OllamaErrorKind.HTTP_ERROR: ok({"error": "boom"}, 500),
            OllamaErrorKind.INVALID_RESPONSE: OllamaResponse(
                status=200, body=b"<html>"
            ),
        }
        for kind, response in cases.items():
            with self.subTest(kind):
                with self.assertRaises(OllamaError) as raised:
                    client(Scripted(response)).chat(MODEL, ASK)
                self.assertIs(raised.exception.kind, kind)

    def test_malformed_answers_are_rejected(self) -> None:
        bad = {
            "no message": ok({"model": MODEL, "done": True}),
            "not text": ok(
                {"model": MODEL, "message": {"role": "assistant", "content": 3}}
            ),
            "other role": ok(
                {"model": MODEL, "message": {"role": "user", "content": "x"}}
            ),
            "incomplete": answer("x", done=False),
            "other model": answer("x", model="other:latest"),
            "reason not text": answer("x", done_reason=7),
            "too long": answer("x" * 20001),
        }
        for name, response in bad.items():
            with self.subTest(name):
                with self.assertRaises(OllamaError) as raised:
                    client(Scripted(response)).chat(MODEL, ASK)
                self.assertIs(raised.exception.kind, OllamaErrorKind.INVALID_RESPONSE)

    def test_bad_requests_are_refused_before_sending(self) -> None:
        transport = Scripted()
        many = tuple(ASK * (MAX_CHAT_MESSAGES + 1))
        huge = (ChatMessage(role="user", content="x" * (MAX_CHAT_CHARACTERS + 1)),)
        for messages in (
            (),
            many,
            huge,
            (ChatMessage(role="tool", content="x"),),
            (ChatMessage(role="user", content="  "),),
        ):
            with self.subTest(len(messages)):
                with self.assertRaises(OllamaError) as raised:
                    client(transport).chat(MODEL, messages)
                self.assertIs(raised.exception.kind, OllamaErrorKind.INVALID_REQUEST)
        self.assertEqual(transport.requests, [])

    def test_nothing_listening_is_unavailable(self) -> None:
        offline = OllamaClient(f"http://127.0.0.1:{closed_port()}", timeout_seconds=2)
        with self.assertRaises(OllamaError) as raised:
            offline.chat(MODEL, ASK)
        self.assertIs(raised.exception.kind, OllamaErrorKind.UNAVAILABLE)


if __name__ == "__main__":
    unittest.main()
