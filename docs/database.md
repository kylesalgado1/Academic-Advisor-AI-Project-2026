# Database: schema and migrations

The backend stores everything in one SQLite file. Its schema is created and
upgraded only by the versioned migrations in
`backend/src/academic_advisor/persistence/migrations/`, and the `persistence`
component is the only code that runs SQL (see [architecture.md](architecture.md)).
The migrations create structure only: they contain no catalog facts. Courses,
programs, rules, and policies enter the database only through the reviewed,
source-backed catalog publication workflow.

## Running migrations

```bash
cd backend
.venv/bin/python -m academic_advisor.persistence migrate   # create or upgrade
.venv/bin/python -m academic_advisor.persistence status    # report, change nothing
```

The database path is `ADVISOR_DATABASE_PATH` (default
`data/academic_advisor.sqlite3`, relative to the working directory). The tool
reads it from the environment and then from `./.env` or `--env-file`, like the
API launcher. `--database PATH` overrides it. Exit status is 0 on success
(`status`: schema up to date). It is 1 on failure, a missing database, or
pending migrations. It is 2 on a configuration or usage error. A new database
file, its write-ahead log, and a directory created to hold it are accessible
only by their owner, because the file holds student records.

From Python, `persistence.connect(path, create=...)` opens a connection with
foreign keys enforced and in autocommit mode. `persistence.transaction(conn)`
wraps a block in one `BEGIN IMMEDIATE` transaction that commits on success and
rolls back on any exception. `persistence.apply_migrations(conn)` and
`persistence.migrate_database(path)` upgrade the schema, and
`persistence.read_migration_status(conn)` reports on it.

### How a migration run works

1. All pending scripts, their `schema_migrations` history rows, and the header
   marks (`PRAGMA application_id` = `0x41414456`, "AADV", and
   `PRAGMA user_version` = schema version) are written in **one** transaction.
2. Foreign-key enforcement is off while scripts run, so that a later migration
   can rebuild a table the way SQLite documents. `PRAGMA foreign_key_check`
   must then pass before commit. This check also fails for a malformed foreign
   key definition.
3. Any failure rolls back everything. The database stays exactly at its
   previous version, and the error names the migration and statement.
4. Re-running on a current database is a no-op that writes nothing, so it is
   safe on every start and from concurrent processes. A second migrator waits
   for the write lock (busy timeout), then finds nothing left to do.

The runner refuses to touch a database in any of these states:

- created by other software (another application id, or tables without a
  migration history);
- at a schema version newer than the application;
- containing an applied migration whose script has since changed (SHA-256
  checksum or name mismatch: schema drift);
- asked to migrate to a lower version (downgrades are not supported).

### Writing a migration

- Add `NNNN_snake_case_name.sql` with the next version number. Never edit or
  delete a released script, because checksums detect it. A mistake is fixed by
  a new migration.
- Scripts may contain only `ALTER`, `CREATE`, `DELETE`, `DROP`, `INSERT`,
  `REPLACE`, and `UPDATE` statements, each terminated by `;`. The runner owns
  transactions and pragmas. Changing a CHECK constraint means rebuilding the
  table (create new, copy, drop, rename) inside the migration.
- Test upgrades with `apply_migrations(conn, target_version=N)`: migrate to
  the previous version, insert representative rows, then apply the rest.

## Conventions

| Topic         | Rule                                                                                                                                                                                                                       |
| ------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Identifiers   | `<table>_id INTEGER PRIMARY KEY AUTOINCREMENT`; ids are never reused.                                                                                                                                                      |
| Timestamps    | UTC text `YYYY-MM-DDTHH:MM:SS.sssZ` (`persistence.format_timestamp`). Every `*_at` column checks the exact spelling with `strftime()` and real calendar values with `datetime(x, '+0 seconds')`. Text order is time order. |
| Units and GPA | Integers scaled by 100 (`*_x100`): 3 units = `300`, GPA 2.0 = `200`. Sums are exact.                                                                                                                                       |
| Types         | SQLite 3.34 has no STRICT tables, so columns check `typeof()`, enumerations use `CHECK (... IN (...))`, and booleans are `0`/`1`.                                                                                          |
| Text          | Keys are lowercase kebab-case; catalog codes are uppercase; single-line fields reject tabs and line breaks; all free text is length-bounded.                                                                                |
| Errors        | Named table constraints and trigger messages appear in SQLite errors (for example `CHECK constraint failed: course_attempt_grade_matches_outcome`) so repositories can map them to typed errors.                          |

