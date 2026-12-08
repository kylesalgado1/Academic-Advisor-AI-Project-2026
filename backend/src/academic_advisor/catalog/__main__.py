"""Archive official catalog sources from the command line.

    python -m academic_advisor.catalog sources
    python -m academic_advisor.catalog fetch KEY [KEY ...] | --all
                                       [--expect-edition YYYY-YYYY] [--force]
    python -m academic_advisor.catalog discover RETRIEVAL_ID
    python -m academic_advisor.catalog fetch-discovered RETRIEVAL_ID KEY [KEY ...]
                                       | --all [--force]
    python -m academic_advisor.catalog history [--source KEY] [--limit N]
    python -m academic_advisor.catalog extract RETRIEVAL_ID | --source KEY [--json]
    python -m academic_advisor.catalog review show RETRIEVAL_ID
    python -m academic_advisor.catalog review {approve,needs-review,reject}
                                       RETRIEVAL_ID KEY [KEY ...] --by NAME
                                       [--note TEXT] [--skip-blocked]
    python -m academic_advisor.catalog validate --edition YYYY-YYYY RETRIEVAL_ID ...
    python -m academic_advisor.catalog publish --edition YYYY-YYYY --by NAME
                                       RETRIEVAL_ID ...
    python -m academic_advisor.catalog publications [--limit N]
    python -m academic_advisor.catalog minors [KEY ...] [--edition YYYY-YYYY]
    python -m academic_advisor.catalog index [--rebuild]
    python -m academic_advisor.catalog index-status [--verify]

``sources`` lists the manifest and needs neither network nor database.
``fetch`` retrieves the named program pages over HTTPS (allowlisted hosts
only, robots.txt honored, one request at a time) and archives each page that
verifies; every attempt, failed or not, is logged. ``discover`` lists the
course-description and general education pages linked from an archived
program page, offline; ``fetch-discovered`` fetches the ones you name.
Nothing is crawled: only named sources are requested. ``extract`` reads an
archived retrieval offline and prints its candidate courses, requisites,
requirement groups, and statements with their flags; it writes nothing, and
candidates are never published by it.

``review show`` lists the reviewable items of an archived retrieval (its
document identity, courses, requisites, requirement groups, statements)
with what each would publish, why it cannot be approved, and the latest
decision. ``review approve|needs-review|reject`` records explicit, named
decisions on exact candidates; a decision an item cannot support is
refused. ``validate`` checks the decided items of retrievals for one
catalog edition without writing; ``publish`` runs the same checks and
writes everything in one transaction, or nothing. Every publish attempt is
recorded; ``publications`` lists them.

``minors`` reports, offline and read-only, each minor's official page (from
the reviewed manifest only), the catalog editions its archived retrievals
state, and what each published edition supports: ``supported`` (verified
rules), ``pending_review`` (selectable only with pending-availability
guidance, never a definitive completion), or ``unavailable``, plus whether a
verified policy decides double use with a major. A minor without an
official source is reported as pending review, never filled in.

``index`` brings the passage index (the optional retrieval layer) in step
with the archive, offline: the latest verified retrieval of each source and
stated edition is cut into cited passages; unchanged pages are skipped, a
page archived again with other text replaces its passages. ``index-status``
lists what is indexed per university and edition; ``--verify`` also checks
every passage's hash, pages archived again since indexing, and the
full-text index. The index holds quotes, never catalog facts.

Options before the command: ``--database PATH`` (default:
ADVISOR_DATABASE_PATH, read like the API launcher reads it, from the
environment, then ``./.env`` or ``--env-file``) and ``--manifest PATH``
(default: the bundled Sacramento State manifest). The database must exist
and be migrated (``python -m academic_advisor.persistence migrate``).

Exit status: 0 success; 1 a fetch failed, the database or retrieval is
unusable, (extract) the source has no archived retrieval, (review) a
decision was refused, or (validate, publish) the candidates did not
validate or writing failed; 2 usage, manifest, or configuration error.
"""

import argparse
import os
import sys
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Final

