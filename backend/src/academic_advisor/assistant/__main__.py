"""Local assistant tools: the Ollama smoke test and catalog-text embeddings.

    python -m academic_advisor.assistant smoke [--json] [--skip-chat]
                                               [--skip-embed] [--base-url URL]
                                               [--chat-model NAME]
                                               [--embed-model NAME]
                                               [--timeout SECONDS]
                                               [--chat-timeout SECONDS]
                                               [--embed-timeout SECONDS]
    python -m academic_advisor.assistant status
    python -m academic_advisor.assistant embed [--batch-size N] [--limit N]
    python -m academic_advisor.assistant clear-embeddings
    python -m academic_advisor.assistant search --student ID [--limit N]
                                                [--json] QUESTION

``smoke`` checks the local Ollama setup without a database: is Ollama
answering (``/api/version``), are the chat and embedding models installed
(``/api/tags``), does the chat model answer one small JSON-schema request,
and does the embedding model return one valid vector; each step within a
time limit (see :mod:`academic_advisor.assistant.smoke`). It distinguishes
Ollama not installed, not started, a model absent, a timeout, a malformed
response, an Ollama error, and success, and never downloads a model.
``status`` shows the stored embedding model identities and how many passages
still lack a vector, and whether the local Ollama service answers and has
the configured model (it never downloads one). ``embed`` computes missing
vectors with the configured model in bounded batches; a changed model,
digest, or dimension count replaces every stored vector. ``clear-embeddings``
deletes all vectors (retrieval becomes lexical). ``search`` runs the same
retrieval the API runs for a student and prints cited passages, the mode
(``hybrid`` or ``lexical``), and any fallback reason.

Settings come from the environment, then ``./.env`` or ``--env-file``:
``ADVISOR_DATABASE_PATH``, ``OLLAMA_BASE_URL`` (loopback only),
``OLLAMA_EMBED_MODEL`` (default ``embeddinggemma``; install it with ``ollama
pull embeddinggemma``), ``OLLAMA_EMBED_TIMEOUT_SECONDS``, and
``ADVISOR_RETRIEVAL_EMBEDDINGS`` (``auto`` or ``off``). The passage index
itself is built by ``python -m academic_advisor.catalog index``.

Exit status: 0 success; 1 Ollama or the database failed (nothing is lost:
finished batches stay stored); 2 usage or configuration error. ``smoke``
exits with 0 (all checks passed), 3 (not installed), 4 (not running), 5 (a
model is missing), 6 (timeout), 7 (malformed response), or 8 (Ollama
error), so scripts can tell the cases apart.
"""

import argparse
import json
import os
import shutil
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Final

from academic_advisor.assistant import embedder_from_settings
from academic_advisor.assistant.embeddings import (
    DEFAULT_BATCH_SIZE,
    DEFAULT_MAX_PASSAGES,
    MAX_BATCH_SIZE,
    EmbeddingIndexer,
)
from academic_advisor.assistant.ollama import OllamaError, OllamaTransport
from academic_advisor.assistant.retrieval import EvidenceRetriever
from academic_advisor.assistant.smoke import (
    DEFAULT_TIMEOUT_SECONDS,
    SmokeConfig,
    format_report,
    report_document,
    run_smoke,
)
from academic_advisor.assistant.status import Locate
from academic_advisor.config import (
    ENV_OLLAMA_BASE_URL,
    ENV_OLLAMA_CHAT_MODEL,
    ENV_OLLAMA_CHAT_TIMEOUT,
    ENV_OLLAMA_EMBED_MODEL,
    ENV_OLLAMA_EMBED_TIMEOUT,
    MAX_TIMEOUT_SECONDS,
    MIN_TIMEOUT_SECONDS,
    Settings,
    SettingsError,
    load_settings,
    read_env_file,
)
from academic_advisor.domain.errors import AdvisorError
from academic_advisor.domain.identifiers import StudentId
from academic_advisor.services.evidence import (
    MAX_LIMIT,
    EmbeddingStore,
    EvidenceSearch,
    EvidenceService,
)
from academic_advisor.services.runtime import PersistenceError, ServiceRuntime

EXIT_OK: Final = 0
EXIT_FAILURE: Final = 1
EXIT_USAGE: Final = 2
DEFAULT_ENV_FILE: Final = Path(".env")