## Catalog (migration 0001)

| Table                      | Holds                                                                                                                                                                                        |
| -------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `university`               | An institution (stable `university_key`).                                                                                                                                                    |
| `source_document`          | Immutable, content-addressed archive of retrieved bytes (SHA-256, media type, size). Repeated identical retrievals share one row.                                                            |
| `source_retrieval`         | Immutable record of one successful HTTPS retrieval: requested and final URL, time, status, response metadata, and the catalog edition **as stated by the source** (never inferred from dates). |
| `source_citation`          | Provenance: an exact statement (`excerpt`) at a `locator` inside a retrieval, with the reviewer decision (`pending` or `approved` + reviewer + time). Approved citations are final.           |
| `catalog_edition`          | A catalog year of a university (`draft` → `published` → `withdrawn`; never back to draft).                                                                                                   |
| `program`                  | Program identity across editions, `program_kind` `major` or `minor`.                                                                                                                        |
| `program_edition`          | A program as published in one catalog edition: its effective catalog, title, and stated total units.                                                                                        |
| `course`                   | Course identity at a university (subject + catalog number). Student records point here.                                                                                                     |
| `course_version`           | A course as described by one catalog edition: title, units (fixed or variable), level, description.                                                                                         |
| `course_version_attribute` | Source-stated designations of a course version, such as a general education area code.                                                                                                     |
| `requisite_rule`           | One course version's prerequisite/corequisite rule: `none` (source states none), `expression` (a tree), or `unparsed` (source text only, always needs review).                              |
| `requisite_node`           | Boolean tree: `all_of`/`any_of` groups; leaves are a course (minimum grade; timing `prior`, `prior_or_concurrent`, `concurrent`) or a placement, permission, standing, or other condition. |
| `requirement_set`          | A body of degree rules in an edition: a major or minor edition's requirements, general education, or graduation rules.                                                                      |
| `requirement_group`        | Requirement tree: `all_of`, `choose_count`, `choose_units`, or `unstructured` (source text only), with an optional minimum grade.                                                            |
| `requirement_option`       | Assigns courses to a group: one course version, a filter (subject, level, attribute), or any course; options can be exclusions.                                                             |
| `requirement_constraint`   | Source-stated constraints on a set or group: minimum grade or GPA, unit thresholds, residency, unit caps, or `other` (needs review).                                                         |
| `overlap_policy`           | Whether the same credit may count toward two scopes (`course_sharing`: allowed, prohibited, or limited) or whether two programs may be combined (`program_combination`).                    |

**Catalog version isolation.** Every row that belongs to an edition carries
`catalog_edition_id`, and composite foreign keys include it. A requisite,
requirement option, group, or policy can therefore reference only rows of its
own edition, and two editions can describe the same course differently without
interfering. A program edition must use a catalog edition of its own
university, and a requirement set's scope must match its program's kind.

**Provenance and review.** Existence facts (`program_edition`,
`course_version`, `course_version_attribute`, a published `catalog_edition`)
must cite an approved citation. A rule (`requisite_rule`, `requirement_set`,
`requirement_group`, `requirement_constraint`, `overlap_policy`) may cite a
pending statement only while its `review_status` is `needs_review`. When no
official source is available, no row is written, so the engines report the
rule as missing (`unknown` / `undetermined`) instead of guessing.

**Course data shared by programs** is stored once. A course shared by a major
and a minor is one `course` and one `course_version` per edition, linked by
several `requirement_option` rows.

**Incomplete structures are invalid, never guessed.** An `expression` rule
with no nodes, or a group with no children or options, cannot be prevented at
insert time. The publication workflow rejects them, and the engines treat
them as unknown or undetermined.

**Requisite trees are acyclic by construction.** A node's parent must already
exist as a group of the same rule, nodes are write-once, and a course version
cannot list itself. Requirement groups follow the same parent rule, and their
parent link cannot change. Cycles across different courses' rules are
reported by the eligibility engine.

## Student records (migration 0002)

