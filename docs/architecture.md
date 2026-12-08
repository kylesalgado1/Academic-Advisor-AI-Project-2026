# Architecture and module contracts

This document fixes the component boundaries and public contracts that every
feature builds on. Backend import rules are enforced by
`backend/tests/test_architecture.py`; when a contract changes, update this file,
that test, and all callers together.

## Non-negotiable rules

- Academic decisions (prerequisite eligibility, degree applicability, completion
  state) are made only by deterministic backend code over SQL-backed, versioned
  catalog data. A language model never decides them.
- Catalog facts come only from versioned official sources with recorded
  provenance. Missing or unverified rules yield an explicit `unknown` /
  `undetermined` / needs-review result, never a guess. Test fixtures are
  synthetic and labeled as such.
- Three separate concerns: academic history (what the student took or claims),
  eligibility (what may be taken next), and audit (what counts toward the
  selected plan).
- Student coursework is never keyed by program. Selecting or switching a major,
  minor, or catalog edition never deletes or rewrites it.

## Runtime topology

```text
Browser ─► Vite dev server :5173 ─(/api proxy)─► FastAPI :8000 (/api/v1) ─► SQLite (one file)
                                                  └─► Ollama :11434 (optional, local only)
```

Entrypoints: one ASGI factory, `academic_advisor.api.app:create_app`, and one
launcher, `python -m academic_advisor`. Operator tools are command-line modules
inside their component, never a second web application. Examples are
`python -m academic_advisor.persistence {migrate,status}` for the database
schema and `python -m academic_advisor.catalog` for catalog ingestion.

## Backend components

All live under `backend/src/academic_advisor/`. A component may import itself,
the root package (version metadata only), and the components listed.

| Component     | Owns                                                                                                                                                  | May import                                             |
| ------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| `config`      | Typed settings from environment variables and `.env`                                                                                                  | —                                                      |
| `domain`      | Immutable standard-library dataclasses shared by components: identifiers, catalog editions, courses, requisite trees, requirement groups, student evidence, statuses, typed errors | —                                                      |
| `persistence` | SQLite schema, versioned migrations, typed repositories, transactions — the only code that runs SQL                                                   | `domain`, `config`                                     |
| `catalog`     | Official-source retrieval, immutable archival, parsing, review, validation, publication, and the passage index of archived pages (derived quotes)    | `domain`, `config`, `persistence`                      |
| `eligibility` | Pure prerequisite and corequisite evaluation                                                                                                          | `domain`                                               |
| `audit`       | Pure degree audit: major + optional minor + GE + electives                                                                                            | `domain`                                               |
| `roadmap`     | Pure assembly of the single course graph, display statuses, and the course-state transition rules                                                    | `domain`, `eligibility`, `audit`                       |
| `services`    | Use cases and transaction boundaries: onboarding, plan selection, the one course-status command service, roadmap snapshots, cited catalog-text search, advisor grounding (verified facts, proposal validation) | `domain`, `config`, `persistence`, `eligibility`, `audit`, `roadmap` |
| `assistant`   | Optional local Ollama: embeddings for hybrid retrieval (lexical fallback), explanations, chat action proposals, the availability check, and the smoke test | `domain`, `config`, `services`                         |
| `api`         | FastAPI app factory, routers, Pydantic request/response models                                                                                        | `domain`, `config`, `services`, `assistant`            |

External libraries are restricted too: `sqlite3` only in `persistence`; outbound
network clients only in `catalog` and `assistant`; FastAPI, Starlette, and
Uvicorn only in `api` and the launcher. `domain`, `eligibility`, `audit`, and
`roadmap` are pure: no database, network, web framework, `os`, subprocess, or
Pydantic.

## Public contracts

### Catalog ingestion → repository

- Retrieves only allowlisted official hosts (initially `catalog.csus.edu`), with
  timeouts, retry and size limits, and no crawling beyond explicit sources.
- Archives every retrieval immutably: URL, UTC retrieval time, content hash,
  response metadata, and the catalog edition as stated by the source (never
  inferred from the current date).
- Extracted courses, requisites, and requirement rules carry provenance (source
  and location) and a review state. Only validated, explicitly reviewed data
  is published into a catalog edition, each publication in one transaction;
  failed or partial runs never alter published data.
- Writes catalog data only, never student data.

#### Source retrieval and archival (`catalog`)

`SourceArchiver` (in `catalog.archive`), driven by
`python -m academic_advisor.catalog`, is the only code that fetches from the
network for the catalog.

- **Reviewed source manifest.** It is one JSON file per university, bundled
  as `catalog/manifests/csus.json`. It names the allowlisted hosts, the page
  layout (the element ids that state the edition and hold the main content,
  the course reference path, the course listing path pattern, and the
  general education paths), and the program pages of majors and minors.
  Each program page has an expected heading and an `origin` note saying how
  its URL was verified. A manifest never lists courses or rules. The loader
  rejects unknown fields, duplicates, and URLs outside the allowlist.
- **Fetch policy** (`catalog.policy.FetchLimits`, conservative defaults):
  - HTTPS on port 443 to allowlisted hosts only, and every redirect target is
    re-checked (at most 3 redirects).
  - robots.txt is read per host and per run (RFC 9309). If it is
    unreachable, the host is treated as disallowed.
  - One request at a time, with 2 s between requests to a host, or a longer
    `Crawl-delay`.
  - Timeouts: 10 s to connect, 20 s per read, and 90 s per source.
  - Retries: at most 3 attempts, only for timeouts, connection errors, and
    HTTP 429, 500, 502, 503, and 504, with backoff or a short `Retry-After`.
  - Bodies: uncompressed only, at most 8 MiB, complete as declared.
  - At most 25 sources per command. A source archived in the last 6 hours
    is skipped unless forced. Otherwise it is re-requested conditionally
    (ETag, Last-Modified).
- **Verification before archival.** The response must:
  - have an HTML media type and decode strictly;
  - have exactly one `<h1>` that equals the expected heading (course
    descriptions: ends with `(SUBJ)`);
  - state a catalog edition at the manifest's element ids. Conflicting or
    missing statements fail, and an edition is never inferred from a date;
  - state the expected edition when one is required. A discovered page must
    state the edition of the program page that linked it.
