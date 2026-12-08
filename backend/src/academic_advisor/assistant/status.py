"""Is the optional local AI advisor available? A cheap, bounded Ollama check.

:func:`check_assistant` asks the local Ollama service (``OLLAMA_BASE_URL``,
loopback only) two cheap questions, each within a short time limit: its
version (``GET /api/version``) and its installed models (``GET
/api/tags``). It loads no model, generates nothing, and never downloads
anything: installing a model is always the user's own ``ollama pull``. The
answer is an :class:`AssistantStatus`: whether the chat model
(``OLLAMA_CHAT_MODEL``: wording explanations, reading chat requests) can be
used, whether the embedding model (``OLLAMA_EMBED_MODEL``: hybrid
catalog-text search) is installed, and one plain-language sentence saying
what is missing and how to fix it. Every failure is a state, never an
exception.

:class:`AssistantMonitor` reuses the last answer for a short while (the
API's ``GET /api/v1/health/assistant``) and runs the startup check on a
background thread that logs one line, so a missing or hanging Ollama never
delays or stops the degree planner. The roadmap, onboarding, course and plan
changes, verified answers, and keyword (FTS5) catalog search never depend on
this check.
"""

import logging
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Final

from academic_advisor.assistant.ollama import (
    OllamaClient,
    OllamaError,
    OllamaErrorKind,
    OllamaTransport,
    tagged,
)
from academic_advisor.config import Settings

#: Time limit of each status request. A local Ollama answers these within
#: milliseconds, so waiting longer means it hangs.
STATUS_TIMEOUT_SECONDS: Final = 3.0
#: How long an answer is reused before Ollama is asked again.
STATUS_MAX_AGE_SECONDS: Final = 15.0
#: The command an Ollama installation puts on the PATH.
OLLAMA_COMMAND: Final = "ollama"
#: Where to install Ollama from (never done by this application).
OLLAMA_DOWNLOAD_URL: Final = "https://ollama.com/download"
LOGGER: Final = logging.getLogger("academic_advisor.assistant")

#: Finds a command on the PATH (``shutil.which``), or None.
type Locate = Callable[[str], str | None]
type Now = Callable[[], datetime]


class AssistantState(StrEnum):
    """Whether the local chat model can word answers and read requests."""

    AVAILABLE = "available"
    #: It cannot be used now: see ``ollama`` and ``chat_model`` for why.
    UNAVAILABLE = "unavailable"
    #: Switched off by configuration (``ADVISOR_EXPLANATIONS=off``).
    OFF = "off"


class OllamaState(StrEnum):
    REACHABLE = "reachable"
    #: Nothing answers, and no ``ollama`` command is on this computer's PATH.
    NOT_INSTALLED = "not_installed"
    #: Nothing answers, although the ``ollama`` command is installed.
    NOT_RUNNING = "not_running"
    #: No answer within the time limit.
    TIMEOUT = "timeout"
    #: Ollama answered with an error status.
    SERVICE_ERROR = "service_error"
    #: Something answered, but not the way Ollama does (check the address).
    INVALID_RESPONSE = "invalid_response"
    #: Not contacted: both local AI features are switched off.
    NOT_CHECKED = "not_checked"


class ModelState(StrEnum):
    INSTALLED = "installed"
    #: Not in Ollama's model list (install it with ``ollama pull <name>``).
    MISSING = "missing"
    #: Ollama could not be asked.
    UNKNOWN = "unknown"
    #: The feature that uses the model is switched off.
    OFF = "off"


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelCheck:
    """One configured model and whether Ollama has it installed."""

    name: str
    state: ModelState

    @property
    def pull_command(self) -> str:
        """The command that installs it (run by the user, never by this code)."""
        return f"ollama pull {self.name}"


@dataclass(frozen=True, slots=True, kw_only=True)
class AssistantStatus:
    """The local AI advisor's availability, with the reason in plain words."""

    state: AssistantState
    #: What is available and, if something is not, why and how to fix it.
    message: str
    base_url: str
    ollama: OllamaState
    #: Ollama's version, when it answered.
    version: str | None
    #: The failure as reported by the client (None when Ollama answered).
    detail: str | None
    chat_model: ModelCheck
    embedding_model: ModelCheck
    checked_at: datetime


def _utc_now() -> datetime:
    return datetime.now(UTC)


_FAILURE_STATES: Final = {
    OllamaErrorKind.TIMEOUT: OllamaState.TIMEOUT,
    OllamaErrorKind.HTTP_ERROR: OllamaState.SERVICE_ERROR,
    OllamaErrorKind.MODEL_MISSING: OllamaState.SERVICE_ERROR,
    OllamaErrorKind.INVALID_REQUEST: OllamaState.SERVICE_ERROR,
    OllamaErrorKind.INVALID_RESPONSE: OllamaState.INVALID_RESPONSE,
}