def _positive(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a positive whole number") from None
    if value < 1:
        raise argparse.ArgumentTypeError("expected a positive whole number")
    return value


def _seconds(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = float("nan")
    if not MIN_TIMEOUT_SECONDS <= value <= MAX_TIMEOUT_SECONDS:
        raise argparse.ArgumentTypeError(
            f"expected seconds from {MIN_TIMEOUT_SECONDS:g} to {MAX_TIMEOUT_SECONDS:g}"
        )
    return value


#: Smoke-test options that override a setting (validated by the settings rules).
_SMOKE_OVERRIDES: Final = (
    ("base_url", ENV_OLLAMA_BASE_URL),
    ("chat_model", ENV_OLLAMA_CHAT_MODEL),
    ("embed_model", ENV_OLLAMA_EMBED_MODEL),
    ("chat_timeout", ENV_OLLAMA_CHAT_TIMEOUT),
    ("embed_timeout", ENV_OLLAMA_EMBED_TIMEOUT),
)


def _smoke_options(smoke: argparse.ArgumentParser) -> None:
    smoke.add_argument(
        "--base-url",
        metavar="URL",
        help="Ollama address (loopback only; default OLLAMA_BASE_URL)",
    )
    smoke.add_argument("--chat-model", metavar="NAME", help="default OLLAMA_CHAT_MODEL")
    smoke.add_argument(
        "--embed-model", metavar="NAME", help="default OLLAMA_EMBED_MODEL"
    )
    smoke.add_argument(
        "--timeout",
        type=_seconds,
        default=DEFAULT_TIMEOUT_SECONDS,
        metavar="SECONDS",
        help="time limit of the server and model-list checks "
        f"(default {DEFAULT_TIMEOUT_SECONDS:g})",
    )
    smoke.add_argument(
        "--chat-timeout",
        metavar="SECONDS",
        help="time limit of the chat request, including loading the model "
        "(default OLLAMA_CHAT_TIMEOUT_SECONDS)",
    )
    smoke.add_argument(
        "--embed-timeout",
        metavar="SECONDS",
        help="time limit of the embedding request (default "
        "OLLAMA_EMBED_TIMEOUT_SECONDS)",
    )
    smoke.add_argument("--skip-chat", action="store_true", help="skip the chat step")
    smoke.add_argument(
        "--skip-embed", action="store_true", help="skip the embedding step"
    )
    smoke.add_argument("--json", action="store_true", help="print a JSON report")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m academic_advisor.assistant",
        description=(
            "The local Ollama smoke test, and local embeddings for catalog-text "
            "retrieval (optional; Ollama only)."
        ),
    )
    parser.add_argument("--database", type=Path, default=None, metavar="PATH")
    parser.add_argument("--env-file", type=Path, default=None, metavar="PATH")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    _smoke_options(
        commands.add_parser(
            "smoke",
            help="check the local Ollama setup (no database needed)",
            description=(
                "Check, on this computer only, that Ollama answers, that the chat "
                "and embedding models are installed, and that each answers one "
                "small request. Never downloads a model. Exit status: 0 ok, 3 not "
                "installed, 4 not running, 5 model missing, 6 timeout, 7 malformed "
                "response, 8 Ollama error, 2 usage error."
            ),
        )
    )
    commands.add_parser("status", help="stored vectors and the local model")
    embed = commands.add_parser("embed", help="embed passages that lack a vector")
    embed.add_argument(
        "--batch-size",
        type=_positive,
        default=DEFAULT_BATCH_SIZE,
        metavar="N",
        help=f"passages per request (1-{MAX_BATCH_SIZE})",
    )
    embed.add_argument(
        "--limit",
        type=_positive,
        default=DEFAULT_MAX_PASSAGES,
        metavar="N",
        help="embed at most N passages in this run",
    )
    commands.add_parser("clear-embeddings", help="delete every stored vector")
    search = commands.add_parser("search", help="retrieve cited passages")
    search.add_argument("--student", type=_positive, required=True, metavar="ID")
    search.add_argument("--limit", type=_positive, default=5, metavar="N")
    search.add_argument("--json", action="store_true")
    search.add_argument("question", metavar="QUESTION")
    return parser


def _settings(
    env_file: Path | None, overrides: Mapping[str, str] | None = None
) -> Settings:
    environ = dict(os.environ)
    path = env_file if env_file is not None else DEFAULT_ENV_FILE
    if env_file is not None or path.exists():
        for key, value in read_env_file(path).items():
            environ.setdefault(key, value)
    environ.update(overrides or {})
    return load_settings(environ)


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: OllamaTransport | None = None,
    locate: Locate = shutil.which,
) -> int:
    """Run one command; ``transport`` replaces HTTP and ``locate`` the PATH in tests."""
    args = _build_parser().parse_args(argv)
    overrides: dict[str, str] = {}
    if args.command == "smoke":
        for option, variable in _SMOKE_OVERRIDES:
            value: str | None = getattr(args, option)
            if value is not None:
                overrides[variable] = value
    try:
        settings = _settings(args.env_file, overrides)
    except SettingsError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if args.command == "smoke":
        return _smoke(args, settings, transport=transport, locate=locate)
    path = args.database if args.database is not None else settings.database_path
    try:
        services = ServiceRuntime.for_path(path).services()
    except PersistenceError as exc:
        print(
            f"Cannot use the database {path}: {exc} (create or upgrade it with: "
            "python -m academic_advisor.persistence migrate)",
            file=sys.stderr,
        )
        return EXIT_FAILURE
    embedder = embedder_from_settings(settings, transport=transport)
    command: str = args.command
    try:
        if command == "search":
            if args.limit > MAX_LIMIT:
                print(f"--limit must be at most {MAX_LIMIT}.", file=sys.stderr)
                return EXIT_USAGE
            retriever = EvidenceRetriever(services.evidence, embedder)
            result = retriever.search_for_student(
                StudentId(args.student), args.question, limit=args.limit
            )
            _print_search(result, as_json=args.json)
            return EXIT_OK
        store = services.embeddings
        if command == "clear-embeddings":
            print(f"Deleted {store.clear()} stored vector(s).")
            return EXIT_OK
        if command == "status":
            return _status(store, services.evidence, settings, embedder)
        if embedder is None:
            print(
                "Embeddings are switched off (ADVISOR_RETRIEVAL_EMBEDDINGS=off); "
                "retrieval uses SQLite FTS5 only.",
                file=sys.stderr,
            )
            return EXIT_USAGE
        run = EmbeddingIndexer(
            store,
            embedder,
            batch_size=min(args.batch_size, MAX_BATCH_SIZE),
            max_passages=args.limit,
        ).run()
        if run.spec is not None:
            print(
                f"Model {run.spec.model_name} ({run.spec.dimensions} dimensions): "
                f"embedded {run.embedded} passage(s), {run.remaining} remaining."
            )
        if run.stopped is not None:
            print(f"Stopped: {run.stopped}", file=sys.stderr)
            return EXIT_FAILURE
        return EXIT_OK
    except AdvisorError as exc:
        print(f"Error: {exc.message}", file=sys.stderr)
        return EXIT_FAILURE
    except PersistenceError as exc:
        print(f"Database error: {exc}", file=sys.stderr)
        return EXIT_FAILURE