from academic_advisor.catalog.archive import (
    FetchReport,
    RequestLimitError,
    SourceArchiver,
)
from academic_advisor.catalog.discovery import Discovery
from academic_advisor.catalog.errors import (
    DiscoveryError,
    ManifestError,
    UnknownSourceError,
)
from academic_advisor.catalog.extraction import (
    CandidateExtractor,
    CourseListingExtraction,
    CourseOptionCandidate,
    DocumentExtraction,
    ExtractionError,
    Flag,
    RequirementGroupCandidate,
    Severity,
    SourceUnavailable,
    describe_expression,
    extraction_json,
    status_of,
    summary,
)
from academic_advisor.catalog.indexing import IndexChange, IndexedPage, PassageIndexer
from academic_advisor.catalog.minors import (
    MinorCatalog,
    MinorCatalogStatus,
    MinorEditionState,
    MinorEditionStatus,
)
from academic_advisor.catalog.pages import EditionYears
from academic_advisor.catalog.publication import (
    CatalogPublisher,
    CatalogReviewer,
    DecisionRefusedError,
    IssueSeverity,
    ItemKind,
    PlanReport,
    PublicationReport,
    ReviewSheet,
)
from academic_advisor.catalog.sources import (
    SourceManifest,
    default_manifest,
    load_manifest,
)
from academic_advisor.catalog.transport import Transport
from academic_advisor.config import SettingsError, load_settings, read_env_file
from academic_advisor.domain.errors import AdvisorError, InvalidInputError
from academic_advisor.domain.identifiers import SourceRetrievalId
from academic_advisor.domain.provenance import FetchOutcome, SourceFetch
from academic_advisor.domain.publication import (
    CandidateDecision,
    CatalogPublication,
    PublicationOutcome,
)
from academic_advisor.persistence import (
    Clock,
    Database,
    PersistenceError,
    utc_now,
)