def unreachable_state(locate: Locate = shutil.which) -> OllamaState:
    """Nothing answers: installed but not started, or apparently not installed."""
    return (
        OllamaState.NOT_RUNNING
        if locate(OLLAMA_COMMAND) is not None
        else OllamaState.NOT_INSTALLED
    )


def check_assistant(
    client: OllamaClient,
    *,
    base_url: str,
    chat_model: str,
    embedding_model: str,
    chat_enabled: bool = True,
    embeddings_enabled: bool = True,
    locate: Locate = shutil.which,
    now: Now = _utc_now,
) -> AssistantStatus:
    """Ask Ollama for its version and models; never raises.

    Nothing is contacted when both features are switched off.
    """
    checked_at = now()

    def model(name: str, enabled: bool, state: ModelState) -> ModelCheck:
        return ModelCheck(name=name, state=state if enabled else ModelState.OFF)

    if not chat_enabled and not embeddings_enabled:
        chat = model(chat_model, False, ModelState.OFF)
        embed = model(embedding_model, False, ModelState.OFF)
        return AssistantStatus(
            state=AssistantState.OFF,
            message=_message(
                AssistantState.OFF, OllamaState.NOT_CHECKED, None, chat, embed, base_url
            ),
            base_url=base_url,
            ollama=OllamaState.NOT_CHECKED,
            version=None,
            detail=None,
            chat_model=chat,
            embedding_model=embed,
            checked_at=checked_at,
        )
    try:
        version = client.version()
        installed = {tagged(found.name) for found in client.list_models()}
    except Exception as exc:  # the planner must never fail because of this check
        if isinstance(exc, OllamaError):
            ollama = (
                unreachable_state(locate)
                if exc.kind is OllamaErrorKind.UNAVAILABLE
                else _FAILURE_STATES[exc.kind]
            )
            detail = exc.message
        else:
            LOGGER.exception("The local AI status check failed unexpectedly.")
            ollama = OllamaState.SERVICE_ERROR
            detail = f"The status check failed unexpectedly ({type(exc).__name__})."
        chat = model(chat_model, chat_enabled, ModelState.UNKNOWN)
        embed = model(embedding_model, embeddings_enabled, ModelState.UNKNOWN)
        state = AssistantState.UNAVAILABLE if chat_enabled else AssistantState.OFF
        return AssistantStatus(
            state=state,
            message=_message(
                state,
                ollama,
                None,
                chat,
                embed,
                base_url,
                timeout=client.timeout_seconds,
                detail=detail,
            ),
            base_url=base_url,
            ollama=ollama,
            version=None,
            detail=detail,
            chat_model=chat,
            embedding_model=embed,
            checked_at=checked_at,
        )

    def presence(name: str) -> ModelState:
        return ModelState.INSTALLED if tagged(name) in installed else ModelState.MISSING

    chat = model(chat_model, chat_enabled, presence(chat_model))
    embed = model(embedding_model, embeddings_enabled, presence(embedding_model))
    if not chat_enabled:
        state = AssistantState.OFF
    elif chat.state is ModelState.INSTALLED:
        state = AssistantState.AVAILABLE
    else:
        state = AssistantState.UNAVAILABLE
    return AssistantStatus(
        state=state,
        message=_message(state, OllamaState.REACHABLE, version, chat, embed, base_url),
        base_url=base_url,
        ollama=OllamaState.REACHABLE,
        version=version,
        detail=None,
        chat_model=chat,
        embedding_model=embed,
        checked_at=checked_at,
    )


def _message(
    state: AssistantState,
    ollama: OllamaState,
    version: str | None,
    chat: ModelCheck,
    embed: ModelCheck,
    base_url: str,
    *,
    timeout: float = STATUS_TIMEOUT_SECONDS,
    detail: str | None = None,
) -> str:
    if ollama is OllamaState.NOT_CHECKED:
        return (
            "The local AI advisor is switched off (ADVISOR_EXPLANATIONS=off and "
            "ADVISOR_RETRIEVAL_EMBEDDINGS=off), so Ollama is not contacted."
        )
    if ollama is not OllamaState.REACHABLE:
        lead = (
            "AI advisor unavailable: "
            if state is AssistantState.UNAVAILABLE
            else "The local AI advisor is switched off (ADVISOR_EXPLANATIONS=off), "
            "and local embeddings are unavailable: "
        )
        return lead + _unreachable(ollama, base_url, chat, timeout, detail)
    named = f"Ollama {version} at {base_url}" if version else f"Ollama at {base_url}"
    if state is AssistantState.AVAILABLE:
        head = (
            f"The local AI advisor is available: {named} has the chat model "
            f"{chat.name}."
        )
    elif state is AssistantState.OFF:
        head = "The local AI advisor is switched off (ADVISOR_EXPLANATIONS=off)."
    else:
        head = (
            f"AI advisor unavailable: the chat model {chat.name} is not installed in "
            f"{named}. Install it with '{chat.pull_command}'."
        )
    return head + _embedding_sentence(embed)


