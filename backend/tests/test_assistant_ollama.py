"""The local Ollama client: validation, error kinds, and real loopback HTTP.

No model and no Ollama installation is needed: responses come from a scripted
transport or from a tiny HTTP server on 127.0.0.1 started by the test.
"""

import json
import socket
import threading
import time
import unittest
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

from academic_advisor.assistant.ollama import (
    OllamaClient,
    OllamaError,
    OllamaErrorKind,
    OllamaRequest,
    OllamaResponse,
    UrllibTransport,
    tagged,
)

TAGS = {
    "models": [
        {"name": "embeddinggemma:latest", "digest": "sha256-aaa", "size": 1},
        {"model": "qwen3:8b", "digest": "sha256-bbb"},
    ]
}


def vector(*values: float) -> list[float]:
    return [*values, *([0.5] * (8 - len(values)))]


class Scripted:
    """A transport answering from a script; records every request."""

    def __init__(self, *answers: OllamaResponse | OllamaError) -> None:
        self.answers = list(answers)
        self.requests: list[OllamaRequest] = []

    def __call__(self, request: OllamaRequest) -> OllamaResponse:
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, OllamaError):
            raise answer
        return answer


def ok(document: object, status: int = 200) -> OllamaResponse:
    return OllamaResponse(status=status, body=json.dumps(document).encode())


def client(transport: Scripted) -> OllamaClient:
    return OllamaClient("http://127.0.0.1:1", timeout_seconds=2.5, transport=transport)


class ClientTests(unittest.TestCase):
    def test_models_are_listed_and_found_by_tag(self) -> None:
        transport = Scripted(ok(TAGS), ok(TAGS), ok(TAGS))
        models = client(transport).list_models()
        self.assertEqual(
            [m.name for m in models], ["embeddinggemma:latest", "qwen3:8b"]
        )
        found = client(transport).find_model("embeddinggemma")
        self.assertEqual(found.digest if found else None, "sha256-aaa")
        self.assertIsNone(client(transport).find_model("missing-model"))
        request = transport.requests[0]
        self.assertEqual(
            (request.method, request.path, request.body), ("GET", "/api/tags", None)
        )
        self.assertEqual(request.timeout_seconds, 2.5)
        self.assertEqual(tagged("library/model"), "library/model:latest")
        self.assertEqual(tagged("host:5000/model:v1"), "host:5000/model:v1")

    def test_embeddings_are_requested_and_validated(self) -> None:
        transport = Scripted(
            ok({"model": "embeddinggemma", "embeddings": [vector(1), vector(2)]})
        )
        result = client(transport).embed("embeddinggemma", ["one", "two"])
        self.assertEqual(result.dimensions, 8)
        self.assertEqual(result.vectors[1][0], 2.0)
        body = json.loads(transport.requests[0].body or b"{}")
        self.assertEqual(
            body, {"model": "embeddinggemma", "input": ["one", "two"], "truncate": True}
        )

    def test_malformed_embedding_answers_are_rejected(self) -> None:
        bad = [
            b"not json",
            json.dumps([1, 2]).encode(),
            json.dumps({"embeddings": "x"}).encode(),
            json.dumps({"embeddings": [vector(1)]}).encode(),  # one for two inputs
            json.dumps({"embeddings": [vector(1), [1, 2]]}).encode(),  # ragged
            json.dumps(
                {"embeddings": [[1.0, 2.0], [1.0, 2.0]]}
            ).encode(),  # too few dims
            json.dumps({"embeddings": [vector(1), [True] * 8]}).encode(),
            json.dumps({"embeddings": [vector(1), ["1"] * 8]}).encode(),
            b'{"embeddings": [[NaN, 1, 1, 1, 1, 1, 1, 1], [1, 1, 1, 1, 1, 1, 1, 1]]}',
            json.dumps({"embeddings": [vector(1), [0] * 8]}).encode(),
            json.dumps(
                {"model": "other", "embeddings": [vector(1), vector(2)]}
            ).encode(),
        ]
        for body in bad:
            with self.subTest(body=body[:60]), self.assertRaises(OllamaError) as caught:
                client(Scripted(OllamaResponse(status=200, body=body))).embed(
                    "embeddinggemma", ["one", "two"]
                )
            self.assertIs(caught.exception.kind, OllamaErrorKind.INVALID_RESPONSE)

    def test_empty_or_oversized_input_is_refused_before_sending(self) -> None:
        transport = Scripted()
        for inputs in ([], [""], ["  "], ["x" * 8001], ["x"] * 65):
            with (
                self.subTest(count=len(inputs)),
                self.assertRaises(OllamaError) as caught,
            ):
                client(transport).embed("embeddinggemma", inputs)
            self.assertIs(caught.exception.kind, OllamaErrorKind.INVALID_REQUEST)
        self.assertEqual(transport.requests, [])

    def test_error_statuses_have_stable_kinds(self) -> None:
        cases: list[tuple[OllamaResponse | OllamaError, OllamaErrorKind]] = [
            (ok({"error": "model 'x' not found"}, 404), OllamaErrorKind.MODEL_MISSING),
            (
                ok({"error": 'model "x" not found, try pulling it first'}, 500),
                OllamaErrorKind.MODEL_MISSING,
            ),
            (ok({"error": "out of memory"}, 500), OllamaErrorKind.HTTP_ERROR),
            (OllamaResponse(status=302, body=b""), OllamaErrorKind.HTTP_ERROR),
            (OllamaError(OllamaErrorKind.TIMEOUT, "slow"), OllamaErrorKind.TIMEOUT),
            (
                OllamaError(OllamaErrorKind.UNAVAILABLE, "down"),
                OllamaErrorKind.UNAVAILABLE,
            ),
        ]
        for answer, kind in cases:
            with self.subTest(kind=kind), self.assertRaises(OllamaError) as caught:
                client(Scripted(answer)).embed("x", ["text"])
            self.assertIs(caught.exception.kind, kind)
        with self.assertRaises(OllamaError) as caught:
            client(Scripted(ok({"error": "gone"}, 404))).list_models()
        self.assertIs(caught.exception.kind, OllamaErrorKind.HTTP_ERROR)

    def test_the_server_version_is_read_and_validated(self) -> None:
        transport = Scripted(ok({"version": " 0.12.6 "}))
        self.assertEqual(client(transport).version(), "0.12.6")
        request = transport.requests[0]
        self.assertEqual((request.method, request.path), ("GET", "/api/version"))
        for document in (
            {},
            {"version": 12},
            {"version": ""},
            {"version": "   "},
            {"version": "0.1\u0007"},
            {"version": "9" * 65},
            ["0.12.6"],
        ):
            with (
                self.subTest(document=document),
                self.assertRaises(OllamaError) as caught,
            ):
                client(Scripted(ok(document))).version()
            self.assertIs(caught.exception.kind, OllamaErrorKind.INVALID_RESPONSE)
        with self.assertRaises(OllamaError) as caught:
            client(Scripted(ok({"error": "404 page not found"}, 404))).version()
        self.assertIs(caught.exception.kind, OllamaErrorKind.HTTP_ERROR)

    def test_malformed_model_lists_are_rejected(self) -> None:
        for document in (
            {},
            {"models": [1]},
            {"models": [{"name": "x"}]},
            {"models": [{"name": "x", "digest": ""}]},
        ):
            with self.subTest(document=document), self.assertRaises(OllamaError):
                client(Scripted(ok(document))).list_models()


