"""Local embeddings for the optional hybrid retrieval.

:class:`OllamaEmbedder` is the default :class:`Embedder`: the configured
model (``OLLAMA_EMBED_MODEL``, default ``embeddinggemma``) on the local
Ollama service. Its identity is the installed model's name and content
digest plus the vector dimensions and :data:`INPUT_FORMAT`; vectors of any
other identity are never compared with it. Another implementation (another
local runtime, a test double) only has to provide the same two methods.

:class:`EmbeddingIndexer` (``python -m academic_advisor.assistant embed``)
embeds passages that lack a vector of the current identity, in bounded
batches. Each batch is stored in its own short transaction after the model
answered, so a failure (Ollama stopped, a timeout) keeps the finished
batches and the next run continues.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol

from academic_advisor.assistant.ollama import OllamaClient, OllamaError, OllamaErrorKind
from academic_advisor.domain.errors import InvalidInputError
from academic_advisor.domain.passages import EmbeddingModelSpec, EmbeddingTarget
from academic_advisor.services.evidence import EmbeddingStore

#: How passage and question text become model input. Change it whenever that
#: changes: stored vectors of another format are then re-embedded.
INPUT_FORMAT: Final = "plain/1"
DEFAULT_BATCH_SIZE: Final = 16
MAX_BATCH_SIZE: Final = 64
DEFAULT_MAX_PASSAGES: Final = 5000
_PROBE_TEXT: Final = "catalog passage"


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelIdentity:
    name: str
    digest: str


class Embedder(Protocol):
    def identity(self) -> ModelIdentity:
        """The installed model; raises OllamaError if it is not available."""
        ...

    def embed(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        """One validated vector per text; raises OllamaError on failure."""
        ...


class OllamaEmbedder:
    """The configured embedding model on the local Ollama service."""

    def __init__(self, client: OllamaClient, model: str) -> None:
        self._client = client
        self._model = model

    @property
    def model(self) -> str:
        return self._model

    def identity(self) -> ModelIdentity:
        found = self._client.find_model(self._model)
        if found is None:
            raise OllamaError(
                OllamaErrorKind.MODEL_MISSING,
                f"The embedding model {self._model} is not installed in Ollama "
                f"(install it with: ollama pull {self._model}).",
            )
        return ModelIdentity(name=found.name, digest=found.digest)

    def embed(self, texts: Sequence[str]) -> tuple[tuple[float, ...], ...]:
        return self._client.embed(self._model, texts).vectors


def passage_input(target: EmbeddingTarget) -> str:
    """The model input of a passage (format :data:`INPUT_FORMAT`)."""
    return f"{target.heading_text}\n{target.body_text}"


def question_input(question: str) -> str:
    """The model input of a question (format :data:`INPUT_FORMAT`)."""
    return question


@dataclass(frozen=True, slots=True, kw_only=True)
class EmbeddingRun:
    spec: EmbeddingModelSpec | None
    embedded: int
    remaining: int
    #: Why the run stopped early, if it did (the finished batches are kept).
    stopped: str | None
    error_kind: OllamaErrorKind | None = None


class EmbeddingIndexer:
    """Embed passages without a vector of the current model identity."""

    def __init__(
        self,
        store: EmbeddingStore,
        embedder: Embedder,
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
        max_passages: int = DEFAULT_MAX_PASSAGES,
    ) -> None:
        if type(batch_size) is not int or not 1 <= batch_size <= MAX_BATCH_SIZE:
            raise ValueError(f"batch_size must be 1 to {MAX_BATCH_SIZE}.")
        if type(max_passages) is not int or max_passages < 1:
            raise ValueError("max_passages must be positive.")
        self._store = store
        self._embedder = embedder
        self._batch = batch_size
        self._max = max_passages

    def run(self) -> EmbeddingRun:
        try:
            identity = self._embedder.identity()
            probe = self._embedder.embed([_PROBE_TEXT])
        except OllamaError as exc:
            return EmbeddingRun(
                spec=None,
                embedded=0,
                remaining=0,
                stopped=exc.message,
                error_kind=exc.kind,
            )
        try:
            spec = EmbeddingModelSpec(
                model_name=identity.name,
                model_digest=identity.digest,
                dimensions=len(probe[0]),
                input_format=INPUT_FORMAT,
            )
        except InvalidInputError as exc:
            return EmbeddingRun(
                spec=None,
                embedded=0,
                remaining=0,
                stopped=f"The model's identity is unusable: {exc.message}",
                error_kind=OllamaErrorKind.INVALID_RESPONSE,
            )
        model = self._store.prepare(spec)
        embedded = 0
        stopped: str | None = None
        kind: OllamaErrorKind | None = None
        while embedded < self._max:
            targets = self._store.pending(
                model, limit=min(self._batch, self._max - embedded)
            )
            if not targets:
                break
            try:
                vectors = self._embedder.embed([passage_input(t) for t in targets])
                stored = self._store.store(
                    model, list(zip(targets, vectors, strict=True))
                )
            except OllamaError as exc:
                stopped, kind = exc.message, exc.kind
                break
            except (InvalidInputError, ValueError) as exc:
                message = (
                    exc.message if isinstance(exc, InvalidInputError) else str(exc)
                )
                stopped, kind = (
                    f"Invalid embeddings: {message}",
                    OllamaErrorKind.INVALID_RESPONSE,
                )
                break
            if stored == 0:
                stopped = "No vector of the last batch could be stored."
                break
            embedded += stored
        return EmbeddingRun(
            spec=spec,
            embedded=embedded,
            remaining=self._store.pending_count(model),
            stopped=stopped,
            error_kind=kind,
        )
