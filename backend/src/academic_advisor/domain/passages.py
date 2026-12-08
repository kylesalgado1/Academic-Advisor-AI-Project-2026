"""The passage index: quotable sections of archived official catalog pages.

Passages are derived data for optional retrieval (RAG). They quote archived,
verified official pages exactly (whitespace-normalized) and carry where they
were read: university, source identity, the catalog edition the page states,
the retrieval, and a locator. They are evidence for explanations, never
catalog facts: eligibility and audits read only the published catalog.

Every passage has a stable key (``passage_key``) derived from its content and
identity, so re-indexing unchanged text yields the same keys, and a SHA-256
of its text that is checked on every read, so a corrupted row is detected and
never served. Embedding vectors are stored per model identity (name, digest,
dimensions, input format); vectors of different identities are never
compared.
"""

import hashlib
import json
import math
import re
import sys
from array import array
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Self

from academic_advisor.domain import checks
from academic_advisor.domain.catalog import ProgramKind
from academic_advisor.domain.errors import InvalidInputError
from academic_advisor.domain.identifiers import (
    SourceRetrievalId,
    UniversityId,
)
from academic_advisor.domain.provenance import SourceIdentity, SourceKind

#: Version of the page-to-passage normalizer (``catalog.passages``). Pages
#: indexed by another version are stale until re-indexed.
NORMALIZER_VERSION: Final = "passages-1"
MAX_PASSAGE_BODY_LENGTH: Final = 4000
MAX_PASSAGE_HEADING_LENGTH: Final = 2000
MAX_HEADING_PATH_JSON_LENGTH: Final = 4000
MAX_LOCATOR_LENGTH: Final = 1000
MAX_PASSAGES_PER_SOURCE: Final = 20000
MIN_EMBEDDING_DIMENSIONS: Final = 8
MAX_EMBEDDING_DIMENSIONS: Final = 8192
#: Separator of the heading path in ``heading_text`` (indexed for search).
HEADING_SEPARATOR: Final = " > "
_PASSAGE_KEY: Final = re.compile(
    r"[a-z0-9]+(?:-[a-z0-9]+)*:[a-z0-9]+(?:-[a-z0-9]+)*:[0-9]{4}-[0-9]{4}:[0-9a-f]{16}"
)
_NORMALIZER_VERSION: Final = re.compile(r"[a-z0-9.-]{1,32}")
_MODEL_NAME: Final = re.compile(r"[A-Za-z0-9._:/-]{1,200}")
_MODEL_DIGEST: Final = re.compile(r"[A-Za-z0-9:._-]{1,200}")
_INPUT_FORMAT: Final = re.compile(r"[a-z0-9./-]{1,64}")
_SHA256: Final = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True, order=True)
class EditionSpan:
    """The academic years a catalog edition covers, e.g. 2026-2027."""

    start_year: int
    end_year: int

    def __post_init__(self) -> None:
        if not (
            type(self.start_year) is int
            and type(self.end_year) is int
            and 1900 <= self.start_year < self.end_year <= 2200
            and self.end_year <= self.start_year + 5
        ):
            raise InvalidInputError(
                "A catalog edition spans 1 to 5 years between 1900 and 2200.",
                field="edition",
                code="invalid_edition",
            )

    @classmethod
    def parse(cls, text: str) -> Self:
        """Exactly ``YYYY-YYYY``."""
        match = re.fullmatch(r"([0-9]{4})-([0-9]{4})", text.strip())
        if match is None:
            raise InvalidInputError(
                "Write a catalog edition as YYYY-YYYY, e.g. 2026-2027.",
                field="edition",
                code="invalid_edition",
            )
        return cls(int(match[1]), int(match[2]))

    def __str__(self) -> str:
        return f"{self.start_year}-{self.end_year}"


def passage_text_sha256(heading_text: str, body_text: str) -> str:
    """The integrity hash of a passage's indexed text."""
    return hashlib.sha256(f"{heading_text}\n{body_text}".encode()).hexdigest()


