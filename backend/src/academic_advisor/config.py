"""Typed, validated runtime settings for the backend.

Settings are read from environment variables. ``read_env_file`` parses an
optional ``.env`` file with a deliberately small, strict syntax; the launcher
(``python -m academic_advisor``) applies those values without overriding
variables that are already present in the process environment.
"""

import ipaddress
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

type LogLevel = Literal["critical", "error", "warning", "info", "debug", "trace"]

LOG_LEVELS: Final[tuple[LogLevel, ...]] = (
    "critical",
    "error",
    "warning",
    "info",
    "debug",
    "trace",
)

ENV_HOST: Final = "ADVISOR_HOST"
ENV_PORT: Final = "ADVISOR_PORT"
ENV_LOG_LEVEL: Final = "ADVISOR_LOG_LEVEL"
ENV_DATABASE_PATH: Final = "ADVISOR_DATABASE_PATH"
ENV_CORS_ORIGINS: Final = "ADVISOR_CORS_ORIGINS"
ENV_OLLAMA_BASE_URL: Final = "OLLAMA_BASE_URL"
ENV_OLLAMA_EMBED_MODEL: Final = "OLLAMA_EMBED_MODEL"
ENV_OLLAMA_EMBED_TIMEOUT: Final = "OLLAMA_EMBED_TIMEOUT_SECONDS"
ENV_RETRIEVAL_EMBEDDINGS: Final = "ADVISOR_RETRIEVAL_EMBEDDINGS"
ENV_OLLAMA_CHAT_MODEL: Final = "OLLAMA_CHAT_MODEL"
ENV_OLLAMA_CHAT_TIMEOUT: Final = "OLLAMA_CHAT_TIMEOUT_SECONDS"
ENV_EXPLANATIONS: Final = "ADVISOR_EXPLANATIONS"
ENV_EXPLANATION_PASSAGES: Final = "ADVISOR_EXPLANATION_PASSAGES"
ENV_EXPLANATION_CHARACTERS: Final = "ADVISOR_EXPLANATION_CONTEXT_CHARACTERS"

#: Every environment variable read by :func:`load_settings`.
SETTING_ENV_VARS: Final = (
    ENV_HOST,
    ENV_PORT,
    ENV_LOG_LEVEL,
    ENV_DATABASE_PATH,
    ENV_CORS_ORIGINS,
    ENV_OLLAMA_BASE_URL,
    ENV_OLLAMA_EMBED_MODEL,
    ENV_OLLAMA_EMBED_TIMEOUT,
    ENV_RETRIEVAL_EMBEDDINGS,
    ENV_OLLAMA_CHAT_MODEL,
    ENV_OLLAMA_CHAT_TIMEOUT,
    ENV_EXPLANATIONS,
    ENV_EXPLANATION_PASSAGES,
    ENV_EXPLANATION_CHARACTERS,
)

#: Relative paths resolve against the working directory when the database is
#: opened (``backend/`` when following the README).
DEFAULT_DATABASE_PATH: Final = Path("data") / "academic_advisor.sqlite3"

#: Browser origins allowed to call the API directly (CORS): the frontend's
#: Vite dev server (port 5173) and preview server (port 4173) on loopback.
#: The dev and preview servers proxy ``/api``, so the browser normally makes
#: same-origin requests and CORS is only a fallback for direct calls.
DEFAULT_CORS_ORIGINS: Final = (
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:4173",
    "http://localhost:4173",
)
#: The only hosts a CORS origin may name: the API holds student records and
#: has no authentication, so only pages served from this machine may call it.
LOOPBACK_HOSTS: Final = ("127.0.0.1", "localhost", "[::1]")
#: The value that disables cross-origin access entirely.
CORS_DISABLED: Final = "none"
_MAX_CORS_ORIGINS: Final = 16
_ORIGIN: Final = re.compile(
    r"(?P<scheme>https?)://(?P<host>localhost|127\.0\.0\.1|\[::1\])"
    r"(?::(?P<port>[0-9]{1,5}))?"
)

