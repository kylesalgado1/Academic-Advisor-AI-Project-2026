"""Catalog ingestion: official-source retrieval, archival, extraction, publication.

* :mod:`~academic_advisor.catalog.sources`: the reviewed source manifest
  (allowlisted hosts, site layout, program pages of majors and minors);
* :mod:`~academic_advisor.catalog.policy`, :mod:`~.transport`,
  :mod:`~.robots`, :mod:`~.fetcher`: bounded, polite HTTPS retrieval;
* :mod:`~academic_advisor.catalog.pages`: what a page states about itself
  (heading, catalog edition, links), deterministic and offline;
* :mod:`~academic_advisor.catalog.discovery`: course-description and general
  education pages linked from an archived program page;
* :mod:`~academic_advisor.catalog.archive`: :class:`SourceArchiver`, which
  verifies and archives pages and logs every fetch;
* :mod:`~academic_advisor.catalog.extraction`: typed, source-linked review
  candidates (courses, requisite expressions, requirement groups, prose
  statements) read from archived pages;
* :mod:`~academic_advisor.catalog.passages`, :mod:`~.indexing`: the passage
  index of the optional retrieval layer, quotable sections of archived pages
  with their provenance (derived data, never catalog facts);
* :mod:`~academic_advisor.catalog.publication`: explicit reviewer decisions
  on those candidates, validation, and atomic, audited publication into the
  catalog tables. It is the only path by which catalog facts (editions,
  programs, courses, requisites, requirements, overlap policies) are
  written, and it publishes only items a named reviewer decided on.

Operator commands: ``python -m academic_advisor.catalog --help``.
"""

from academic_advisor.catalog.archive import (
    FetchReport,
    RequestLimitError,
    SourceArchiver,
)
from academic_advisor.catalog.discovery import (
    DiscoveredSource,
    Discovery,
    discover_related_sources,
)
from academic_advisor.catalog.errors import (
    CatalogSourceError,
    DiscoveryError,
    ManifestError,
    PageDecodeError,
    UnknownSourceError,
    UrlRefusedError,
)
from academic_advisor.catalog.fetcher import (
    Conditional,
    FetchedResponse,
    Fetcher,
    FetchFailure,
    FetchResult,
    NotModifiedResponse,
)
from academic_advisor.catalog.pages import (
    CatalogPage,
    EditionReading,
    EditionYears,
    PageMarkers,
    StatedEdition,
    decode_html,
    parse_page,
)
from academic_advisor.catalog.policy import (
    DEFAULT_USER_AGENT,
    FetchLimits,
    FetchPolicy,
)
from academic_advisor.catalog.robots import RobotsRules
from academic_advisor.catalog.sources import (
    ProgramPage,
    SiteLayout,
    SourceManifest,
    default_manifest,
    load_manifest,
    parse_manifest,
)
from academic_advisor.catalog.transport import (
    HttpRequest,
    HttpResponse,
    HttpsTransport,
    Transport,
    TransportError,
    TransportErrorKind,
)

__all__ = [
    "DEFAULT_USER_AGENT",
    "CatalogPage",
    "CatalogSourceError",
    "Conditional",
    "DiscoveredSource",
    "Discovery",
    "DiscoveryError",
    "EditionReading",
    "EditionYears",
    "FetchFailure",
    "FetchLimits",
    "FetchPolicy",
    "FetchReport",
    "FetchResult",
    "FetchedResponse",
    "Fetcher",
    "HttpRequest",
    "HttpResponse",
    "HttpsTransport",
    "ManifestError",
    "NotModifiedResponse",
    "PageDecodeError",
    "PageMarkers",
    "ProgramPage",
    "RequestLimitError",
    "RobotsRules",
    "SiteLayout",
    "SourceArchiver",
    "SourceManifest",
    "StatedEdition",
    "Transport",
    "TransportError",
    "TransportErrorKind",
    "UnknownSourceError",
    "UrlRefusedError",
    "decode_html",
    "default_manifest",
    "discover_related_sources",
    "load_manifest",
    "parse_manifest",
    "parse_page",
]