class _Handler(BaseHTTPRequestHandler):
    routes: ClassVar[dict[str, Callable[["_Handler"], None]]] = {}

    def do_GET(self) -> None:
        self.routes[self.path](self)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        self.routes[self.path](self)

    def log_message(self, format: str, *args: object) -> None:
        return

    def reply(
        self, status: int, body: bytes, headers: dict[str, str] | None = None
    ) -> None:
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _slow(handler: _Handler) -> None:
    time.sleep(1.0)
    handler.reply(200, b"{}")


class LoopbackTransportTests(unittest.TestCase):
    server: ClassVar[ThreadingHTTPServer]
    base: ClassVar[str]

    @classmethod
    def setUpClass(cls) -> None:
        _Handler.routes = {
            "/api/tags": lambda h: h.reply(200, json.dumps(TAGS).encode()),
            "/api/embed": lambda h: h.reply(
                200,
                json.dumps(
                    {"model": "embeddinggemma:latest", "embeddings": [vector(1)]}
                ).encode(),
            ),
            "/slow": _slow,
            "/redirect": lambda h: h.reply(
                302, b"", {"Location": "https://example.invalid/"}
            ),
            "/large": lambda h: h.reply(200, b"x" * 2048),
        }
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def request(
        self, path: str, *, timeout: float = 5.0, max_bytes: int = 1 << 20
    ) -> OllamaResponse:
        transport = UrllibTransport(self.base + "/", max_bytes=max_bytes)
        return transport(
            OllamaRequest(method="GET", path=path, body=None, timeout_seconds=timeout)
        )

    def test_a_real_round_trip(self) -> None:
        live = OllamaClient(self.base, timeout_seconds=5.0)
        found = live.find_model("embeddinggemma")
        self.assertEqual(found.digest if found else None, "sha256-aaa")
        result = live.embed("embeddinggemma", ["SYNTHETIC text"])
        self.assertEqual(result.dimensions, 8)

    def test_a_timeout_is_reported_as_such(self) -> None:
        with self.assertRaises(OllamaError) as caught:
            self.request("/slow", timeout=0.2)
        self.assertIs(caught.exception.kind, OllamaErrorKind.TIMEOUT)

    def test_redirects_are_not_followed(self) -> None:
        self.assertEqual(self.request("/redirect").status, 302)

    def test_oversized_answers_are_refused(self) -> None:
        with self.assertRaises(OllamaError) as caught:
            self.request("/large", max_bytes=1024)
        self.assertIs(caught.exception.kind, OllamaErrorKind.INVALID_RESPONSE)

    def test_nothing_listening_means_unavailable(self) -> None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        transport = UrllibTransport(f"http://127.0.0.1:{port}")
        with self.assertRaises(OllamaError) as caught:
            transport(
                OllamaRequest(
                    method="GET", path="/api/tags", body=None, timeout_seconds=2.0
                )
            )
        self.assertIs(caught.exception.kind, OllamaErrorKind.UNAVAILABLE)


if __name__ == "__main__":
    unittest.main()