_MIN_PORT: Final = 1
_MAX_PORT: Final = 65535
_MAX_HOSTNAME_LENGTH: Final = 253
_HOSTNAME_LABEL: Final = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_ENV_KEY: Final = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_EXPORT_PREFIX: Final = "export "
_PATH_CONTROL_CHARACTERS: Final = frozenset({chr(0), chr(10), chr(13)})


#: The local Ollama service (optional). Only loopback addresses are accepted:
#: the assistant never calls a hosted model.
DEFAULT_OLLAMA_BASE_URL: Final = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_EMBED_MODEL: Final = "embeddinggemma"
DEFAULT_OLLAMA_EMBED_TIMEOUT_SECONDS: Final = 20.0
MIN_TIMEOUT_SECONDS: Final = 0.5
MAX_TIMEOUT_SECONDS: Final = 600.0
type RetrievalEmbeddings = Literal["auto", "off"]
RETRIEVAL_EMBEDDINGS: Final[tuple[RetrievalEmbeddings, ...]] = ("auto", "off")
#: Chat model for optional explanations and chat-intent interpretation.
#: ``qwen3:4b`` is a configurable lower-resource alternative.
DEFAULT_OLLAMA_CHAT_MODEL: Final = "qwen3:8b"
#: Time limit of one chat request; a cold model may need a while to load.
DEFAULT_OLLAMA_CHAT_TIMEOUT_SECONDS: Final = 60.0
type Explanations = Literal["auto", "off"]
EXPLANATIONS: Final[tuple[Explanations, ...]] = ("auto", "off")
#: Retrieval budget of one explanation: cited passages and their characters.
DEFAULT_EXPLANATION_PASSAGES: Final = 4
MAX_EXPLANATION_PASSAGES: Final = 10
DEFAULT_EXPLANATION_CHARACTERS: Final = 6000
MIN_EXPLANATION_CHARACTERS: Final = 500
MAX_EXPLANATION_CHARACTERS: Final = 40000
_OLLAMA_URL: Final = re.compile(
    r"(?P<scheme>https?)://(?P<host>localhost|127(?:\.[0-9]{1,3}){3}|\[::1\])"
    r"(?::(?P<port>[0-9]{1,5}))?/?"
)
_MODEL_NAME: Final = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9._-]+)*(?::[A-Za-z0-9._-]+)?"
)
_MAX_MODEL_NAME_LENGTH: Final = 200


class SettingsError(ValueError):
    """Raised when configuration input is unreadable, malformed, or out of range."""