| Table                        | Holds                                                                                                                                                                                                          |
| ---------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `student`                    | Profile with an optional nickname only (no legal name, email, student ID, or birth date), onboarding status, an optional unverified prior-coursework note, and `progress_version`.                            |
| `onboarding_session`         | One pass through onboarding (`initial` or `edit`); at most one open per student; closed sessions are final.                                                                                                   |
| `onboarding_answer`          | Which onboarding questions are answered, including explicit `none` (for example, no minor) and `unsure`.                                                                                                      |
| `student_plan`               | University and catalog edition (catalog year) chosen; the edition may be unset during onboarding.                                                                                                             |
| `student_program_selection`  | Selected major and optional minor (at most one each). Each names a program edition, so each program has its own effective catalog.                                                                             |
| `plan_change`                | Append-only history of plan changes with before and after values, so every change can be reviewed and reversed.                                                                                               |
| `action_request`             | Confirmation trail for proposed changes from the roadmap, plan settings, or chat: structured request, the preview shown, a hash of the one-time token, idempotency key, expected `progress_version`, decision. |
| `course_attempt`             | Coursework at the university: one row per attempt and term; `outcome` with a consistent grade; self-reported or verified.                                                                                     |
| `external_credit`            | Transfer, AP, IB, CLEP, or other exam credit: source institution, course or exam, term, units (semester or quarter), and an equivalent course that is explicitly `claimed` or `verified`.                     |
| `eligibility_evidence`       | Placement, prerequisite waiver, or enrollment permission: may satisfy eligibility where a rule allows it, and is never credit.                                                                                 |
| `starting_course_preference` | The course a student plans to start with, per subject, taken from the catalog edition it was offered from. Not credit and not eligibility.                                                                     |
| `experience_record`          | Experience without academic credit.                                                                                                                                                                           |

**Evidence vocabulary to tables** (the categories in
[architecture.md](architecture.md#student-evidence-vocabulary)):

| Evidence                                             | Table                                                         |
| ---------------------------------------------------- | ------------------------------------------------------------- |
| Institutional completion (self-reported or verified) | `course_attempt` with `outcome = 'completed'`                 |
| Verified transfer, AP, or equivalency credit         | `external_credit` (`verification_status`, `equivalence_status`) |
| Documented placement, waiver, or permission          | `eligibility_evidence`                                        |
| Planned starting course                              | `starting_course_preference`                                  |
| Experience without academic credit                   | `experience_record`                                           |

Because the categories are separate tables, a starting point or a placement can
never be read as a completed course, and no trigger creates one from another.

**Attempted versus completed.** `outcome` is `in_progress`, `completed`,
`not_passed`, `withdrawn`, or `incomplete`. A recorded grade must agree with
it: A through D-, CR, or P for `completed`; F, NC, NP, WU, or IC for
`not_passed`; W for `withdrawn`; I for `incomplete`; no grade while in
progress. Whether a grade meets a rule's minimum is decided by the engines.
Repeats are separate attempts in different terms. Only one active attempt per
course and term is allowed, and an unknown term counts as one term.

**Self-reported versus verified.** Every evidence row has
`verification_status`; `verified` requires `verification_source` and
`verified_at`. `origin` records the channel (`onboarding`, `profile_form`,
`roadmap`, `chat`). Roadmap and chat rows must be `self_reported` and must
reference an `applied` `action_request` of the same student and channel. Any
row that references an action request has that request's channel as its
`origin`, so chat-derived evidence cannot be relabeled as a form entry. The
database therefore rejects any chat or roadmap write that skipped preview and
confirmation, and any attempt by the assistant to create verified credit.
A course code that does not resolve to a catalog course is kept as reported
(`reported_course_code`, `course_id` NULL) until resolved.

**Proposals before decisions.** An `action_request` is always stored as
`proposed`, together with its preview and token hash, before anything is
decided. Its single decision (`applied`, `cancelled`, `expired`, or
`rejected`) is recorded later and is final, and a request cannot be applied
after its `expires_at`.

**Retraction instead of deletion.** Reversing evidence sets `retracted_at`
(with the applied request that reversed it). Retracted rows are frozen
history, and a new record can be added afterwards.

**One request per record.** A planner transition that writes several
records (same-term corequisites marked together, or a reversal with the
dependent completions the student confirmed) creates one applied
`action_request` per record, linked by a shared transition id in
`request_json`. All of them are decided before the first write in the same
transaction, because every write advances `progress_version`; any failure
rolls back the requests and the records together.

**Confirmations.** A course change previewed from a roadmap node or chat
(`services.course_commands`) is stored as a `proposed` request with the
SHA-256 digest of its one-time token (never the token), the progress
version, and a short expiry. Its `request_json` (schema `course_command/1`)
holds the structured change the confirmation applies: operation, exact
claim type, source, course id and code, which parts of the reference
matched (never the typed text), the student's own claim (grade, term,
evidence kind, placement code), the ids of the other courses the change
touches (`consent`), every planned record, and the plan. Its
`preview_json` holds the decision code, verdict, status, and status
changes shown. Confirming it records `applied` and then creates the
per-record requests described above, each with the proposal's id
(`"proposal"`) and claim type in `request_json` and an idempotency key
derived from the confirmation's key, so a repeated confirmation finds them
instead of writing again. A confirmation refused because the token
expired, the progress version moved on, or the change no longer matches
the preview records the proposal's final decision (`expired`, or `rejected`
with `stale_progress_version` or `preview_outdated`); a declined change is
`cancelled`.

