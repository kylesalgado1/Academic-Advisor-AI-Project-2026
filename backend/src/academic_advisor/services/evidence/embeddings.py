"""Store passage embeddings for the optional hybrid retrieval.

The assistant computes vectors with a local model; this store keeps them in
the passage index under one exact model identity (name, digest, dimensions,
input format). Registering another identity drops every vector of the old
one, so vectors of different models are never compared. Vectors are
validated (dimension count, finite values, not zero) and stored at unit
length; a passage that changed or disappeared since it was read is skipped.
"""

from collections.abc import Sequence
from typing import Final

from academic_advisor.domain.errors import InvalidInputError
from academic_advisor.domain.passages import (
    EmbeddingModel,
    EmbeddingModelSpec,
    EmbeddingTarget,
    NewEmbedding,
    encode_vector,
)
from academic_advisor.persistence import Database

MAX_BATCH: Final = 256


class EmbeddingStore:
    """Vectors of the passage index, one model identity at a time."""

    def __init__(self, database: Database) -> None:
        self._database = database

    def models(self) -> tuple[EmbeddingModel, ...]:
        with self._database.read() as unit:
            return unit.passages.list_embedding_models()

    def prepare(self, spec: EmbeddingModelSpec) -> EmbeddingModel:
        """Use ``spec`` from now on (drops vectors of any other identity)."""
        with self._database.write() as unit:
            return unit.passages.use_embedding_model(spec)

    def pending(
        self, model: EmbeddingModel, *, limit: int
    ) -> tuple[EmbeddingTarget, ...]:
        with self._database.read() as unit:
            return unit.passages.embedding_targets(
                model.embedding_model_id, limit=limit
            )

    def pending_count(self, model: EmbeddingModel) -> int:
        with self._database.read() as unit:
            return unit.passages.count_embedding_targets(model.embedding_model_id)

    def store(
        self,
        model: EmbeddingModel,
        vectors: Sequence[tuple[EmbeddingTarget, Sequence[float]]],
    ) -> int:
        """Validate and store vectors; returns how many were stored."""
        if len(vectors) > MAX_BATCH:
            raise InvalidInputError(
                f"Store at most {MAX_BATCH} vectors at a time.", field="vectors"
            )
        dimensions = model.spec.dimensions
        embeddings = [
            NewEmbedding(
                passage_id=target.passage_id,
                text_sha256=target.text_sha256,
                vector=encode_vector(values, dimensions=dimensions),
            )
            for target, values in vectors
        ]
        with self._database.write() as unit:
            if unit.passages.find_embedding_model(model.spec) is None:
                raise InvalidInputError(
                    "The embedding model was replaced while vectors were computed.",
                    field="model",
                    code="embedding_model_changed",
                )
            return unit.passages.store_embeddings(model.embedding_model_id, embeddings)

    def clear(self) -> int:
        """Delete every stored vector (retrieval becomes lexical only)."""
        with self._database.write() as unit:
            return unit.passages.clear_embeddings()