@dataclass(frozen=True, slots=True)
class Settings:
    """Validated backend runtime settings.

    The default host is the loopback interface: the API is designed for a
    single local user and has no authentication, so it should not be exposed
    to a network.
    """

    host: str = "127.0.0.1"
    port: int = 8000
    log_level: LogLevel = "info"
    database_path: Path = DEFAULT_DATABASE_PATH
    #: Loopback origins allowed to make cross-origin requests; empty disables
    #: CORS (only same-origin and proxied requests work then).
    cors_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    #: Base URL of the local Ollama service (loopback only, no path).
    ollama_base_url: str = DEFAULT_OLLAMA_BASE_URL
    #: Embedding model for the optional hybrid catalog-text retrieval.
    ollama_embed_model: str = DEFAULT_OLLAMA_EMBED_MODEL
    #: Time limit of one embedding request (connect and read).
    ollama_embed_timeout_seconds: float = DEFAULT_OLLAMA_EMBED_TIMEOUT_SECONDS
    #: ``auto`` uses stored embeddings when Ollama answers; ``off`` keeps
    #: retrieval lexical (SQLite FTS5 only) and never contacts Ollama.
    retrieval_embeddings: RetrievalEmbeddings = "auto"
    #: Chat model for optional explanations and chat-intent proposals.
    ollama_chat_model: str = DEFAULT_OLLAMA_CHAT_MODEL
    #: Time limit of one chat request (connect, model load, and generation).
    ollama_chat_timeout_seconds: float = DEFAULT_OLLAMA_CHAT_TIMEOUT_SECONDS
    #: ``auto`` asks the chat model to word explanations when it answers;
    #: ``off`` never contacts it (verified facts and cited passages only).
    explanations: Explanations = "auto"
    #: Retrieval budget of one explanation: at most this many cited passages
    #: (0 disables catalog quotes) ...
    explanation_passages: int = DEFAULT_EXPLANATION_PASSAGES
    #: ... and at most this many characters of passage text sent to the model.
    explanation_context_characters: int = DEFAULT_EXPLANATION_CHARACTERS

    @property
    def allowed_hosts(self) -> tuple[str, ...]:
        """Host header values the API answers (protection against DNS rebinding).

        Loopback names always, plus the configured bind address when it names
        one specific interface.
        """
        hosts = list(LOOPBACK_HOSTS)
        try:
            address = ipaddress.ip_address(self.host)
        except ValueError:
            extra = self.host.lower()
        else:
            if address.is_unspecified:
                return tuple(hosts)
            extra = f"[{address}]" if address.version == 6 else str(address)
        if extra not in hosts:
            hosts.append(extra)
        return tuple(hosts)


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Build settings from ``environ`` (default: the process environment).

    Unset variables fall back to defaults. A variable that is set but empty is
    rejected rather than silently ignored.
    """
    source: Mapping[str, str] = os.environ if environ is None else environ
    defaults = Settings()

    raw_host = _read(source, ENV_HOST)
    raw_port = _read(source, ENV_PORT)
    raw_log_level = _read(source, ENV_LOG_LEVEL)
    raw_database_path = _read(source, ENV_DATABASE_PATH)
    raw_cors_origins = _read(source, ENV_CORS_ORIGINS)
    raw_ollama_url = _read(source, ENV_OLLAMA_BASE_URL)
    raw_embed_model = _read(source, ENV_OLLAMA_EMBED_MODEL)
    raw_embed_timeout = _read(source, ENV_OLLAMA_EMBED_TIMEOUT)
    raw_embeddings = _read(source, ENV_RETRIEVAL_EMBEDDINGS)
    raw_chat_model = _read(source, ENV_OLLAMA_CHAT_MODEL)
    raw_chat_timeout = _read(source, ENV_OLLAMA_CHAT_TIMEOUT)
    raw_explanations = _read(source, ENV_EXPLANATIONS)
    raw_passages = _read(source, ENV_EXPLANATION_PASSAGES)
    raw_characters = _read(source, ENV_EXPLANATION_CHARACTERS)

    return Settings(
        host=defaults.host if raw_host is None else _parse_host(raw_host),
        port=defaults.port if raw_port is None else _parse_port(raw_port),
        log_level=(
            defaults.log_level
            if raw_log_level is None
            else _parse_log_level(raw_log_level)
        ),
        database_path=(
            defaults.database_path
            if raw_database_path is None
            else _parse_database_path(raw_database_path)
        ),
        cors_origins=(
            defaults.cors_origins
            if raw_cors_origins is None
            else _parse_cors_origins(raw_cors_origins)
        ),
        ollama_base_url=(
            defaults.ollama_base_url
            if raw_ollama_url is None
            else _parse_ollama_url(raw_ollama_url)
        ),
        ollama_embed_model=(
            defaults.ollama_embed_model
            if raw_embed_model is None
            else _parse_model_name(raw_embed_model, ENV_OLLAMA_EMBED_MODEL)
        ),
        ollama_embed_timeout_seconds=(
            defaults.ollama_embed_timeout_seconds
            if raw_embed_timeout is None
            else _parse_timeout(raw_embed_timeout, ENV_OLLAMA_EMBED_TIMEOUT)
        ),
        retrieval_embeddings=(
            defaults.retrieval_embeddings
            if raw_embeddings is None
            else _parse_retrieval_embeddings(raw_embeddings)
        ),
        ollama_chat_model=(
            defaults.ollama_chat_model
            if raw_chat_model is None
            else _parse_model_name(raw_chat_model, ENV_OLLAMA_CHAT_MODEL)
        ),
        ollama_chat_timeout_seconds=(
            defaults.ollama_chat_timeout_seconds
            if raw_chat_timeout is None
            else _parse_timeout(raw_chat_timeout, ENV_OLLAMA_CHAT_TIMEOUT)
        ),
        explanations=(
            defaults.explanations
            if raw_explanations is None
            else _parse_explanations(raw_explanations)
        ),
        explanation_passages=(
            defaults.explanation_passages
            if raw_passages is None
            else _parse_count(
                raw_passages, ENV_EXPLANATION_PASSAGES, 0, MAX_EXPLANATION_PASSAGES
            )
        ),
        explanation_context_characters=(
            defaults.explanation_context_characters
            if raw_characters is None
            else _parse_count(
                raw_characters,
                ENV_EXPLANATION_CHARACTERS,
                MIN_EXPLANATION_CHARACTERS,
                MAX_EXPLANATION_CHARACTERS,
            )
        ),
    )


def read_env_file(path: Path) -> dict[str, str]:
    """Parse a ``.env`` file into a mapping of variable names to values.

    Supported syntax: blank lines and lines starting with ``#`` are ignored;
    every other line must be ``KEY=VALUE`` with an optional ``export`` prefix.
    Keys and values are trimmed, and one pair of matching surrounding quotes is
    removed from a value. Interpolation, escape sequences, inline comments, and
    multi-line values are intentionally unsupported. Duplicate keys are errors.
    Error messages cite line numbers only, never line contents.
    """
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise SettingsError(f"Environment file not found: {path}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise SettingsError(f"Cannot read environment file {path}: {exc}") from exc

    values: dict[str, str] = {}
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(_EXPORT_PREFIX):
            line = line.removeprefix(_EXPORT_PREFIX).lstrip()
        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or not _ENV_KEY.fullmatch(key):
            raise SettingsError(
                f"{path}:{line_number}: expected KEY=VALUE with a key made of "
                "letters, digits, and underscores."
            )
        if key in values:
            raise SettingsError(f"{path}:{line_number}: duplicate key {key}.")
        values[key] = _unquote(value.strip())
    return values


def _read(source: Mapping[str, str], name: str) -> str | None:
    raw = source.get(name)
    if raw is None:
        return None
    value = raw.strip()
    if not value:
        raise SettingsError(f"{name} is set but empty; unset it to use the default.")
    return value


def _parse_host(value: str) -> str:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        labels = value.split(".")
        if len(value) <= _MAX_HOSTNAME_LENGTH and all(
            _HOSTNAME_LABEL.fullmatch(label) for label in labels
        ):
            return value
        raise SettingsError(
            f"{ENV_HOST} must be an IP address or hostname (no scheme, port, or "
            f"path), got {value!r}."
        ) from None
    return value


def _parse_port(value: str) -> int:
    if not (value.isascii() and value.isdigit()):
        raise SettingsError(
            f"{ENV_PORT} must be a whole number from {_MIN_PORT} to {_MAX_PORT}, "
            f"got {value!r}."
        )
    port = int(value)
    if not _MIN_PORT <= port <= _MAX_PORT:
        raise SettingsError(
            f"{ENV_PORT} must be from {_MIN_PORT} to {_MAX_PORT}, got {port}."
        )
    return port


def _parse_log_level(value: str) -> LogLevel:
    normalized = value.lower()
    for level in LOG_LEVELS:
        if level == normalized:
            return level
    raise SettingsError(
        f"{ENV_LOG_LEVEL} must be one of {', '.join(LOG_LEVELS)}, got {value!r}."
    )


def _parse_database_path(value: str) -> Path:
    if any(character in _PATH_CONTROL_CHARACTERS for character in value):
        raise SettingsError(f"{ENV_DATABASE_PATH} must be a single-line file path.")
    if value == ":memory:" or value.lower().startswith("file:"):
        raise SettingsError(
            f"{ENV_DATABASE_PATH} must be a file path, not an SQLite URI or "
            f"':memory:', got {value!r}."
        )
    if value.endswith(("/", "\\")):
        raise SettingsError(
            f"{ENV_DATABASE_PATH} must name a database file, not a directory, "
            f"got {value!r}."
        )
    return Path(value)


def _parse_cors_origins(value: str) -> tuple[str, ...]:
    """Comma-separated loopback origins, or ``none`` to disable CORS."""
    if value.lower() == CORS_DISABLED:
        return ()
    origins: list[str] = []
    for item in value.split(","):
        origin = item.strip().lower()
        match = _ORIGIN.fullmatch(origin)
        port = None if match is None else match["port"]
        if match is None or (
            port is not None and not _MIN_PORT <= int(port) <= _MAX_PORT
        ):
            raise SettingsError(
                f"{ENV_CORS_ORIGINS} must list origins such as "
                f"{DEFAULT_CORS_ORIGINS[0]} (http or https, host "
                f"{', '.join(LOOPBACK_HOSTS)}, optional port, no path), separated "
                f"by commas, or be {CORS_DISABLED!r}; got {item.strip()!r}."
            )
        if origin in origins:
            raise SettingsError(f"{ENV_CORS_ORIGINS} lists {origin} twice.")
        origins.append(origin)
    if len(origins) > _MAX_CORS_ORIGINS:
        raise SettingsError(
            f"{ENV_CORS_ORIGINS} may list at most {_MAX_CORS_ORIGINS} origins."
        )
    return tuple(origins)


def _parse_ollama_url(value: str) -> str:
    """``http(s)://`` + a loopback host + optional port; no path or query."""
    match = _OLLAMA_URL.fullmatch(value.lower())
    port = None if match is None else match["port"]
    if match is None or (port is not None and not _MIN_PORT <= int(port) <= _MAX_PORT):
        raise SettingsError(
            f"{ENV_OLLAMA_BASE_URL} must be a local Ollama address such as "
            f"{DEFAULT_OLLAMA_BASE_URL} (http or https, host localhost, "
            f"127.x.x.x, or [::1], optional port, no path); got {value!r}. Hosted "
            "model services are not supported."
        )
    return value.lower().rstrip("/")