Several courses of one chat request are stored as one such proposal per
change that can be made (schema `course_command_batch/1`: the same fields
plus `batch` with the batch id, the change's position, and how many there
are), with the idempotency keys `batch-<id>-<n>`, the same channel,
proposer, progress version, and expiry, and one final decision recorded for
all of them together. Only the first holds the token's digest, and its
`preview_json` also keeps the combined status changes
(`batch_status_changes`). Their per-record requests also carry the first
proposal's id (`"batch_proposal"`) and the change's position.

**Confirmed plan changes.** A plan change confirmed with an idempotency key
(`services.degree_plan`, used by the HTTP API) is authorized by one
`plan_settings` request (`select_program`, `remove_program`, or
`set_catalog_edition`, with exactly the targets of the one plan write),
proposed by the student, created and decided `applied` in the same
transaction as the write, and cited by the `plan_change` row. A minor change
confirmed in the advisor pane is authorized the same way by a `chat`
request proposed by the assistant, and its `plan_change` row has origin
`chat`. Its
`request_json` (schema `plan_change/1`) holds the change as ids only
(`change`: its kind and the program or catalog edition ids) and the current
and proposed plans; its `preview_json` lists the issue codes of the proposed
plan's check. Its idempotency key is `plan-` plus a digest of the client's
key (the key itself is never stored), so the same confirmation sent again
finds the request and returns the first outcome instead of writing again.
No token is involved: the plan change is decided again inside the
transaction, and the previewed `progress_version` must still be current.

**Independent of programs.** No evidence table references a program, a
requirement, or the plan. Selecting, switching, or removing a major, minor, or
catalog edition changes only `student_plan` and `student_program_selection`.
Deleting a student deletes all of their rows through cascades and leaves the
catalog untouched.

**Concurrency.** Triggers increment `student.progress_version` on every change
to evidence, starting points, or the plan. A preview records the version it was
computed against, and a stale confirmation can be detected. The version never
decreases.

## Audit snapshots (migration 0003)

| Table                      | Holds                                                                                                         |
| -------------------------- | ------------------------------------------------------------------------------------------------------------- |
| `audit_run`                | One stored audit: a `snapshot`, or a `preview` tied to its `action_request`; progress version, engine version. |
| `audit_run_program`        | The major and optional minor evaluated (for previews, the proposed plan).                                     |
| `audit_requirement_result` | Per-group status: `satisfied`, `partially_satisfied`, `not_satisfied`, or `undetermined`, plus applied units and courses. |
| `audit_course_result`      | Per-course applicability: `counts`, `does_not_count`, or `undetermined`.                                      |
| `requirement_allocation`   | Which earned credit (a completed attempt or an external credit) was applied to which requirement group.       |

Audit results are derived data, so storing them needs a justification. They
preserve the exact preview a student confirmed, for example the effect of
adding or removing a minor, and they give a reviewable audit history.
Snapshots are immutable, never authoritative, and always recomputable.
Allocations guard against double counting: each credit has at most one
`primary` allocation per run, and any further allocation must be
`shared_by_policy` and cite a **verified** `course_sharing` overlap policy
that allows or limits sharing. Retracted or not-completed attempts cannot be
allocated.

## Source fetch log (migration 0004)

