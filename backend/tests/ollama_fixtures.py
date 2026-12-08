"""A SYNTHETIC stand-in for the local Ollama HTTP API, on a loopback port.

:class:`FakeOllama` serves ``GET /api/version``, ``GET /api/tags``,
``POST /api/chat``, and ``POST /api/embed`` from a standard-library HTTP
server bound to 127.0.0.1, so the real client, transport, embedder,
retriever, advisor, status check, and smoke test run end to end without
Ollama, a model, or a network. It is not a language model: embeddings are
deterministic hashed word vectors, and chat answers come from a script or
from a fixed responder that only cites ids it was given. Every request is
recorded (method, path, JSON body); any other path answers 404, so tests can
prove that nothing ever asks for ``/api/pull``. Failure modes (``hang``,
``malformed``, ``error``, ``empty``) apply to all or some paths, and
:meth:`FakeOllama.stop` takes it offline. All data is SYNTHETIC.

It can also run on its own, to dry-run the opt-in live tests' wiring without
models (this checks the harness, never a model)::

    .venv/bin/python -m tests.ollama_fixtures --port 11500
    ADVISOR_LIVE_OLLAMA_TESTS=1 OLLAMA_BASE_URL=http://127.0.0.1:11500 \
        .venv/bin/python -m unittest -v tests.test_live_ollama
"""

import argparse
import hashlib
import json
import math
import re
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar, Final

from academic_advisor.assistant import OllamaRequest, OllamaResponse

#: The chat and embedding models a default stand-in has "installed".
CHAT_MODEL: Final = "qwen3:8b"
EMBED_MODEL: Final = "embeddinggemma"
SYNTHETIC_VERSION: Final = "0.0.0-synthetic"
DIMENSIONS: Final = 32
#: How long a ``hang`` answer waits (longer than the time limits tests use).
HANG_SECONDS: Final = 2.0
#: The Ollama endpoints the application uses. None of them downloads,
#: creates, copies, or deletes a model (``/api/pull`` and the like).
USED_ENDPOINTS: Final = frozenset(
    {
        ("GET", "/api/version"),
        ("GET", "/api/tags"),
        ("POST", "/api/chat"),
        ("POST", "/api/embed"),
    }
)
#: A course code as the advisor's rules spell it (``SYNC 20``, ``SYN 20``).
_CODE: Final = re.compile(r"\b([A-Z]{2,5}) ?([0-9]{1,3}[A-Z]?)\b")

type ChatResponder = Callable[[list[dict[str, Any]], Mapping[str, Any]], str]


@dataclass(frozen=True, slots=True)
class Recorded:
    method: str
    path: str
    body: Any


def hashed_vector(text: str, *, dimensions: int = DIMENSIONS) -> list[float]:
    """A deterministic bag-of-words vector (never the zero vector)."""
    values = [0.0] * dimensions
    values[0] = 0.01
    for word in re.findall(r"[a-z0-9]+", text.casefold()):
        digest = hashlib.sha256(word.encode()).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        values[index] += 1.0 if digest[4] % 2 == 0 else -1.0
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


def explain_default(messages: list[dict[str, Any]]) -> str:
    """Two neutral statements citing the first fact and the first quote given."""
    try:
        context = json.loads(messages[-1]["content"])
    except (ValueError, KeyError, TypeError):
        return json.dumps({"statements": []})
    facts = [f["id"] for f in context.get("facts", [])]
    quotes = [q["id"] for q in context.get("quotes", [])]
    statements = []
    if facts:
        statements.append(
            {"text": "The verified facts answer this question.", "sources": facts[:1]}
        )
    if quotes:
        statements.append(
            {"text": "The quoted catalog text explains it.", "sources": quotes[:1]}
        )
    return json.dumps({"statements": statements})


def intent_default(messages: list[dict[str, Any]]) -> str:
    """A literal reading: completed/passed + course codes, else no request."""
    text = str(messages[-1].get("content", ""))
    codes = [f"{subject} {number}" for subject, number in _CODE.findall(text)]
    if codes and re.search(r"\b(completed|passed|finished)\b", text, re.IGNORECASE):
        return json.dumps(
            {"intent": "mark_completed", "courses": [{"code": c} for c in codes[:5]]}
        )
    return json.dumps({"intent": "none", "courses": []})