def passage_key(
    *,
    university_key: str,
    source_key: str,
    edition: EditionSpan,
    heading_path: Sequence[str],
    body_text: str,
) -> str:
    """The stable chunk id of a passage.

    It depends only on the passage's identity and content, so re-indexing
    unchanged text (another retrieval of the same bytes, or a re-run) keeps
    every key, and an edited section gets a new key.
    """
    material = json.dumps(
        [university_key, source_key, str(edition), list(heading_path), body_text],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(material.encode()).hexdigest()[:16]
    return f"{university_key}:{source_key}:{edition}:{digest}"


def check_passage_key(value: object) -> str:
    return checks.matches(
        value,
        _PASSAGE_KEY,
        field="passage_key",
        max_length=220,
        min_length=30,
        description="a passage key such as csus:courses-csc:2026-2027:<16 hex>",
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class NewPassage:
    """One quotable section of a page, as the normalizer produced it."""

    passage_key: str
    ordinal: int
    #: Headings above the passage, the page heading first.
    heading_path: tuple[str, ...]
    #: The exact normalized text; quotes are substrings of it.
    body_text: str
    locator: str

    def __post_init__(self) -> None:
        check_passage_key(self.passage_key)
        checks.integer(
            self.ordinal, field="ordinal", minimum=1, maximum=MAX_PASSAGES_PER_SOURCE
        )
        if not self.heading_path or not all(
            isinstance(part, str) and part.strip() for part in self.heading_path
        ):
            raise InvalidInputError(
                "A passage needs a heading path of non-empty headings.",
                field="heading_path",
            )
        checks.text(
            self.heading_text,
            field="heading_text",
            max_length=MAX_PASSAGE_HEADING_LENGTH,
        )
        if len(self.heading_path_json) > MAX_HEADING_PATH_JSON_LENGTH:
            raise InvalidInputError(
                "The heading path is too long.", field="heading_path"
            )
        body = checks.text(
            self.body_text, field="body_text", max_length=MAX_PASSAGE_BODY_LENGTH
        )
        if body != body.strip():
            raise InvalidInputError(
                "Passage text must not start or end with whitespace.",
                field="body_text",
            )
        checks.single_line(self.locator, field="locator", max_length=MAX_LOCATOR_LENGTH)

    @property
    def heading_text(self) -> str:
        return HEADING_SEPARATOR.join(self.heading_path)

    @property
    def heading_path_json(self) -> str:
        return json.dumps(list(self.heading_path), ensure_ascii=False)

    @property
    def text_sha256(self) -> str:
        return passage_text_sha256(self.heading_text, self.body_text)


@dataclass(frozen=True, slots=True, kw_only=True)
class NewPassageSource:
    """An archived page and every passage read from it (indexed together)."""

    university_id: UniversityId
    source_retrieval_id: SourceRetrievalId
    identity: SourceIdentity
    stated_catalog_edition: str
    edition: EditionSpan
    page_heading: str
    document_sha256: str
    normalizer_version: str
    passages: tuple[NewPassage, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.identity, SourceIdentity):
            raise InvalidInputError(
                "identity must be a SourceIdentity.", field="identity"
            )
        if not isinstance(self.edition, EditionSpan):
            raise InvalidInputError("edition must be an EditionSpan.", field="edition")
        checks.single_line(
            self.stated_catalog_edition, field="stated_catalog_edition", max_length=200
        )
        checks.single_line(self.page_heading, field="page_heading", max_length=300)
        checks.matches(
            self.document_sha256,
            _SHA256,
            field="document_sha256",
            max_length=64,
            description="a lowercase SHA-256",
        )
        checks.matches(
            self.normalizer_version,
            _NORMALIZER_VERSION,
            field="normalizer_version",
            max_length=32,
            description="a short version label",
        )
        if len(self.passages) > MAX_PASSAGES_PER_SOURCE:
            raise InvalidInputError("Too many passages.", field="passages")
        if [p.ordinal for p in self.passages] != list(range(1, len(self.passages) + 1)):
            raise InvalidInputError(
                "Passage ordinals must be 1, 2, 3, ... in order.", field="passages"
            )
        if len({p.passage_key for p in self.passages}) != len(self.passages):
            raise InvalidInputError(
                "Passage keys must be unique within a source.", field="passages"
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class PassageSource:
    """An indexed archived page (read model)."""

    passage_source_id: int
    university_id: UniversityId
    university_key: str
    source_retrieval_id: SourceRetrievalId
    identity: SourceIdentity
    stated_catalog_edition: str
    edition: EditionSpan
    page_heading: str
    document_sha256: str
    normalizer_version: str
    passage_count: int
    indexed_at: datetime
    #: Where the indexed retrieval was read from, and when.
    url: str
    retrieved_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class StoredPassage:
    """A stored passage (read model); check :attr:`intact` before quoting it."""

    passage_id: int
    passage_source_id: int
    passage_key: str
    ordinal: int
    heading_path: tuple[str, ...]
    heading_text: str
    body_text: str
    locator: str
    text_sha256: str

    @property
    def intact(self) -> bool:
        """The stored text still has the hash it was indexed with."""
        return passage_text_sha256(self.heading_text, self.body_text) == (
            self.text_sha256
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ScopeRule:
    """One kind of source a retrieval may quote, in one catalog edition.

    A program page matches only with its program kind and key; course
    descriptions and the general education page match every page of their
    kind of the edition (they belong to no program).
    """

    source_kind: SourceKind
    edition: EditionSpan
    program_kind: ProgramKind | None = None
    program_key: str | None = None

    def __post_init__(self) -> None:
        kind = checks.coerce_member(self, "source_kind", SourceKind)
        checks.coerce_optional_member(self, "program_kind", ProgramKind)
        if self.program_key is not None:
            checks.key(self.program_key, field="program_key")
        is_program = kind is SourceKind.PROGRAM_PAGE
        if is_program != (self.program_kind is not None) or is_program != (
            self.program_key is not None
        ):
            raise InvalidInputError(
                "A program-page rule, and only one, names the program kind and key.",
                field="program_key",
            )

    def as_json(self) -> dict[str, object]:
        return {
            "kind": self.source_kind.value,
            "program_kind": (
                None if self.program_kind is None else self.program_kind.value
            ),
            "program_key": self.program_key,
            "start": self.edition.start_year,
            "end": self.edition.end_year,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class PassageScope:
    """Which sources one retrieval may quote: one university, explicit rules.

    Nothing outside the scope is ever returned, so a response never mixes
    another school's, another program's, or another edition's text.
    """

    university_id: UniversityId
    rules: tuple[ScopeRule, ...]

    def __post_init__(self) -> None:
        if not self.rules or not all(isinstance(r, ScopeRule) for r in self.rules):
            raise InvalidInputError("A scope needs at least one rule.", field="rules")

    def rules_json(self) -> str:
        return json.dumps([rule.as_json() for rule in self.rules], sort_keys=True)

    def admits(self, source: PassageSource) -> bool:
        """The scope check in Python (repeated after SQL, defense in depth)."""
        if source.university_id != self.university_id:
            return False
        identity = source.identity
        return any(
            rule.source_kind is identity.kind
            and rule.edition == source.edition
            and rule.program_kind is identity.program_kind
            and rule.program_key == identity.program_key
            for rule in self.rules
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexedEdition:
    """How much of one university's catalog edition is indexed."""

    university_id: UniversityId
    university_key: str
    edition: EditionSpan
    sources: int
    passages: int


@dataclass(frozen=True, slots=True, kw_only=True)
class LexicalHit:
    """A full-text match: the passage, its source, and the BM25 rank."""

    passage: StoredPassage
    source: PassageSource
    #: SQLite FTS5 bm25(): lower is better.
    rank: float
    #: The body with matched tokens wrapped in U+0002 / U+0003.
    highlighted_body: str


#: Markers around matched tokens in :attr:`LexicalHit.highlighted_body`.
MATCH_OPEN: Final = chr(2)
MATCH_CLOSE: Final = chr(3)


# -- embeddings -------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class EmbeddingModelSpec:
    """Everything that makes two vectors comparable."""

    model_name: str
    model_digest: str
    dimensions: int
    input_format: str

    def __post_init__(self) -> None:
        checks.matches(
            self.model_name,
            _MODEL_NAME,
            field="model_name",
            max_length=200,
            description="a model name such as embeddinggemma:latest",
        )
        checks.matches(
            self.model_digest,
            _MODEL_DIGEST,
            field="model_digest",
            max_length=200,
            description="a model digest",
        )
        checks.integer(
            self.dimensions,
            field="dimensions",
            minimum=MIN_EMBEDDING_DIMENSIONS,
            maximum=MAX_EMBEDDING_DIMENSIONS,
        )
        checks.matches(
            self.input_format,
            _INPUT_FORMAT,
            field="input_format",
            max_length=64,
            description="an input format label such as plain/1",
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class EmbeddingModel:
    embedding_model_id: int
    spec: EmbeddingModelSpec
    created_at: datetime
    embedded_passages: int


@dataclass(frozen=True, slots=True, kw_only=True)
class EmbeddingTarget:
    """A passage that has no vector for a model yet."""

    passage_id: int
    passage_key: str
    text_sha256: str
    heading_text: str
    body_text: str


@dataclass(frozen=True, slots=True, kw_only=True)
class NewEmbedding:
    passage_id: int
    text_sha256: str
    vector: bytes

    def __post_init__(self) -> None:
        checks.matches(
            self.text_sha256,
            _SHA256,
            field="text_sha256",
            max_length=64,
            description="a lowercase SHA-256",
        )
        if not isinstance(self.vector, bytes) or len(self.vector) % 4:
            raise InvalidInputError("vector must be float32 bytes.", field="vector")


@dataclass(frozen=True, slots=True, kw_only=True)
class StoredVector:
    passage_id: int
    text_sha256: str
    vector: bytes


def encode_vector(values: Sequence[float], *, dimensions: int) -> bytes:
    """Validate, normalize to unit length, and pack as little-endian float32."""
    if len(values) != dimensions:
        raise InvalidInputError(
            f"Expected {dimensions} dimensions, got {len(values)}.",
            field="vector",
            code="embedding_dimension_mismatch",
        )
    floats: list[float] = []
    for value in values:
        if type(value) not in (int, float) or not math.isfinite(value):
            raise InvalidInputError(
                "Embedding values must be finite numbers.",
                field="vector",
                code="embedding_invalid",
            )
        floats.append(float(value))
    norm = math.sqrt(math.fsum(v * v for v in floats))
    if norm == 0.0 or not math.isfinite(norm):
        raise InvalidInputError(
            "An embedding must not be the zero vector.",
            field="vector",
            code="embedding_invalid",
        )
    packed = array("f", (v / norm for v in floats))
    if sys.byteorder != "little":
        packed.byteswap()
    return packed.tobytes()


def decode_vector(data: bytes, *, dimensions: int) -> array[float] | None:
    """Unpack a stored vector; None if it is malformed (corrupt row)."""
    if len(data) != dimensions * 4:
        return None
    unpacked = array("f")
    unpacked.frombytes(data)
    if sys.byteorder != "little":
        unpacked.byteswap()
    if not all(math.isfinite(v) for v in unpacked):
        return None
    norm = math.sqrt(math.fsum(v * v for v in unpacked))
    if not 0.99 <= norm <= 1.01:
        return None
    return unpacked


def dot(left: Iterable[float], right: Iterable[float]) -> float:
    """Cosine similarity of two unit vectors."""
    return math.fsum(a * b for a, b in zip(left, right, strict=True))
