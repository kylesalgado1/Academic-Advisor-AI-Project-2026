"""The passage index (migration 0006): indexed pages, passages, FTS5, vectors.

Derived data for optional retrieval. It is written only by the catalog's
passage indexer (pages) and the assistant's embedding run (vectors), and
read by the evidence search. A source is replaced as a whole: its passages
(and their FTS rows, through triggers) and vectors are deleted, then the new
page is inserted, all in one savepoint. Reads never trust stored text: the
search returns each passage's stored hash so callers can drop corrupted
rows.
"""

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from academic_advisor.domain import checks
from academic_advisor.domain.catalog import ProgramKind
from academic_advisor.domain.errors import InvalidInputError, NotFoundError
from academic_advisor.domain.identifiers import SourceRetrievalId, UniversityId
from academic_advisor.domain.passages import (
    EditionSpan,
    EmbeddingModel,
    EmbeddingModelSpec,
    EmbeddingTarget,
    IndexedEdition,
    LexicalHit,
    NewEmbedding,
    NewPassageSource,
    PassageScope,
    PassageSource,
    StoredPassage,
    StoredVector,
)
from academic_advisor.domain.provenance import SourceIdentity, SourceKind
from academic_advisor.persistence.errors import CorruptDataError, PersistenceError
from academic_advisor.persistence.repositories._rows import Row
from academic_advisor.persistence.repositories._session import Session, json_ids

MAX_SEARCH_LIMIT: Final = 200
MAX_TARGET_LIMIT: Final = 5000
MAX_VECTOR_LIMIT: Final = 20000

type SourceChange = Literal["added", "replaced", "unchanged"]