DEFAULT_ENV_FILE: Final = Path(".env")
EXIT_OK: Final = 0
EXIT_FAILURE: Final = 1
EXIT_USAGE: Final = 2
_MAX_HISTORY: Final = 1000


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m academic_advisor.catalog",
        description=(
            "Fetch, verify, and archive official catalog pages. Only sources "
            "you name are requested; nothing is crawled."
        ),
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=None,
        metavar="PATH",
        help="database file (default: ADVISOR_DATABASE_PATH)",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=None,
        metavar="PATH",
        help="read settings from PATH instead of ./.env",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        metavar="PATH",
        help="source manifest JSON (default: the bundled Sacramento State manifest)",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    commands.add_parser(
        "sources", help="list the manifest's hosts, layout, and program pages"
    )

    fetch = commands.add_parser("fetch", help="fetch and archive program pages")
    fetch.add_argument("keys", nargs="*", metavar="KEY", help="program page keys")
    fetch.add_argument(
        "--all", action="store_true", help="every program page of the manifest"
    )
    fetch.add_argument(
        "--expect-edition",
        type=_edition,
        default=None,
        metavar="YYYY-YYYY",
        help="archive only pages that state this catalog edition",
    )
    fetch.add_argument(
        "--force",
        action="store_true",
        help="fetch even if archived within the refetch interval",
    )

    discover = commands.add_parser(
        "discover",
        help="list related pages linked from an archived program page (offline)",
    )
    discover.add_argument("retrieval", type=_positive, metavar="RETRIEVAL_ID")

    fetch_discovered = commands.add_parser(
        "fetch-discovered", help="fetch and archive named discovered pages"
    )
    fetch_discovered.add_argument("retrieval", type=_positive, metavar="RETRIEVAL_ID")
    fetch_discovered.add_argument(
        "keys", nargs="*", metavar="KEY", help="keys listed by discover"
    )
    fetch_discovered.add_argument(
        "--all", action="store_true", help="every page discover lists"
    )
    fetch_discovered.add_argument(
        "--force",
        action="store_true",
        help="fetch even if archived within the refetch interval",
    )

    extract = commands.add_parser(
        "extract",
        help="print candidates read from an archived page (offline, read-only)",
    )
    extract.add_argument(
        "retrieval", type=_positive, nargs="?", default=None, metavar="RETRIEVAL_ID"
    )
    extract.add_argument(
        "--source",
        default=None,
        metavar="KEY",
        help="the latest archived retrieval of this source key",
    )
    extract.add_argument(
        "--json", action="store_true", help="print the full candidates as JSON"
    )

    history = commands.add_parser("history", help="show the fetch log, newest first")
    history.add_argument("--source", default=None, metavar="KEY")
    history.add_argument("--limit", type=_positive, default=20, metavar="N")

    review = commands.add_parser(
        "review", help="inspect candidates and record explicit reviewer decisions"
    )
    actions = review.add_subparsers(dest="action", required=True, metavar="ACTION")
    show = actions.add_parser(
        "show", help="list an archived retrieval's review items and decisions"
    )
    show.add_argument("retrieval", type=_positive, metavar="RETRIEVAL_ID")
    for action, text in (
        ("approve", "publish the items as verified (complete, faithful readings)"),
        ("needs-review", "publish the items as needs-review (kept visibly unknown)"),
        ("reject", "do not publish the items"),
    ):
        decide = actions.add_parser(action, help=text)
        decide.add_argument("retrieval", type=_positive, metavar="RETRIEVAL_ID")
        decide.add_argument(
            "keys",
            nargs="+",
            metavar="KEY",
            help="item keys from 'review show' (course:* and requisites:* expand)",
        )
        decide.add_argument(
            "--by", required=True, metavar="NAME", help="who is deciding (recorded)"
        )
        decide.add_argument("--note", default=None, metavar="TEXT")
        if action != "reject":
            decide.add_argument(
                "--skip-blocked",
                action="store_true",
                help="leave out items the decision does not fit instead of failing",
            )

    validate = commands.add_parser(
        "validate", help="check decided candidates for one edition (writes nothing)"
    )
    publish = commands.add_parser(
        "publish", help="validate and publish decided candidates atomically"
    )
    for command in (validate, publish):
        command.add_argument(
            "--edition",
            type=_edition,
            required=True,
            metavar="YYYY-YYYY",
            help="the catalog edition every page must state",
        )
        command.add_argument(
            "retrievals", type=_positive, nargs="+", metavar="RETRIEVAL_ID"
        )
    publish.add_argument(
        "--by", required=True, metavar="NAME", help="who publishes (recorded)"
    )
    publications = commands.add_parser(
        "publications", help="show publication attempts, newest first"
    )
    publications.add_argument("--limit", type=_positive, default=20, metavar="N")
    minors = commands.add_parser(
        "minors",
        help="show each minor's official source, archived catalog years, and "
        "publication status (offline, read-only)",
    )
    minors.add_argument(
        "keys",
        nargs="*",
        metavar="KEY",
        help="minor program keys (default: every listed or published minor)",
    )
    minors.add_argument(
        "--edition",
        type=_edition,
        default=None,
        metavar="YYYY-YYYY",
        help="also report what this catalog edition supports for each minor",
    )
    index = commands.add_parser(
        "index",
        help="index archived official pages as cited passages for retrieval (offline)",
    )
    index.add_argument(
        "--rebuild",
        action="store_true",
        help="re-read every archived page, even unchanged ones",
    )
    index_status = commands.add_parser(
        "index-status", help="show what the passage index holds (offline)"
    )
    index_status.add_argument(
        "--verify",
        action="store_true",
        help="check passage hashes, re-archived pages, and the full-text index",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: Transport | None = None,
    clock: Clock = utc_now,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Run one command; the keyword arguments exist for tests."""
    args = _build_parser().parse_args(argv)
    command: str = args.command
    try:
        manifest = _manifest(args.manifest)
    except ManifestError as exc:
        print(f"Manifest error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if command == "sources":
        _print_sources(manifest)
        return EXIT_OK
    try:
        path = (
            args.database
            if args.database is not None
            else _configured_path(args.env_file)
        )
    except SettingsError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    try:
        database = Database.open(path, clock=clock)
    except PersistenceError as exc:
        print(
            f"Cannot use the database {path}: {exc} (create or upgrade it with: "
            "python -m academic_advisor.persistence migrate)",
            file=sys.stderr,
        )
        return EXIT_FAILURE
    archiver = SourceArchiver.create(
        database,
        manifest,
        transport=transport,
        clock=clock,
        monotonic=monotonic,
        sleep=sleep,
    )
    try:
        if command == "extract":
            return _extract(CandidateExtractor(database, manifest), args)
        if command == "minors":
            return _minors(MinorCatalog(database, manifest), args)
        if command in {"index", "index-status"}:
            return _index_command(PassageIndexer(database, manifest), database, args)
        if command in {"review", "validate", "publish", "publications"}:
            return _publication_command(database, manifest, args, clock)
        return _run(archiver, args)
    except ExtractionError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILURE
    except DecisionRefusedError as exc:
        _print_refusals(exc)
        return EXIT_FAILURE
    except InvalidInputError as exc:
        print(f"Error: {exc.message}", file=sys.stderr)
        return EXIT_USAGE
    except (UnknownSourceError, RequestLimitError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except DiscoveryError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILURE
    except AdvisorError as exc:
        print(f"Error: {exc.message}", file=sys.stderr)
        return EXIT_FAILURE
    except PersistenceError as exc:
        print(f"Database error: {exc}", file=sys.stderr)
        return EXIT_FAILURE


def _index_command(
    indexer: PassageIndexer, database: Database, args: argparse.Namespace
) -> int:
    if args.command == "index":
        report = indexer.sync(rebuild=args.rebuild, progress=_print_indexed_page)
        if not report.pages:
            print(
                f"Nothing archived for {report.university_key}; fetch official "
                "pages first (python -m academic_advisor.catalog fetch --all)."
            )
        for retrieval in report.skipped_retrievals:
            print(f"Skipped retrieval {retrieval}: it states no catalog edition.")
        if report.lexical_index_rebuilt:
            print("The full-text index failed its integrity check and was rebuilt.")
        counts = ", ".join(
            f"{report.count(change)} {change.value}" for change in IndexChange
        )
        print(f"Index of {report.university_key}: {counts}.")
        return EXIT_FAILURE if report.failed else EXIT_OK
    with database.read() as unit:
        editions = unit.passages.list_editions()
        models = unit.passages.list_embedding_models()
    if not editions:
        print(
            "The passage index is empty (run: python -m academic_advisor.catalog "
            "index)."
        )
    for edition in editions:
        print(
            f"{edition.university_key} {edition.edition}: {edition.sources} "
            f"page(s), {edition.passages} passage(s)"
        )
    for model in models:
        spec = model.spec
        print(
            f"Embeddings: {spec.model_name} ({spec.dimensions} dimensions, digest "
            f"{spec.model_digest[:19]}, input {spec.input_format}): "
            f"{model.embedded_passages} passage(s)"
        )
    if not models:
        print("Embeddings: none (retrieval is lexical: SQLite FTS5).")
    if not args.verify:
        return EXIT_OK
    verification = indexer.verify()
    print(
        f"Verified {verification.passages} passage(s) of "
        f"{verification.sources} page(s)."
    )
    for key in verification.corrupted_passage_keys:
        print(f"  corrupted (never served): {key}")
    for key in verification.superseded_source_keys:
        print(f"  archived again with other text (re-index): {key}")
    for key in verification.stale_normalizer_source_keys:
        print(f"  indexed by an older normalizer (re-index): {key}")
    if not verification.lexical_index_intact:
        print("  the full-text index is damaged (run: index --rebuild)")
    if verification.healthy:
        print("The index is consistent.")
        return EXIT_OK
    print("Problems found; affected passages are withheld from search.")
    return EXIT_FAILURE


def _print_indexed_page(page: IndexedPage) -> None:
    edition = "?" if page.edition is None else str(page.edition)
    detail = "" if page.detail is None else f" - {page.detail}"
    retrieval = "" if page.retrieval_id is None else f", retrieval {page.retrieval_id}"
    print(
        f"{page.change.value:9} {page.source_key} {edition}{retrieval}: "
        f"{page.passages} passage(s){detail}"
    )


def _run(archiver: SourceArchiver, args: argparse.Namespace) -> int:
    command: str = args.command
    if command == "fetch":
        keys = _keys(args, [page.key for page in archiver.manifest.program_pages])
        reports = archiver.fetch_program_pages(
            keys, expected_edition=args.expect_edition, force=args.force
        )
        return _print_reports(reports)
    retrieval = SourceRetrievalId(args.retrieval) if "retrieval" in args else None
    if command == "discover" and retrieval is not None:
        _print_discovery(retrieval, archiver.discover(retrieval))
        return EXIT_OK
    if command == "fetch-discovered" and retrieval is not None:
        discovered = [source.key for source in archiver.discover(retrieval).sources]
        reports = archiver.fetch_discovered(
            retrieval, _keys(args, discovered), force=args.force
        )
        return _print_reports(reports)
    limit = min(args.limit, _MAX_HISTORY)
    _print_history(archiver.history(source_key=args.source, limit=limit))
    return EXIT_OK


def _publication_command(
    database: Database,
    manifest: SourceManifest,
    args: argparse.Namespace,
    clock: Clock,
) -> int:
    command: str = args.command
    publisher = CatalogPublisher(database, manifest, clock=clock)
    if command == "publications":
        _print_publications(publisher.history(limit=min(args.limit, _MAX_HISTORY)))
        return EXIT_OK
    retrievals = [SourceRetrievalId(value) for value in getattr(args, "retrievals", [])]
    if command == "validate":
        report = publisher.validate(args.edition, retrievals)
        _print_plan(report.report, retrievals)
        if report.report.ok:
            ids = " ".join(str(r) for r in retrievals)
            print(
                f"Valid. Publish with: python -m academic_advisor.catalog publish "
                f"--edition {args.edition} --by NAME {ids}"
            )
            return EXIT_OK
        print(
            f"Not valid: {len(report.report.errors)} error(s); nothing would be "
            "published."
        )
        return EXIT_FAILURE
    if command == "publish":
        published = publisher.publish(args.edition, retrievals, requested_by=args.by)
        _print_plan(published.report, retrievals)
        return _print_publication_result(published)
    reviewer = CatalogReviewer(database, manifest)
    retrieval = SourceRetrievalId(args.retrieval)
    if args.action == "show":
        _print_sheet(reviewer.sheet(retrieval))
        return EXIT_OK
    decision = {
        "approve": CandidateDecision.APPROVED,
        "needs-review": CandidateDecision.NEEDS_REVIEW,
        "reject": CandidateDecision.REJECTED,
    }[args.action]
    result = reviewer.decide(
        retrieval,
        args.keys,
        decision,
        reviewer=args.by,
        note=args.note,
        skip_blocked=getattr(args, "skip_blocked", False),
    )
    for review in result.recorded:
        print(
            f"Recorded {review.decision.value} for {review.item_key} "
            f"(decision {review.candidate_review_id} by {review.reviewed_by})."
        )
    for key, reason in result.skipped:
        print(f"Skipped {key}: {reason}")
    if not result.recorded:
        print("No decision was recorded.")
    return EXIT_OK


def _keys(args: argparse.Namespace, every: list[str]) -> list[str]:
    keys: list[str] = list(args.keys)
    if args.all and keys:
        raise UnknownSourceError("Name sources or use --all, not both.")
    if args.all:
        return every
    if not keys:
        raise RequestLimitError("Name at least one source (or use --all).")
    return keys


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def _print_sources(manifest: SourceManifest) -> None:
    university = manifest.university
    layout = manifest.layout
    print(f"Manifest: {manifest.origin}")
    short = f" ({university.short_name})" if university.short_name else ""
    print(f"University: {university.name}{short} [key {university.key}]")
    print(f"Allowed hosts: {', '.join(sorted(manifest.allowed_hosts))}")
    edition_ids = ", ".join(f"#{i}" for i in layout.markers.edition_element_ids)
    print(f"Edition statements read from: {edition_ids}")
    print(f"Main content: #{layout.markers.main_content_element_id}")
    print(
        "Discoverable: course descriptions at "
        f"{layout.course_listing_path}; general education at "
        f"{', '.join(layout.general_education_paths)} "
        f"(heading {layout.general_education_heading!r})"
    )
    print("Program pages:")
    for page in manifest.program_pages:
        identity = page.identity
        kind = identity.program_kind.value if identity.program_kind else "-"
        print(f"  {page.key:<24} {kind:<6} heading {page.expected_heading!r}")
        print(f"  {'':<24} {page.url}")


def _print_reports(reports: Sequence[FetchReport]) -> int:
    counts: dict[str, int] = {}
    for report in reports:
        label = _report_label(report)
        counts[label] = counts.get(label, 0) + 1
        print(f"{report.identity.key}: {_describe(report)}")
    summary = ", ".join(f"{count} {label}" for label, count in sorted(counts.items()))
    print(f"Done: {summary}.")
    return EXIT_OK if all(report.succeeded for report in reports) else EXIT_FAILURE


def _report_label(report: FetchReport) -> str:
    if report.outcome is None:
        return "skipped"
    if report.outcome is FetchOutcome.ARCHIVED:
        return "archived"
    if report.outcome is FetchOutcome.NOT_MODIFIED:
        return "unchanged"
    return "failed"


def _describe(report: FetchReport) -> str:
    retrieval = report.retrieval
    if report.outcome is None:
        return f"skipped. {report.detail}"
    if report.outcome is FetchOutcome.ARCHIVED and retrieval is not None:
        document = retrieval.document
        stored = "existing document" if report.document_reused else "new document"
        return (
            f"archived as retrieval {retrieval.source_retrieval_id} ({stored} "
            f"{document.source_document_id}, {document.byte_length} bytes, sha256 "
            f"{document.sha256[:16]}...), states "
            f"{retrieval.stated_catalog_edition!r}; {report.url}"
        )
    if report.outcome is FetchOutcome.NOT_MODIFIED and retrieval is not None:
        return (
            f"unchanged since retrieval {retrieval.source_retrieval_id} (HTTP 304), "
            f"which states {retrieval.stated_catalog_edition!r}"
        )
    return f"FAILED ({report.outcome.value}): {report.detail}"


def _print_discovery(retrieval: SourceRetrievalId, discovery: Discovery) -> None:
    print(f"Retrieval {retrieval}: {discovery.page_url}")
    if not discovery.sources:
        print("No course-description or general education links were found.")
    else:
        print(
            "Discovered (fetch with: python -m academic_advisor.catalog "
            f"fetch-discovered {retrieval} KEY ...):"
        )
        for source in discovery.sources:
            print(f"  {source.key:<20} {source.identity.describe():<28} {source.url}")
            evidence = f"link #{source.link_ordinal} {source.link_text!r}"
            if source.referenced_courses:
                evidence += f"; referenced: {', '.join(source.referenced_courses)}"
            print(f"  {'':<20} {evidence}")
    if discovery.unlinked_subjects:
        print(
            "Referenced subjects without a course-description link on the page: "
            f"{', '.join(discovery.unlinked_subjects)}"
        )
    if discovery.unreadable_course_references:
        print(
            f"Course reference links that could not be read: "
            f"{discovery.unreadable_course_references}"
        )


def _extract(extractor: CandidateExtractor, args: argparse.Namespace) -> int:
    if (args.retrieval is None) == (args.source is None):
        raise UnknownSourceError("Name a RETRIEVAL_ID or --source KEY (one of them).")
    if args.retrieval is not None:
        result: DocumentExtraction | SourceUnavailable = extractor.extract_retrieval(
            SourceRetrievalId(args.retrieval)
        )
    else:
        result = extractor.extract_source(args.source)
    if isinstance(result, SourceUnavailable):
        outcome = result.latest_outcome or "never fetched"
        print(
            f"Source {result.source_key} has no archived retrieval ({outcome}): "
            f"{result.detail} Nothing was extracted; its candidates need review "
            "once the official page is available.",
            file=sys.stderr,
        )
        return EXIT_FAILURE
    if args.json:
        print(extraction_json(result))
    else:
        _print_extraction(result)
    return EXIT_OK


def _print_extraction(result: DocumentExtraction) -> None:
    source = result.source
    print(
        f"Retrieval {source.retrieval_id}: {source.url} "
        f"({source.identity.describe()}, states {source.stated_edition!r})"
    )
    print(
        f"Extractor {result.extractor_version}. Candidates are pending review; "
        "nothing is published."
    )
    if isinstance(result, CourseListingExtraction):
        for course in result.courses:
            units = "?" if course.units is None else str(course.units)
            print(
                f"  {course.code_text or '?':<10} {course.title or '?'} "
                f"({units} units) [{course.overall_status.value}]"
            )
            for requisite in course.requisites:
                shown = (
                    "not read"
                    if requisite.expression is None
                    else describe_expression(requisite.expression)
                )
                print(
                    f"      {requisite.kind.value}: {shown} [{requisite.status.value}]"
                )
    else:
        for section in result.sections:
            heading = " > ".join(section.heading) or "(no heading)"
            print(f"  Section {heading!r} [{section.kind.value}]")
            for group in section.groups:
                _print_group(group, 2)
        print(f"  Statements: {len(result.statements)}")
        for statement in result.statements:
            if statement.kind.value != "other":
                print(
                    f"    {statement.key} {statement.kind.value} "
                    f"[{statement.status.value}]: {statement.text[:100]}"
                )
        for related in result.related_sources:
            state = (
                f"retrieval {related.retrieval_id}"
                if related.retrieval_id is not None
                else f"UNAVAILABLE ({related.detail})"
            )
            print(f"  Course descriptions {related.subject}: {state}")
    document_flags = [f for f in result.flags if f.severity is not Severity.NOTE]
    for flag in document_flags:
        print(f"  [{flag.severity.value}] {flag.code.value}: {flag.message}")
    counts = summary(result)
    print(f"Summary: {counts}")


def _print_group(
    node: RequirementGroupCandidate | CourseOptionCandidate, depth: int
) -> None:
    indent = "  " * depth
    if isinstance(node, CourseOptionCandidate):
        units = "" if node.units is None else f" ({node.units} units)"
        excluded = " EXCLUDED" if node.is_exclusion else ""
        print(
            f"{indent}{node.key} {node.code}{units}{excluded} "
            f"[{node.status.value}]{_codes(node.flags)}"
        )
        return
    rule = node.rule.value
    if node.min_count is not None:
        rule += f" {node.min_count}"
    if node.min_units is not None:
        rule += f" {node.min_units} units"
    stated = "" if node.stated_units is None else f" ({node.stated_units} units)"
    print(
        f"{indent}{node.key} {rule} {node.title!r}{stated} "
        f"[{status_of(node.flags).value}]{_codes(node.flags)}"
    )
    for child in node.children:
        _print_group(child, depth + 1)


def _codes(flags: Sequence[Flag]) -> str:
    codes = sorted({f.code.value for f in flags if f.severity is not Severity.NOTE})
    return f" {', '.join(codes)}" if codes else ""


#: Item kinds that may have a needs-review form (documents and courses never do).
_PENDING_KINDS: Final = frozenset(
    {ItemKind.REQUISITES, ItemKind.GROUP, ItemKind.STATEMENT}
)
_DECISION_LABELS: Final = {
    CandidateDecision.APPROVED: "approved",
    CandidateDecision.NEEDS_REVIEW: "needs-review",
    CandidateDecision.REJECTED: "rejected",
}


def _print_sheet(sheet: ReviewSheet) -> None:
    document = sheet.document
    source = document.extraction.source
    print(
        f"Retrieval {sheet.retrieval_id}: {source.url} "
        f"({source.identity.describe()}, states {document.edition.text!r}; "
        f"extractor {document.extraction.extractor_version})"
    )
    print(
        "Decide with: python -m academic_advisor.catalog review "
        f"{{approve|needs-review|reject}} {sheet.retrieval_id} KEY ... --by NAME"
    )
    print("Items marked * need a decision before the page can be published.")
    counts: Counter[str] = Counter()
    for state in sheet.states:
        item = state.item
        if state.stale and state.review is not None:
            decided = f"STALE {_DECISION_LABELS[state.review.decision]}"
        elif state.review is not None:
            decided = (
                f"{_DECISION_LABELS[state.review.decision]} by "
                f"{state.review.reviewed_by} {_stamp(state.review.reviewed_at)}"
            )
        else:
            decided = "undecided"
        counts[decided.split(" ")[0].lower()] += 1
        marker = "*" if item.required else " "
        print(f"{marker} {item.key:<24} [{item.status.value}] {item.label}")
        print(f"      decision: {decided}")
        print(f"      publishes: {item.proposal}")
        codes = sorted({f.code.value for f in item.flags if f.severity.value != "note"})
        if codes:
            print(f"      flags: {', '.join(codes)}")
        if item.approve_blockers:
            print(f"      cannot approve: {' '.join(item.approve_blockers)}")
        if item.pending_blockers and item.kind in _PENDING_KINDS:
            print(f"      no needs-review form: {' '.join(item.pending_blockers)}")
    summary = ", ".join(f"{count} {label}" for label, count in sorted(counts.items()))
    print(f"Items: {len(sheet.states)} ({summary}).")


def _print_refusals(error: DecisionRefusedError) -> None:
    print(
        f"Error: nothing was recorded; {len(error.refusals)} item(s) cannot be "
        f"{_DECISION_LABELS[error.decision]}:",
        file=sys.stderr,
    )
    for key, reason in error.refusals:
        print(f"  {key}: {reason}", file=sys.stderr)
    if error.decision is CandidateDecision.APPROVED:
        hint = "mark them needs-review (kept visibly unknown) or reject them"
    else:
        hint = "reject them"
    print(
        f"Decide those items differently ({hint}), or pass --skip-blocked to "
        "record the others.",
        file=sys.stderr,
    )


def _print_plan(report: PlanReport, retrievals: Sequence[SourceRetrievalId]) -> None:
    ids = ", ".join(str(r) for r in retrievals)
    print(f"Edition {report.edition_key} from retrieval(s) {ids}:")
    for issue in report.issues:
        label = "ERROR  " if issue.severity is IssueSeverity.ERROR else "WARNING"
        print(f"  {label} {issue.where()} {issue.code}: {issue.message}")
    if report.ok:
        print(f"  Would create: {_counts(report.new_records) or 'nothing new'}.")
        if report.reused_records:
            print(f"  Already published (reused): {_counts(report.reused_records)}.")
        if report.unresolved:
            print(
                "  Published as needs-review (visibly unknown): "
                f"{', '.join(report.unresolved)}."
            )


def _print_publication_result(result: PublicationReport) -> int:
    publication = result.publication
    outcome = result.outcome
    number = (
        ""
        if publication is None
        else f"Publication {publication.catalog_publication_id}: "
    )
    if publication is not None:
        print(f"{number}{publication.outcome.value}. {publication.detail}")
    elif outcome is not None:
        print(f"{outcome.value}. The attempt could not be recorded.")
    if result.write is not None and result.write.changed:
        print(f"Created: {_counts(result.write.created)}.")
    if outcome in {PublicationOutcome.PUBLISHED, PublicationOutcome.UNCHANGED}:
        return EXIT_OK
    return EXIT_FAILURE


def _print_publications(publications: Sequence[CatalogPublication]) -> None:
    if not publications:
        print("No publication attempts are recorded.")
        return
    for publication in publications:
        sources = ", ".join(str(s.retrieval_id) for s in publication.sources) or "-"
        plan = "-" if publication.plan_sha256 is None else publication.plan_sha256[:16]
        print(
            f"{_stamp(publication.finished_at)}  #{publication.catalog_publication_id} "
            f"{publication.outcome.value:<9} edition {publication.edition_key} by "
            f"{publication.requested_by}; retrievals {sources}; plan {plan}"
        )
        print(f"    {publication.detail}")


def _counts(counts: Mapping[str, int]) -> str:
    return ", ".join(
        f"{count} {kind.replace('_', ' ')}" for kind, count in sorted(counts.items())
    )


def _print_history(fetches: Sequence[SourceFetch]) -> None:
    if not fetches:
        print("No fetches are logged.")
        return
    for fetch in fetches:
        status = "-" if fetch.http_status is None else str(fetch.http_status)
        retrieval = (
            "-" if fetch.source_retrieval_id is None else str(fetch.source_retrieval_id)
        )
        print(
            f"{_stamp(fetch.finished_at)}  {fetch.identity.key:<22} "
            f"{fetch.outcome.value:<18} HTTP {status:<4} retrieval {retrieval:<5} "
            f"{fetch.requested_url}"
        )
        if fetch.detail:
            print(f"    {fetch.detail}")


def _minors(catalog: MinorCatalog, args: argparse.Namespace) -> int:
    keys: list[str] = list(dict.fromkeys(args.keys))
    statuses = (
        [catalog.status(key) for key in keys] if keys else list(catalog.statuses())
    )
    if not statuses:
        print("No minor is listed in the manifest or published.")
        return EXIT_OK
    edition: EditionYears | None = args.edition
    for status in statuses:
        _print_minor(status)
        if edition is not None:
            _print_minor_edition(status.for_edition(str(edition)))
    return EXIT_OK


def _print_minor(status: MinorCatalogStatus) -> None:
    page = status.page
    title = "" if page is None else f" ({page.expected_heading})"
    print(f"Minor {status.program_key}{title}")
    if page is None:
        print("  Official page: none listed in the reviewed manifest")
    else:
        print(f"  Official page: {page.url}")
    fetch = status.latest_fetch
    last = (
        ""
        if fetch is None
        else f" (latest fetch {_stamp(fetch.finished_at)}: {fetch.outcome.value})"
    )
    print(f"  Source: {status.source_state.value}{last}")
    if fetch is not None and fetch.detail and not status.archived:
        print(f"    {fetch.detail}")
    for archived in status.archived:
        print(
            f"  Archived: {archived.stated_edition!r} retrieval "
            f"{archived.retrieval_id}, retrieved {_stamp(archived.retrieved_at)}, "
            f"sha256 {archived.sha256[:12]}, {archived.url}"
        )
    for published in status.published:
        support = published.support
        citation = published.citation
        reviewed = (
            ""
            if citation.reviewed_at is None
            else f" by {citation.reviewed_by} at {_stamp(citation.reviewed_at)}"
        )
        print(
            f"  Published {published.edition_key}: {support.support.value} "
            f"(rules {support.availability.value}; double use with a major: "
            f"{support.major_double_use.value}); cites retrieval "
            f"{citation.retrieval.source_retrieval_id}, "
            f"{citation.review_decision.value}{reviewed}"
        )
        for note in support.guidance:
            print(f"    {note}")
    for note in status.guidance:
        print(f"  {note}")


def _print_minor_edition(status: MinorEditionStatus) -> None:
    support = status.support
    selectable = "selectable" if support.selectable else "not selectable"
    definitive = (
        "definitive progress" if support.definitive_audit else "no definitive progress"
    )
    print(
        f"  Edition {status.edition_key}: {status.state.value}, "
        f"{support.support.value} ({selectable}, {definitive})"
    )
    if status.state is not MinorEditionState.PUBLISHED:
        for note in status.guidance:
            print(f"    {note}")


def _stamp(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Arguments and settings
# ---------------------------------------------------------------------------


def _manifest(path: Path | None) -> SourceManifest:
    return default_manifest() if path is None else load_manifest(path)


def _configured_path(env_file: Path | None) -> Path:
    if env_file is not None:
        file_values = read_env_file(env_file)
    elif DEFAULT_ENV_FILE.is_file():
        file_values = read_env_file(DEFAULT_ENV_FILE)
    else:
        file_values = {}
    return load_settings({**file_values, **os.environ}).database_path


def _edition(text: str) -> EditionYears:
    try:
        return EditionYears.parse(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _positive(text: str) -> int:
    if not text.isascii() or not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError("must be a positive whole number")
    return int(text)


if __name__ == "__main__":
    raise SystemExit(main())