- **Archival is atomic.** A verified page becomes, in one transaction, a
  content-addressed `source_document`, a `source_retrieval`, and an
  `archived` `source_fetch` row. Every other outcome writes only its
  `source_fetch` row (see [database.md](database.md#source-fetch-log-migration-0004)),
  so failures and malformed responses never alter archived or catalog data.
- **Discovery, only when verified.** `discover RETRIEVAL_ID` reads an
  archived program page offline. It lists that page's own links to the
  course descriptions of every subject its main content references (for
  example `/courses-a-z/csc/`), and its main-content link to the general
  education page. URLs are taken from the page, never constructed. Subjects
  without a link are reported instead of guessed. Discovered pages are
  fetched only by explicit `fetch-discovered`, and their log rows cite the
  program page.
- **Tests never use the network.** They use a scripted transport and SYNTHETIC,
  NONAUTHORITATIVE HTML fixtures (`backend/tests/fixtures/catalog/`). An
  optional live check runs only with `ADVISOR_LIVE_CATALOG_TESTS=1`.
- **Known limit: earlier editions.** On 2026-11-07 the live pages stated
  "2026-2027 Edition". The official site keeps earlier editions under
  `/archives/`, which its robots.txt disallows for automated clients. The
  archiver therefore archives only the edition that the live pages state.
  Earlier catalog years stay unavailable (needs review) until an
  official source the policy allows provides them.

#### Candidate extraction (`catalog.extraction`)

`CandidateExtractor` (driven by `python -m academic_advisor.catalog extract
RETRIEVAL_ID | --source KEY [--json]`) reads an archived retrieval through a
read-only unit of work and returns typed candidates. `extract_document` is
the pure core: same bytes and extractor version, same candidates (and the
same `extraction_json` / `fingerprint`).

- **Candidates are not catalog data.** They have no database ids and no
  `verified` state, are never written by this stage, and can always be
  regenerated from the immutable archive. Review, validation, and
  publication are a separate stage. `EXTRACTOR_VERSION` changes whenever the
  output for the same document may change.
- **Source-linked.** Every candidate records its heading path, an XPath-like
  element path anchored at the nearest `id`, and the line and column in the
  archived document (`SourceLocation.locator` fits a citation locator),
  plus the exact text it was read from. Each result names its retrieval,
  URL, SHA-256, stated edition, and source identity. The page must still
  read as the edition it was archived with, or extraction is refused.
- **Explicit doubt.** Every uncertainty or parse warning is a `Flag` with a
  fixed `FlagCode` whose severity is fixed by the code: `note`, `review`
  (a person must resolve the interpretation), or `invalid` (malformed or
  contradictory). Statuses summarize flags: `parsed` (supported structure,
  still pending review), `needs_review`, `malformed`.
- **Course descriptions.** One `CourseCandidate` per course block: code,
  title, units (fixed or range), icon designations, description, labeled
  statements (terms, notes, GE designations, cross-listings), and separate
  prerequisite and corequisite `RequisiteStatement`s. A missing prerequisite
  paragraph is flagged `requisites_not_stated` and never read as "none".
  Duplicate codes are noted when identical and all flagged `invalid` when
  they differ; nothing is chosen silently.
- **Requisite expressions** keep AND/OR trees (`all_of`, `any_of`, course
  leaves with timing and minimum grade, condition leaves, `unparsed`
  segments). The grammar is deliberately small (documented in
  `catalog/extraction/requisites.py`): comma lists, `;`, `either`/`both`,
  `one of`, parentheses, "may be taken concurrently". Mixed and/or without
  punctuation, count selections, "and/or", and words next to a course
  become `unparsed` segments, locally; convention-based readings are
  flagged. Conditions, recommendations, restrictions ("not currently
  enrolled in"), unlinked plain-text codes, and self-references are kept
  and flagged, never turned into course requirements.
- **Requirement pages** (majors, minors, general education) yield sections
  classified by heading (`program`, `admission`, `general_education`,
  `graduation`, `unclassified`), each with requirement group trees that map
  onto `requirement_group`/`requirement_option`: course list tables, areas,
  instruction rows (`choose_count` / `choose_units` over more-indented rows),
  "or" rows (alternatives), "&" rows (combinations), and text-only rows
  (`unstructured`). Instructions without indented members, extra
  conditions, exclusion lists, unit arithmetic that does not add up,
  footnotes on rows, and prose that selects among tables are all flagged.
  Sample plans are ignored.
- **Statements and policies.** Every prose paragraph, list item, and
  footnote becomes a `StatementCandidate` with its kind (unit total, grade,
  GPA, residency, upper-division units, overlap policy, course exclusivity,
  program restriction, other), the cues that classified it, and the
  footnote rows that reference it. A units value is read only when the text
  names one number of units ("6 or 9 units" and "3-6 units" give none). Major/minor/GE sharing statements carry an `OverlapCandidate` (scopes,
  permission, limits) whose permission is filled only by explicit patterns;
  otherwise `overlap_permission_undetermined`. Headings naming years are
  flagged `period_in_heading`.
- **Unavailable sources.** `extract --source KEY` for a source without an
  archived retrieval reports the latest fetch outcome and extracts nothing.
  A requirement page lists, per referenced subject, whether its course
  descriptions are archived for the same edition, and flags the ones that
  are not.

#### Review, validation, and publication (`catalog.publication`)

`CatalogReviewer` and `CatalogPublisher` (driven by `python -m
academic_advisor.catalog review show|approve|needs-review|reject`,
`validate`, `publish`, and `publications`) are the only path by which
catalog facts reach the catalog tables. They always regenerate candidates
from the immutable archive, so text reaches the catalog only from an
official page, through an explicit decision of a named person on exactly
that reading. Nothing is approved automatically, and no language model is
involved.

- **Review items.** Each archived retrieval is cut into items: `document`
  (the page's identity and stated edition; required before anything from
  the page is published), `course:<CODE>` (code, title, units,
  description), `requisites:<CODE>` (the course's prerequisite and
  corequisite rule, or the explicit finding that the course states none),
  `group:<key>` (one top-level requirement table with everything nested in
  it), and `statement:<key>` (prose and footnotes). `review show` prints, per
  item, what approving it publishes and why it cannot be approved.
- **Decisions are explicit and bound to a reading.** `approved` publishes an
  item as `verified`, citing an approved statement that names the reviewer
  and time. `needs_review` publishes it as needs-review data with its source
  text and a pending citation, so the engines report it as unknown:
  unparsed requisites, unstructured requirement groups, and `other`
  constraints. `rejected` publishes nothing. Each decision records the
  extractor version and the candidate's SHA-256; if the extraction changes,
  the decision is stale and must be renewed. The latest decision on an item
  counts, and all decisions stay as history.
- **What can be approved.** An item with a malformed value (`invalid` flag)
  cannot be published. A `review` flag listed in
  `catalog.publication.items.CONFIRMABLE_FLAGS` (for example
  `precedence_by_convention`, `footnote_qualifies`, `rule_statement`) asks a
  person to confirm a complete reading, and approving resolves it. Any other
  review flag (ambiguous precedence, unstructured rows, undetermined sharing
  permission, inconsistent unit arithmetic) means the structure itself is
  uncertain, so the item can only be kept as needs-review or rejected. A
  decision the item cannot support is refused before anything is recorded.
- **Statements.** An approved statement publishes only a structured form:
  a program's stated total units (plus a `min_total_units` constraint), a
  set-wide `min_grade`, `min_gpa` (0.01 to 4.00), `min_residency_units`, or
  `min_upper_division_units` constraint, or a course-sharing overlap policy
  whose permission is explicit and whose two scopes are this page's set and
  exactly one other. An upper-division threshold is approvable only in the
  plain set-wide shape ("At least 12 upper-division units are required for
  the minor."); one qualified by subject, course list, or place of study
  stays needs-review.
  Fail-safe cues refuse approval when a statement is in an admission,
  general education, or graduation section of a program page, has several
  sentences, names specific courses, concerns prerequisites, lacks
  requirement wording, or (for residency) also mentions upper-division
  units. Course-exclusivity, program-restriction, and unclassified prose can
  only be kept as needs-review text or rejected.
- **Validation** (`validate`, and again inside `publish`) checks, across all
  named retrievals and the edition as already published:
  - every page states the target edition (`--edition YYYY-YYYY`) and its
    `document` item is approved, its identity still matches the manifest,
    and no page appears twice;
  - every requirement group of a program's own sections and every rule
    statement has a decision (a partial rule set is never published);
  - every course a requisite or requirement option names is a course version
    of the same edition, published or approved in this publication. An
    approved rule never drops an unresolved alternative; a needs-review
    group that names one is kept as source text instead;
  - course units are within 0 to 30, and units a table states for a course
    agree with the course's own units;
  - keys are unique: one version per course, one requisite rule per course,
    one requirement set per program, unique set and group keys;
  - a program (major or minor) is published only with its requirements.
    Every sharing statement on its page must be decided: an approved one
    becomes a verified overlap policy, an unresolved one stays visibly
    unknown (a pending constraint, so the minor's rules show as needs
    review, and no policy, so double use stays undetermined). A minor whose
    page states no sharing policy is published with a warning.

  Every issue names the retrieval and item and says how to resolve it.
- **Atomic, idempotent publication.** `publish` validates and writes in one
  transaction: the catalog edition (created as published), programs and
  their editions, courses and versions, requisite rules, requirement sets
  with groups, options, constraints, and overlap policies, their citations,
  and a `published` audit record. A record the edition already holds
  identically is reused, so repeating a publication of the same validated
  source version changes nothing and is recorded as `unchanged`. A record
  stored differently is a conflict: published facts are never overwritten
  (keep the published version by rejecting the differing item, or publish
  the change in a later edition). Validation errors write only a `rejected`
  record; a failure while writing rolls everything back and writes only a
  `failed` record. `publications` lists the audit trail.
- **Needs-review groups keep all of their official text**, including table
  rows the extractor could not classify (for example an unreadable "or"
  alternative), in document order, so an ambiguous row is never silently
  dropped from what the engines and the student see.

#### Minor catalogs (`catalog.minors`)

Minors use exactly the pipeline majors use: a reviewed manifest entry, the
archive, review items, and one publication into the same normalized tables
(`program_edition`, `requirement_set`, groups, options, constraints,
`overlap_policy`). There is no minor-specific data path, so another minor
needs only a reviewed manifest entry and reviewed decisions, never code.

- **Resolution (read-only).** `MinorCatalog.status(KEY)` and `statuses()`
  (driven by `python -m academic_advisor.catalog minors [KEY ...] [--edition
  YYYY-YYYY]`) report, without fetching or writing:
  - the source state: `not_listed` (the reviewed manifest names no official
    page; never guessed), `not_retrieved`, `unavailable` (every fetch failed
    or was refused, with the latest outcome), or `archived`;
  - the effective catalog years the archived pages state, each with
    retrieval id, URL, retrieval time, and SHA-256;
  - every published edition with its contract and the approved citation of
    the program edition (exact excerpt, locator, retrieval, reviewer, time);
  - per requested edition: `published`, `archived_not_published` (pending
    review), or `not_archived`, with plain-language guidance.
  A key the manifest or catalog holds as a major is refused.
- **Publication contract** (`domain.minor_support`, pure, so `services` can
  apply it without importing `catalog`):
  - `supported`: published with verified, structured rules (`availability`
    `verified`); selectable, and progress may be reported definitively.
  - `pending_review`: published from a reviewed official page, but some rules
    are needs-review; selectable only with its pending-availability guidance,
    and anything depending on those rules is `undetermined`, never complete
    or incomplete (`definitive_audit` is false).
  - `unavailable`: not published in the edition, or published without any
    requirement rules; not selectable.
  - `major_double_use` is `verified` only when a verified `course_sharing`
    policy of the minor (its own requirement set, or university-wide for
    minors) covers majors or any scope; otherwise `needs_review`, so a course
    that would count toward both stays undetermined. Silence is never read as
    permission or prohibition.
  The minor selector and the major + minor audit must consult this contract;
  the repository alone only checks that a selected edition is published.
- **Sacramento State status (checked 2026-11-07).** The Mathematics minor
  page is in the manifest, and its live page was archived stating
  "2026-2027 Edition". No catalog data is bundled, so until a reviewer
  publishes it into a database the minor reports `archived_not_published`
  and `unavailable` (pending review) there.
  Earlier catalog years are not retrievable (see the `/archives/` limit
  above). Its requirements cannot be fully verified as read today: the two
  options are selected by prose, the unit total is a range (20-24), the
  residency and upper-division rule is combined with a subject restriction
  in one paragraph, two footnotes restrict course combinations, and the page
  states no major/minor sharing policy. In a throwaway copy of the archive,
  publishing it as the review allows (the page identity and the C- minimum
  grade approved, everything else needs-review) produced `pending_review`
  with double use `needs_review`, and repeating it was `unchanged`.

### Repository (`persistence`)

- Typed functions or classes return immutable `domain` objects; SQL is always
  parameterized; transactions are explicit; failures raise typed not-found,
  invalid, or conflict errors.
- Catalog data is scoped by university and catalog edition. Student coursework
  and evidence are keyed by student and course, never by program. The selected
  plan (catalog edition, one major, zero or one minor) is a separate record.
- One SQLite database with versioned migrations that are safe to reapply.
  All pending migrations apply in one transaction with checksummed history.
  A failure leaves the schema unchanged, and databases that are foreign,
  newer, or drifted are refused. Tables, conventions, and the invariants the
  schema enforces are in [database.md](database.md).
- Connections enforce foreign keys and use explicit `transaction()` blocks.
  Tests use the same migrations on in-memory or temporary databases with
  SYNTHETIC data.
- Other components reach the database only through `persistence.Database`
  (`open(path)`, or `from_connection(connection)` in tests). Its `read()` and
  `write()` units of work expose the `catalog`, `provenance`, `students`,
  `plans`, `evidence`, `actions`, `audits`, and `publication` repositories.
  Only `publication` writes catalog facts, and only for the reviewed
  publication workflow. A read unit is
  one consistent snapshot and cannot write. A write unit takes the write lock
  up front and commits all of its writes, or none of them when it raises.
  Every multi-statement repository write is also a savepoint, so a caught
  error leaves no partial change. No caller handles SQL or a connection.
- Lookups: `get_*` raises `NotFoundError`; `find_*` returns None where absence
  is a legitimate state (a missing requisite rule means eligibility is
  unknown); `list_*` returns an empty tuple for a known parent. Records of one
  student are never visible through another student's id. Errors are the
  `domain.errors` families `NotFoundError`, `InvalidInputError`, and
  `ConflictError` (including `DuplicateRecordError`, `ConflictingRecordError`,
  `StaleVersionError`, and `ConfirmationRequiredError`). Infrastructure failures
  raise `DatabaseUnavailableError` or `PersistenceError`.
- Roadmap and chat writes, and confirmed plan changes, must cite an applied
  action request of the same student, channel, kind, and targets. Each request
  authorizes exactly one write, and applying a request requires an unchanged
  progress version. The full list of rules is in
  [database.md](database.md#repositories).
- `catalog.load_requirement_graph(plan)` returns the merged requirement graph
  of a current or proposed plan (major, optional minor, GE, graduation). Each
  course appears once, linked to every requirement group that names it, with
  its prerequisite ancestors, requisite rules, applicable overlap policies,
  and explicit gaps where rules are missing.

### Prerequisite engine (`eligibility`)

- Pure function of (requisite rule tree, student evidence) returning `eligible`,
  `blocked`, or `unknown` with structured reasons and unmet requirements, never
  a bare boolean.
- `unknown` whenever a rule is missing, unparsed, or unverified; `unknown` never
  unlocks a course.
- Never consults the selected program. Documented placement or permission may
  satisfy eligibility but never creates earned credit.

#### Evaluation contract (`eligibility`)

`evaluate_course(catalog, evidence, course_version_id)` and
`evaluate_courses(catalog, evidence, ids=None)` are pure: no database,
network, clock, or plan. A service reads both inputs in one unit of work:
`RequisiteCatalog` (the course versions and requisite rules of exactly one
catalog edition and university, for example
`RequisiteCatalog.for_requirement_graph(graph, university_id=...)`) and
`StudentEvidence.from_record(record, university_id=...)` (active records
only, keyed by course). Equal inputs give equal results.

- **Results.** An `EligibilityResult` has a status, a `ReasonCode`, and a
  message. It names the rule it used: rule id, structure, review status,
  official source text, and citation. `tree` holds every node's outcome
  (`satisfied`, `needs_co_enrollment`, `unknown`, `unsatisfied`). `missing`
  lists the unmet or undetermined parts, with met parts pruned, and
  alternatives kept together. `evidence_used` lists the records on the
  strongest path; an `any_of` prefers a met alternative, then a verified
  one. `notes` lists records considered but not applied, and `diagnostics`
  the catalog problems that affect the course. `evaluate_courses` returns
  each course once, plus `missing_courses`: every unmet required course,
  listed once with all the courses that need it.
- **Rules.** A missing, unparsed, unverified, or malformed rule is
  `unknown`, and its tree is not evaluated. A verified `none` rule is
  `eligible`. In a verified expression, `all_of` takes the worst child and
  `any_of` the best. An unknown part therefore never turns an unmet
  requirement into a met one, and an empty group is never vacuously true.
- **Required courses.** A required course is met by an institutional
  completion, or by transfer or exam credit whose equivalence to that exact
  course is verified, with a grade that meets the minimum. Only the letter
  order is used for grades. A credit/pass grade against a letter minimum,
  a missing grade where a minimum is stated, and a claimed equivalence are
  `unknown`. No course ever stands for another: taking a later course never
  proves an earlier one.
- **Self-reported records.** Self-reported completions, including every
  completion marked on the roadmap or in chat, count. Each use is labeled
  `self_reported` with its origin, and `relies_on_self_reported` reports
  it. `EvidencePolicy.VERIFIED_ONLY` treats such records as `unknown`.
- **Timing** follows the schema. `prior` must be completed beforehand, so
  current (in-progress) enrollment does not meet it. `prior_or_concurrent`
  is also met by current enrollment, and `concurrent` only by current
  enrollment. An earlier completion of a `concurrent` corequisite is
  `unknown`, because no published rule says whether it counts.
- **Co-enrollment.** A same-term requirement that no record meets can be
  met by enrolling in that course in the same term, if that course can
  itself be taken. Such a leaf is `needs_co_enrollment`, and
  `co_enrollment_versions` lists every course to take together. This is
  solved as a greatest fixpoint, so a lecture and lab that require each
  other are taken together, and fail together if either is blocked.
- **Placement, waivers, permissions.** These are never credit. A verified
  placement into the course meets a `placement` condition of its rule. A
  placement code meets one only when the condition states that same code.
  A verified permission or waiver for the course meets a `permission`
  condition. A self-reported one is `unknown`. Where the rule states no
  matching condition, the record is not applied, and the result has a
  `no_matching_condition` note. Class standing and `other` conditions are
  not recorded data, so they are `unknown`.
- **Planned starting courses and experience** never meet anything; the
  results note that they were not applied.
- **Diagnostics** (`CatalogDiagnostic`, never exceptions, for problems in
  the data):
  - **Cycles** across courses' rules (every rule tree given) are found
    with an iterative Tarjan search. A cycle with a requirement to be completed beforehand can
    never be satisfied in any order. It is reported as needing review,
    and each unmet `prior` requirement on it is `unknown`, not blocked. A
    cycle of same-term requisites only is a `corequisite_group` note.
  - **References** that are dangling, mismatched, to another edition, or
    to the course itself are `unknown` leaves.
  - **Malformed rules**, and rules or courses of another edition or
    university, are reported and left out. Malformed rules include an
    expression without nodes, an empty or mislabeled group, a node id
    used twice, a `none` or `unparsed` rule with a tree, a non-letter
    minimum, and nesting deeper than 32 levels.
- **Scope and pathways.** Results belong to the catalog's edition, while
  evidence is keyed by course identity, so it carries across editions.
  Nothing takes a program or plan. A course shared by a major and a minor
  is one result, and `prerequisite_closure(ids)` lists shared
  prerequisites once.

### Audit engine (`audit`)

- Pure function of (requirement groups for major + optional minor + GE +
  electives, earned credit) returning, per course, `counts`, `does_not_count`,
  or `undetermined` with the matched requirements and their provenance, plus
  per-requirement progress.
- `does_not_count` only after major, minor, GE, and elective rules have all been
  evaluated; incomplete rules yield `undetermined`.
- Earned units are never double-counted unless a verified catalog policy allows
  it; an absent policy yields `undetermined`. Independent of eligibility.

#### Audit contract (`audit`)

`audit_degree(catalog, credits)` is pure: no database, network, clock, or
eligibility. A service reads both inputs in one unit of work:
`AuditCatalog.build(graph, university_id=..., course_versions=...,
course_codes=...)` (the plan's merged requirement graph plus how every edition
of `catalog.editions()` describes the credited courses, loaded with
`catalog.find_course_versions`) and `StudentCredits.from_record(record,
university_id=...)`. The result is a `DegreeAudit`; `to_new_run()` turns it
into the stored snapshot (`NewAuditRun`). `ENGINE_VERSION` changes whenever
results for equal inputs may change.

- **Earned credit** is a completed course attempt (self-reported or
  verified; each use is labeled) or transfer/exam credit through the
  equivalent course it states. A claimed equivalence, credit without an
  equivalent, and an unresolved course code never count with certainty.
  In-progress, failed, withdrawn, and retracted records, placement,
  waivers, permissions, starting courses, and experience are not credit.
- **One credit per course.** The best record of a course (usable, then
  highest grade, verified, latest term) is used; repeats and credit recorded
  twice never add units or requirements and stay `undetermined` (whether a
  course may be repeated for credit is not recorded).
- **Matching** is by course identity (credit carries across catalog
  editions), by filters evaluated against the catalog's description in the
  rule's edition (an unstated level or designation is `undetermined`, never
  a mismatch; designations are not published yet), never by subject prefix
  alone. Minimum grades use the letter order (`domain.check_grade`, shared
  with eligibility); CR/P or a missing grade against a minimum is
  `undetermined`.
- **Allocation.** Rules are processed major, general education, graduation,
  and the optional minor last, each in document order: credit goes to the
  degree requirements first, and a minor uses only credit they leave unused
  or credit a verified policy lets it share (results are still reported
  major, minor, general education, graduation). Each credit has one primary
  use. `all_of`
  fills every option and subgroup; a choice takes the least-contested unused
  credit, then completable alternatives (trial allocations are undone), then
  credit used elsewhere where a verified policy permits sharing, then partial
  progress. A second use is decided only by verified `course_sharing`
  policies covering both requirement sets (`audit.policies`): none, pending,
  or conflicting policies, or two groups of the same set, leave it
  `undetermined`; `prohibited` refuses it; `limited` limits are enforced
  (a minimum of unshared units is not evaluated, so it stays undetermined).
  Verified unit caps are enforced.
- **Requirements** are `satisfied` only by certain uses, `undetermined` when
  possible uses could complete them or the rule (or an ancestor, or a
  constraint on it or its set) is pending review, unstructured, or
  malformed, else `partially_satisfied` / `not_satisfied`. A set or source
  whose rules are not fully verified is `undetermined`. Minimum GPA is never
  decided (grade points are not published data). Unit thresholds report
  certain and possible units.
- **Courses** (the green/orange basis): `counts` with a certain use;
  `undetermined` when the credit is uncertain, a needed requirement might use
  it, no major is selected, any body of rules is missing or not fully
  verified, or the graduation rules state a verified total-unit minimum (it
  may count as elective units, which no rule confirms course by course);
  only otherwise `does_not_count`, with the reason (grade below minimum, unit
  cap, requirement already met, excluded, no matching rule).
- **Units are never double counted.** Per-scope units count a shared course
  in each scope; `AuditTotals.distinct_units` counts every course once, so
  selecting a minor never adds earned units. Per-scope results
  (`DegreeAudit.sources`) are what the combined major + minor audit reports
  separately.

#### Combined plans (`audit.plan_check`, `audit.progress`)

A combined plan is one major plus zero or one minor, each with its own
effective catalog edition, plus the general education and graduation rules
of the student's catalog year. Both functions are pure.

- **`check_plan(graph)`** decides whether a plan may be selected, from the
  plan's merged requirement graph only, and returns a `PlanCheck`: the
  minor's publication contract (`domain.minor_support`), the
  program-combination decision, a course-sharing decision for the minor
  against every other body of rules with requirement groups, and
  `PlanIssue`s with a stable `code`, a `severity`, the programs and policy
  ids involved, and their citations.
  - `blocking` (`conflicts`, `can_apply` is false): a minor without a major
    (`major_required`), a minor not published with requirement rules
    (`minor_unavailable`), or a combination that the verified
    `program_combination` policies covering this major and minor agree is
    prohibited (`combination_prohibited`). A policy covers the pair through
    its requirement set, or university-wide for its kind of program in the
    program's catalog edition, and matches the counterpart scope and, if
    stated, the counterpart program.
  - `needs_review` (`unresolved`; the plan may still be applied): a minor
    whose rules are pending review, no combination policy, a pending one,
    or verified ones that disagree (`combination_undetermined`, never
    allowed or refused by assumption), double use that no verified policy
    decides (`double_use_undetermined`, decided by `sharing_decision`
    exactly as the audit does), and a minor from another catalog year than
    the major's (`catalog_editions_differ`; catalog-rights policies are not
    recorded).
  - `note`: decided by verified policies (`combination_allowed`,
    `double_use_allowed` / `limited` / `prohibited`).
- **`plan_progress(audit)`** reports `ScopeProgress` for the major, the
  minor (None without one), general education, and graduation: status,
  `definitive` only when that body of rules is verified (otherwise shown as
  needs review), top-level requirements with results and citations, the
  distinct courses certainly counting there and their units, and those
  shared with another scope. `OverallProgress` keeps requirement coverage
  apart from earned units: `distinct_units` counts each course once (with a
  verified graduation total as `required_x100`), while
  `requirement_units_x100` and `requirement_uses` count a shared course once
  per scope and per use. `shared` lists courses that count, or might count,
  in two or more scopes, and why a second use is or is not certain.

### Roadmap graph (`roadmap`)

`build_roadmap(graph, audit, evidence, course_versions=...)` is pure and
assembles the single graph that the rectangle and circle views both render
for a plan. Its inputs come from one read: the plan's merged requirement
graph, its `DegreeAudit`, `StudentEvidence` of the same student and progress
version (a mismatch is refused), and descriptions of credited courses
outside the graph (titles and units only).

- **Nodes** are every distinct course that a requirement names in a course
  option, every course with earned credit, and every prerequisite ancestor
  their valid requisite rules reach, each once. A node keeps all its
  `RequirementLink`s (scope, set, group, option, group title, rule kind,
  `alternative` when a choice or text-only rule lies between the course and
  its top-level requirement, `listed`, `excluded`, how the student's credit
  is used there, review status, citation, the requirement's result), so a
  course shared by the major and the minor is one node linked to both.
  Completed coursework that no requirement names stays a node with no
  pathway: adding or removing a program never hides recorded work.
- **Edges** go from a required course to the course whose rule names it,
  only from rules whose structure is valid (verified or pending, with the
  rule's review status). Each keeps the rule id, citation, timing, minimum
  grade, the `all_of`/`any_of` groups around the leaf from the root down
  (`RuleGroup`: node id, kind, and `size`, the group's number of parts
  including conditions and other parts that draw no edge; `alternative` for
  an `any_of`), the student's current outcome for that leaf, and
  `in_cycle`. Views rebuild each rule's AND/OR tree from these paths, and
  `size` lets them say "one of 2" when the other alternative is a
  placement even for a rule pending review (which has no evaluated tree).
  Cycles and other data problems are in `diagnostics`; nothing loops.
- **Statuses** (`DisplayStatus`, each with a text label and a color hint):
  a completed course is `counts` (green), `not_applicable` (orange, only on
  an audit `does_not_count`), or `needs_review`; any other course is
  `available` (yellow), `locked` (red), or `needs_review` from eligibility,
  which is evaluated once per course and never depends on the plan.
  `needs_review` is a neutral state labeled "Needs verification", never one
  of the four colors; `CourseNode.label` says what needs verification
  (whether a completed course counts, or whether a course's prerequisites
  are met). A course's description in the student's catalog year is
  preferred, then the major's edition, then the minor's, and eligibility is
  evaluated within that edition (`RoadmapRequisites` owns this choice, so
  hypothetical evaluations apply exactly the same rules). Each node keeps
  its full `eligibility_result`, so a locked course can show what is
  missing. Completed coursework the plan's data does not describe has no
  eligibility result; its status comes from the audit alone.
- **Pathways.** `pathways` lists the scopes whose requirements name or use a
  course and `supports` the scopes it only serves as a prerequisite
  ancestor; `shared` means both the major and the minor. `view(filter)`
  (`all`, `major`, `minor`, `shared`, `general_education`, `graduation`)
  returns the members, their prerequisite ancestors outside the pathway
  (always kept visible), every other course, and the edges among visible
  courses. A view changes emphasis only; the graph is never altered.
- **Outstanding courses** (`outstanding(filter)`) are courses not completed
  that a needed requirement names while it is unmet. An alternative stops
  being outstanding once its requirement is met through another course
  (`RequirementLink.needed` is false then).
- **Transitions and records** are decided purely from one read of a plan
  (`TransitionContext`): `roadmap.transitions` marks and reverses
  completions (below), and `roadmap.records` decides the two other records
  a node offers, a planned starting course (`decide_starting_course`) and
  self-reported placement, waiver, or permission evidence
  (`decide_eligibility_evidence`, which asks the eligibility engine whether
  the course's own published rule would apply the record).

### Application services (`services`)

- One typed course-status command service,
  `services.course_commands.CourseCommandService`, serves both node clicks
  and chat: side-effect-free preview, short-lived one-time confirmation
  token, then a validated, idempotent, transactional commit that returns a
  fresh snapshot.
- Completing a `blocked` course is rejected with the unmet prerequisites.
  Reversing a completion discloses dependent effects and needs explicit consent.
- Plan changes are atomic setting updates followed by recomputation; they never
  modify coursework.
- Every service evaluates a plan through one pipeline,
  `services.evaluation` (`current_plan`, `evaluate_plan` → `PlanEvaluation`
  with its audit and roadmap), so statuses are always derived from the
  current plan, catalog data, and record, and two services never disagree.

#### Degree plan (`services.degree_plan`)

`DegreePlanService` owns the degree audit, combined major + minor plans, and
plan changes after onboarding. Every method is one unit of work.

- `get_audit(student_id)` reads the plan, its requirement graph, the
  academic record, and the credited courses' catalog descriptions in one
  snapshot and runs `audit_degree`.
- `get_combined_plan(student_id)` returns a `CombinedPlanSnapshot` from one
  snapshot: the `CombinedPlan` identity (university, catalog year, major and
  optional minor with their effective catalog editions), its `PlanCheck`,
  the audit, `PlanProgress`, the `RoadmapGraph`, and the `progress_version`.
  A conflict of the current plan (for example a minor selected during
  onboarding that is not published with rules) is reported there.
- `list_minor_options(student_id)` lists the minors of the student's catalog
  year with their publication contract and the check of the current plan
  with each one; `selectable` is false for unavailable or prohibited ones,
  which are shown, never hidden.
- `preview_plan_change(student_id, change)` takes `ChangeMajor`,
  `ChangeCatalogYear`, `AddMinor`, `ChangeMinor`, or `RemoveMinor` and
  evaluates the current and proposed plan side by side, writing nothing:
  per-course applicability changes, both plan identities, checks, and
  progress, the top-level requirements added and removed
  (`uncovered_requirements` are the added ones not yet met),
  `shared_credits`, `conflicts`, `unresolved` policy questions, `can_apply`,
  preserved record counts, notices, and the `progress_version` to confirm.
  Commands that do not fit the plan raise: a program of another kind or
  university (`program_kind_mismatch`, `program_other_university`), an
  unpublished edition, a second minor (`minor_limit_reached`), changing
  without a minor (`minor_not_selected`), or a `replaces` /
  `program_edition_id` guard naming a minor that is no longer selected
  (`minor_selection_changed`). One minor at most is supported; the minor
  commands name the minor they act on so more can be supported later.
- `apply_plan_change(student_id, change, expected_progress_version=...)` is
  one transaction: stale-version check, refusal of a plan with a blocking
  conflict (`PlanConflictError`, a `ConflictError` whose `code` is the first
  conflict and whose `issues` list all of them), the plan or selection row
  and its `plan_change` history entry (origin `plan_settings`), the
  re-evaluated audit and its immutable snapshot, and the new check,
  progress, and roadmap graph in the outcome. Any failure rolls all of it
  back. Selecting the current value, or removing a minor that is not
  selected, changes and stores nothing. Changing the major or catalog year
  keeps the minor and checks the combination again; removing the minor is
  always possible and resolves every minor conflict.
- **Idempotent confirmation.** `apply_plan_change(...,
  idempotency_key=KEY)` (the HTTP API always passes one) also records the
  student's confirmation: one `plan_settings` action request with exactly
  the targets of the plan write, created and decided `applied` in the same
  transaction and cited by the `plan_change` row (request schema
  `plan_change/1`, see [database.md](database.md#student-records-migration-0002)).
  The same change confirmed again with the same key and progress version
  returns the first outcome (`replayed`, no snapshot, nothing written),
  before the stale-version check, so a retried or duplicated confirmation
  never applies twice; the same key with another change or version is
  refused (`idempotency_key_reused`). A change that writes nothing stores
  no request. Without a key the behavior is unchanged (no request).
  `list_plan_changes` returns the history, oldest first.
- **Chat confirmations.** `apply_plan_change(..., source=PlanChangeChannel.CHAT)`
  is the same use case, confirmed in the advisor pane: only `AddMinor`,
  `ChangeMinor`, and `RemoveMinor` (`chat_plan_change_not_allowed`), always
  with an idempotency key (`idempotency_key_required`). Its action request is
  stored in the `chat` channel, proposed by the assistant that interpreted
  the request, and the history entry has origin `chat`. A key used from
  one source cannot replay a confirmation of the other
  (`idempotency_key_reused`).
- Only `student_plan`, `student_program_selection`, `plan_change`, and the
  audit snapshot tables are written (and `progress_version` advances).
  Coursework, credit, placement, starting courses, experience, and
  onboarding answers are never written, so a plan change only changes what
  the history counts toward, and every change can be reversed by another.
  The selected roadmap view (rectangle or circle) and pathway filter are
  presentation state of the client over the same graph; no plan change
  touches them. Chat-confirmed plan changes cite an applied `chat` action
  request.

#### Course state transitions (`services.course_transitions`)

`CourseTransitionService` is the one backend use case that changes a
course's completion in the planner. A click, a tap, or a key press on a node
(channel `roadmap`) and a confirmed chat request (channel `chat`) become the
same typed command, `MarkCourseCompleted(course_id, grade=, term=,
with_corequisites=)` or `ReverseCourseCompletion(course_id,
reset_dependents=)`, and reach the same deterministic rules in the pure
module `roadmap.transitions`; the channel only labels the records' origin.
No other module creates `mark_course_completed` or
`reverse_course_completion` requests or writes planner completions
(`tests/test_services_course_transitions.py` checks this statically), so no
backend path can mark a locked course completed. The HTTP API and the
assistant reach these transitions only through the confirmation workflow of
`services.course_commands` (below), which decides and writes them with this
package's engine functions (`load_transition_state`, `decide_transition`,
`preview_status_changes`, `execute_transition`, `authorize_writes`) inside
its own transaction; `apply` is the engine's direct application of an
already confirmed transition and is not exposed to clients.

What each status allows (`TransitionCode` values in code font):

| Status (display)                                                      | Mark completed                                                         | Reverse completion                                                                     |
| --------------------------------------------------------------------- | ---------------------------------------------------------------------- | -------------------------------------------------------------------------------------- |
| `available` (yellow)                                                  | Allowed: one self-reported completion with the optional grade and term | `not_completed`                                                                        |
| `locked` (red)                                                        | Refused, `course_locked`, with the unmet prerequisites                 | `not_completed`                                                                        |
| `needs_review`, not completed ("Needs verification")                  | Refused, `eligibility_unknown`: unknown never unlocks a course         | `not_completed`                                                                        |
| `counts` (green), `not_applicable` (orange), `needs_review` completed | `already_completed`                                                    | Allowed for self-reported completions; `verified_record` and `external_credit` refused |

- **Marking** records one `self_reported` completed attempt per course,
  never verified and never transfer or exam credit. A course that is
  available only together with same-term corequisites (the eligibility
  engine's co-enrollment) is marked only together with exactly those
  courses (`corequisites_required`, then `with_corequisites`); the grade
  applies to the selected course only. Also refused: a course not on the
  roadmap (`course_not_on_roadmap`), one recorded as in progress
  (`course_in_progress`), and one with a record for the same term
  (`term_already_recorded`); those records are corrected in the academic
  history form. Placement, waivers, and permissions can make a course
  available but never become a completion. Without a grade, courses whose
  rules require a minimum grade in it stay "Needs verification", and the
  decision says so.
- **Reversal** retracts the course's self-reported completion records
  (retracted rows stay as history; the course can be marked again).
  Verified records and transfer or exam credit can be changed only in the
  forms. A *planner claim* is a completion that rests on self-reported
  coursework here with no verified record. The planner claims whose
  prerequisite support the reversal removes are its *dependents*: without
  the reversed completions, their requisite rule is met less well (in the
  engine's order unsatisfied < unknown < needs co-enrollment < satisfied),
  or their rule names a reversed course as a same-term corequisite. The
  search repeats over the dependents' dependents until nothing changes.
  The conservative choice: dependents are never reset silently. The
  reversal is refused (`dependents_require_confirmation`) until the command
  names exactly that set in `reset_dependents`; a different set is refused
  (`dependents_changed`) and must be previewed and confirmed again. A
  dependent that also has transfer or exam credit cannot be reset from the
  planner (`dependent_not_reversible`). Verified and transfer or exam
  completions downstream do not rest on self-reported prerequisites: they
  are kept and disclosed (`kept`). Completions that were already
  unsupported before (for example history entered without its
  prerequisites) are not made dependents and are never rewritten.
- **Methods** (one unit of work each): `list_courses` (every roadmap course
  with its status, color, text label, what its completion rests on, and the
  interactions it offers), `get_course` (both transitions decided in full:
  for a locked course what is missing, for a completion which courses would
  be reset), `preview` (decision plus every status change, computed on a
  hypothetical record through the same pipeline; writes nothing; refused
  transitions are explained, not raised), and `apply`.
- **`apply(student_id, command, expected_progress_version=, channel=)`** is
  one transaction: stale-version check (`StaleVersionError`), the decision
  made again on fresh data (so newly published rules count), refusal before
  any write (`CourseTransitionRefusedError`, or
  `CourseTransitionConfirmationError`, a `ConfirmationRequiredError`, when
  further changes need confirmation; both carry the decision), one applied
  `action_request` per record written (all decided before the first write,
  linked by a shared transition id; no free text), the self-reported writes
  or retractions, re-evaluation, a consistency check of the result against
  the decision (`TransitionConsistencyError` on any violation), and an
  audit snapshot. Any failure rolls all of it back. The outcome holds the
  records written, the request ids, every status change, the new progress
  version, the audit and its snapshot, progress, and the rebuilt roadmap.
- **Re-evaluation, never rewriting.** Statuses are derived on every read.
  A major, minor, or catalog-year change (`DegreePlanService`) or newly
  published catalog data changes what the next read shows, never a record:
  a completion stays recorded even when the current catalog's
  prerequisites for it are not met (its eligibility is shown, and its
  color still comes from the audit), and dependents are decided under the
  current rules. A plan change advances the progress version, so an
  earlier preview is refused as stale.

##### Self-reported planning data versus official transcripts

The planner is a planning tool, not a transcript. Everything a student
marks in it (or confirms in chat) is stored as `self_reported`, labeled
with its origin (`roadmap` or `chat`) and the confirmed action request,
and shown as "Self-reported: not verified against an official transcript"
(`CompletionBasis`). Self-reported completions count for eligibility and
the audit by default, so the plan is useful before documents are checked,
and every use stays labeled (`EvidencePolicy.VERIFIED_ONLY` evaluates
without them). A record is `verified` only with a stated verification
source and time, entered through the forms; the planner and chat can never
create, verify, or retract one, and never create transfer or exam credit.
The university's official transcript and degree audit remain
authoritative: where they differ from the planner, the official records
win, and the student corrects the planner's records.

#### Course commands (`services.course_commands`)

`CourseCommandService` is the one course-status command service for both
entry paths: a click, tap, or key press on a roadmap node (source `node`,
stored as channel `roadmap`) and a chat request (source `chat`). The HTTP
API and the assistant change a student's course records only through it,
so every node, whichever major, minor, or shared pathway it belongs to, and
every chat request reaches the same validated path. Each method is one unit
of work.

- **Commands.** `CourseCommand(operation, course, ...)`, checked on
  creation, with a `CourseOperation`: `mark_completed` (optional `grade` and
  `term`), `reverse_completion`, `record_planned` (the planned starting
  course of the course's subject), or `attach_placement_evidence`
  (`evidence_kind` placement by default, or a prerequisite waiver or an
  enrollment permission, an optional `placement_code` as stated on the
  student's documentation, and an optional `term`). An option that does not
  belong to the operation is refused (`option_not_allowed`). The course is
  a `CourseReference`: an official `course_id` (from a node), a `code`
  (loose spellings such as `csc15` are accepted), and/or a `title`, as a
  person or the local model stated them. A command carries no catalog fact,
  status, eligibility, or verification, only the student's own claim, and
  each operation records one exact `ClaimType`: `self_reported_completion`,
  `completion_retraction`, `planned_starting_course`,
  `self_reported_placement`, `self_reported_prerequisite_waiver`, or
  `self_reported_enrollment_permission`.
- **Actors and permissions.** An `Actor` is the student
  (`Actor.student(id)`) or the local assistant working in that student's
  chat (`Actor.assistant(id)`); there is no other role. An actor acts only
  for its own student, and another student's records and tokens are
  reported as not found. The assistant proposes only in chat
  (`assistant_only_in_chat`) and never confirms
  (`student_confirmation_required`). A proposal is confirmed or cancelled
  through the source it was previewed from (`confirmation_source_mismatch`).
- **Resolution.** References are looked up only in published data. An id
  must be a course of the plan's university (unknown: `NotFoundError`;
  another university: `course_other_university`), a code is unique at the
  university, and a title is compared with the titles that the plan's
  catalog editions publish, ignoring case, spacing, and punctuation.
  References reaching the same course id are equivalent (a loose code
  spelling, or a course renamed between editions). A `CourseResolution` is
  `resolved`, `ambiguous` (several courses share the title), `mismatch` (the
  id, code, and title given name different courses), or `not_found` (with
  courses of similar titles as suggestions). Only a resolved reference is
  decided; the others return `candidates` to ask the student, never a
  guess, and their messages never repeat typed text.
- **`preview(student_id, command, actor=, source=, expected_progress_version=None)`**
  decides the command with the pure rules on current data, identically for
  both sources, and evaluates every status change on a hypothetical record
  through the shared pipeline. It writes no academic record and never
  changes the progress version. The optional `expected_progress_version` is
  the version of the roadmap the request came from; another current version
  raises `StaleVersionError` so the client refreshes first. A refused
  command is explained (for a locked course, its unmet prerequisites) and
  gets no token. A change that can be made (verdict `allowed`, or
  `confirmation_required` when it also changes other courses) is stored as a
  `proposed` action request: the structured change (schema
  `course_command/1`, see [database.md](database.md#student-records-migration-0002)),
  the preview's codes and status changes, the progress version, an expiry
  (10 minutes by default; the service accepts 1 minute to 1 hour), and the
  SHA-256 digest of a one-time token. The token (32 random bytes, URL-safe)
  is returned once in a `Confirmation` and is never stored, logged, or shown
  in `repr`. `CommandDecision.changes` itemizes every record the change
  would write, and `consent` names the other courses it touches (same-term
  corequisites marked together, or dependent completions reset together).
- **`confirm(student_id, actor=, source=, token=, idempotency_key=, expected_progress_version=, consent=)`**
  is one transaction. In order: the student, not the assistant, confirms
  through the preview's source; the token belongs to a course-command
  proposal of this student (`confirmation_not_found`); the previewed
  progress version is named (`confirmation_version_mismatch`); `consent`
  names exactly the other courses the change touches
  (`CascadeConsentError`, `cascade_consent_required` or
  `cascade_consent_mismatch`; the token stays usable); an idempotency key
  already used for this confirmation replays its outcome without writing
  (`replayed`), and one used for another confirmation is refused
  (`idempotency_key_reused`); the proposal is still `proposed`
  (`ConfirmationClosedError`: `confirmation_already_used`,
  `confirmation_cancelled`, `confirmation_expired`, or
  `confirmation_rejected`); it has not expired; the progress version has not
  changed (`StaleVersionError`, for example after another confirmation or a
  plan change); and the command, rebuilt from the stored proposal (never from
  the confirming request) and decided again on current data, writes exactly
  the previewed records and changes exactly the previewed statuses
  (`PreviewOutdatedError`, `preview_outdated`, for example after new catalog
  rules are published). Only then is the proposal applied and every record
  written with its own applied action request (linked to the proposal, keyed
  by a digest of the idempotency key); the plan is evaluated again and
  checked (`TransitionConsistencyError` rolls everything back) and its audit
  stored as a snapshot. An expired, stale, or outdated confirmation records
  the proposal's final decision (`expired`, or `rejected` with
  `stale_progress_version` or `preview_outdated`) and writes nothing else.
  A failure inside the transaction leaves the proposal `proposed`, so the
  same confirmation can be retried with the same key.
- **`CommandOutcome`** holds the records written (completions, retractions,
  the planned start, or the evidence), the proposal and per-record request
  ids, every status change, the new progress version, the audit and its
  stored snapshot, progress, the rebuilt combined roadmap, and every
  course's `CourseState` (status, label, what its completion rests on, and
  the interactions it now offers). A replay returns the records of the
  first confirmation and the current state, without status changes or a
  new snapshot.
- **`cancel(student_id, actor=, source=, token=)`** records that the student
  declined (`cancelled`, or `expired` past the expiry). Cancelling again
  changes nothing; an applied change cannot be cancelled (reverse it).

What each operation allows, decided purely and the same for both sources:

- `mark_completed` and `reverse_completion`: the transition rules above. A
  locked course is refused (`course_locked`) with its unmet prerequisites.
  A reversal that other completions rely on lists them, and the
  confirmation must consent to exactly that set.
- `record_planned`: any course on the roadmap, also one that is locked or
  needs verification (the notices say what is missing; a plan unlocks
  nothing). It replaces the subject's previous planned start, which the
  preview names, and changes no status. Refused: `already_completed`,
  `already_planned`, `course_not_on_roadmap`, `not_in_catalog`.
- `attach_placement_evidence`: allowed only when the eligibility engine
  would apply the record to a matching `placement` or `permission` condition
  of the course's own published rule. It is never credit, and a
  self-reported record makes that condition "Needs verification" until it
  is verified in the forms. Refused: `evidence_not_applicable` (no matching
  condition, no requisites, or no verified rule), `evidence_already_recorded`,
  `already_completed`, `course_not_on_roadmap`, `not_in_catalog`.

**Several courses in one chat request.** `preview_batch(student_id,
commands, actor=, source=, expected_progress_version=None)` (one to five
commands), `confirm_batch(...)` (the same arguments as `confirm`), and
`cancel_batch(...)` treat a request such as "I completed CSC 15 and MATH 30"
as one change, with the same decisions, tokens, and checks:

- Every course is resolved and decided exactly as its node would decide it
  on the roadmap as shown (`BatchItem.decision`), so a locked course is
  `refused` even when another course of the same request would unlock it;
  ask about it again after confirming. A reference that names no single
  course is `unresolved` (with candidates), a course named twice is a
  `duplicate`, and a course already written by an earlier change (a same-term
  corequisite) is `covered`. The changes that can be made are decided again
  in request order on the record as it would be after the earlier ones
  (`hypothetical_state`); one whose result would differ (for example a
  second planned start of one subject) is `dependent` and left out. Only
  `ready` changes are applied.
- Each ready change is stored as its own `proposed` request (schema
  `course_command_batch/1`: the `course_command/1` fields plus its position
  in the batch) with the idempotency key `batch-<id>-<n>`; the first holds
  the token's digest and the combined status changes. A batch token is never
  accepted by the single `confirm` or `cancel`, and the reverse
  (`confirmation_not_found`).
- `confirm_batch` checks the source, the version, the union of the changes'
  consents, the idempotency key (shared with single confirmations: a key
  used for one confirmation cannot confirm another), the decision, the
  expiry, and the progress version for the request as a whole; it then
  rehearses every change in order without writing and requires each one and
  the combined effect to reproduce the preview (else every proposal of the
  request is closed as `preview_outdated`), and only then applies them in
  order in the same transaction, each record with its own applied request
  linked to its proposal and the batch's first proposal. Any failure rolls
  the whole request back and leaves it usable; the same key replays it.

Planned starts and evidence recorded here are planner data like
completions: self-reported, labeled with their origin and the confirmed
action request, and described by generated text, never typed text; they
are corrected or removed in the academic history forms. Only this service
issues confirmation tokens and writes roadmap or chat starting courses and
placement evidence (`tests/test_services_course_commands.py` checks this
statically), and completions are still written only by the
`course_transitions` engine it calls. Proposals that are never confirmed
or cancelled stay `proposed` and can no longer be applied once expired.

#### Onboarding (`services.onboarding`)

`OnboardingService` collects the starting point before the first
personalized roadmap and handles later edits. Commands are immutable and
checked on creation. Each method is one unit of work and returns a fresh
`OnboardingSnapshot`: the lifecycle state, every question with its effective
answer, and the normalized `StudentAcademicProfile`.

- States: `no_profile` → `draft` → `complete`, plus `editing` and
  `not_started`. A draft is the initial session: `save_and_exit` keeps every
  answer, and `start_or_resume` reopens at the last step. `editing` is an edit
  session that re-enters a completed profile without redoing onboarding.
  `not_started` is a profile created outside onboarding. Writes need an open
  session.
- Questions, in order: catalog year and major (required), minor (optional),
  a starting course per subject (optional), and academic history (required).
  `none` and `unsure` are complete answers to the minor, starting-course, and
  history questions. Saved data answers a question first; stored answers
  supply only `none` and `unsure`. `complete` fails with
  `onboarding_incomplete`, which names the missing questions.
- Starting-course examples are input suggestions only: CSC 10/15/20 and MATH
  12/29/30/31 by default, configurable. Each is offered only when the
  student's selected published catalog edition lists it. A starting course
  is a plan, never a completion, credit, or eligibility.
- Each item keeps its classification: planned, self-reported completed,
  institution-verified completed, attempt not completed, transfer or exam
  credit, placement or permission, and experience only. Transfer and exam
  credit records an equivalence only as the student states it (`claimed`, or
  `verified` with documentation). Placement and permission are never credit.
  Codes the selected edition does not list are refused
  (`course_not_in_catalog`). On request, coursework may instead be kept as an
  unresolved, self-reported claim.
- Duplicates and contradictions raise `DuplicateRecordError` or
  `ConflictingRecordError`; nothing is overwritten. An edit (`replaces`)
  retracts and records in one transaction. Items that need review become
  profile issues and are never fixed by guessing: unresolved codes, a planned
  course already reported, credit reported twice, and a starting course outside
  the plan's catalog edition.
- Plan answers write `plan_change` history with origin `onboarding` and never
  touch academic history. A minor can be added or removed later in an edit
  session. A plan answer that leaves a selected minor blocked by the plan
  check of plan changes (`audit.check_plan`: no major yet, no published
  requirements, or a verified program restriction with the major) is refused
  with `PlanConflictError` (409 with `plan_issues`) and writes nothing; a plan
  without a minor is never refused for it, and `none` / `unsure` always remove
  the minor.
- `list_profiles()` lists every local profile (state and `roadmap_ready`),
  so a returning student continues with the plan saved in the backend
  instead of onboarding again.

#### Catalog queries and the roadmap snapshot

- **`services.catalog_queries.CatalogQueryService`** (read-only) returns
  universities with their published catalog editions, one edition with the
  citation that names it, the programs of an edition with the completeness
  of their rules (`RequirementsAvailability` plus a plain-language reason)
  and, for minors, the `domain.minor_support` contract, one program with its
  requirement set, the published policies that concern it, and every
  citation they reference, the courses an edition describes (by subject and
  number), one course with its requisite rule, and a course's prerequisite
  map. Only published editions are visible; any other is not found
  (`catalog_edition_not_published`), so unreviewed data never reaches a
  client as catalog fact. A course's `RequisiteState` is `no_requisites`,
  `verified`, `needs_review`, `unparsed`, `invalid`, or `missing` (a missing
  rule is never "no prerequisites"), with a reason. The prerequisite map is
  the published structure only (each course once, nearest first, every
  course leaf with its AND/OR groups, timing, minimum grade, unresolved
  references, and cycles); it is read with the eligibility component's own
  `RequisiteCatalog` checks, so it never disagrees with the engine about
  which rules are usable, and it evaluates no student.
- **`services.roadmap_view.RoadmapViewService.get_roadmap`** returns, from
  one read and one `progress_version`, the plan identity, its check,
  separate major / minor / general education / graduation / overall
  progress, the combined graph, every course's `CourseState` (status, label,
  completion basis, offered interactions), and one `PathwayView` per
  `RoadmapFilter`. Both roadmap views render this payload.
- **`services.runtime.ServiceRuntime`** is what an entry point holds: it
  opens the configured database on first use (a failed open is retried on
  the next use, so migrating while the API runs needs no restart) and builds
  every service once (`ApplicationServices`). Database failures surface as
  `PersistenceError`, which `classify_failure` turns into a stable
  `FailureKind` with a message free of paths and SQL; `readiness()` never
  raises for them.
- **`services.vocabulary`** re-exports the engines' enumerations (status,
  reason, and issue codes) and nothing else, so the API can document them
  without reaching an engine (`tests/test_services_vocabulary.py`).

### HTTP API (`api`)

`academic_advisor.api.app:create_app(settings=None, *, runtime=None)` builds
the one ASGI application: routers in `api/routes/`, Pydantic schemas in
`api/schemas/`, one error format in `api/errors.py`. Handlers validate input,
call one service method, and convert its read model; they contain no SQL and
no academic rules (`tests/test_api_openapi.py` checks routes for SQL and for
imports of persistence or the engines).

- **Versioned and typed.** Everything is under `/api/v1` (plus the discovery
  document at `/`), documented by OpenAPI (`/openapi.json`, UI at `/docs`).
  Response models declare exactly the fields a client gets, read from the
  services' read models by attribute, without defaults (a missing field
  fails loudly); request models forbid unknown fields and take ids and
  versions as strict integers. Codes are documented as enumerations.
- **Endpoints** (paths below `/api/v1`):

  | Area | Endpoints |
  | ---- | --------- |
  | System | `GET /health` (liveness, unchanged contract), `GET /health/ready` (database and catalog readiness), `GET /health/assistant?refresh=` (whether the optional local AI advisor can be used; always 200) |
  | Catalog | `GET /universities`, `/universities/{id}`, `/catalogs/{id}`, `/catalogs/{id}/programs?kind=`, `/programs/{id}`, `/catalogs/{id}/courses?subject=`, `/catalogs/{id}/courses/{course_id}`, `.../{course_id}/prerequisites` |
  | Provenance | `GET /citations/{id}`, `GET /citations?id=&id=` |
  | Profiles | `GET /students`, `POST /students`, `GET /students/{id}` |
  | Onboarding | under `/students/{id}/onboarding`: `POST session`, `PUT step`, `POST complete`, `POST save-and-exit`, `PUT catalog-year`, `PUT major`, `PUT minor`, `GET programs?role=`, `GET starting-points`, `PUT starting-points/{subject}`, `POST history/coursework`, `POST history/external-credits`, `POST history/placements`, `POST history/experiences`, `DELETE history/{kind}/{record_id}`, `PUT history/note`, `PUT history/answer` |
  | Plan | under `/students/{id}/plan`: `GET` (identity, check, progress), `GET minor-options`, `GET history`, `POST changes/preview`, `POST changes/confirm` |
  | Roadmap | `GET /students/{id}/roadmap`, `GET /students/{id}/courses/{course_id}` |
  | Audit | `GET /students/{id}/audit`, `GET /students/{id}/audit/history` |
  | Course commands | under `/students/{id}/course-commands`: `POST preview`, `POST confirm`, `POST cancel`; several courses of one chat request: `POST batch/preview`, `POST batch/confirm`, `POST batch/cancel` |
  | Evidence | `GET /students/{id}/evidence?q=&limit=` (cited catalog text; read-only) |
  | Advisor | `POST /students/{id}/advisor/messages` (explanation or uncommitted proposal; read-only) |

- **One change workflow.** Every change is previewed first (nothing
  academic is written) and then confirmed with the preview's
  `progress_version` (optimistic concurrency: anything that changed in
  between is refused as `stale_progress_version`) and a client-chosen
  `idempotency_key` (the same confirmation again replays its first outcome,
  `replayed: true`, so a retry or a duplicated chat confirmation never
  applies twice). Course changes (`course-commands`) go through
  `CourseCommandService` with a one-time token; there is no direct write
  endpoint. A single preview is made as the student (`Actor.student`), for
  both sources (`node` and `chat`); a chat request's `batch/preview` is
  recorded as proposed by the assistant (`Actor.assistant`), and every
  confirmation and cancellation is the student's. Plan changes (major,
  catalog year, optional minor) go through
  `DegreePlanService.preview_plan_change` and the idempotent
  `apply_plan_change`; `changes/confirm` takes `source` (`plan_settings` by
  default, or `chat` for a minor change confirmed in the advisor pane). The
  preview echoes the change in request form.
  Tokens travel only in bodies, never in URLs (which access logs record).
- **Errors** are one `ErrorResponse` (`status`, stable `code`, `detail`,
  plus typed context such as `field`, `errors`, `expected_progress_version`
  / `current_progress_version`, `missing_questions`, `required_consent`,
  `plan_issues`, or the outdated `decision`). Messages never repeat typed
  text, tokens, paths, or SQL.

  | Status | When |
  | ------ | ---- |
  | 400 | body is not valid JSON (`malformed_json`) |
  | 404 | unknown record, another student's record or token, unpublished edition |
  | 405 | method not allowed (with `Allow`) |
  | 409 | `ConflictError` family: stale version, duplicate or contradictory record, used / cancelled / expired / outdated confirmation, reused idempotency key, blocking plan conflict, onboarding incomplete, catalog year required |
  | 415 | body not declared as JSON (`json_content_type_required`) |
  | 422 | schema violation (`invalid_request` with `errors`) or `InvalidInputError` (`field`, specific `code`) |
  | 500 | stored data invalid, or an unexpected defect (`internal_error`; the client reloads, since a change may have been stored before the failure) |
  | 503 | database not created, not migrated, busy, locked, or unreadable (`database_*`; `Retry-After` when retrying may help) |

  Expected failures write nothing (a refused confirmation records only the
  proposal's final decision). Unknown routes keep FastAPI's `detail` text
  inside the same format.
- **Honest empty state.** The API starts without a database and answers
  503 per request until it is migrated; `GET /health/ready` says why. With
  no published catalog edition, lists are empty and say so (`notice`, and
  readiness `catalog.status` `empty`); nothing is ever filled in.
- **Local only.** Binds to loopback by default; there is no authentication
  (one local user). Requests whose `Host` is not a loopback name or the
  configured bind address are refused (DNS rebinding), cross-origin browser
  requests are allowed only from the loopback origins in
  `ADVISOR_CORS_ORIGINS` (default: the frontend's dev and preview servers;
  `none` disables CORS; methods GET, POST, PUT, DELETE; no credentials), and
  JSON bodies need a JSON `Content-Type`, so a cross-site form cannot submit
  one.

### Visualization (`frontend/`)

- Talks to the backend only through `/api/v1` with typed clients
  (`frontend/src/api/`); in development Vite proxies `/api` to the backend.
  Student state lives in the backend, not only in the browser.
- **Contract.** `frontend/src/api/generated/contract.ts` declares every schema
  and operation (`ApiPaths`: path and query parameters, body, success
  response) and the values of every enumeration. It is generated by
  `python -m academic_advisor.api.contract PATH` from `create_app().openapi()`
  (unsupported JSON Schema constructs fail instead of widening to `unknown`);
  `tests/test_api_contract.py` fails while the committed copy is stale. The one
  transport, `api/http.ts` `apiRequest(method, path, parts)`, is typed by that
  contract and reports failures as `ApiError` (`http` with the backend's
  `ErrorResponse`, `unreachable`, `timeout`, `invalid_response`).
- **State.** One TanStack Query cache (`state/queries.ts`) holds backend state;
  every student key starts with `['student', id]`. Every write goes through a
  backend service and then `refreshStudent` (store the returned snapshot,
  refetch the student's other queries), so both roadmap views, the panels, and
  later the assistant always show the same saved state. Writes are never
  retried automatically; reads retry only transport failures and retryable
  503s. The URL (`state/location.ts`) holds presentation only: profile,
  screen (`settings`), view (`rectangle` default / `circle`), pathway
  highlight, and selected course.
- **Routing** comes from backend state: no profile → create one; a profile
  whose onboarding is not complete → setup; `roadmap_ready` → the roadmap.
  Settings reopen onboarding as an edit session. After onboarding, plan
  changes use the plan-change preview and confirmation (one idempotency key
  per preview, reused on retry; a stale preview is previewed again;
  `components/plan/usePlanChange.ts` and `PlanChangeReview.tsx` are shared by
  every control that changes the plan).
- **Onboarding** (`components/onboarding/`) is a step-by-step setup in the
  backend's `OnboardingStep` order: university and catalog year, major,
  optional minor (no minor by default; choices from `GET .../plan/minor-options`,
  a minor the plan check refuses is shown with the backend's reason and cannot
  be chosen), optional starting course per subject (only the options
  `GET .../onboarding/starting-points` returns, as a plan), academic history,
  and a review. Each step saves its changed answers through the onboarding
  service when the student continues, then `PUT .../onboarding/step`; the open
  session remembers the step, so a reload, "Save and finish later", or a lost
  connection resumes where the student stopped (`state/mutations.ts`
  `useStudentWriteSequence`: writes in order, the first failure stops the rest,
  the form keeps what was entered). History is entered with one form per kind,
  never mixed: coursework at the university (self-reported unless checked
  against a stated official document; a code the catalog year does not list can
  be kept only as an unresolved claim), transfer or exam credit (an
  equivalence only as stated: claimed, or verified with a document), a
  placement, waiver, or permission (never credit), and experience (never
  credit), plus an optional unverified note. `none` and `unsure` answer the
  history question without inventing records. Forms check input before
  sending (mirroring the backend's rules; the backend stays authoritative) and
  report problems in one focused error summary linked to the fields. The
  review lists everything by kind with "Change" links; finishing calls
  `POST .../onboarding/complete` and shows the roadmap the backend builds.
  Returning students are never sent through setup again: settings
  (`?screen=settings`) open an edit session at an overview where the starting
  courses and history are edited with the same step forms, and the optional
  minor is added, changed, or removed with the previewed plan change.
- **Shell surfaces**: plan bar (with the optional-minor selector and concise
  major / minor / overall progress), view switch, pathway highlight (emphasis
  only), status legend, the roadmap area, a collapsible course-details pane
  (catalog facts and the student's own records labeled separately), and
  separate major / minor / general education / graduation / overall progress.
- **Optional minor** (`components/plan/MinorSelector.tsx`,
  `useMinorSelector.ts`): one compact selector in the roadmap's plan header
  ("Add minor" without one; "Change minor" and "Remove minor" with one) and in
  the profile settings (the same panel, shown in place). Choices are "No
  minor" (the default) and the minors `GET .../plan/minor-options` returns for
  the student's catalog year, each with its publication status as text
  ("Verified rules", "Rules pending review", "Not available"), the backend's
  reasons, and its official source (`GET /citations?id=...` for the program
  editions' citations: page, retrieval date, stated edition). A minor that
  cannot be chosen is listed, explained, and disabled, never hidden; nothing
  is hardcoded. Choosing previews `add_minor` / `change_minor` (with
  `replaces`) / `remove_minor` (naming the selected minor) and the review
  (`PlanChangeReview.tsx`, shared with "Change plan") lists the requirements
  added and removed, the added ones completed courses do not meet yet, the
  completed courses shared with the minor (counted in both only under a
  verified policy, otherwise "needs review"), distinct units before and
  after (each course once), completed courses that would count differently,
  conflicts (apply disabled), and unresolved policy questions. A major or
  catalog-year change says the minor stays and is checked again. A preview
  whose `progress_version` differs from the data on screen is marked out of
  date and cannot be applied until previewed again (the backend refuses it
  anyway); a refused stale preview is previewed again on request; a failed
  confirmation leaves the screen on the saved plan (the backend rolled
  everything back) and a retry resends the same idempotency key. Nothing is
  shown as changed before the backend confirms it. A confirmed change
  refreshes every student query, so both views rebuild from the one new
  graph; the view, highlight, selected course, and records are untouched, and
  the announcement says what changed on the roadmap (`planSummary.ts`).
  Keyboard: the list opens on the chosen option, arrow keys choose, Escape
  closes and returns to the button, and focus returns to the minor's button
  after a change; touch targets grow on coarse pointers.
- **Rectangle view (default, `components/roadmap/RoadmapGraph.tsx` with `shape="rectangle"`)**
  renders the roadmap graph with React Flow (`@xyflow/react`), from pure,
  unit-tested modules in `components/roadmap/graph/`:
  - `requisites.ts` rebuilds each course's AND/OR rule from its edges'
    `groups` (a one-part group is its part; same-kind nesting is merged; an
    unexpected group kind is drawn as a choice, never as compulsory), counts
    the parts that draw no edge from `size`, names them from the evaluated
    rule tree when there is one, and states the rule in words ("Requires one
    of 2: SYNQ 30 or Placement: ..."). It decides nothing academic.
  - `drawing.ts` turns that into lines and connectors: parts of a plain
    "all of" rule go straight into the course (solid, required); a choice, a
    nested group, or a group with undrawn parts gets a connector ("One of 2",
    "All of 3", "+1 other"); lines into a "one of" connector are options
    (dashed). Every backend edge is drawn exactly once, from its required
    course toward its course; lines of a rule pending review are lighter.
  - `tracks.ts` puts each course in one band from its `pathways`/`supports`:
    major, shared (both programs name it; it appears once, between the
    branches), minor, general education, graduation, other coursework; a
    prerequisite-only course sits with the branch it leads to. The major,
    shared, and minor bands carry a two-circle glyph (`BranchGlyph.tsx`: left
    circle major, right circle minor, the overlap shared, both circles the
    whole plan) next to their names, so branches differ by text and shape,
    never by a new color: every categorical hue except blue measured too
    close to a reserved status color (validated with the dataviz palette
    checks), so the bands stay neutral and only the shared band keeps its
    light blue wash.
  - `layout.ts` is the deterministic layout (same data in any order, same
    drawing): column = longest prerequisite chain (iterative Tarjan; a
    same-term cycle shares a column), tracks stacked in order, barycenter
    sweeps with code-order ties, unlinked courses in a grid under each track,
    connectors in the gap left of their course (each column's gap sized for
    its deepest connectors). `courseInDirection` drives arrow-key moves.
  - `flowElements.ts` builds fixed nodes with declared sizes and handles
    (edges render without measuring the DOM; nothing is draggable,
    connectable, selectable, or deletable) and edges with plain-language
    `ariaLabel`s.
  Cards are buttons (one tab stop, arrow keys / Home / End move between
  them, Enter or a click or tap selects); bands and connectors are
  `aria-hidden` because each card's accessible name states its status,
  pathway, and rule. With a minor the highlight offers "Both" (the default,
  the `all` filter: nothing faded), "Major", "Minor", and "Shared"; without
  one, "All courses" and "Major". A highlight never changes a status.
  - **Transitions** (`graph/transitions.ts`, `graph/motion.ts`,
    `GhostNode.tsx`, `components/status/statusTransitions.ts`, keyframes
    in `index.css`): `RoadmapGraph` compares what it is about to draw with
    what it drew before, while rendering, so the backend's new statuses,
    labels, and icons show from the first frame and an animation never
    delays, hides, or contradicts one (and never delays persistence: the
    backend has already saved the change). Three kinds of change:
    an `update` (new data in the same view; a refetch that changes nothing
    lets a running animation finish), a `morph` (the same courses in the
    other shape), and an `intro` (the first drawing of the roadmap that
    setup just built). `classifyTransition` names each status change from
    the before/after statuses and completion: `completed` (yellow to green
    or orange), `unlocked` (red to yellow), `not_applied` (green to orange,
    e.g. after a major change), `applied`, `reopened`, `locked`, `review`.
    Each changed node pulses a ring in the new status's color (a
    pseudo-element, so the focus outline and selection ring stay) and its
    new icon arrives by kind (the check draws in, the arrow slides in, the
    dash grows, the lock drops in); a course that became or stopped being
    shared pulses in the shared band's blue; joining courses and bands fade
    and scale in with their lines, leaving ones are faint `aria-hidden`
    outlines at their previous place. The drawing moves as a whole through
    `data-graph-motion` on its container: `glide` (courses, connectors, and
    bands transition to new positions after a plan change; transforms only;
    lines fade back once they arrive), `morph` (the same, plus each node
    settling into its new shape), `intro` (bands, then courses column by
    column at 70 ms steps, capped at 8, then the lines), or, from
    `LARGE_GRAPH_COURSES` (150) courses on, one `fade` of the whole drawing
    instead of node-by-node motion (changed courses still animate). After
    about a second (the intro: when its lines are in) the graph is drawn
    still. Highlights, selection, and progress meters fade instead of
    jumping. With "reduce motion" nothing is added at all (no classes,
    attributes, or outlines) and `index.css` declares every animation and
    transition only inside `@media (prefers-reduced-motion: no-preference)`
    (`src/motionStyles.test.ts` checks the stylesheet and that components
    use Tailwind motion utilities only behind `motion-safe:`).
  - **Focus** (`graph/focusKeeper.ts`): a course node that loses the
    keyboard focus by being redrawn (the other shape's component) hands it
    to the same course's new node; when its course leaves the graph, the
    tab stop takes it, so no update or animation drops the focus to the page.
    A course chosen outside the graph (details pane, latest update) is
    panned into view at the same zoom, and the keyboard moves to its title in
    the details pane.
  - **Latest roadmap update** (`LatestUpdate.tsx`, `useLatestUpdate.ts`):
    whatever caused a change (a node, a plan change, later a confirmed chat
    proposal: they all end in the same refreshed roadmap), the screen lists
    it in words and icons: courses whose status changed (grouped by kind,
    before and after labels), added, and removed, each with a way to show
    it. The first roadmap loaded is the baseline; it stays until the next
    change or until dismissed (the keyboard then returns to the roadmap
    heading). It is not a live region: the control that made the change
    announces it once, in the same words (`describeStatusChanges`: "SYNX 30
    and SYNX 31 are now shown as “Available to take”.").
  - **Arrival**: finishing setup leads to the roadmap with a short fade and
    the `intro` drawing (`StudentGate` knows the student came from setup);
    a reload, a return from settings, or reduced motion shows it at once.
  The view pans and zooms (drag, wheel, pinch, buttons);
  the first view fits the whole drawing when it is readable at 70% or more,
  else opens at 70% on the selected course or the start; "Fit to view" and
  the overview map (wide screens, 13+ courses) show everything; a different
  course set (a plan change) is fitted again, a status change never moves
  the view.
- **Circle view (`?view=circle`)** is the same component,
  `components/roadmap/RoadmapGraph.tsx`, with `shape="circle"`: one React
  Flow graph renders both views, so they share the graph payload, drawing,
  layout algorithm, tracks, selection (URL), highlight, roving focus, card
  actions, and the course-details pane and its course commands. There is no
  per-view state or storage: completions live only in the backend and the
  one query cache, so a change confirmed in either view shows in both at once.
  The shape changes only presentation: `flowElements.ts` `SHAPE_METRICS`
  (circles: 144 px square slots, wider column gaps for lines and their labels;
  same columns, tracks, and reading order), the node renderer
  (`CourseCircleNode` vs `CourseCardNode`; same accessible name, code, status
  icon, short status text from `statusPresentation.short`, status-colored
  outline as a hint only), and line anchors (`declaredHandle(..., round)` /
  `CourseHandles` put every handle on the circle outline, so lines start and end
  on it). `RoadmapCanvas` keeps the graph mounted when the view switches: the
  keyboard position stays, an open preview stays, and the viewport keeps the
  course at its center (same zoom), or fits again if the whole drawing was shown.
- **Node actions** live in the course-details pane, shared by both views
  (`CourseActions.tsx`, `useCourseCommand.ts`, `api/courseCommands.ts`):
  only an action whose `ActionAvailabilityModel.offered` is true gets a
  button (mark an available course completed with an optional grade, or
  undo a self-reported completion); otherwise the backend's reason is shown
  under "Why this course cannot be marked completed" / "Why this completion
  cannot be undone here", with why the roadmap cannot change a verified
  record or transfer/exam credit, and a way to the academic history for
  every refusal only the history can resolve (`verified_record`,
  `external_credit`, `dependent_not_reversible`, `course_in_progress`,
  `term_already_recorded`, `eligibility_unknown`). A locked course's details
  open with "Why … is locked": the backend's unmet parts of its rule, each
  missing course with its own status (icon and words) and a "Show" button,
  and the missing courses available to take now. Every change goes through
  `course-commands/preview` (source `node`, the roadmap's progress version),
  a review of what will be recorded, the status changes, and any consent
  (a checkbox naming the other courses), then `confirm` with the preview's
  token and version, the exact consent, and one idempotency key per preview
  (a retry replays). A stale, outdated, expired, or closed preview is never
  retried as is: the roadmap is refreshed and the student previews again.
  Cancelling, or choosing another course, declines the preview. Loading
  races are handled in the workflow, not by timing: only the latest preview
  request may show its answer (a late answer, or one arriving after the
  control is gone, is declined at once); a second click while a request is
  on its way sends nothing; a confirmation already sent is never cancelled
  by leaving the course: it completes, and a failure is announced when its
  control is gone. The confirmation's own answer (graph, course states,
  progress, newer `progress_version` only) is stored in the roadmap query
  at once, so both views and their animations show the confirmed state
  even if the refetch that follows fails. Plan changes follow the same
  rules (`usePlanChange`: the latest preview wins; a change being applied
  cannot be cancelled or its panel closed halfway).
- Renders the backend's roadmap graph and never computes eligibility,
  applicability, or status itself.
- Rectangle (default) and circle views render the same graph payload: one node
  per course (a shared course links to several requirement groups), prerequisite
  edges, status with a human-readable reason, and a progress version for
  concurrency control. Major/minor/shared filters change emphasis, not data.
- Status is always conveyed by text and an icon or shape, never color alone:

| Display                            | Backend condition                                                         |
| ---------------------------------- | ------------------------------------------------------------------------- |
| Green — counts                     | Completion recorded and audit `counts`                                    |
| Orange — completed, not applicable | Completion recorded and audit `does_not_count`                            |
| Yellow — available                 | No completion and eligibility `eligible`                                  |
| Red — locked                       | No completion and eligibility `blocked`                                   |
| Needs verification (neutral)       | Completion with audit `undetermined`, or no completion with eligibility `unknown` |

### Catalog evidence retrieval (RAG, optional)

An isolated retrieval layer quotes archived official pages for explanations
and onboarding questions (placement, course sequences, transfer, where to
start). It never decides anything: eligibility, audits, roadmaps, and course
commands never read it, and retrieved text never becomes a catalog rule, a
transfer or articulation approval, a recorded placement, or an approved
exception to a sharing (double-use) policy.

- **Index (`catalog.passages`, `catalog.indexing`; migration 0006).**
  `python -m academic_advisor.catalog index [--rebuild]` reads, offline, the
  latest archived retrieval of each source and stated edition that a
  verified fetch archived (the fetch log names the source: program page with
  program kind and key, course descriptions with subject, or general
  education). The page must still decode and state its archived edition.
  The normalizer (`NORMALIZER_VERSION`) cuts the main content into passages:
  heading paths (page heading first; a course block is its own section),
  table rows as `cell | cell`, hidden elements and navigation skipped, at
  most 1600 characters each. Each passage keeps the exact normalized text,
  a locator (element path, line, column), its SHA-256, and a stable chunk key
  `<university>:<source>:<YYYY-YYYY>:<16 hex>` derived from identity, heading
  path, and text. Deduplication: the same bytes read by the same normalizer
  version are not indexed again, and identical passages of a page are kept
  once. A newer archive of the same source and edition with other bytes
  replaces the page (vectors, passages, FTS rows) in one transaction; pages
  no longer backed by an archive are removed. `index-status [--verify]`
  reports per edition and checks hashes, re-archived pages, and the FTS5
  index (repaired by `index`).
- **Lexical baseline (`services.evidence.EvidenceService`).** SQLite FTS5
  (`porter unicode61`, bm25 with headings weighted 3:1). Questions are
  tokenized by the service: course codes become phrases, common words are
  dropped, and every term is a quoted FTS5 string, so user text is never FTS
  syntax. A hit must match an asked course code or enough of the terms.
  Deterministic order: course-code matches, bm25, chunk key.
- **Strict scope.** A student's scope is the plan's university; course
  descriptions and the general education page of the plan's catalog edition;
  and the selected major's and minor's own program pages in each program
  edition's catalog edition. Other schools, programs, and editions are
  excluded in SQL and checked again in Python. An edition without indexed
  pages is `edition_not_indexed`, never answered from another edition.
- **Fail-safe results.** `status` is `found`, `no_match` (with an
  `unanswered` explanation), `index_empty`, `edition_not_indexed`,
  `unsupported_query` (empty, over 500 characters, no searchable word),
  `scope_unavailable` (no catalog year), or `index_unavailable` (the index
  cannot be read). Withheld passages are listed with a reason: corrupted
  (hash mismatch), superseded (re-archived with other text), outdated index
  (older normalizer), or out of scope. Every hit carries the page URL,
  retrieval id and time, document SHA-256, stated edition and its years,
  heading path, locator, and an exact quote with offsets. Notices always say
  that quotes are not verified rules; topic notices cover transfer credit,
  placement, double counting, and sample sequences.
- **Optional embeddings (`assistant`).** `python -m academic_advisor.assistant
  embed` stores unit-length float32 vectors from the local Ollama `/api/embed`
  (`OLLAMA_EMBED_MODEL`, default `embeddinggemma`) in SQLite, in bounded
  batches outside write transactions. A model identity is name + digest
  (from `/api/tags`) + dimensions + input format; registering another
  identity drops every old vector, and a replaced page's passages are
  re-embedded. `EvidenceRetriever` embeds the question only when embeddings
  are on (`ADVISOR_RETRIEVAL_EMBEDDINGS=auto`), vectors exist, and the model
  answers; vectors are compared only with the identical identity (cosine,
  at most 5000 per search) and fused with the lexical ranking (reciprocal
  rank fusion). Otherwise the result is the deterministic FTS5 search with a
  `fallback_reason` (`embeddings_off`, `no_embeddings`, `ollama_unavailable`,
  `ollama_timeout`, `embedding_model_missing`, `embedding_model_changed`,
  `embedding_dimension_mismatch`, `invalid_embedding_response`,
  `too_many_vectors`). The Ollama client accepts loopback URLs only, ignores
  proxies, refuses redirects, and bounds time and response size.
- **API.** `GET /api/v1/students/{id}/evidence?q=...&limit=1..20` returns the
  result above; it writes nothing.

### Assistant (`assistant`, optional)

- Local Ollama only, configured by `OLLAMA_BASE_URL` (default
  `http://127.0.0.1:11434`), `OLLAMA_CHAT_MODEL` (default `qwen3:8b`;
  `qwen3:4b` is a lower-resource alternative), and `OLLAMA_EMBED_MODEL`
  (default `embeddinggemma`). No hosted LLMs or agent frameworks.
  `OllamaClient.chat` uses `POST /api/chat` without streaming, with a JSON
  schema (`format`), `think: false` (dropped once if Ollama rejects it),
  temperature 0 and a fixed seed, bounded by `OLLAMA_CHAT_TIMEOUT_SECONDS`;
  failures are `OllamaError` kinds (unavailable, timeout, model_missing,
  http_error, invalid_response, invalid_request), and an empty answer with
  `done_reason: load` is a model warmup (`ChatReply.loading`).
- **Grounding (`services.advisor`, deterministic, read-only).**
  `AdvisorService.ground(student, question, course_id=None)` returns a
  `Grounding`: topic (`course`, `major_switch`, `minor`, `general`; decided by
  rules: catalog-confirmed course codes, switch verbs plus a program title's
  distinctive words, the word "minor"), subjects, verified `facts` (`F1`...,
  kinds plan/course_status/prerequisite/completion/requirement/plan_change/
  minor/progress, each with the `SourceCitation`s behind it: URL, stated
  edition, excerpt), `open_questions` (`U1`..., codes such as
  `eligibility_unknown`, `rule_not_verified`, `self_reported`,
  `applicability_needs_review`, `plan_needs_review`, `minor_rules_pending`,
  `course_not_on_roadmap`, `catalog_year_required`), a deterministic `answer`,
  and `known_courses` (each roadmap course's display statuses under the
  current plan and, for a previewed switch, the proposed plan). Facts come
  from `CourseTransitionService.get_course` (status, missing prerequisites,
  the published requisite text, the completion decision),
  `DegreePlanService.preview_plan_change` (`ChangeMajor`, `AddMinor` /
  `ChangeMinor`; preserved records, applicability changes, added and
  uncovered requirements, conflicts, unresolved policies, shared credits),
  `list_minor_options`, and the combined plan. Nothing is written.
- **Reading a request (`assistant.requests.interpret_request`).** A
  question is never a request. A statement goes first to the local chat
  model with a bounded JSON schema (`INTENT_SCHEMA`: one kind, at most five
  course mentions as a code or title, a minor or experience name; nothing
  else). `read_model_intent` treats the answer as data and rejects it whole
  (`rejected_output` / `malformed_output`) for any other field (a grade, a
  term, "verified", credit, SQL...), a course code the message does not
  contain (a hallucinated course), a title, minor, or experience whose words
  are not all in the message, too many courses, control characters, or a
  request missing what it needs. When the model is off (`ADVISOR_EXPLANATIONS=off`),
  unavailable, timing out, loading, or rejected, or reads no request, the
  fixed phrase rules (`services.advisor.parse_intent`) read explicit
  statements: "I completed CSC 15 and MATH 30" (several courses only as a
  plain list of codes), "I am starting at MATH 31", "I placed into MATH 31",
  "I have Python experience", "I have AP credit for CSC 15", and "Add /
  change to / remove a math minor"; anything else says plainly that chat
  requests need the local model and how to make the change by hand. Codes
  the message names that the model left out are listed in a note.
  `AdvisorReply.interpretation` says who read it (`model`, `rules`, or
  none), what became of the model's reading (`used`, `not_asked`,
  `no_request`, a failure kind, `rejected_output`, `malformed_output`), and
  why.
- **Requests (`AdvisorService.propose`).** Validated with the same engines,
  never applied (`committed` false). Course requests (`mark_completed`,
  `record_planned`, `record_placement`) are checked course by course
  (`ProposalItem`s) with `resolve_course` and the same pure decisions the
  course-command service makes (`decide_completion`,
  `decide_starting_course`, `decide_eligibility_evidence`): unresolved ->
  `needs_clarification` with candidates; locked, unknown, not on the
  roadmap, or not applicable -> `refused`. Minor requests (`add_minor`,
  `change_minor`, `remove_minor`) are previewed with
  `DegreePlanService.preview_plan_change` (unavailable, prohibited, already
  selected, a second minor, or no minor to remove -> `refused`; pending review
  or unresolved policies -> `tentative`). Experience and transfer, AP, IB, or
  exam credit (`report_credit`) are `form_required`: chat never records them,
  so a completion, a placement, a planned start, credit, and experience stay
  distinct. A proposal that can be confirmed carries a `ChatAction`: course
  commands (an operation and the courses by id, or by code/title to clarify)
  for `course-commands/batch/preview`, or a minor `change` for
  `plan/changes/preview`.
- **Explanations (`assistant.Advisor`).** `reply(student, message,
  course_id=None)`: phrase rules first; for a statement they cannot read, the
  chat model returns a schema-bound intent that is kept only when every name
  it extracted appears in the message (a course code must be one the student
  typed); otherwise the message is explained. `explain` = grounding +
  `EvidenceRetriever` passages within the budget
  (`ADVISOR_EXPLANATION_PASSAGES`, `ADVISOR_EXPLANATION_CONTEXT_CHARACTERS`)
  as sources `S1`... + optional wording. The model receives only the facts,
  open questions, and quotes, and must answer
  `{"statements": [{"text", "sources"}]}`. `assistant.grounding.check_answer`
  accepts it only if every statement cites provided ids, every status claim
  (available/eligible, locked/blocked, completed, counts toward) cites a fact
  and agrees with `known_courses` (negation-aware; requirement wording and
  conditional sentences make no present claim), and no claim names a course
  outside the roadmap; one failure rejects the whole wording.
  `narrative_status`: `checked`, `off` (`ADVISOR_EXPLANATIONS=off`),
  `skipped` (nothing verified), `unavailable`, `timeout`, `model_missing`,
  `model_loading`, `service_error`, `empty_output`, `malformed_output`,
  `invalid_citation`, `uncited_statement`, `ungrounded_claim`,
  `contradicts_facts`, each with a plain-language `narrative_message`. A
  model failure while reading a request is reused for the explanation, so an
  unreachable model is not waited for twice.
- **API.** `POST /api/v1/students/{id}/advisor/messages` with
  `{"message", "course_id"?}` returns `{kind: explanation | proposal,
  interpretation, ...}`; it writes nothing. `app.state.chat_model` (from
  `chat_model_from_settings`, None when explanations are off) and
  `app.state.advisor_budget` can be replaced (tests use scripted stand-ins).
- **Availability (`assistant.status`).** `check_assistant` asks the local
  Ollama two cheap questions, `GET /api/version` and `GET /api/tags`, each
  within `STATUS_TIMEOUT_SECONDS` (3 s); it loads no model, generates
  nothing, downloads nothing, and never raises. `AssistantStatus`: `state`
  (`available`: the chat model is installed and Ollama answers;
  `unavailable`; `off`: `ADVISOR_EXPLANATIONS=off`), `ollama` (`reachable`,
  `not_installed`: nothing answers and no `ollama` command is on the PATH,
  `not_running`: nothing answers although the command exists, `timeout`,
  `service_error`, `invalid_response`: something else answers at the
  address, `not_checked`: both features off, nothing contacted), the
  version, `chat_model` / `embedding_model` (`installed`, `missing`,
  `unknown`, `off`, with the `ollama pull` command), and one plain-language
  `message` with the reason and the fix. `AssistantMonitor` (on
  `app.state.assistant_monitor`, replaceable in tests) reuses an answer for
  15 s unless refreshed; concurrent callers share one check. At startup the
  app's lifespan runs the check on a daemon thread
  (`app.state.assistant_startup_check`) and logs one line
  (`academic_advisor.assistant`: INFO when available or off, WARNING with
  what keeps working when unavailable; the launcher routes
  `academic_advisor.*` loggers to Uvicorn's handler), so a missing or hanging
  Ollama never delays or stops the server. `GET /api/v1/health/assistant`
  returns the status (always 200; `refresh=true` asks again).
- **Smoke test (`assistant.smoke`).** `python -m academic_advisor.assistant
  smoke` checks, without a database and only on loopback, that Ollama
  answers, that both models are installed, that the chat model answers one
  small JSON-schema request, and that the embedding model returns one valid
  vector, each step within its time limit (`--timeout`, and the chat and
  embedding settings). Outcomes per step: `ok`, `not_installed`,
  `not_running`, `model_missing`, `timeout`, `malformed_response`,
  `http_error`, `skipped`; the first failure decides the exit status (0, 3,
  4, 5, 6, 7, 8; 2 for usage). It calls only `/api/version`, `/api/tags`,
  `/api/chat`, and `/api/embed` (never `/api/pull`) and prints the `ollama
  pull` command for a missing model.
- **Frontend.** `components/advisor/AdvisorPane.tsx` (collapsed by default, in
  the roadmap aside, identical in both views): suggested questions (the
  selected course, a major switch, minors), a message box, and the reply:
  "Verified" answer, the model's checked wording with source links to `F`/`S`
  items, or a note why it is absent; "Verified facts" with official-source
  links, "Not verified", "Catalog quotes"; proposals as "Proposed change (not
  applied)" with a status label, effects, and "Show <code> on the roadmap".
  A proposal's action is previewed at once (`useChatCourseAction` through
  `course-commands/batch/preview`, or `usePlanChange` with `source: 'chat'`
  through the minor selector's plan-change preview): "Review before
  saving" lists every course with what would happen, in words (will be
  saved, saved with another course, named twice, not included, not allowed,
  which course? with "Use <code>" candidates), the status changes on the
  roadmap, and "Confirm N changes" / "Cancel". Asking something else,
  cancelling, or leaving declines the preview; a confirmation is sent once
  per click with one idempotency key per preview (a retry replays); a stale
  or outdated preview says nothing was saved and offers a new preview.
  `form_required` proposals offer "Open your academic history". The
  interpretation note is shown with every reply. `api/advisor.ts` allows
  `ADVISOR_TIMEOUT_MS` (150 s) for up to two model calls. Once the pane is
  opened (never before: the roadmap does not wait for it), it shows the
  local AI status from `GET /health/assistant` (`api/assistant.ts`,
  `useAssistantStatus`, `AssistantStatusNote`): "Local AI model ready", or
  "AI advisor unavailable" / "Local AI switched off" with the backend's
  reason and what keeps working (verified answers with official sources,
  keyword catalog quotes, simple requests read by the fixed rules, and the
  whole roadmap, setup, and every course and plan change), with "Check
  again" (`refresh=true`, the result announced); the pane header then
  reads "· AI unavailable" / "· local AI ready". An answer that shows the
  model's state changed since the check (unreachable or missing although
  "ready", or answering although "unavailable") refreshes the status once.
- May explain and propose actions; proposals go through the same `services`
  preview and confirmation flow as node clicks: course changes are a
  `CourseCommandService.preview_batch` from chat by `Actor.assistant`, minor
  changes the plan-change preview, each applied only when the student
  confirms it. It never writes SQL, rules, grades, or credit. Everything
  else works when Ollama is absent. In the frontend a confirmed chat change
  ends like a node change: store the outcome (`storeCommandOutcome`),
  `refreshStudent`, and announce it (`describeChatOutcome`, the same
  wording); the roadmap then animates it and lists it under "Latest roadmap
  update" exactly as it does for a node, in both views, and switching the
  view or the major keeps it (it is the backend's state).

## Student evidence vocabulary

| Evidence                                             | Completion? | Satisfies eligibility?                            |
| ---------------------------------------------------- | ----------- | ------------------------------------------------- |
| Institutional completion (self-reported or verified) | Yes         | Yes, if rule conditions (e.g. minimum grade) hold |
| Verified transfer, AP, or equivalency credit         | Yes         | Yes, if rule conditions (e.g. minimum grade) hold |
| Documented placement, waiver, or permission          | No          | Only where the catalog rule allows it             |
| Planned starting course                              | No          | No                                                |
| Experience without academic credit                   | No          | No                                                |

Self-reported evidence stays labeled as self-reported everywhere it appears. A
starting level is never recorded as a completed course.