def default_chat(messages: list[dict[str, Any]], schema: Mapping[str, Any]) -> str:
    properties = schema.get("properties", {})
    if "statements" in properties:
        return explain_default(messages)
    if "intent" in properties:
        return intent_default(messages)
    if "reply" in properties:
        return json.dumps({"reply": "ok"})
    return json.dumps({})


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    #: Stopping never waits for a request that is still "hanging".
    block_on_close = False
    fake: "FakeOllama"

    def handle_error(self, request: object, client_address: object) -> None:
        """A client that gave up (time limit) is expected; stay quiet."""


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    protocol_version = "HTTP/1.1"
    routes: ClassVar[frozenset[tuple[str, str]]] = USED_ENDPOINTS

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        self._serve("GET", None)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            body: Any = json.loads(raw) if raw else None
        except ValueError:
            body = raw.decode("utf-8", "replace")
        self._serve("POST", body)

    def _serve(self, method: str, body: Any) -> None:
        fake = self.server.fake
        fake.record(Recorded(method=method, path=self.path, body=body))
        if (method, self.path) not in self.routes:
            self._send(404, {"error": "404 page not found"})
            return
        mode = fake.mode_for(self.path)
        if mode == "hang":
            time.sleep(fake.hang_seconds)
        elif mode == "malformed":
            self._send_raw(200, b"<html>SYNTHETIC: not Ollama</html>", "text/html")
            return
        elif mode == "error":
            self._send(500, {"error": "SYNTHETIC: out of memory"})
            return
        handler = {
            "/api/version": self._version,
            "/api/tags": self._tags,
            "/api/chat": self._chat,
            "/api/embed": self._embed,
        }[self.path]
        handler(body, mode)

    # -- endpoints ---------------------------------------------------------------

    def _version(self, body: Any, mode: str) -> None:
        self._send(200, {"version": self.server.fake.version})

    def _tags(self, body: Any, mode: str) -> None:
        models = [] if mode == "empty" else self.server.fake.installed
        self._send(
            200,
            {
                "models": [
                    {
                        "name": name,
                        "model": name,
                        "digest": hashlib.sha256(name.encode()).hexdigest(),
                        "size": 1,
                    }
                    for name in models
                ]
            },
        )

    def _model(self, body: Any) -> str | None:
        """The requested model if installed; else answers 404 and returns None."""
        fake = self.server.fake
        model = body.get("model") if isinstance(body, dict) else None
        if not isinstance(model, str) or not fake.has(model):
            self._send(404, {"error": f"model '{model}' not found"})
            return None
        return model

    def _chat(self, body: Any, mode: str) -> None:
        model = self._model(body)
        if model is None:
            return
        if mode == "empty":
            content = ""
        else:
            content = self.server.fake.chat_answer(
                body.get("messages", []), body.get("format") or {}
            )
        self._send(
            200,
            {
                "model": model,
                "created_at": "2091-01-01T00:00:00Z",
                "message": {"role": "assistant", "content": content},
                "done": True,
                "done_reason": "stop",
            },
        )

    def _embed(self, body: Any, mode: str) -> None:
        model = self._model(body)
        if model is None:
            return
        inputs = body.get("input", [])
        texts = [inputs] if isinstance(inputs, str) else list(inputs)
        vectors = (
            [] if mode == "empty" else [hashed_vector(str(text)) for text in texts]
        )
        self._send(200, {"model": model, "embeddings": vectors})

    # -- replies -----------------------------------------------------------------

    def _send(self, status: int, document: object) -> None:
        self._send_raw(status, json.dumps(document).encode(), "application/json")

    def _send_raw(self, status: int, body: bytes, content_type: str) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            # The client stopped waiting (a time limit in the test).
            return