| Table          | Holds                                                                                                                                                                                                                             |
| -------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `source_fetch` | Append-only log of every requested fetch of an official source, successful or not: source identity, requested URL, start and end time, outcome, last HTTP status, request count, what the page stated, and a one-line reason. |

Every fetch the catalog archiver performs or refuses writes exactly one row.
A source skipped because it was archived recently sends no request and
writes nothing. Only `archived` creates anything else (a `source_retrieval` and, for
new bytes, a `source_document`, in the same transaction). `not_modified`
names the earlier retrieval it confirmed. Every other outcome writes nothing
but its log row, so a failed or malformed response can never replace or alter
archived sources, and no fetch ever writes catalog rows. The outcomes are
`archived`, `not_modified`, `blocked_by_policy`, `blocked_by_robots`,
`redirect_refused`, `http_error`, `network_error`, `timeout`, `too_large`,
`invalid_response`, `identity_mismatch`, `edition_not_stated`, and
`edition_mismatch`.

**Source identity.** `source_kind` is `program_page`, which names
`program_kind` (`major` or `minor`) and `program_key`; `course_descriptions`,
which names `subject_code`; or `general_education`. Program pages come from
the reviewed source manifest. The other two kinds must cite
`discovered_from_retrieval_id`, a program page that this log archived for the
same university. `expected_heading` is the heading the page must carry.
Course descriptions have none: their heading must end with the subject code
in parentheses.

**What the schema enforces.** Refusals sent no request (`request_count` 0)
and have no HTTP status. `archived` means HTTP 200 and `not_modified` HTTP
304. Every outcome except these two carries a `detail`. A page's observed
heading and edition are recorded only for outcomes reached after parsing it.
An archived row's `observed_edition` equals its retrieval's
`stated_catalog_edition`, and the retrieval time falls between `started_at`
and `finished_at`. A retrieval is archived by at most one fetch. A
`not_modified` row may confirm only a retrieval that the same source archived.
Rows are never updated or deleted.

## Catalog review and publication (migration 0005)

| Table                        | Holds                                                                                                                                                                                                                  |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `candidate_review`           | Append-only reviewer decisions on candidates extracted from an archived retrieval: item key, extractor version, the candidate's SHA-256, decision (`approved`, `needs_review`, `rejected`), reviewer, time, and note. |
| `catalog_publication`        | Append-only audit trail of every publication attempt: target edition, outcome (`published`, `unchanged`, `rejected`, `failed`), who ran it, the plan fingerprint, a one-line detail, and a JSON summary.            |
| `catalog_publication_source` | The archived retrievals an attempt read, with the extractor version and the fingerprint of the extraction it validated.                                                                                               |

**Decisions are bound to what was reviewed.** A decision names the
extractor version and the SHA-256 of the exact candidate the reviewer saw.
A later extraction that reads the page differently is not covered: the
decision is reported as stale and nothing is published under it. The
latest decision on an item key is the effective one; earlier decisions stay
as history. Decisions are accepted only for retrievals that the fetch log
archived as verified (`source_fetch.outcome = 'archived'`).

**Publication writes catalog rows atomically.** One publication validates
the decided candidates of one or more retrievals for one catalog edition
and then writes, in one transaction, the edition, programs and their
editions, courses and versions, requisite rules, requirement sets with
groups, options, constraints, and overlap policies, plus the citations
they need and its `published` audit row. A record already stored
identically is reused, so repeating a publication of the same validated
source version changes nothing (`unchanged`). A record stored differently
is a conflict and is never overwritten. Validation failures write only a
`rejected` row; a failure while writing rolls everything back and then
writes only a `failed` row.

**Provenance of published rows.** Every row cites a `source_citation`
created from the candidate's exact text and location. Rows published from
`approved` decisions are `verified` and cite an approved citation that names
the reviewer and time of that decision; rows published from `needs_review`
decisions keep their source text, are `needs_review`, and cite a pending
citation, so the engines report them as unknown. A successful attempt names
a published catalog edition and its plan fingerprint (the schema checks
both).

## Passage index (migration 0006)

Derived data for the optional retrieval layer (RAG): quotable sections of
archived official pages. Every row can be regenerated from the immutable
archive, nothing here is a catalog fact, and the eligibility, audit, and
roadmap code never reads these tables. An empty or damaged index only makes
the evidence search report `index_empty` or `index_unavailable`.

