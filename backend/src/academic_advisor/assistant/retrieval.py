"""Evidence retrieval with optional local embeddings and a lexical fallback.

:class:`EvidenceRetriever` answers like ``services.evidence.EvidenceService``
and adds the embedding of the question when that can help: only if
embeddings are switched on, the index holds vectors, and the local model
answers. Every other case (Ollama not installed, not started, the model
missing, a timeout, a malformed answer, a changed model) is a deterministic
SQLite FTS5 search whose result names the fallback reason. Unsupported
questions and students without a catalog year never contact Ollama.
"""

from academic_advisor.assistant.embeddings import (
    INPUT_FORMAT,
    Embedder,
    question_input,
)
from academic_advisor.assistant.ollama import OllamaError, OllamaErrorKind
from academic_advisor.domain.errors import InvalidInputError
from academic_advisor.domain.identifiers import StudentId
from academic_advisor.domain.passages import EmbeddingModelSpec
from academic_advisor.services.evidence import (
    DEFAULT_LIMIT,
    EvidenceScope,
    EvidenceSearch,
    EvidenceService,
    FallbackReason,
    QueryVector,
    analyze,
)

_FALLBACKS = {
    OllamaErrorKind.UNAVAILABLE: FallbackReason.OLLAMA_UNAVAILABLE,
    OllamaErrorKind.TIMEOUT: FallbackReason.OLLAMA_TIMEOUT,
    OllamaErrorKind.MODEL_MISSING: FallbackReason.EMBEDDING_MODEL_MISSING,
    OllamaErrorKind.HTTP_ERROR: FallbackReason.OLLAMA_UNAVAILABLE,
    OllamaErrorKind.INVALID_RESPONSE: FallbackReason.INVALID_EMBEDDING_RESPONSE,
    OllamaErrorKind.INVALID_REQUEST: FallbackReason.INVALID_EMBEDDING_RESPONSE,
}


class EvidenceRetriever:
    """Hybrid when possible, lexical otherwise; never fails because of Ollama."""

    def __init__(self, service: EvidenceService, embedder: Embedder | None) -> None:
        self._service = service
        self._embedder = embedder

    @property
    def embeddings_enabled(self) -> bool:
        return self._embedder is not None

    def search_for_student(
        self, student_id: StudentId, question: object, *, limit: int = DEFAULT_LIMIT
    ) -> EvidenceSearch:
        resolution = self._service.resolve_scope(student_id)
        if resolution.scope is None:
            return self._service.search_for_student(student_id, question, limit=limit)
        return self.search(resolution.scope, question, limit=limit)

    def search(
        self, scope: EvidenceScope, question: object, *, limit: int = DEFAULT_LIMIT
    ) -> EvidenceSearch:
        embedder = self._embedder
        analyzed = analyze(question)
        if embedder is None:
            return self._service.search(
                scope, question, limit=limit, fallback=FallbackReason.EMBEDDINGS_OFF
            )
        if analyzed.problem is not None:
            return self._service.search(scope, question, limit=limit)
        if not self._service.embedding_models():
            return self._service.search(
                scope, question, limit=limit, fallback=FallbackReason.NO_EMBEDDINGS
            )
        try:
            identity = embedder.identity()
            vectors = embedder.embed([question_input(analyzed.text)])
        except OllamaError as exc:
            return self._service.search(
                scope, question, limit=limit, fallback=_FALLBACKS[exc.kind]
            )
        if len(vectors) != 1:
            return self._service.search(
                scope,
                question,
                limit=limit,
                fallback=FallbackReason.INVALID_EMBEDDING_RESPONSE,
            )
        try:
            spec = EmbeddingModelSpec(
                model_name=identity.name,
                model_digest=identity.digest,
                dimensions=len(vectors[0]),
                input_format=INPUT_FORMAT,
            )
        except InvalidInputError:
            return self._service.search(
                scope,
                question,
                limit=limit,
                fallback=FallbackReason.INVALID_EMBEDDING_RESPONSE,
            )
        return self._service.search(
            scope,
            question,
            limit=limit,
            query_vector=QueryVector(spec=spec, values=vectors[0]),
        )