def _parse_model_name(value: str, name: str) -> str:
    if len(value) > _MAX_MODEL_NAME_LENGTH or not _MODEL_NAME.fullmatch(value):
        raise SettingsError(
            f"{name} must be an Ollama model name such as "
            f"{DEFAULT_OLLAMA_EMBED_MODEL}, {DEFAULT_OLLAMA_CHAT_MODEL}, or "
            f"embeddinggemma:latest; got {value!r}."
        )
    return value


def _parse_timeout(value: str, name: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        seconds = float("nan")
    if not MIN_TIMEOUT_SECONDS <= seconds <= MAX_TIMEOUT_SECONDS:
        raise SettingsError(
            f"{name} must be a number of seconds from {MIN_TIMEOUT_SECONDS:g} to "
            f"{MAX_TIMEOUT_SECONDS:g}; got {value!r}."
        )
    return seconds


def _parse_retrieval_embeddings(value: str) -> RetrievalEmbeddings:
    normalized = value.lower()
    for option in RETRIEVAL_EMBEDDINGS:
        if option == normalized:
            return option
    raise SettingsError(
        f"{ENV_RETRIEVAL_EMBEDDINGS} must be one of "
        f"{', '.join(RETRIEVAL_EMBEDDINGS)}; got {value!r}."
    )


def _parse_explanations(value: str) -> Explanations:
    normalized = value.lower()
    for option in EXPLANATIONS:
        if option == normalized:
            return option
    raise SettingsError(
        f"{ENV_EXPLANATIONS} must be one of {', '.join(EXPLANATIONS)}; got {value!r}."
    )


def _parse_count(value: str, name: str, low: int, high: int) -> int:
    if not value.isascii() or not value.isdigit() or not low <= int(value) <= high:
        raise SettingsError(
            f"{name} must be a whole number from {low} to {high}; got {value!r}."
        )
    return int(value)


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value