| Table               | Holds                                                                                                                                                                                                                                                                         |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `passage_source`    | One indexed archived page per university, source key, and stated catalog edition (its years): the retrieval it was read from, the source identity copied from the fetch log (program kind and key, or subject), the stated edition text, the page heading, the document SHA-256, the normalizer version. |
| `passage`           | Immutable passages of a page: a stable chunk key (`<university>:<source>:<YYYY-YYYY>:<16 hex>`, derived from identity, heading path, and text), its ordinal, heading path (JSON array, page heading first), the exact normalized text, a locator (element path, line, column), and the SHA-256 of its text. |
| `passage_fts`       | SQLite FTS5 index over `heading_text` and `body_text` of `passage` (external content, `porter unicode61` tokenizer), kept in step by insert and delete triggers. Its shadow tables (`passage_fts_data`, `_idx`, `_docsize`, `_config`) are SQLite's own.                          |
| `embedding_model`   | An embedding model identity: model name, the runtime's content digest, dimensions, and input format. Vectors of different identities are never compared.                                                                                                                       |
| `passage_embedding` | One unit-length, little-endian float32 vector per passage and model, with the passage text hash it was computed from.                                                                                                                                                          |

**Integrity.** A `passage_source` must cite a retrieval of its own university
that states the recorded edition and holds the recorded bytes (trigger). Pages
and passages are never updated (triggers): a page archived again with other
bytes is replaced by deleting its vectors, passages (and FTS rows), and source
row, then inserting the new page, in one savepoint. A vector must have exactly
`4 x dimensions` bytes and match its passage's current text hash (trigger).
Reads re-check each passage's SHA-256, so a corrupted row is withheld, not
served. Requires SQLite with FTS5 (bundled with standard Python builds, like
JSON1).

## Repositories

Code outside `persistence` reaches the database only through units of work.
Repositories take and return immutable `academic_advisor.domain` objects and
raise its typed errors:

```python
database = Database.open(settings.database_path)
with database.read() as unit:  # one consistent snapshot; writes are refused
    plan = unit.plans.get(student_id)
with database.write() as unit:  # BEGIN IMMEDIATE: all of it commits, or none
    unit.students.require_progress_version(student_id, expected_version)
    unit.actions.decide(student_id, request_id, ActionStatus.APPLIED)
    unit.plans.select_program(student_id, SelectionRole.MINOR, edition_id, source=source)
```

| Repository    | Tables                                                                                                                   | Writes                                                                         |
| ------------- | ------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------ |
| `catalog`     | universities, editions, programs, courses, requisites, requirements, overlap policies                                    | none: catalog data enters through `publication`                                |
| `provenance`  | `university` registration, `source_document` (metadata and bytes), `source_retrieval`, `source_fetch`, `source_citation` | catalog ingestion only: institutions, archived retrievals, the fetch log       |
| `students`    | `student`, `onboarding_session`, `onboarding_answer`                                                                     | profile, onboarding progress                                                   |
| `plans`       | `student_plan`, `student_program_selection`, `plan_change`                                                               | catalog year, major and minor, with history                                    |
| `evidence`    | `course_attempt`, `external_credit`, `eligibility_evidence`, `starting_course_preference`, `experience_record`           | records, code resolution, retraction                                           |
| `actions`     | `action_request`                                                                                                         | proposals and their one decision                                               |
| `audits`      | `audit_run`, `audit_run_program`, `audit_*_result`, `requirement_allocation`                                             | immutable snapshots and previews                                               |
| `publication` | `candidate_review`, `catalog_publication`, `catalog_publication_source`; writes the catalog tables                       | reviewer decisions, atomic publication of validated plans, the publication log |
| `passages`    | `passage_source`, `passage`, `passage_fts`, `embedding_model`, `passage_embedding`                                      | the passage indexer (pages) and the embedding run (vectors); derived data only |

`catalog.load_requirement_graph(plan)` loads one plan's merged requirement
graph in a single snapshot (see `domain/graph.py`). It includes every body of
rules, even missing ones, and each course named by an explicit option. Each
course appears once, with links to all of its requirement groups, plus the
prerequisite ancestors reachable through requisite trees (cycles terminate).
It also includes their requisite rules and the overlap policies of the
involved editions. `catalog.find_course_versions(edition, course_ids)` returns how one
edition describes several courses (absent ones are not described), which the
degree audit needs for a student's credited courses. `catalog.list_program_offerings` lists majors or minors
with the completeness of their stored rules (`verified`, `needs_review`, or
`missing`), so a program without verified rules is never presented as fully
supported.