def _smoke(
    args: argparse.Namespace,
    settings: Settings,
    *,
    transport: OllamaTransport | None,
    locate: Locate,
) -> int:
    config = SmokeConfig(
        base_url=settings.ollama_base_url,
        chat_model=settings.ollama_chat_model,
        embedding_model=settings.ollama_embed_model,
        timeout_seconds=args.timeout,
        chat_timeout_seconds=settings.ollama_chat_timeout_seconds,
        embed_timeout_seconds=settings.ollama_embed_timeout_seconds,
        run_chat=not args.skip_chat,
        run_embedding=not args.skip_embed,
    )
    report = run_smoke(config, transport=transport, locate=locate)
    if args.json:
        print(json.dumps(report_document(report), indent=2))
    else:
        print(format_report(report))
        for setting, value in (
            ("ADVISOR_EXPLANATIONS", settings.explanations),
            ("ADVISOR_RETRIEVAL_EMBEDDINGS", settings.retrieval_embeddings),
        ):
            if value == "off":
                print(
                    f"Note: {setting}=off, so the app does not use this model even "
                    "when the test passes."
                )
    return report.exit_status


def _status(
    store: EmbeddingStore,
    service: EvidenceService,
    settings: Settings,
    embedder: object,
) -> int:
    models = store.models()
    if not models:
        print("Stored vectors: none (retrieval is lexical: SQLite FTS5).")
    for model in models:
        spec = model.spec
        print(
            f"Stored vectors: {spec.model_name}, digest {spec.model_digest[:19]}, "
            f"{spec.dimensions} dimensions, input {spec.input_format}: "
            f"{model.embedded_passages} passage(s), "
            f"{store.pending_count(model)} without a vector."
        )
    if embedder is None:
        print("Embeddings are switched off (ADVISOR_RETRIEVAL_EMBEDDINGS=off).")
        return EXIT_OK
    from academic_advisor.assistant.embeddings import OllamaEmbedder

    if not isinstance(embedder, OllamaEmbedder):
        return EXIT_OK
    try:
        identity = embedder.identity()
    except OllamaError as exc:
        print(f"Ollama at {settings.ollama_base_url}: {exc.kind.value} - {exc.message}")
        return EXIT_FAILURE
    current = [m for m in models if m.spec.model_digest == identity.digest]
    print(
        f"Ollama at {settings.ollama_base_url}: {identity.name} installed (digest "
        f"{identity.digest[:19]})"
        + (
            "."
            if current or not models
            else "; stored vectors are of another "
            "model version and are not used until re-embedded."
        )
    )
    return EXIT_OK


def _print_search(result: EvidenceSearch, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(asdict(result), default=_json_default, indent=2))
        return
    reason = "" if result.fallback_reason is None else f", {result.fallback_reason}"
    print(f"{result.status.value} ({result.mode.value}{reason}): {result.question}")
    for hit in result.hits:
        citation = hit.citation
        print(
            f"{hit.rank}. [{hit.passage_key}] {' > '.join(citation.heading_path)}\n"
            f'   "{citation.quote}"\n'
            f"   {citation.url} ({citation.stated_catalog_edition}, retrieved "
            f"{citation.retrieved_at:%Y-%m-%d}, {citation.locator})"
        )
    for exclusion in result.exclusions:
        print(f"Withheld {exclusion.passage_key}: {exclusion.reason.value}")
    if result.unanswered:
        print(f"Unanswered: {result.unanswered}")
    for notice in result.notices:
        print(f"Note: {notice.text}")


def _json_default(value: object) -> object:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    raise TypeError(f"not serializable: {type(value).__name__}")


if __name__ == "__main__":
    sys.exit(main())
