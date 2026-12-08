"""A small client for the local Ollama service (version, tags, embed, and chat).

Endpoints: ``GET /api/version``, ``GET /api/tags``, ``POST /api/embed``, and
``POST /api/chat`` (non-streaming, optionally constrained to a JSON schema
with ``format``). There is deliberately no call that pulls, creates, copies,
or deletes a model.

Ollama is optional local infrastructure. This client only talks to the
loopback address from the settings (``OLLAMA_BASE_URL``), ignores proxy
environment variables, refuses redirects, bounds every request by a time
limit and every response by a size limit, and validates every response
before anything uses it. Failures are :class:`OllamaError` with a stable
kind, so callers can fall back (retrieval falls back to SQLite FTS5) instead
of failing. Models are never downloaded by this code.
"""

import json
import math
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from email.message import Message
from enum import StrEnum
from typing import IO, Final

MAX_RESPONSE_BYTES: Final = 64 * 1024 * 1024
MAX_EMBED_INPUTS: Final = 64
MAX_INPUT_CHARACTERS: Final = 8000
MIN_DIMENSIONS: Final = 8
MAX_DIMENSIONS: Final = 8192
MAX_CHAT_MESSAGES: Final = 16
#: Characters of all chat messages together (prompt size bound).
MAX_CHAT_CHARACTERS: Final = 60000
#: Characters of a chat answer accepted (the rest is refused, not cut).
MAX_CHAT_ANSWER: Final = 20000
CHAT_ROLES: Final = frozenset({"system", "user", "assistant"})
#: Characters of a version string accepted from ``/api/version``.
MAX_VERSION_LENGTH: Final = 64
_MAX_ERROR_TEXT: Final = 300


class OllamaErrorKind(StrEnum):
    #: Nothing answers at the address (not installed or not started).
    UNAVAILABLE = "unavailable"
    #: The time limit expired (a model may still be loading).
    TIMEOUT = "timeout"
    #: The model is not installed (``ollama pull <model>``).
    MODEL_MISSING = "model_missing"
    #: Ollama answered with an error status.
    HTTP_ERROR = "http_error"
    #: The answer is not what the API documents (or too large).
    INVALID_RESPONSE = "invalid_response"
    #: The request itself was refused before sending (empty input, too long).
    INVALID_REQUEST = "invalid_request"


class OllamaError(Exception):
    def __init__(self, kind: OllamaErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


@dataclass(frozen=True, slots=True, kw_only=True)
class OllamaRequest:
    method: str
    path: str
    body: bytes | None
    timeout_seconds: float


@dataclass(frozen=True, slots=True, kw_only=True)
class OllamaResponse:
    status: int
    body: bytes


#: Sends one request; raises OllamaError(UNAVAILABLE | TIMEOUT | INVALID_RESPONSE).
type OllamaTransport = Callable[[OllamaRequest], OllamaResponse]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: Message,
        newurl: str,
    ) -> None:
        """Never follow a redirect: the 3xx answer is reported as an error."""
        return None


class UrllibTransport:
    """HTTP over the standard library, without proxies or redirects."""

    def __init__(self, base_url: str, *, max_bytes: int = MAX_RESPONSE_BYTES) -> None:
        self._base = base_url.rstrip("/")
        self._max = max_bytes
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect()
        )

    def __call__(self, request: OllamaRequest) -> OllamaResponse:
        headers = {"Accept": "application/json"}
        if request.body is not None:
            headers["Content-Type"] = "application/json"
        prepared = urllib.request.Request(  # noqa: S310 - fixed loopback http(s) base
            self._base + request.path,
            data=request.body,
            headers=headers,
            method=request.method,
        )
        try:
            with self._opener.open(prepared, timeout=request.timeout_seconds) as reply:
                return OllamaResponse(status=reply.status, body=self._read(reply))
        except urllib.error.HTTPError as exc:
            try:
                body = self._read(exc)
            except OllamaError:
                body = b""
            return OllamaResponse(status=exc.code, body=body)
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise OllamaError(
                    OllamaErrorKind.TIMEOUT, "Ollama did not answer in time."
                ) from None
            raise OllamaError(
                OllamaErrorKind.UNAVAILABLE,
                f"Ollama is not reachable at {self._base} ({exc.reason}).",
            ) from None
        except TimeoutError:
            raise OllamaError(
                OllamaErrorKind.TIMEOUT, "Ollama did not answer in time."
            ) from None
        except (ConnectionError, OSError) as exc:
            raise OllamaError(
                OllamaErrorKind.UNAVAILABLE,
                f"Ollama is not reachable at {self._base} ({exc}).",
            ) from None

    def _read(self, reply: object) -> bytes:
        read = getattr(reply, "read", None)
        if not callable(read):
            return b""
        data = read(self._max + 1)
        if not isinstance(data, bytes):
            raise OllamaError(OllamaErrorKind.INVALID_RESPONSE, "Unreadable answer.")
        if len(data) > self._max:
            raise OllamaError(
                OllamaErrorKind.INVALID_RESPONSE, "Ollama's answer is too large."
            )
        return data