_SOURCES: Final = (
    "SELECT ps.passage_source_id, ps.university_id, u.university_key, "
    "ps.source_retrieval_id, ps.source_key, ps.source_kind, ps.program_kind, "
    "ps.program_key, ps.subject_code, ps.stated_catalog_edition, "
    "ps.edition_start_year, ps.edition_end_year, ps.page_heading, "
    "ps.document_sha256, ps.normalizer_version, ps.passage_count, ps.indexed_at, "
    "sr.final_url, sr.retrieved_at "
    "FROM passage_source AS ps "
    "JOIN university AS u ON u.university_id = ps.university_id "
    "JOIN source_retrieval AS sr ON sr.source_retrieval_id = ps.source_retrieval_id "
    "WHERE ? IS NULL OR ps.university_id = ? "
    "ORDER BY ps.university_id, ps.edition_start_year, ps.source_key"
)
_SOURCE_BY_ID: Final = (
    "SELECT ps.passage_source_id, ps.university_id, u.university_key, "
    "ps.source_retrieval_id, ps.source_key, ps.source_kind, ps.program_kind, "
    "ps.program_key, ps.subject_code, ps.stated_catalog_edition, "
    "ps.edition_start_year, ps.edition_end_year, ps.page_heading, "
    "ps.document_sha256, ps.normalizer_version, ps.passage_count, ps.indexed_at, "
    "sr.final_url, sr.retrieved_at "
    "FROM passage_source AS ps "
    "JOIN university AS u ON u.university_id = ps.university_id "
    "JOIN source_retrieval AS sr ON sr.source_retrieval_id = ps.source_retrieval_id "
    "WHERE ps.passage_source_id = ?"
)
_SOURCE_BY_IDENTITY: Final = (
    "SELECT ps.passage_source_id, ps.university_id, u.university_key, "
    "ps.source_retrieval_id, ps.source_key, ps.source_kind, ps.program_kind, "
    "ps.program_key, ps.subject_code, ps.stated_catalog_edition, "
    "ps.edition_start_year, ps.edition_end_year, ps.page_heading, "
    "ps.document_sha256, ps.normalizer_version, ps.passage_count, ps.indexed_at, "
    "sr.final_url, sr.retrieved_at "
    "FROM passage_source AS ps "
    "JOIN university AS u ON u.university_id = ps.university_id "
    "JOIN source_retrieval AS sr ON sr.source_retrieval_id = ps.source_retrieval_id "
    "WHERE ps.university_id = ? AND ps.source_key = ? "
    "AND ps.edition_start_year = ? AND ps.edition_end_year = ?"
)
_INSERT_SOURCE: Final = (
    "INSERT INTO passage_source (university_id, source_retrieval_id, source_key, "
    "source_kind, program_kind, program_key, subject_code, stated_catalog_edition, "
    "edition_start_year, edition_end_year, page_heading, document_sha256, "
    "normalizer_version, passage_count, indexed_at) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_INSERT_PASSAGE: Final = (
    "INSERT INTO passage (passage_source_id, passage_key, ordinal, "
    "heading_path_json, heading_text, body_text, locator, text_sha256) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
)
_DELETE_SOURCE_EMBEDDINGS: Final = (
    "DELETE FROM passage_embedding WHERE passage_id IN "
    "(SELECT passage_id FROM passage WHERE passage_source_id = ?)"
)
_DELETE_SOURCE_PASSAGES: Final = "DELETE FROM passage WHERE passage_source_id = ?"
_DELETE_SOURCE: Final = "DELETE FROM passage_source WHERE passage_source_id = ?"
_PASSAGES_OF_SOURCE: Final = (
    "SELECT passage_id, passage_source_id, passage_key, ordinal, heading_path_json, "
    "heading_text, body_text, locator, text_sha256 "
    "FROM passage WHERE passage_source_id = ? ORDER BY ordinal"
)
_PASSAGE_BY_KEY: Final = (
    "SELECT passage_id, passage_source_id, passage_key, ordinal, heading_path_json, "
    "heading_text, body_text, locator, text_sha256 "
    "FROM passage WHERE passage_key = ?"
)
_PASSAGES_BY_IDS: Final = (
    "SELECT passage_id, passage_source_id, passage_key, ordinal, heading_path_json, "
    "heading_text, body_text, locator, text_sha256 "
    "FROM passage WHERE passage_id IN (SELECT value FROM json_each(?)) "
    "ORDER BY passage_id"
)
_ALL_PASSAGE_IDS: Final = "SELECT passage_id FROM passage ORDER BY passage_id"
#: Scope filter shared by search and vector reads (bound: university, rules).
_SEARCH: Final = (
    "SELECT p.passage_id, p.passage_source_id, p.passage_key, p.ordinal, "
    "p.heading_path_json, p.heading_text, p.body_text, p.locator, p.text_sha256, "
    "bm25(passage_fts, 3.0, 1.0) AS score, "
    "highlight(passage_fts, 1, char(2), char(3)) AS highlighted "
    "FROM passage_fts "
    "JOIN passage AS p ON p.passage_id = passage_fts.rowid "
    "JOIN passage_source AS ps ON ps.passage_source_id = p.passage_source_id "
    "WHERE passage_fts MATCH ? AND ps.university_id = ? "
    "AND EXISTS (SELECT 1 FROM json_each(?) AS r "
    "WHERE json_extract(r.value, '$.kind') = ps.source_kind "
    "AND json_extract(r.value, '$.program_kind') IS ps.program_kind "
    "AND json_extract(r.value, '$.program_key') IS ps.program_key "
    "AND json_extract(r.value, '$.start') = ps.edition_start_year "
    "AND json_extract(r.value, '$.end') = ps.edition_end_year) "
    "ORDER BY score, p.passage_key LIMIT ?"
)
_MATCHING_IDS: Final = (
    "SELECT rowid AS passage_id FROM passage_fts WHERE passage_fts MATCH ? "
    "AND rowid IN (SELECT value FROM json_each(?))"
)
_COUNT_IN_SCOPE: Final = (
    "SELECT count(*) AS passages FROM passage AS p "
    "JOIN passage_source AS ps ON ps.passage_source_id = p.passage_source_id "
    "WHERE ps.university_id = ? "
    "AND EXISTS (SELECT 1 FROM json_each(?) AS r "
    "WHERE json_extract(r.value, '$.kind') = ps.source_kind "
    "AND json_extract(r.value, '$.program_kind') IS ps.program_kind "
    "AND json_extract(r.value, '$.program_key') IS ps.program_key "
    "AND json_extract(r.value, '$.start') = ps.edition_start_year "
    "AND json_extract(r.value, '$.end') = ps.edition_end_year)"
)
_COUNT_OF_UNIVERSITY: Final = (
    "SELECT count(*) AS passages FROM passage AS p "
    "JOIN passage_source AS ps ON ps.passage_source_id = p.passage_source_id "
    "WHERE ps.university_id = ?"
)
_EDITIONS: Final = (
    "SELECT ps.university_id, u.university_key, ps.edition_start_year, "
    "ps.edition_end_year, count(*) AS sources, sum(ps.passage_count) AS passages "
    "FROM passage_source AS ps "
    "JOIN university AS u ON u.university_id = ps.university_id "
    "GROUP BY ps.university_id, u.university_key, ps.edition_start_year, "
    "ps.edition_end_year "
    "ORDER BY u.university_key, ps.edition_start_year"
)
#: Indexed sources whose page was archived again (same source, same stated
#: edition) with other bytes after the indexed retrieval.
_SUPERSEDED: Final = (
    "SELECT ps.passage_source_id FROM passage_source AS ps "
    "JOIN source_retrieval AS indexed "
    "ON indexed.source_retrieval_id = ps.source_retrieval_id "
    "WHERE ps.passage_source_id IN (SELECT value FROM json_each(?)) "
    "AND EXISTS (SELECT 1 FROM source_fetch AS f "
    "JOIN source_retrieval AS sr ON sr.source_retrieval_id = f.source_retrieval_id "
    "JOIN source_document AS sd ON sd.source_document_id = sr.source_document_id "
    "WHERE f.outcome = 'archived' AND f.university_id = ps.university_id "
    "AND f.source_key = ps.source_key "
    "AND sr.stated_catalog_edition = ps.stated_catalog_edition "
    "AND sr.retrieved_at > indexed.retrieved_at "
    "AND sd.sha256 <> ps.document_sha256)"
)
_FTS_INTEGRITY: Final = (
    "INSERT INTO passage_fts (passage_fts) VALUES ('integrity-check')"
)
#: FTS5 keeps one docsize row per indexed passage; SQLite 3.34's
#: integrity-check does not compare an external-content index with its rows.
_FTS_DOCUMENTS_MATCH: Final = (
    "SELECT (SELECT count(*) FROM passage_fts_docsize) = "
    "(SELECT count(*) FROM passage) AS same"
)
_FTS_REBUILD: Final = "INSERT INTO passage_fts (passage_fts) VALUES ('rebuild')"

