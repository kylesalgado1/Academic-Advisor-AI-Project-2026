"""A localhost-only smoke test of the optional Ollama setup.

Run it with ``python -m academic_advisor.assistant smoke`` (see ``--help``).
It needs no database and no third-party package, and only accepts loopback
addresses (``OLLAMA_BASE_URL`` rules). Four steps, each bounded by its own
time limit:

1. ``server``: ``GET /api/version``: does Ollama answer at the address?
2. ``models``: ``GET /api/tags``: are the chat and embedding models installed?
3. ``chat``: one small ``POST /api/chat`` with a JSON schema: does the chat
   model answer, in the requested form?
4. ``embedding``: one ``POST /api/embed`` of a SYNTHETIC sentence: one
   finite, non-zero vector of a plausible size?

Each step reports one :class:`SmokeOutcome`: ``ok``; ``not_installed``
(nothing answers and no ``ollama`` command is on the PATH); ``not_running``
(nothing answers, but the command exists); ``model_missing``; ``timeout``;
``malformed_response`` (an answer that is not what Ollama documents, for
example another program on the port, an empty or off-schema chat answer, or
a zero vector); ``http_error`` (Ollama answered with an error, for example
out of memory); or ``skipped``. The first failure decides the result and the
exit status (:data:`EXIT_STATUS`).

It never pulls, creates, or deletes a model: a missing model is reported
with the ``ollama pull`` command to run yourself.
"""

import shutil
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from academic_advisor.assistant.grounding import answer_document
from academic_advisor.assistant.ollama import (
    ChatMessage,
    OllamaClient,
    OllamaError,
    OllamaErrorKind,
    OllamaTransport,
    tagged,
)
from academic_advisor.assistant.status import (
    OLLAMA_COMMAND,
    OLLAMA_DOWNLOAD_URL,
    Locate,
)

#: Time limit of the server and model-list steps unless ``--timeout`` is given.
DEFAULT_TIMEOUT_SECONDS: Final = 5.0
#: The one text embedded (SYNTHETIC; no student or catalog data).
SMOKE_SENTENCE: Final = (
    "SYNTHETIC smoke test sentence: a course may require a prerequisite."
)
SMOKE_PROMPT: Final = 'Reply with the JSON object {"reply": "ok"} and nothing else.'
SMOKE_SCHEMA: Final[Mapping[str, object]] = {
    "type": "object",
    "properties": {"reply": {"type": "string", "maxLength": 40}},
    "required": ["reply"],
}
#: The only Ollama endpoints the smoke test calls (nothing that downloads).
ENDPOINTS: Final = frozenset(
    {
        ("GET", "/api/version"),
        ("GET", "/api/tags"),
        ("POST", "/api/chat"),
        ("POST", "/api/embed"),
    }
)
_ANSWER_PREVIEW: Final = 40


class SmokeOutcome(StrEnum):
    OK = "ok"
    NOT_INSTALLED = "not_installed"
    NOT_RUNNING = "not_running"
    MODEL_MISSING = "model_missing"
    TIMEOUT = "timeout"
    MALFORMED_RESPONSE = "malformed_response"
    HTTP_ERROR = "http_error"
    SKIPPED = "skipped"