Rules the repositories check before any SQL runs (the schema stays the final
authority for everything it can express):

- **Duplicates and conflicts are reported, never overwritten.** Each of these
  counts as the same active record:
  - an attempt of the same course in the same term, whether resolved or still
    unresolved under the same reported code (an unknown term is one term);
  - external credit with the same source and term;
  - eligibility evidence of the same kind and target;
  - an identical experience.

  The repository raises `DuplicateRecordError` when the new record says the
  same thing, and `ConflictingRecordError` when it contradicts it. Both name
  the existing id.
- **Confirmation matches the write.** A roadmap or chat write, or a plan
  change that cites a request, needs an *applied* request of the same student
  and channel. Its kind must match the write: completion
  `mark_course_completed`, reversal `reverse_course_completion`, starting
  course `set_starting_course`, placement, waiver, or permission
  `record_eligibility_evidence`, experience `record_experience`, and the three
  plan kinds. Its targets (course, role, program edition, catalog edition)
  must match exactly. A request authorizes one write; reusing it is a
  conflict.
- **Interactive input stays self-reported.** Roadmap and chat writes cannot be
  verified and record only completions. They can never create transfer or exam
  credit, because no action kind authorizes it. They cannot retract verified
  records. Retracting external credit, eligibility evidence, or experience, and
  clearing a starting course, happen only in the forms.
- **Stale or expired confirmations are refused.** Applying a request requires
  that it has not expired. The student's `progress_version` must also still
  equal the version the preview was computed for (`StaleVersionError`).
- **Plan changes never touch academic history.** Each change writes the plan or
  selection row, the plan's `updated_at`, and one `plan_change` row, all in one
  savepoint. Setting the value already in place changes nothing and returns
  None. A program must fit the role, belong to the plan's university, and come
  from a published edition.
- **References are consistent.** Courses, equivalent courses, and context
  editions belong to the record's university. A resolved attempt's course has
  the reported code. A starting course is described by the published edition
  it was chosen from.
- **Onboarding.** A student has at most one open session: `initial` before
  completion, `edit` after. Completing a session marks the profile completed.
  Closed sessions are final. The questions, and which of them must be answered
  before completion, are defined by `services.onboarding`, not by the
  repository.
- **Audit runs.** A preview belongs to exactly one request, and a request has
  at most one preview. Allocations use completed, unretracted credit of the same
  student. Any further use of that credit must cite a verified `course_sharing`
  policy that allows or limits sharing.
- **Archives are content-addressed and append-only.**
  `provenance.archive_retrieval` stores a document's bytes once per SHA-256. It
  compares the bytes, so a repeated retrieval of unchanged content shares the
  existing document. It adds a new `source_retrieval` in the same savepoint.
  The document keeps the media type it was first archived with, and each
  retrieval's metadata records what its response declared.
  `provenance.record_fetch` appends one log row.
  `register_university` is idempotent for identical names and reports other
  names as a `ConflictingRecordError`. Only the catalog ingestion workflow
  writes these tables.
- **Parameter binding only.** Every statement is a constant string, and values
  are always bound parameters. `tests/test_repository_sql_safety.py` checks this
  statically.

## Enforced by the database versus by services

The database enforces types, formats, and ranges; referential integrity,
including the composite keys for edition and university isolation and
role/kind matching; uniqueness; tree shape; source immutability; review and
provenance rules; the confirmation requirement for roadmap and chat writes;
retraction freezing; progress-version bumps; and the allocation guard. The
repositories add the checks listed under [Repositories](#repositories).

Services and engines own everything that needs academic reasoning:
eligibility (`eligible` / `blocked` / `unknown`), degree applicability and
allocation choices, overlap-policy interpretation, preview contents, token
expiry and reuse checks against the clock, and the decision whether a course
may be marked complete.

Not modeled yet, by design: course equivalences from renumbering or
cross-listing, department-approved requirement substitutions, more than one
minor (the selection key would be relaxed by a new migration), and
replacing or withdrawing published catalog facts within an edition
(publication only adds; a changed fact is reported as a conflict). Each
needs its own verified source statements or workflow before it gets a
table.