@dataclass(frozen=True, slots=True, kw_only=True)
class OllamaModel:
    """An installed model: its name and content digest."""

    name: str
    digest: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Embeddings:
    #: The model that answered, as Ollama names it.
    model: str
    dimensions: int
    vectors: tuple[tuple[float, ...], ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class ChatMessage:
    role: str
    content: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ChatReply:
    """One complete (non-streamed) chat answer, validated."""

    model: str
    #: The answer text; may be empty (see ``loading``).
    content: str
    #: Ollama's ``done_reason`` (``stop``, ``length``, ``load``, ...).
    done_reason: str | None

    @property
    def loading(self) -> bool:
        """The model was only being loaded (warmup): no answer yet."""
        return self.done_reason == "load"


def tagged(name: str) -> str:
    """``embeddinggemma`` -> ``embeddinggemma:latest`` (Ollama's default tag)."""
    last = name.rsplit("/", 1)[-1]
    return name if ":" in last else f"{name}:latest"


class OllamaClient:
    """The calls the assistant needs, validated."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float,
        transport: OllamaTransport | None = None,
    ) -> None:
        if not (isinstance(timeout_seconds, int | float) and timeout_seconds > 0):
            raise ValueError("timeout_seconds must be positive.")
        self._timeout = float(timeout_seconds)
        self._transport = UrllibTransport(base_url) if transport is None else transport

    @property
    def timeout_seconds(self) -> float:
        """The time limit of each request."""
        return self._timeout

    def version(self) -> str:
        """The server's version (``GET /api/version``): is Ollama itself answering?

        Anything else answering at the address (an HTML page, another API)
        is an ``invalid_response``, not a working Ollama.
        """
        document = self._json(
            self._send("GET", "/api/version", None), context="the version request"
        )
        version = document.get("version")
        if not isinstance(version, str):
            raise _invalid("The version answer has no version text.")
        text = " ".join(version.split())
        if not text or len(text) > MAX_VERSION_LENGTH or not text.isprintable():
            raise _invalid("The version answer is malformed.")
        return text

    def list_models(self) -> tuple[OllamaModel, ...]:
        """Installed models (``GET /api/tags``)."""
        document = self._json(
            self._send("GET", "/api/tags", None), context="the model list"
        )
        models = document.get("models")
        if not isinstance(models, list):
            raise _invalid("The model list has no 'models' array.")
        found: list[OllamaModel] = []
        for item in models:
            if not isinstance(item, dict):
                raise _invalid("A model list entry is not an object.")
            name = item.get("name", item.get("model"))
            digest = item.get("digest")
            if not isinstance(name, str) or not name or not isinstance(digest, str):
                raise _invalid("A model list entry lacks a name or digest.")
            if not digest or len(digest) > 200:
                raise _invalid("A model digest is malformed.")
            found.append(OllamaModel(name=name, digest=digest))
        return tuple(found)

    def find_model(self, name: str) -> OllamaModel | None:
        wanted = tagged(name)
        for model in self.list_models():
            if tagged(model.name) == wanted:
                return model
        return None

    def embed(self, model: str, inputs: Sequence[str]) -> Embeddings:
        """One vector per input (``POST /api/embed``), validated."""
        if not inputs or len(inputs) > MAX_EMBED_INPUTS:
            raise OllamaError(
                OllamaErrorKind.INVALID_REQUEST,
                f"Embed 1 to {MAX_EMBED_INPUTS} texts at a time.",
            )
        for text in inputs:
            if not isinstance(text, str) or not text.strip():
                raise OllamaError(
                    OllamaErrorKind.INVALID_REQUEST, "Cannot embed empty text."
                )
            if len(text) > MAX_INPUT_CHARACTERS:
                raise OllamaError(
                    OllamaErrorKind.INVALID_REQUEST,
                    f"Cannot embed more than {MAX_INPUT_CHARACTERS} characters.",
                )
        body = json.dumps(
            {"model": model, "input": list(inputs), "truncate": True}
        ).encode()
        response = self._send("POST", "/api/embed", body)
        document = self._json(response, context="the embedding answer", model=model)
        vectors = document.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(inputs):
            raise _invalid("The embedding answer does not have one vector per text.")
        checked: list[tuple[float, ...]] = []
        for vector in vectors:
            if not isinstance(vector, list):
                raise _invalid("An embedding is not an array.")
            values: list[float] = []
            for value in vector:
                if (
                    isinstance(value, bool)
                    or not isinstance(value, int | float)
                    or not math.isfinite(value)
                ):
                    raise _invalid("An embedding holds a value that is not a number.")
                values.append(float(value))
            checked.append(tuple(values))
        dimensions = len(checked[0])
        if not MIN_DIMENSIONS <= dimensions <= MAX_DIMENSIONS:
            raise _invalid(f"An embedding has {dimensions} dimensions.")
        if any(len(vector) != dimensions for vector in checked):
            raise _invalid("The embeddings do not all have the same dimensions.")
        if any(not any(vector) for vector in checked):
            raise _invalid("An embedding is the zero vector.")
        answered = document.get("model", model)
        if not isinstance(answered, str) or tagged(answered) != tagged(model):
            raise _invalid("The embedding answer names another model.")
        return Embeddings(model=answered, dimensions=dimensions, vectors=tuple(checked))

    def chat(
        self,
        model: str,
        messages: Sequence[ChatMessage],
        *,
        schema: Mapping[str, object] | None = None,
    ) -> ChatReply:
        """One answer from ``POST /api/chat`` (no streaming), validated.

        ``schema`` constrains the answer to a JSON schema (Ollama structured
        outputs). Thinking is switched off and sampling is deterministic
        (temperature 0, fixed seed); the content is returned as is, also when
        empty, so the caller decides what an empty or unusable answer means.
        """
        if not messages or len(messages) > MAX_CHAT_MESSAGES:
            raise OllamaError(
                OllamaErrorKind.INVALID_REQUEST,
                f"Send 1 to {MAX_CHAT_MESSAGES} chat messages.",
            )
        total = 0
        for message in messages:
            if (
                not isinstance(message, ChatMessage)
                or message.role not in CHAT_ROLES
                or not isinstance(message.content, str)
                or not message.content.strip()
            ):
                raise OllamaError(
                    OllamaErrorKind.INVALID_REQUEST,
                    "A chat message needs a role and non-empty content.",
                )
            total += len(message.content)
        if total > MAX_CHAT_CHARACTERS:
            raise OllamaError(
                OllamaErrorKind.INVALID_REQUEST,
                f"The chat messages exceed {MAX_CHAT_CHARACTERS} characters.",
            )
        payload: dict[str, object] = {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
            "think": False,
            "options": {"temperature": 0, "seed": 0},
        }
        if schema is not None:
            payload["format"] = dict(schema)
        response = self._send("POST", "/api/chat", json.dumps(payload).encode())
        if response.status == 400 and "think" in _error_text(response.body).lower():
            # An Ollama version that rejects the ``think`` switch for this model.
            del payload["think"]
            response = self._send("POST", "/api/chat", json.dumps(payload).encode())
        document = self._json(response, context="the chat answer", model=model)
        answer = document.get("message")
        if not isinstance(answer, dict):
            raise _invalid("The chat answer has no message.")
        content = answer.get("content")
        if not isinstance(content, str) or answer.get("role", "assistant") != (
            "assistant"
        ):
            raise _invalid("The chat answer's message is not an assistant text.")
        if len(content) > MAX_CHAT_ANSWER:
            raise _invalid("The chat answer is too long.")
        if document.get("done", True) is not True:
            raise _invalid("The chat answer is incomplete.")
        reason = document.get("done_reason")
        if reason is not None and not isinstance(reason, str):
            raise _invalid("The chat answer's done_reason is not text.")
        answered = document.get("model", model)
        if not isinstance(answered, str) or tagged(answered) != tagged(model):
            raise _invalid("The chat answer names another model.")
        return ChatReply(model=answered, content=content, done_reason=reason)

    # -- internals ------------------------------------------------------------

    def _send(self, method: str, path: str, body: bytes | None) -> OllamaResponse:
        return self._transport(
            OllamaRequest(
                method=method, path=path, body=body, timeout_seconds=self._timeout
            )
        )

    def _json(
        self, response: OllamaResponse, *, context: str, model: str | None = None
    ) -> dict[str, object]:
        detail = _error_text(response.body)
        if model is not None and (
            response.status == 404
            or (response.status >= 400 and "not found" in detail.lower())
        ):
            raise OllamaError(
                OllamaErrorKind.MODEL_MISSING,
                f"The model {model} is not installed in Ollama (install it with: "
                f"ollama pull {model}).",
            )
        if response.status != 200:
            raise OllamaError(
                OllamaErrorKind.HTTP_ERROR,
                f"Ollama answered HTTP {response.status} for {context}"
                + (f": {detail}" if detail else "."),
            )
        try:
            document: object = json.loads(response.body)
        except (UnicodeDecodeError, ValueError):
            raise _invalid(f"Ollama's answer for {context} is not JSON.") from None
        if not isinstance(document, dict):
            raise _invalid(f"Ollama's answer for {context} is not a JSON object.")
        return {str(key): value for key, value in document.items()}


def _invalid(message: str) -> OllamaError:
    return OllamaError(OllamaErrorKind.INVALID_RESPONSE, message)


def _error_text(body: bytes) -> str:
    """The ``error`` field of an error answer, shortened and single-line."""
    try:
        document: object = json.loads(body)
    except (UnicodeDecodeError, ValueError):
        return ""
    if isinstance(document, dict):
        error = document.get("error")
        if isinstance(error, str):
            return " ".join(error.split())[:_MAX_ERROR_TEXT]
    return ""