#: Exit status per result (2 is a usage or configuration error).
EXIT_STATUS: Final[Mapping[SmokeOutcome, int]] = {
    SmokeOutcome.OK: 0,
    SmokeOutcome.NOT_INSTALLED: 3,
    SmokeOutcome.NOT_RUNNING: 4,
    SmokeOutcome.MODEL_MISSING: 5,
    SmokeOutcome.TIMEOUT: 6,
    SmokeOutcome.MALFORMED_RESPONSE: 7,
    SmokeOutcome.HTTP_ERROR: 8,
}
_ERROR_OUTCOMES: Final[Mapping[OllamaErrorKind, SmokeOutcome]] = {
    OllamaErrorKind.TIMEOUT: SmokeOutcome.TIMEOUT,
    OllamaErrorKind.MODEL_MISSING: SmokeOutcome.MODEL_MISSING,
    OllamaErrorKind.HTTP_ERROR: SmokeOutcome.HTTP_ERROR,
    OllamaErrorKind.INVALID_RESPONSE: SmokeOutcome.MALFORMED_RESPONSE,
    OllamaErrorKind.INVALID_REQUEST: SmokeOutcome.HTTP_ERROR,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class SmokeConfig:
    base_url: str
    chat_model: str
    embedding_model: str
    #: Time limit of the server and model-list requests.
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    #: Time limit of the chat request (includes loading the model).
    chat_timeout_seconds: float = 60.0
    embed_timeout_seconds: float = 20.0
    run_chat: bool = True
    run_embedding: bool = True


@dataclass(frozen=True, slots=True, kw_only=True)
class SmokeStep:
    #: ``server``, ``models``, ``chat``, or ``embedding``.
    name: str
    outcome: SmokeOutcome
    detail: str
    #: Time taken (None when skipped).
    seconds: float | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SmokeReport:
    config: SmokeConfig
    #: Ollama's version, when it answered.
    version: str | None
    steps: tuple[SmokeStep, ...]
    #: What to do next, one command or instruction per line.
    advice: tuple[str, ...]

    @property
    def outcome(self) -> SmokeOutcome:
        """The first failure in step order, or ``ok``."""
        for step in self.steps:
            if step.outcome not in (SmokeOutcome.OK, SmokeOutcome.SKIPPED):
                return step.outcome
        return SmokeOutcome.OK

    @property
    def exit_status(self) -> int:
        return EXIT_STATUS[self.outcome]


class _Run:
    def __init__(
        self,
        config: SmokeConfig,
        transport: OllamaTransport | None,
        locate: Locate,
        clock: Callable[[], float],
    ) -> None:
        self.config = config
        self.transport = transport
        self.locate = locate
        self.clock = clock
        self.steps: list[SmokeStep] = []
        self.advice: list[str] = []
        self.version: str | None = None

    def client(self, timeout: float) -> OllamaClient:
        return OllamaClient(
            self.config.base_url, timeout_seconds=timeout, transport=self.transport
        )

    def add(
        self, name: str, outcome: SmokeOutcome, detail: str, seconds: float | None
    ) -> None:
        self.steps.append(
            SmokeStep(name=name, outcome=outcome, detail=detail, seconds=seconds)
        )

    def skip(self, name: str, why: str) -> None:
        self.add(name, SmokeOutcome.SKIPPED, why, None)

    def failed(self, name: str, error: OllamaError, started: float) -> SmokeOutcome:
        detail = error.message
        if error.kind is OllamaErrorKind.UNAVAILABLE:
            outcome, why = self.unreachable()
            detail = f"{detail} {why}"
        else:
            outcome = _ERROR_OUTCOMES[error.kind]
        self.add(name, outcome, detail, self.clock() - started)
        return outcome

    def unreachable(self) -> tuple[SmokeOutcome, str]:
        """Not running or not installed, and why it looks that way."""
        if self.version is not None:
            self.advise(
                "Ollama stopped answering during the test (did it stop or crash?); "
                "start it again, then run this test again."
            )
            return SmokeOutcome.NOT_RUNNING, "It answered earlier in this test."
        found = self.locate(OLLAMA_COMMAND)
        if found is None:
            self.advise(
                f"Install Ollama from {OLLAMA_DOWNLOAD_URL} (follow the instructions "
                "for your operating system), then pull the models below."
            )
            for name in self.needed_models():
                self.advise(f"ollama pull {name}")
            return (
                SmokeOutcome.NOT_INSTALLED,
                f"No '{OLLAMA_COMMAND}' command is on the PATH either.",
            )
        self.advise(
            f"The '{OLLAMA_COMMAND}' command is at {found}, but nothing answers at "
            f"{self.config.base_url}. Start Ollama (for example 'ollama serve' in "
            "another terminal, or the Ollama app or service of your installation), "
            "then run this test again."
        )
        return (
            SmokeOutcome.NOT_RUNNING,
            f"The '{OLLAMA_COMMAND}' command is installed, so it is not running.",
        )

    def advise(self, line: str) -> None:
        if line not in self.advice:
            self.advice.append(line)

    def needed_models(self) -> list[str]:
        needed: list[str] = []
        if self.config.run_chat:
            needed.append(self.config.chat_model)
        if self.config.run_embedding:
            needed.append(self.config.embedding_model)
        return needed

    # -- steps -------------------------------------------------------------------

    def server(self) -> bool:
        started = self.clock()
        try:
            self.version = self.client(self.config.timeout_seconds).version()
        except OllamaError as exc:
            if exc.kind is OllamaErrorKind.TIMEOUT:
                self.advise(
                    "Ollama did not answer in time; check that it is not stuck "
                    "(restart it), or allow longer with --timeout."
                )
            elif exc.kind is OllamaErrorKind.INVALID_RESPONSE:
                self.advise(
                    "Something other than Ollama answers at "
                    f"{self.config.base_url}; check OLLAMA_BASE_URL or --base-url."
                )
            self.failed("server", exc, started)
            return False
        self.add(
            "server",
            SmokeOutcome.OK,
            f"Ollama {self.version} answers at {self.config.base_url}.",
            self.clock() - started,
        )
        return True

    def models(self) -> set[str]:
        """The needed models that are installed (tagged names)."""
        started = self.clock()
        try:
            listed = self.client(self.config.timeout_seconds).list_models()
        except OllamaError as exc:
            self.failed("models", exc, started)
            return set()
        installed = {tagged(model.name) for model in listed}
        needed = self.needed_models()
        missing = [name for name in needed if tagged(name) not in installed]
        present = [name for name in needed if tagged(name) in installed]
        parts = [f"{name} is installed" for name in present]
        parts += [f"{name} is NOT installed" for name in missing]
        detail = (
            "; ".join(parts) + "."
            if parts
            else f"{len(listed)} model(s) installed; none needed (both steps skipped)."
        )
        for name in missing:
            self.advise(f"ollama pull {name}")
        self.add(
            "models",
            SmokeOutcome.MODEL_MISSING if missing else SmokeOutcome.OK,
            detail,
            self.clock() - started,
        )
        return {tagged(name) for name in present}

    def chat(self) -> None:
        model = self.config.chat_model
        started = self.clock()
        try:
            reply = self.client(self.config.chat_timeout_seconds).chat(
                model,
                [
                    ChatMessage(role="system", content="You are a connectivity check."),
                    ChatMessage(role="user", content=SMOKE_PROMPT),
                ],
                schema=SMOKE_SCHEMA,
            )
        except OllamaError as exc:
            outcome = self.failed("chat", exc, started)
            if outcome is SmokeOutcome.TIMEOUT:
                self.advise(
                    "The chat model did not answer in time. Loading it the first "
                    "time can take long on a slow machine: run the test again, allow "
                    "longer with --chat-timeout, or try a smaller model such as "
                    "qwen3:4b (OLLAMA_CHAT_MODEL)."
                )
            elif outcome is SmokeOutcome.MODEL_MISSING:
                self.advise(f"ollama pull {model}")
            return
        seconds = self.clock() - started
        if not reply.content.strip():
            why = (
                "the model was only loaded (done_reason 'load'); run the test again"
                if reply.loading
                else "the answer was empty"
            )
            self.add(
                "chat", SmokeOutcome.MALFORMED_RESPONSE, f"{model}: {why}.", seconds
            )
            return
        try:
            document = answer_document(reply.content)
        except ValueError:
            document = None
        answer = document.get("reply") if isinstance(document, dict) else None
        if not isinstance(answer, str):
            self.add(
                "chat",
                SmokeOutcome.MALFORMED_RESPONSE,
                f"{model} did not answer in the requested JSON form: "
                f"{_preview(reply.content)!r}.",
                seconds,
            )
            return
        self.add(
            "chat",
            SmokeOutcome.OK,
            f"{model} answered in the requested JSON form ({_preview(answer)!r}).",
            seconds,
        )

    def embedding(self) -> None:
        model = self.config.embedding_model
        started = self.clock()
        try:
            result = self.client(self.config.embed_timeout_seconds).embed(
                model, [SMOKE_SENTENCE]
            )
        except OllamaError as exc:
            outcome = self.failed("embedding", exc, started)
            if outcome is SmokeOutcome.MODEL_MISSING:
                self.advise(f"ollama pull {model}")
            return
        self.add(
            "embedding",
            SmokeOutcome.OK,
            f"{model} returned one vector of {result.dimensions} dimensions.",
            self.clock() - started,
        )


def run_smoke(
    config: SmokeConfig,
    *,
    transport: OllamaTransport | None = None,
    locate: Locate = shutil.which,
    clock: Callable[[], float] = time.perf_counter,
) -> SmokeReport:
    """Run the four steps; every failure is reported, never raised."""
    run = _Run(config, transport, locate, clock)
    if not run.server():
        for name in ("models", "chat", "embedding"):
            run.skip(name, "Ollama did not answer.")
        return _report(run)
    installed = run.models()
    listed = run.steps[-1].outcome in (SmokeOutcome.OK, SmokeOutcome.MODEL_MISSING)
    for name, wanted, model, step in (
        ("chat", config.run_chat, config.chat_model, run.chat),
        ("embedding", config.run_embedding, config.embedding_model, run.embedding),
    ):
        if not wanted:
            run.skip(name, "Skipped on request.")
        elif not listed:
            run.skip(name, "The model list could not be read.")
        elif tagged(model) not in installed:
            run.skip(name, f"{model} is not installed.")
        else:
            step()
    return _report(run)


def _report(run: _Run) -> SmokeReport:
    return SmokeReport(
        config=run.config,
        version=run.version,
        steps=tuple(run.steps),
        advice=tuple(run.advice),
    )


def _preview(text: str) -> str:
    flat = " ".join(text.split())
    if len(flat) <= _ANSWER_PREVIEW:
        return flat
    return flat[: _ANSWER_PREVIEW - 3] + "..."


def format_report(report: SmokeReport) -> str:
    """The human-readable report."""
    config = report.config
    lines = [
        "Ollama smoke test (local only; never downloads a model)",
        f"  Ollama URL:      {config.base_url}",
        f"  Chat model:      {config.chat_model}",
        f"  Embedding model: {config.embedding_model}",
        "",
    ]
    width = max(len(f"[{outcome.value}]") for outcome in SmokeOutcome)
    for step in report.steps:
        took = "" if step.seconds is None else f" ({step.seconds:.2f} s)"
        lines.append(
            f"  {f'[{step.outcome.value}]':<{width}}  {step.name:<9}  "
            f"{step.detail}{took}"
        )
    lines.append("")
    lines.append(f"Result: {report.outcome.value} (exit status {report.exit_status})")
    lines.extend(f"Next: {line}" for line in report.advice)
    return "\n".join(lines)


def report_document(report: SmokeReport) -> dict[str, object]:
    """The machine-readable report (``--json``)."""
    config = report.config
    return {
        "result": report.outcome.value,
        "exit_status": report.exit_status,
        "base_url": config.base_url,
        "chat_model": config.chat_model,
        "embedding_model": config.embedding_model,
        "version": report.version,
        "timeouts": {
            "server_seconds": config.timeout_seconds,
            "chat_seconds": config.chat_timeout_seconds,
            "embedding_seconds": config.embed_timeout_seconds,
        },
        "steps": [
            {
                "name": step.name,
                "outcome": step.outcome.value,
                "detail": step.detail,
                "seconds": None if step.seconds is None else round(step.seconds, 3),
            }
            for step in report.steps
        ],
        "advice": list(report.advice),
    }