class FakeOllama:
    """A loopback SYNTHETIC Ollama; use as a context manager or start/stop."""

    def __init__(
        self,
        *,
        installed: Iterable[str] = (f"{CHAT_MODEL}", f"{EMBED_MODEL}:latest"),
        version: str = SYNTHETIC_VERSION,
        chat: ChatResponder = default_chat,
        hang_seconds: float = HANG_SECONDS,
    ) -> None:
        self.installed = list(installed)
        self.version = version
        self.hang_seconds = hang_seconds
        self._responder = chat
        self._script: list[str] = []
        self._lock = threading.Lock()
        self._requests: list[Recorded] = []
        #: Failure mode for every path ("ok", "hang", "malformed", "error", "empty").
        self.mode = "ok"
        #: Failure modes of single paths (they win over ``mode``).
        self.path_modes: dict[str, str] = {}
        self._server: _Server | None = None
        self._thread: threading.Thread | None = None
        self.base_url = ""

    def __enter__(self) -> "FakeOllama":
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()

    def start(self, port: int = 0) -> "FakeOllama":
        server = _Server(("127.0.0.1", port), _Handler)
        server.fake = self
        self._server = server
        self.base_url = f"http://127.0.0.1:{server.server_address[1]}"
        self._thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        self._thread.start()
        return self

    def stop(self) -> None:
        """Take the stand-in offline: the port then refuses connections."""
        server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)

    # -- behavior ----------------------------------------------------------------

    def has(self, model: str) -> bool:
        wanted = model if ":" in model.rsplit("/", 1)[-1] else f"{model}:latest"
        return any(
            (name if ":" in name.rsplit("/", 1)[-1] else f"{name}:latest") == wanted
            for name in self.installed
        )

    def script(self, *answers: str) -> None:
        """Chat answers to give, in order, before the default responder."""
        with self._lock:
            self._script.extend(answers)

    def chat_answer(self, messages: Any, schema: Mapping[str, Any]) -> str:
        with self._lock:
            if self._script:
                return self._script.pop(0)
        listed = messages if isinstance(messages, list) else []
        return self._responder(listed, schema)

    def mode_for(self, path: str) -> str:
        return self.path_modes.get(path, self.mode)

    def record(self, request: Recorded) -> None:
        with self._lock:
            self._requests.append(request)

    @property
    def requests(self) -> list[Recorded]:
        with self._lock:
            return list(self._requests)

    def paths(self) -> set[tuple[str, str]]:
        return {(r.method, r.path) for r in self.requests}

    def calls(self, path: str) -> list[Recorded]:
        return [r for r in self.requests if r.path == path]


# ---------------------------------------------------------------------------
# A scripted transport (no HTTP at all), for unit tests of single answers
# ---------------------------------------------------------------------------


def json_response(document: object, status: int = 200) -> OllamaResponse:
    return OllamaResponse(status=status, body=json.dumps(document).encode())


def tags(*names: str) -> OllamaResponse:
    """A model list naming ``names`` (SYNTHETIC digests)."""
    return json_response(
        {
            "models": [
                {"name": name, "digest": hashlib.sha256(name.encode()).hexdigest()}
                for name in names
            ]
        }
    )


VERSION: Final = json_response({"version": SYNTHETIC_VERSION})

type Answer = OllamaResponse | BaseException


class RouteTransport:
    """Answers by (method, path); an exception is raised. Records requests.

    A route may hold one answer (repeated) or a list (used in order). A
    request to any other route fails the test loudly.
    """

    def __init__(self, routes: Mapping[tuple[str, str], Answer | list[Answer]]) -> None:
        self._routes = {key: value for key, value in routes.items()}
        self.requests: list[OllamaRequest] = []

    def __call__(self, request: OllamaRequest) -> OllamaResponse:
        self.requests.append(request)
        key = (request.method, request.path)
        if key not in self._routes:
            raise AssertionError(f"Unscripted Ollama request: {key}")
        answer = self._routes[key]
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def paths(self) -> list[tuple[str, str]]:
        return [(r.method, r.path) for r in self.requests]


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m tests.ollama_fixtures",
        description="Serve the SYNTHETIC Ollama stand-in on 127.0.0.1 (not a model).",
    )
    parser.add_argument("--port", type=int, default=0, help="default: any free port")
    args = parser.parse_args()
    fake = FakeOllama().start(args.port)
    print(
        f"SYNTHETIC Ollama stand-in (not a language model) at {fake.base_url}; "
        "press Ctrl+C to stop.",
        flush=True,
    )
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    finally:
        fake.stop()


if __name__ == "__main__":
    main()
