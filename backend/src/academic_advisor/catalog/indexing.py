"""Keep the passage index in step with the archive of verified official pages.

:class:`PassageIndexer` (driven by ``python -m academic_advisor.catalog index``)
indexes, for one manifest's university, the latest archived retrieval of
every source and catalog edition:

* only retrievals archived by a verified fetch (an ``archived`` row in the
  fetch log, which names the source identity) are read; the page must still
  decode and read as the edition it was archived with, as for extraction;
* the edition is the year range the page states, never a date;
* the same bytes read by the same normalizer version are not indexed again
  (deduplication); a newer archive of the same source and edition with other
  bytes replaces the indexed page, its passages, and their vectors;
* indexed pages whose source and edition no longer have an archived
  retrieval of this university are removed.

Every page is written in its own short transaction (reading and normalizing
happen outside it), so a failure leaves earlier pages indexed and the page
that failed exactly as it was. Nothing here writes catalog facts or student
data, and the deterministic engines never read the index.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from academic_advisor.catalog.errors import PageDecodeError
from academic_advisor.catalog.pages import decode_html, edition_years_in, parse_page
from academic_advisor.catalog.passages import read_passages
from academic_advisor.catalog.sources import SourceManifest
from academic_advisor.domain.errors import AdvisorError, NotFoundError
from academic_advisor.domain.identifiers import SourceRetrievalId, UniversityId
from academic_advisor.domain.passages import (
    NORMALIZER_VERSION,
    EditionSpan,
    NewPassage,
    NewPassageSource,
    PassageSource,
    passage_key,
)
from academic_advisor.domain.provenance import (
    FetchOutcome,
    SourceIdentity,
    SourceRetrieval,
)
from academic_advisor.persistence import Database, UnitOfWork

#: At most this many archived retrievals are considered per run.
MAX_RETRIEVALS: Final = 5000


class IndexChange(StrEnum):
    ADDED = "added"
    REPLACED = "replaced"
    UNCHANGED = "unchanged"
    REMOVED = "removed"
    #: The page could not be read; the index keeps what it had.
    FAILED = "failed"


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexedPage:
    source_key: str
    edition: EditionSpan | None
    retrieval_id: SourceRetrievalId | None
    change: IndexChange
    passages: int
    detail: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexReport:
    university_key: str
    pages: tuple[IndexedPage, ...]
    #: Retrievals skipped because they state no recognizable edition.
    skipped_retrievals: tuple[SourceRetrievalId, ...]
    #: The FTS5 index failed its integrity check and was rebuilt.
    lexical_index_rebuilt: bool

    def count(self, change: IndexChange) -> int:
        return sum(1 for page in self.pages if page.change is change)

    @property
    def failed(self) -> bool:
        return any(page.change is IndexChange.FAILED for page in self.pages)


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexVerification:
    """What ``index-status --verify`` found (read-only except the FTS check)."""

    sources: int
    passages: int
    corrupted_passage_keys: tuple[str, ...]
    superseded_source_keys: tuple[str, ...]
    stale_normalizer_source_keys: tuple[str, ...]
    lexical_index_intact: bool

    @property
    def healthy(self) -> bool:
        return (
            not self.corrupted_passage_keys
            and not self.superseded_source_keys
            and not self.stale_normalizer_source_keys
            and self.lexical_index_intact
        )


@dataclass(frozen=True, slots=True)
class _Current:
    retrieval: SourceRetrieval
    identity: SourceIdentity
    edition: EditionSpan


class PassageIndexer:
    """Index the latest verified archive of each source and edition."""

    def __init__(self, database: Database, manifest: SourceManifest) -> None:
        self._database = database
        self._manifest = manifest

    def sync(
        self,
        *,
        rebuild: bool = False,
        progress: Callable[[IndexedPage], None] | None = None,
    ) -> IndexReport:
        """Bring the index up to date; ``rebuild`` re-reads every page."""
        key = self._manifest.university.key
        with self._database.read() as unit:
            try:
                university = unit.catalog.get_university_by_key(key)
            except NotFoundError:
                return IndexReport(
                    university_key=key,
                    pages=(),
                    skipped_retrievals=(),
                    lexical_index_rebuilt=False,
                )
            current, skipped = self._current_retrievals(unit, university.university_id)
            indexed = unit.passages.list_sources(university.university_id)
        pages: list[IndexedPage] = []
        wanted = {(c.identity.key, c.edition) for c in current}
        for source in indexed:
            if (source.identity.key, source.edition) not in wanted:
                with self._database.write() as unit:
                    unit.passages.remove_source(source.passage_source_id)
                page = IndexedPage(
                    source_key=source.identity.key,
                    edition=source.edition,
                    retrieval_id=source.source_retrieval_id,
                    change=IndexChange.REMOVED,
                    passages=source.passage_count,
                    detail="No archived retrieval backs this page any longer.",
                )
                pages.append(page)
                if progress is not None:
                    progress(page)
        by_identity = {(s.identity.key, s.edition): s for s in indexed}
        for item in current:
            page = self._index_one(
                university.university_id,
                item,
                by_identity.get((item.identity.key, item.edition)),
                rebuild=rebuild,
            )
            pages.append(page)
            if progress is not None:
                progress(page)
        rebuilt = False
        with self._database.write() as unit:
            if not unit.passages.lexical_index_intact():
                unit.passages.rebuild_lexical_index()
                rebuilt = True
        return IndexReport(
            university_key=key,
            pages=tuple(pages),
            skipped_retrievals=tuple(skipped),
            lexical_index_rebuilt=rebuilt,
        )

    def verify(self) -> IndexVerification:
        """Check every passage's hash, superseded pages, and the FTS5 index."""
        corrupted: list[str] = []
        stale: list[str] = []
        with self._database.read() as unit:
            sources = unit.passages.list_sources()
            passages = 0
            for source in sources:
                if source.normalizer_version != NORMALIZER_VERSION:
                    stale.append(_label(source))
                for passage in unit.passages.list_passages(source.passage_source_id):
                    passages += 1
                    if not passage.intact:
                        corrupted.append(passage.passage_key)
            superseded = unit.passages.superseded_sources(
                s.passage_source_id for s in sources
            )
        with self._database.write() as unit:
            intact = unit.passages.lexical_index_intact()
        return IndexVerification(
            sources=len(sources),
            passages=passages,
            corrupted_passage_keys=tuple(corrupted),
            superseded_source_keys=tuple(
                _label(s) for s in sources if s.passage_source_id in superseded
            ),
            stale_normalizer_source_keys=tuple(stale),
            lexical_index_intact=intact,
        )

    # -- internals ------------------------------------------------------------

    def _current_retrievals(
        self, unit: UnitOfWork, university_id: UniversityId
    ) -> tuple[list[_Current], list[SourceRetrievalId]]:
        latest: dict[tuple[str, EditionSpan], _Current] = {}
        skipped: list[SourceRetrievalId] = []
        retrievals = unit.provenance.list_retrievals(university_id)[-MAX_RETRIEVALS:]
        for retrieval in retrievals:
            fetch = unit.provenance.find_archiving_fetch(retrieval.source_retrieval_id)
            if fetch is None or fetch.outcome is not FetchOutcome.ARCHIVED:
                continue
            stated = retrieval.stated_catalog_edition
            years = None if stated is None else edition_years_in(stated)
            if years is None:
                skipped.append(retrieval.source_retrieval_id)
                continue
            edition = EditionSpan(years.start_year, years.end_year)
            # Oldest first, so a later retrieval of the same source wins.
            latest[(fetch.identity.key, edition)] = _Current(
                retrieval=retrieval, identity=fetch.identity, edition=edition
            )
        ordered = sorted(latest.values(), key=lambda c: (c.identity.key, c.edition))
        return ordered, skipped

    def _index_one(
        self,
        university_id: UniversityId,
        item: _Current,
        existing: PassageSource | None,
        *,
        rebuild: bool,
    ) -> IndexedPage:
        retrieval = item.retrieval
        if (
            not rebuild
            and existing is not None
            and existing.document_sha256 == retrieval.document.sha256
            and existing.normalizer_version == NORMALIZER_VERSION
        ):
            return IndexedPage(
                source_key=item.identity.key,
                edition=item.edition,
                retrieval_id=existing.source_retrieval_id,
                change=IndexChange.UNCHANGED,
                passages=existing.passage_count,
            )
        try:
            page = self._read(university_id, item)
        except _UnreadablePageError as exc:
            return IndexedPage(
                source_key=item.identity.key,
                edition=item.edition,
                retrieval_id=retrieval.source_retrieval_id,
                change=IndexChange.FAILED,
                passages=0,
                detail=str(exc),
            )
        try:
            with self._database.write() as unit:
                if rebuild and existing is not None:
                    unit.passages.remove_source(existing.passage_source_id)
                written = unit.passages.replace_source(page)
        except AdvisorError as exc:
            return IndexedPage(
                source_key=item.identity.key,
                edition=item.edition,
                retrieval_id=retrieval.source_retrieval_id,
                change=IndexChange.FAILED,
                passages=0,
                detail=str(exc),
            )
        change = IndexChange(written.change)
        if rebuild and existing is not None:
            change = IndexChange.REPLACED
        return IndexedPage(
            source_key=item.identity.key,
            edition=item.edition,
            retrieval_id=written.source.source_retrieval_id,
            change=change,
            passages=written.source.passage_count,
        )

    def _read(self, university_id: UniversityId, item: _Current) -> NewPassageSource:
        retrieval = item.retrieval
        with self._database.read() as unit:
            content = unit.provenance.read_document_content(
                retrieval.document.source_document_id
            )
        encoding = retrieval.response_metadata().get("text_encoding")
        try:
            text, _ = decode_html(
                content, encoding if isinstance(encoding, str) else None
            )
        except PageDecodeError as exc:
            raise _UnreadablePageError(str(exc)) from None
        markers = self._manifest.layout.markers
        page = parse_page(text, url=retrieval.final_url, markers=markers)
        stated = page.edition().stated
        if stated is None or stated.text != retrieval.stated_catalog_edition:
            raise _UnreadablePageError(
                "The page no longer reads as the edition it was archived with; "
                "check the manifest's layout."
            )
        heading = page.heading
        if heading is None:
            raise _UnreadablePageError("The page does not have exactly one heading.")
        reading = read_passages(
            text,
            main_content_element_id=markers.main_content_element_id,
            page_heading=heading,
        )
        if reading.problem is not None:
            raise _UnreadablePageError(reading.problem)
        passages = tuple(
            NewPassage(
                passage_key=passage_key(
                    university_key=self._manifest.university.key,
                    source_key=item.identity.key,
                    edition=item.edition,
                    heading_path=draft.heading_path,
                    body_text=draft.body_text,
                ),
                ordinal=ordinal,
                heading_path=draft.heading_path,
                body_text=draft.body_text,
                locator=draft.locator,
            )
            for ordinal, draft in enumerate(reading.passages, start=1)
        )
        return NewPassageSource(
            university_id=university_id,
            source_retrieval_id=retrieval.source_retrieval_id,
            identity=item.identity,
            stated_catalog_edition=stated.text,
            edition=item.edition,
            page_heading=heading,
            document_sha256=retrieval.document.sha256,
            normalizer_version=reading.normalizer_version,
            passages=passages,
        )


class _UnreadablePageError(Exception):
    """An archived page cannot be indexed (it stays as indexed before)."""


def _label(source: PassageSource) -> str:
    return f"{source.university_key}:{source.identity.key}:{source.edition}"