def _unreachable(
    ollama: OllamaState,
    base_url: str,
    chat: ModelCheck,
    timeout: float,
    detail: str | None,
) -> str:
    if ollama is OllamaState.NOT_INSTALLED:
        return (
            f"nothing answers at {base_url} and no '{OLLAMA_COMMAND}' command was "
            "found on this computer's PATH, so Ollama does not appear to be "
            f"installed. Install it from {OLLAMA_DOWNLOAD_URL}, then run "
            f"'{chat.pull_command}'."
        )
    if ollama is OllamaState.NOT_RUNNING:
        return (
            f"Ollama is installed but nothing answers at {base_url}. Start it (for "
            "example with 'ollama serve', or by opening the Ollama app), then check "
            "again."
        )
    if ollama is OllamaState.TIMEOUT:
        return f"Ollama at {base_url} did not answer within {timeout:g} seconds."
    if ollama is OllamaState.INVALID_RESPONSE:
        return (
            f"the service at {base_url} does not answer like Ollama; check "
            "OLLAMA_BASE_URL."
        )
    return f"Ollama at {base_url} reported an error ({detail or 'no details'})."


def _embedding_sentence(embed: ModelCheck) -> str:
    if embed.state is ModelState.INSTALLED:
        return (
            f" The embedding model {embed.name} is installed for catalog-text search."
        )
    if embed.state is ModelState.MISSING:
        return (
            f" The embedding model {embed.name} is not installed, so catalog quotes "
            f"use keyword search only ('{embed.pull_command}' adds it)."
        )
    if embed.state is ModelState.OFF:
        return (
            " Local embeddings are switched off (ADVISOR_RETRIEVAL_EMBEDDINGS=off), "
            "so catalog quotes use keyword search only."
        )
    return ""


def log_status(status: AssistantStatus, logger: logging.Logger = LOGGER) -> None:
    """One log line: information when available or off, a warning otherwise."""
    if status.state is AssistantState.UNAVAILABLE:
        logger.warning(
            "%s The degree planner works without it (roadmap, onboarding, course "
            "and plan changes, verified answers, keyword catalog search). "
            "Diagnose with: python -m academic_advisor.assistant smoke",
            status.message,
        )
    else:
        logger.info("%s", status.message)


class AssistantMonitor:
    """The last status, asked again when older than ``max_age_seconds``.

    Thread-safe: concurrent callers share one check, and a check that
    finished after a caller asked counts as fresh for it, even on refresh.
    """

    def __init__(
        self,
        check: Callable[[], AssistantStatus],
        *,
        max_age_seconds: float = STATUS_MAX_AGE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._check = check
        self._max_age = max_age_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._last: tuple[float, AssistantStatus] | None = None

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        transport: OllamaTransport | None = None,
        locate: Locate = shutil.which,
        now: Now = _utc_now,
        timeout_seconds: float = STATUS_TIMEOUT_SECONDS,
    ) -> "AssistantMonitor":
        client = OllamaClient(
            settings.ollama_base_url,
            timeout_seconds=timeout_seconds,
            transport=transport,
        )

        def check() -> AssistantStatus:
            return check_assistant(
                client,
                base_url=settings.ollama_base_url,
                chat_model=settings.ollama_chat_model,
                embedding_model=settings.ollama_embed_model,
                chat_enabled=settings.explanations != "off",
                embeddings_enabled=settings.retrieval_embeddings != "off",
                locate=locate,
                now=now,
            )

        return cls(check)

    def status(self, *, refresh: bool = False) -> AssistantStatus:
        """The cached status if fresh (and not ``refresh``), else a new check."""
        asked = self._clock()
        with self._lock:
            if self._last is not None:
                finished, status = self._last
                if finished > asked or (
                    not refresh and asked - finished < self._max_age
                ):
                    return status
            status = self._check()
            self._last = (self._clock(), status)
            return status

    def check_in_background(self, logger: logging.Logger = LOGGER) -> threading.Thread:
        """The startup check: a daemon thread that checks once and logs it."""

        def run() -> None:
            try:
                log_status(self.status(refresh=True), logger)
            except Exception:  # the startup check must never stop the server
                logger.exception("The local AI advisor check failed unexpectedly.")

        thread = threading.Thread(target=run, name="assistant-status", daemon=True)
        thread.start()
        return thread