# -- embeddings -------------------------------------------------------------------

_MODEL_COLUMNS_QUERY: Final = (
    "SELECT m.embedding_model_id, m.model_name, m.model_digest, m.dimensions, "
    "m.input_format, m.created_at, "
    "(SELECT count(*) FROM passage_embedding AS e "
    "WHERE e.embedding_model_id = m.embedding_model_id) AS embedded "
    "FROM embedding_model AS m ORDER BY m.embedding_model_id"
)
_MODEL_BY_SPEC: Final = (
    "SELECT m.embedding_model_id, m.model_name, m.model_digest, m.dimensions, "
    "m.input_format, m.created_at, "
    "(SELECT count(*) FROM passage_embedding AS e "
    "WHERE e.embedding_model_id = m.embedding_model_id) AS embedded "
    "FROM embedding_model AS m "
    "WHERE m.model_name = ? AND m.model_digest = ? AND m.dimensions = ? "
    "AND m.input_format = ?"
)
_INSERT_MODEL: Final = (
    "INSERT INTO embedding_model (model_name, model_digest, dimensions, "
    "input_format, created_at) VALUES (?, ?, ?, ?, ?)"
)
_DELETE_OTHER_EMBEDDINGS: Final = (
    "DELETE FROM passage_embedding WHERE embedding_model_id <> ?"
)
_DELETE_OTHER_MODELS: Final = (
    "DELETE FROM embedding_model WHERE embedding_model_id <> ?"
)
_DELETE_ALL_EMBEDDINGS: Final = "DELETE FROM passage_embedding"
_DELETE_ALL_MODELS: Final = "DELETE FROM embedding_model"
_TARGETS: Final = (
    "SELECT p.passage_id, p.passage_key, p.text_sha256, p.heading_text, "
    "p.body_text FROM passage AS p "
    "WHERE NOT EXISTS (SELECT 1 FROM passage_embedding AS e "
    "WHERE e.passage_id = p.passage_id AND e.embedding_model_id = ?) "
    "ORDER BY p.passage_id LIMIT ?"
)
_COUNT_TARGETS: Final = (
    "SELECT count(*) AS pending FROM passage AS p "
    "WHERE NOT EXISTS (SELECT 1 FROM passage_embedding AS e "
    "WHERE e.passage_id = p.passage_id AND e.embedding_model_id = ?)"
)
_INSERT_EMBEDDING: Final = (
    "INSERT INTO passage_embedding (passage_id, embedding_model_id, text_sha256, "
    "vector, created_at) VALUES (?, ?, ?, ?, ?)"
)
_EMBEDDING_EXISTS: Final = (
    "SELECT 1 AS present FROM passage_embedding "
    "WHERE passage_id = ? AND embedding_model_id = ?"
)
_PASSAGE_HASH: Final = "SELECT text_sha256 FROM passage WHERE passage_id = ?"
_VECTORS_IN_SCOPE: Final = (
    "SELECT e.passage_id, e.text_sha256, e.vector FROM passage_embedding AS e "
    "JOIN passage AS p ON p.passage_id = e.passage_id "
    "JOIN passage_source AS ps ON ps.passage_source_id = p.passage_source_id "
    "WHERE e.embedding_model_id = ? AND ps.university_id = ? "
    "AND EXISTS (SELECT 1 FROM json_each(?) AS r "
    "WHERE json_extract(r.value, '$.kind') = ps.source_kind "
    "AND json_extract(r.value, '$.program_kind') IS ps.program_kind "
    "AND json_extract(r.value, '$.program_key') IS ps.program_key "
    "AND json_extract(r.value, '$.start') = ps.edition_start_year "
    "AND json_extract(r.value, '$.end') = ps.edition_end_year) "
    "ORDER BY e.passage_id LIMIT ?"
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SourceWrite:
    """The indexed source after a write, and what the write did."""

    source: PassageSource
    change: SourceChange


class PassageIndexRepository:
    """Indexed pages, their passages, the FTS5 index, and embeddings."""

    def __init__(self, session: Session) -> None:
        self._session = session

    # -- sources ----------------------------------------------------------------

    def list_sources(
        self, university_id: UniversityId | None = None
    ) -> tuple[PassageSource, ...]:
        rows = self._session.fetch_all(_SOURCES, (university_id, university_id))
        return tuple(_source(row) for row in rows)

    def get_source(self, passage_source_id: int) -> PassageSource:
        row = self._session.fetch_one(_SOURCE_BY_ID, (passage_source_id,))
        if row is None:
            raise NotFoundError("passage source", passage_source_id)
        return _source(row)

    def find_source(
        self, university_id: UniversityId, source_key: str, edition: EditionSpan
    ) -> PassageSource | None:
        checks.key(source_key, field="source_key")
        row = self._session.fetch_one(
            _SOURCE_BY_IDENTITY,
            (university_id, source_key, edition.start_year, edition.end_year),
        )
        return None if row is None else _source(row)

    def replace_source(self, page: NewPassageSource) -> SourceWrite:
        """Index a page, replacing the indexed page of the same source and edition.

        The same bytes read by the same normalizer version are not indexed
        again (``unchanged``). Otherwise the old page's vectors, passages
        (and their FTS rows), and source row are deleted and the new page is
        inserted, all or nothing.
        """
        if not isinstance(page, NewPassageSource):
            raise InvalidInputError("page must be a NewPassageSource.", field="page")
        self._session.require_writable()
        identity = page.identity
        with self._session.atomic():
            existing = self.find_source(page.university_id, identity.key, page.edition)
            if existing is not None:
                if (
                    existing.document_sha256 == page.document_sha256
                    and existing.normalizer_version == page.normalizer_version
                ):
                    return SourceWrite(source=existing, change="unchanged")
                self._delete(existing.passage_source_id)
            source_id = self._session.insert(
                _INSERT_SOURCE,
                (
                    page.university_id,
                    page.source_retrieval_id,
                    identity.key,
                    identity.kind.value,
                    None if identity.program_kind is None else identity.program_kind,
                    identity.program_key,
                    identity.subject_code,
                    page.stated_catalog_edition,
                    page.edition.start_year,
                    page.edition.end_year,
                    page.page_heading,
                    page.document_sha256,
                    page.normalizer_version,
                    len(page.passages),
                    self._session.stamp(),
                ),
            )
            for passage in page.passages:
                self._session.insert(
                    _INSERT_PASSAGE,
                    (
                        source_id,
                        passage.passage_key,
                        passage.ordinal,
                        passage.heading_path_json,
                        passage.heading_text,
                        passage.body_text,
                        passage.locator,
                        passage.text_sha256,
                    ),
                )
        return SourceWrite(
            source=self.get_source(source_id),
            change="added" if existing is None else "replaced",
        )

    def remove_source(self, passage_source_id: int) -> None:
        """Delete an indexed page with its passages and vectors."""
        self._session.require_writable()
        with self._session.atomic():
            self.get_source(passage_source_id)
            self._delete(passage_source_id)

    def _delete(self, passage_source_id: int) -> None:
        self._session.execute(_DELETE_SOURCE_EMBEDDINGS, (passage_source_id,))
        self._session.execute(_DELETE_SOURCE_PASSAGES, (passage_source_id,))
        self._session.execute(_DELETE_SOURCE, (passage_source_id,))

    def list_editions(self) -> tuple[IndexedEdition, ...]:
        return tuple(
            IndexedEdition(
                university_id=UniversityId(row.integer("university_id")),
                university_key=row.text("university_key"),
                edition=_edition(row),
                sources=row.integer("sources"),
                passages=row.integer("passages"),
            )
            for row in self._session.fetch_all(_EDITIONS)
        )

    def superseded_sources(self, passage_source_ids: Iterable[int]) -> frozenset[int]:
        """Indexed pages the archive holds a newer, different retrieval of."""
        rows = self._session.fetch_all(_SUPERSEDED, (json_ids(passage_source_ids),))
        return frozenset(row.integer("passage_source_id") for row in rows)

    # -- passages ---------------------------------------------------------------

    def list_passages(self, passage_source_id: int) -> tuple[StoredPassage, ...]:
        rows = self._session.fetch_all(_PASSAGES_OF_SOURCE, (passage_source_id,))
        return tuple(_passage(row) for row in rows)

    def find_passage(self, passage_key: str) -> StoredPassage | None:
        row = self._session.fetch_one(_PASSAGE_BY_KEY, (passage_key,))
        return None if row is None else _passage(row)

    def get_passages(self, passage_ids: Iterable[int]) -> tuple[StoredPassage, ...]:
        rows = self._session.fetch_all(_PASSAGES_BY_IDS, (json_ids(passage_ids),))
        return tuple(_passage(row) for row in rows)

    def all_passage_ids(self) -> tuple[int, ...]:
        return tuple(
            row.integer("passage_id")
            for row in self._session.fetch_all(_ALL_PASSAGE_IDS)
        )

    def count_passages(
        self, university_id: UniversityId, scope: PassageScope | None = None
    ) -> int:
        """Passages of a university, or of one scope."""
        if scope is None:
            row = self._session.fetch_one(_COUNT_OF_UNIVERSITY, (university_id,))
        else:
            row = self._session.fetch_one(
                _COUNT_IN_SCOPE, (scope.university_id, scope.rules_json())
            )
        return 0 if row is None else row.integer("passages")

    # -- full-text search ---------------------------------------------------------

    def search(
        self, scope: PassageScope, match_expression: str, *, limit: int
    ) -> tuple[LexicalHit, ...]:
        """Passages of ``scope`` matching an FTS5 expression, best first.

        ``match_expression`` must be built from quoted terms (the evidence
        query builder does this), so user text never becomes FTS syntax.
        """
        checks.integer(limit, field="limit", minimum=1, maximum=MAX_SEARCH_LIMIT)
        checks.text(match_expression, field="match_expression", max_length=4000)
        rows = self._session.fetch_all(
            _SEARCH, (match_expression, scope.university_id, scope.rules_json(), limit)
        )
        sources: dict[int, PassageSource] = {}
        hits: list[LexicalHit] = []
        for row in rows:
            passage = _passage(row)
            source_id = passage.passage_source_id
            if source_id not in sources:
                sources[source_id] = self.get_source(source_id)
            hits.append(
                LexicalHit(
                    passage=passage,
                    source=sources[source_id],
                    rank=row.number("score"),
                    highlighted_body=row.text("highlighted"),
                )
            )
        return tuple(hits)

    def matching_ids(
        self, match_expression: str, passage_ids: Iterable[int]
    ) -> frozenset[int]:
        """Which of ``passage_ids`` match an FTS5 expression."""
        rows = self._session.fetch_all(
            _MATCHING_IDS, (match_expression, json_ids(passage_ids))
        )
        return frozenset(row.integer("passage_id") for row in rows)

    def lexical_index_intact(self) -> bool:
        """The FTS5 index is consistent and indexes exactly the passages.

        Runs FTS5's ``integrity-check`` and compares the number of indexed
        documents with the number of passages.
        """
        self._session.require_writable()
        try:
            with self._session.atomic():
                self._session.execute(_FTS_INTEGRITY, ())
            row = self._session.fetch_one(_FTS_DOCUMENTS_MATCH)
        except PersistenceError:
            return False
        return row is not None and row.flag("same")

    def rebuild_lexical_index(self) -> None:
        """Rebuild the FTS5 index from the passages (repairs a damaged index)."""
        self._session.require_writable()
        self._session.execute(_FTS_REBUILD, ())

    # -- embeddings ---------------------------------------------------------------

    def list_embedding_models(self) -> tuple[EmbeddingModel, ...]:
        return tuple(
            _model(row) for row in self._session.fetch_all(_MODEL_COLUMNS_QUERY)
        )

    def find_embedding_model(self, spec: EmbeddingModelSpec) -> EmbeddingModel | None:
        row = self._session.fetch_one(
            _MODEL_BY_SPEC,
            (spec.model_name, spec.model_digest, spec.dimensions, spec.input_format),
        )
        return None if row is None else _model(row)

    def use_embedding_model(self, spec: EmbeddingModelSpec) -> EmbeddingModel:
        """Register ``spec`` and drop every vector of any other identity.

        The index keeps vectors of one model identity only, so a changed
        model, digest, dimension count, or input format re-embeds everything.
        """
        if not isinstance(spec, EmbeddingModelSpec):
            raise InvalidInputError("spec must be an EmbeddingModelSpec.", field="spec")
        self._session.require_writable()
        with self._session.atomic():
            model = self.find_embedding_model(spec)
            if model is None:
                model_id = self._session.insert(
                    _INSERT_MODEL,
                    (
                        spec.model_name,
                        spec.model_digest,
                        spec.dimensions,
                        spec.input_format,
                        self._session.stamp(),
                    ),
                )
            else:
                model_id = model.embedding_model_id
            self._session.execute(_DELETE_OTHER_EMBEDDINGS, (model_id,))
            self._session.execute(_DELETE_OTHER_MODELS, (model_id,))
        found = self.find_embedding_model(spec)
        if found is None:
            raise NotFoundError("embedding model", model_id)
        return found

    def clear_embeddings(self) -> int:
        """Delete every vector and model identity; returns the vectors deleted."""
        self._session.require_writable()
        with self._session.atomic():
            deleted = self._session.execute(_DELETE_ALL_EMBEDDINGS, ())
            self._session.execute(_DELETE_ALL_MODELS, ())
        return deleted

    def embedding_targets(
        self, embedding_model_id: int, *, limit: int
    ) -> tuple[EmbeddingTarget, ...]:
        """Passages without a vector of the model, in a stable order."""
        checks.integer(limit, field="limit", minimum=1, maximum=MAX_TARGET_LIMIT)
        rows = self._session.fetch_all(_TARGETS, (embedding_model_id, limit))
        return tuple(
            EmbeddingTarget(
                passage_id=row.integer("passage_id"),
                passage_key=row.text("passage_key"),
                text_sha256=row.text("text_sha256"),
                heading_text=row.text("heading_text"),
                body_text=row.text("body_text"),
            )
            for row in rows
        )

    def count_embedding_targets(self, embedding_model_id: int) -> int:
        row = self._session.fetch_one(_COUNT_TARGETS, (embedding_model_id,))
        return 0 if row is None else row.integer("pending")

    def store_embeddings(
        self, embedding_model_id: int, embeddings: Sequence[NewEmbedding]
    ) -> int:
        """Store vectors; skip passages deleted or changed since they were read.

        Returns how many vectors were stored.
        """
        self._session.require_writable()
        stored = 0
        with self._session.atomic():
            for embedding in embeddings:
                if not isinstance(embedding, NewEmbedding):
                    raise InvalidInputError(
                        "embeddings must be NewEmbedding values.", field="embeddings"
                    )
                current = self._session.fetch_one(
                    _PASSAGE_HASH, (embedding.passage_id,)
                )
                if current is None or current.text("text_sha256") != (
                    embedding.text_sha256
                ):
                    continue
                if (
                    self._session.fetch_one(
                        _EMBEDDING_EXISTS, (embedding.passage_id, embedding_model_id)
                    )
                    is not None
                ):
                    continue
                self._session.insert(
                    _INSERT_EMBEDDING,
                    (
                        embedding.passage_id,
                        embedding_model_id,
                        embedding.text_sha256,
                        embedding.vector,
                        self._session.stamp(),
                    ),
                )
                stored += 1
        return stored

    def vectors_in_scope(
        self, embedding_model_id: int, scope: PassageScope, *, limit: int
    ) -> tuple[StoredVector, ...]:
        checks.integer(limit, field="limit", minimum=1, maximum=MAX_VECTOR_LIMIT)
        rows = self._session.fetch_all(
            _VECTORS_IN_SCOPE,
            (embedding_model_id, scope.university_id, scope.rules_json(), limit),
        )
        return tuple(
            StoredVector(
                passage_id=row.integer("passage_id"),
                text_sha256=row.text("text_sha256"),
                vector=row.blob("vector"),
            )
            for row in rows
        )


def _edition(row: Row) -> EditionSpan:
    try:
        return EditionSpan(
            row.integer("edition_start_year"), row.integer("edition_end_year")
        )
    except InvalidInputError as exc:
        raise CorruptDataError("A stored catalog edition is invalid.") from exc


def _source(row: Row) -> PassageSource:
    try:
        identity = SourceIdentity(
            key=row.text("source_key"),
            kind=row.member(SourceKind, "source_kind"),
            program_kind=row.optional_member(ProgramKind, "program_kind"),
            program_key=row.optional_text("program_key"),
            subject_code=row.optional_text("subject_code"),
        )
    except InvalidInputError as exc:
        raise CorruptDataError("A stored source identity is invalid.") from exc
    return PassageSource(
        passage_source_id=row.integer("passage_source_id"),
        university_id=UniversityId(row.integer("university_id")),
        university_key=row.text("university_key"),
        source_retrieval_id=SourceRetrievalId(row.integer("source_retrieval_id")),
        identity=identity,
        stated_catalog_edition=row.text("stated_catalog_edition"),
        edition=_edition(row),
        page_heading=row.text("page_heading"),
        document_sha256=row.text("document_sha256"),
        normalizer_version=row.text("normalizer_version"),
        passage_count=row.integer("passage_count"),
        indexed_at=row.timestamp("indexed_at"),
        url=row.text("final_url"),
        retrieved_at=row.timestamp("retrieved_at"),
    )


def _passage(row: Row) -> StoredPassage:
    try:
        path: object = json.loads(row.text("heading_path_json"))
    except ValueError as exc:
        raise CorruptDataError("A stored heading path is not JSON.") from exc
    if not isinstance(path, list) or not all(isinstance(p, str) for p in path):
        raise CorruptDataError("A stored heading path is not a list of headings.")
    return StoredPassage(
        passage_id=row.integer("passage_id"),
        passage_source_id=row.integer("passage_source_id"),
        passage_key=row.text("passage_key"),
        ordinal=row.integer("ordinal"),
        heading_path=tuple(str(p) for p in path),
        heading_text=row.text("heading_text"),
        body_text=row.text("body_text"),
        locator=row.text("locator"),
        text_sha256=row.text("text_sha256"),
    )


def _model(row: Row) -> EmbeddingModel:
    try:
        spec = EmbeddingModelSpec(
            model_name=row.text("model_name"),
            model_digest=row.text("model_digest"),
            dimensions=row.integer("dimensions"),
            input_format=row.text("input_format"),
        )
    except InvalidInputError as exc:
        raise CorruptDataError("A stored embedding model is invalid.") from exc
    return EmbeddingModel(
        embedding_model_id=row.integer("embedding_model_id"),
        spec=spec,
        created_at=row.timestamp("created_at"),
        embedded_passages=row.integer("embedded"),
    )
