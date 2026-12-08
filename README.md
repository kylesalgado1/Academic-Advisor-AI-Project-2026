# Academic Advisor

A local-first academic degree roadmap planner. A student chooses a university
and catalog year, a major, and optionally a minor, records where they are
starting from, and sees a prerequisite roadmap as rectangle cards (default) or
circular nodes. The first target institution is California State University,
Sacramento.

Course, prerequisite, and requirement data enter the system only from versioned
official catalog sources with recorded provenance. When official data is
missing or unverified, the app reports that it needs review instead of
guessing. Test fixtures are synthetic and labeled as such.

Component boundaries and public contracts are in
[docs/architecture.md](docs/architecture.md).

## Prerequisites

- Python 3.12 or newer
- Node.js `^22.22.2`, `^24.15.0`, or `>=26` (26 LTS recommended; see
  `frontend/.nvmrc`). `npm ci` refuses unsupported versions.
- Optional, for the local assistant only: [Ollama](https://ollama.com). Nothing
  else requires it.

## Backend (FastAPI)

```bash
cd backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -c constraints.txt -e ".[dev]"
.venv/bin/python -m academic_advisor            # add --reload while developing
```

The API listens on <http://127.0.0.1:8000>: health at
<http://127.0.0.1:8000/api/v1/health>, interactive docs at
<http://127.0.0.1:8000/docs>. On Windows use `.venv\Scripts\python`.

Checks (run from `backend/`):

```bash
.venv/bin/python -m unittest discover -s tests -t .
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy
```

The suite needs no network, no Ollama, no model, and no real student data:
everything runs on SYNTHETIC catalogs in temporary databases. It includes
end-to-end acceptance tests (`tests/test_acceptance.py`: onboarding from
scratch, persistence across a restart, adding and removing a minor, chat
changes, locked courses, a major switch, cited catalog answers, and every
Ollama failure). Tests that need a real local Ollama are opt-in; see
[docs/integration.md](docs/integration.md) for the commands and recorded
results.

Settings are read from the environment. To override defaults, copy
`backend/.env.example` to `backend/.env`; the launcher reads `./.env`
automatically (or a file passed with `--env-file`), and variables already set
in the shell take precedence. Invalid settings stop startup with exit status 2.

| Variable                | Default                         | Meaning                                                            |
| ----------------------- | ------------------------------- | ------------------------------------------------------------------ |
| `ADVISOR_HOST`          | `127.0.0.1`                     | Bind address. Keep loopback: the API has no authentication.        |
| `ADVISOR_PORT`          | `8000`                          | TCP port, 1-65535.                                                 |
| `ADVISOR_LOG_LEVEL`     | `info`                          | `critical`, `error`, `warning`, `info`, `debug`, or `trace`.       |
| `ADVISOR_DATABASE_PATH` | `data/academic_advisor.sqlite3` | SQLite file; relative paths resolve against the working directory. |
| `ADVISOR_CORS_ORIGINS`  | the frontend's dev and preview origins (ports 5173 and 4173 on `127.0.0.1` and `localhost`) | Comma-separated loopback origins allowed to call the API from a browser, or `none`. |

### Database

Create the database, or upgrade it to the current schema. This is safe to
repeat. Then check its state:

```bash
.venv/bin/python -m academic_advisor.persistence migrate
.venv/bin/python -m academic_advisor.persistence status   # exit 1 if migrations are pending
```

Both commands take `--database PATH`. Otherwise they use
`ADVISOR_DATABASE_PATH`, read like the launcher reads its settings. The schema,
the migration rules, and what the database enforces are described in
[docs/database.md](docs/database.md). Application code reads and writes it
only through the typed repositories of `persistence.Database` units of work
([docs/database.md#repositories](docs/database.md#repositories)). The database holds student records: it
is created readable only by you and is ignored by version control. No catalog
data is bundled; catalog facts enter only through reviewed, source-backed
publication.

### Official catalog sources

Catalog data starts as archived official pages. The archiver fetches only
the pages you name, from the hosts allowlisted in the reviewed source
manifest (`catalog.csus.edu`). It honors robots.txt, sends one request at a
time with pauses, and enforces time, retry, and size limits. It archives a
page only if the page's heading and stated catalog edition verify. Every
attempt is logged, including failures:

```bash
.venv/bin/python -m academic_advisor.catalog sources                 # manifest: hosts, layout, program pages
.venv/bin/python -m academic_advisor.catalog fetch --all             # or: fetch computer-science-bs ...
.venv/bin/python -m academic_advisor.catalog discover 1              # links on archived retrieval 1 (offline)
.venv/bin/python -m academic_advisor.catalog fetch-discovered 1 courses-csc general-education
.venv/bin/python -m academic_advisor.catalog history
```

Archived pages can then be read into review candidates, offline and
read-only (nothing is published):

```bash
.venv/bin/python -m academic_advisor.catalog extract 1               # one archived retrieval
.venv/bin/python -m academic_advisor.catalog extract --source courses-csc --json
```

Each course, requisite expression, requirement group, and statement is
printed with its status (`parsed`, `needs_review`, `malformed`) and flags,
and the JSON form adds exact source locations.

`fetch` accepts `--expect-edition 2026-2027` (archive only pages that state
that edition) and `--force` (refetch a source archived in the last 6 hours).
The commands take `--database PATH` like the persistence tool, and
`--manifest PATH` for another manifest. Archived pages are evidence, not
published catalog data.

### Reviewing and publishing catalog data

Catalog facts reach the catalog only through explicit, named reviewer
decisions on candidates regenerated from the archive, followed by a
validated, all-or-nothing publication per catalog edition:

```bash
.venv/bin/python -m academic_advisor.catalog review show 4           # items, proposals, blockers
.venv/bin/python -m academic_advisor.catalog review approve 4 document "course:CSC 20" --by "Your Name"
.venv/bin/python -m academic_advisor.catalog review needs-review 4 "requisites:CSC 130" --by "Your Name"
.venv/bin/python -m academic_advisor.catalog review reject 1 group:t3 --by "Your Name" --note "GE section"
.venv/bin/python -m academic_advisor.catalog validate --edition 2026-2027 1 4 5   # dry run
.venv/bin/python -m academic_advisor.catalog publish --edition 2026-2027 --by "Your Name" 1 4 5
.venv/bin/python -m academic_advisor.catalog publications            # audit trail
.venv/bin/python -m academic_advisor.catalog minors --edition 2026-2027   # minor status (read-only)
```

`approve` publishes an item as verified and is refused when its reading is
ambiguous or incomplete; `needs-review` keeps an official statement visibly
unknown (source text only); `reject` leaves it out. `course:*` and
`requisites:*` select every item of that kind (`--skip-blocked` leaves out
the ones the decision does not fit). `validate` and `publish` report every
problem with the item it concerns and how to resolve it; they exit with
status 1 when validation fails or nothing could be written. Publishing is transactional: everything is
written, or nothing; repeating it changes nothing; and records already
published differently are reported as conflicts, never overwritten. The
rules are in [docs/architecture.md](docs/architecture.md) ("Review,
validation, and publication"). `minors` reports each minor's official page,
the catalog years its archived pages state, and whether an edition
publishes it as `supported`, `pending_review` (selectable only with
pending-availability guidance), or `unavailable` ("Minor catalogs").

### Prerequisite eligibility

`academic_advisor.eligibility` decides whether a student may take a course
(`eligible`, `blocked`, or `unknown`, with reasons, missing requirements,
and catalog diagnostics such as cycles) from published requisite rules and
the student's records. It is a pure library for the application services:
it has no command, reads no database, and never consults the selected
major or minor. Missing or unverified rules are always `unknown`. The rules
it applies are in [docs/architecture.md](docs/architecture.md) ("Evaluation
contract").

### Degree audit and plan changes

`academic_advisor.audit` decides, from published rules and the student's
earned credit, whether each completed course `counts`, `does_not_count`, or
is `undetermined` toward the selected major, minor, general education, and
graduation rules, and the status of every requirement, with reasons and
sources. It never guesses: missing or unreviewed rules, unverified credit,
and double use without a verified sharing policy are `undetermined`, and a
course is reported as not counting only when every rule of the plan is
published and verified. A plan is one major plus an optional minor: the
audit also checks the combination against published program restrictions
and the minor's publication status (absent policies are needs review, never
guessed) and reports major, minor, general education, graduation, and
overall progress, counting each course's units once.
`academic_advisor.roadmap` builds the single course graph both roadmap views
render (each course once, prerequisite edges with their sources and the
AND/OR groups of their rule, each group with its number of parts, pathway
filters, and green/orange/yellow/red/needs-review statuses).
`academic_advisor.services.degree_plan` previews a major, catalog-year, or
minor change (add, change, remove) side by side with its conflicts and
unresolved policy questions, and applies it in one transaction (plan
setting, history entry, re-evaluated audit snapshot), never touching
recorded coursework. The rules are in [docs/architecture.md](docs/architecture.md)
("Audit contract", "Combined plans", "Roadmap graph", "Degree plan").

### Course completion in the planner

`academic_advisor.services.course_commands` is the one command service that
changes a course's records, for clicks, taps, and keyboard input on the
roadmap and, later, confirmed chat requests. It marks an available course
completed, reverses a self-reported completion, records the planned starting
course of a subject, or attaches a self-reported placement, waiver, or
permission. Every change is previewed first: the course reference (an id, a
code such as `csc15`, or a title) is resolved against the published catalog,
or an ambiguity is returned to ask about; the change is decided by the same
rules for both sources; and its effect on every status is shown, without
writing any record. A change that can be made comes with a short-lived,
one-time confirmation token. Only the student's confirmation applies it, in
one transaction that checks the token, the student, the source, an
idempotency key (a repeated confirmation is replayed, never applied twice),
that nothing changed since the preview, and the student's consent to every
other course the change touches.

The decisions come from `academic_advisor.services.course_transitions` and
the pure rules of `academic_advisor.roadmap`. Only an available (yellow)
course can be marked completed; a locked (red) course is refused with its
unmet prerequisites, and a course whose prerequisites need verification is
refused too. A green or orange completion can be reversed; when other
recorded completions rely on it, they are reset only after the student
confirms exactly which ones, all in one transaction. A planned starting
course or a placement is never a completion or credit, and a placement is
accepted only where the course's published rule has a condition it can
meet. Any refusal or failure leaves every record unchanged.

Planner completions are self-reported planning data, labeled as such
everywhere. They are never verified, never transfer or exam credit, and not
an official transcript: verified records come only from the forms with a
stated verification source, and the university's official transcript and
degree audit remain authoritative. Switching the major, minor, or catalog
year, or newly published catalog rules, re-evaluate every status without
rewriting any record. The rules are in [docs/architecture.md](docs/architecture.md)
("Course state transitions", "Course commands").

### Catalog text retrieval (optional RAG index)

Archived official pages can be indexed as cited passages, so later
explanations can quote the catalog. The index is optional derived data: the
roadmap, onboarding, eligibility, and audits never read it, and quotes never
count as verified rules, transfer approvals, placements, or approved
double-use exceptions.

```bash
cd backend
.venv/bin/python -m academic_advisor.catalog index           # offline; repeatable
.venv/bin/python -m academic_advisor.catalog index-status --verify
```

`index` reads the latest verified archive of each source and stated catalog
edition, skips unchanged pages, replaces pages archived again with other
text, and repairs the full-text index if needed (`--rebuild` re-reads
everything). Search is SQLite FTS5 and needs no other service.
`GET /api/v1/students/{id}/evidence?q=...` searches only the student's
university, catalog year, major, and minor, and answers `no_match`,
`index_empty`, `edition_not_indexed`, or `index_unavailable` instead of
guessing.

Optional local embeddings (hybrid ranking) use Ollama, which you install
yourself (see [Setting up the local models](#setting-up-the-local-models-optional));
nothing downloads a model automatically:

```bash
cd backend
.venv/bin/python -m academic_advisor.assistant status         # model and stored vectors
.venv/bin/python -m academic_advisor.assistant embed          # bounded batches; resumable
.venv/bin/python -m academic_advisor.assistant search --student 1 "Who evaluates transfer credit?"
```

Settings (`backend/.env.example`): `OLLAMA_BASE_URL` (loopback only, default
`http://127.0.0.1:11434`), `OLLAMA_EMBED_MODEL` (default `embeddinggemma`),
`OLLAMA_EMBED_TIMEOUT_SECONDS`, and `ADVISOR_RETRIEVAL_EMBEDDINGS` (`auto` or
`off`). When Ollama is not running, the model is missing, a request times
out, or the stored vectors belong to another model version, retrieval falls
back to the FTS5 result and reports why (`fallback_reason`). Changing the
embedding model makes `embed` replace every stored vector.

### Local Ollama explanations and chat-driven changes (optional)

The roadmap's **Advisor** pane (collapsed under the course details, the same
in both views) answers questions such as "Why is CSC 130 locked?" or "What
changes if I switch from Computer Science to Health Science?". Every answer
starts from **verified facts** computed by the deterministic engines (the
prerequisite evaluation, the degree audit, and a read-only plan-change
preview), each with the official citation behind it, then lists what is
**not verified** (missing or unreviewed rules, self-reported records,
policies that need review) and the cited **catalog quotes** retrieved from
the passage index. A local chat model, when installed, only words an
explanation from these: its answer is shown only when every statement cites
a provided fact or quote and no statement contradicts a course's verified
status; otherwise the facts stand alone and the pane says why.

Requests such as "I completed CSC 15 and MATH 30", "I am starting at MATH
31", "I placed into MATH 31", "Add / change to / remove a math minor" become
**proposals**, validated by the same services as the roadmap, and are
previewed right away through the same endpoints a roadmap node or the minor
selector uses. "Review before saving" lists every course with what would
happen (saved, not allowed because it is locked, named twice, which course
did you mean, ...) and the status changes on the roadmap; nothing is saved
until the student clicks **Confirm**, and then all ready changes are saved
together, in one transaction, or none. A locked (red) course is never
completed from chat, even if another course of the same request would unlock
it. A confirmed change shows at once in both roadmap views and under "Latest
roadmap update", and a failed or stale confirmation says that nothing was
saved. Experience ("I have coding experience") and transfer, AP, IB, or exam
credit are never recorded from chat; the pane points to the history form.

The local model reads statements first, with a bounded JSON schema (a kind,
up to five course codes or titles, a minor or experience name, nothing
else). Its reading is data, never trusted: any other field (a grade, credit,
"verified", SQL...), a course code the student did not type, or a name not
in the message rejects it whole. Without the model (or when its reading is
rejected), fixed phrase rules still read explicit statements with course
codes, through the identical preview and confirmation; anything else says
that chat requests are unavailable and how to make the change on the
roadmap, in the plan bar, or in the history form.

#### Setting up the local models (optional)

Nothing in this project installs Ollama or downloads a model; you do that
yourself, once:

1. Install Ollama for your operating system from
   <https://ollama.com/download>, then check that the command works:
   `ollama --version`.
2. Make sure the Ollama server is running. Installers usually start it for
   you (as a desktop app or a system service). `ollama list` answers when it
   is running; only if it reports that it cannot connect, start the server
   yourself in a separate terminal with `ollama serve` (and leave it open).
3. Download the two models (this is the only step that downloads anything;
   the chat model is several gigabytes):

   ```bash
   ollama pull qwen3:8b          # chat model for explanations and request reading
   ollama pull embeddinggemma    # embeddings for the hybrid catalog-text retrieval
   ```

4. Verify: `ollama list` shows both models.
5. Smoke-test the setup from `backend/`. It talks only to the loopback
   address in `OLLAMA_BASE_URL`, needs no database, and never downloads
   anything:

   ```bash
   .venv/bin/python -m academic_advisor.assistant smoke           # add --json for a machine-readable report
   ```

   It checks that Ollama answers (`/api/version`), that both models are
   installed (`/api/tags`), that the chat model answers one small request,
   and that the embedding model returns one valid vector, each within a time
   limit (`--timeout`, default 5 s for the first two; the chat and embedding
   limits come from the settings or `--chat-timeout` / `--embed-timeout`).
   Each step prints `ok` or what went wrong and what to run next. Exit
   status: 0 everything works, 3 Ollama not installed, 4 installed but not
   running, 5 a model is missing, 6 timeout, 7 malformed response (for
   example another program answers at that address), 8 Ollama reported an
   error, 2 bad option or setting.
6. Optional: `ollama run qwen3:8b` loads the model and lets you try it in a
   terminal, and `.venv/bin/python -m academic_advisor.assistant embed`
   embeds the indexed catalog passages.

`qwen3:4b` is a configurable lower-resource alternative
(`OLLAMA_CHAT_MODEL=qwen3:4b`). Whether either model runs well depends on the
machine's RAM/VRAM; this project has not measured that, so check Ollama's
documentation for your hardware. A first answer includes loading the model;
raise `OLLAMA_CHAT_TIMEOUT_SECONDS` on a slow machine.

When the backend starts, it checks in the background whether Ollama answers
and has the configured models (two quick requests, nothing generated or
downloaded) and logs one line, for example "AI advisor unavailable: Ollama is
installed but nothing answers at http://127.0.0.1:11434 ..." with what keeps
working; startup never waits for it. `GET /api/v1/health/assistant`
(`?refresh=true` to check again) returns the same status for the app, and
the Advisor pane shows it when opened: "Local AI model ready", or "AI advisor
unavailable" with the reason (not installed, not running, no answer in time,
an error, or the chat model not installed, with the `ollama pull` command)
and a "Check again" button. The roadmap, setup, and every course and plan
change never depend on it.

With your models installed, the opt-in end-to-end tests run the SYNTHETIC
catalog through your real local models (embedding, hybrid retrieval, a
grounded answer whose citations are checked against the archived passages,
request reading, a major switch, and the offline fallback):

```bash
cd backend
ADVISOR_LIVE_OLLAMA_TESTS=1 .venv/bin/python -m unittest -v tests.test_live_ollama
```

They are skipped otherwise. [docs/integration.md](docs/integration.md) lists
every tested command and its recorded result.

| Variable                                 | Default                  | Meaning                                                                 |
| ---------------------------------------- | ------------------------ | ----------------------------------------------------------------------- |
| `OLLAMA_BASE_URL`                        | `http://127.0.0.1:11434` | Local Ollama only (loopback addresses); hosted services are refused.    |
| `OLLAMA_CHAT_MODEL`                      | `qwen3:8b`               | Chat model for explanations and reading requests.                       |
| `OLLAMA_EMBED_MODEL`                     | `embeddinggemma`         | Embedding model for the hybrid retrieval.                               |
| `OLLAMA_CHAT_TIMEOUT_SECONDS`            | `60`                     | Time limit of one chat request (0.5-600), including a cold model load.  |
| `ADVISOR_EXPLANATIONS`                   | `auto`                   | `off` never contacts the chat model (facts and quotes only).            |
| `ADVISOR_EXPLANATION_PASSAGES`           | `4`                      | Catalog passages retrieved per answer (0-10; 0 = no quotes).            |
| `ADVISOR_EXPLANATION_CONTEXT_CHARACTERS` | `6000`                   | Characters of passage text sent to the model per answer (500-40000).   |

Without Ollama (not installed, not running, the model not pulled, a timeout,
the model still loading, or an empty or malformed answer) everything else
works unchanged and the answer says, for example, "The local model is not
reachable; showing verified facts and catalog quotes only." The endpoint is
`POST /api/v1/students/{id}/advisor/messages` (`{"message": "..."}`); it
writes nothing. A course proposal's `action` is previewed with
`POST .../course-commands/batch/preview` and confirmed with
`.../batch/confirm` (or declined with `.../batch/cancel`); a minor proposal's
with `POST .../plan/changes/preview` and `.../plan/changes/confirm` with
`"source": "chat"`.

Known limitations: the wording check is lexical (it recognizes common
English status phrases such as "available", "eligible", "locked", "completed",
and "counts toward"; conditional sentences like "once you complete ..." are
checked only for citations and known courses), so the verified facts above
the wording remain the authority. The budget counts characters, not model
tokens. A chat request holds one kind of change (a message mixing a completion
and a starting course is read as one of them, and the other codes are named
in a note), at most five courses, and never a grade or term (add those in the
history form). The chat path has been tested with scripted stand-ins, a
SYNTHETIC loopback stand-in of the Ollama API, and an unreachable port, not
with a real model on the development machine (Ollama was not installed
there; see [docs/integration.md](docs/integration.md)).

### HTTP API

The API at `/api/v1` exposes everything above to the frontend and the
optional advisor; the interactive documentation at
<http://127.0.0.1:8000/docs> lists every endpoint with its request and
response schema. In short:

- **Catalog** (read-only): universities and their published catalog years,
  the programs of a year with how complete their rules are (and a minor's
  status: supported, pending review, or unavailable), a program's
  requirements, a course's description and prerequisite rule (a missing rule
  is reported as missing, never as "no prerequisites"), a course's
  prerequisite map, and the source citation behind every fact.
- **Students**: create and list local profiles, onboarding (catalog year,
  major, optional minor, a starting course per subject, academic history),
  the combined roadmap both views render, one course in full, the degree
  audit, and the plan with separate major, minor, and overall progress.
- **Changes** are always previewed first and then confirmed with the
  preview's `progress_version` and an `idempotency_key`: a stale preview is
  refused (409), and repeating a confirmation returns its first outcome
  instead of applying it twice. Course changes need the preview's one-time
  token. Plan changes (major, catalog year, adding, changing, or removing the
  minor) never touch recorded coursework.

Errors share one JSON format with a stable `code` (400 malformed JSON, 404
not found, 409 conflict with stored state, 415 not JSON, 422 invalid input,
503 database not ready). The API starts without a database:
`GET /api/v1/health/ready` reports whether the database is migrated and
whether any catalog is published, and an empty catalog is shown as empty,
never filled in. `GET /api/v1/health/assistant` reports whether the optional
local AI advisor can be used, and why not (always 200). It answers only requests addressed to this machine, and
browsers may call it cross-origin only from `ADVISOR_CORS_ORIGINS`.

## Frontend (React, TypeScript, Vite, Tailwind CSS)

```bash
cd frontend
npm ci
npm run dev
```

The app runs on <http://127.0.0.1:5173> and proxies `/api` to the backend.
A first visit creates a local profile and goes through a short step-by-step
setup: university and catalog year, major, an optional minor (none by
default), an optional planned starting course per subject, academic history,
and a review. Every choice comes from published catalogs only; a starting
course is a plan, never a completed course. History is recorded by kind, each
with its own form: a course taken at the university, transfer or exam
credit, a placement, waiver, or permission (never credit), and experience
without credit (never credit). Entries stay labeled self-reported unless they
were checked against a stated official document, and "not sure" is always an
answer. Each step is saved when the student continues, so setup can be
stopped and resumed at the same step. A returning student opens straight to
the saved roadmap. "Edit starting point & history" opens a settings overview
where the starting courses, history, and optional minor can be changed later
(a minor change is previewed first), and "Change plan" previews a major or
catalog-year change before applying it (an optional minor stays and is
checked again with the new major).

The roadmap's plan header shows the university, catalog year, major, and
optional minor, with concise progress of the major, the minor, and the whole
plan (each course's units counted once; "Needs review" where rules are not
verified). "Add minor" (or "Change minor" / "Remove minor") lists only the
minors the backend publishes for the student's catalog year, each with its
status ("Verified rules", "Rules pending review", or "Not available" with
the reason) and its official source. Any change is previewed first: the
requirements it adds or removes, added requirements not met yet, completed
courses shared with the major (counted in both only under a verified
policy, otherwise "needs review"), distinct units before and after, and
open policy questions; nothing changes until "Apply change". Both views then
show the one rebuilt graph: a course both programs name appears once, in
the shared band between the major's and the minor's bands, and the
"Highlight" switch offers Both (default), Major, Minor, and Shared without
changing any status. Everything about the student is stored by the backend;
the URL keeps only presentation choices (`?student=`, `view=circle`,
`highlight=`, `course=`), so a reload or a view switch never loses state. If
the backend is down, the page says so and recovers once it answers.

The default roadmap view draws the backend's course graph with
[React Flow](https://reactflow.dev) (MIT): every course once as a fixed
rectangle card (code, title, units, status icon and text, "Self-reported"
and "Shared" badges), in horizontal tracks for the major, courses shared
with the minor, the minor, general education, graduation, and other
coursework. Columns follow the prerequisite chains, so every line runs left
to right; the layout is computed deterministically in the browser from the
graph data alone. A solid arrow is a required prerequisite; a choice or a
nested group goes through a connector ("One of 2", "All of 3", with "+1
other" for a part that is not a course, such as a placement), and the lines
into a "One of" connector are dashed, so an alternative never looks
compulsory. Cards never move; the view pans and zooms (drag, mouse wheel,
pinch, or the zoom buttons) and "Fit to view" shows the whole roadmap. Tab
reaches the cards and the arrow keys move between them. Choosing a card
opens its details: its rule as a nested list, what is missing, and only the
actions the backend allows (mark an available course completed, or undo a
self-reported completion), each previewed and confirmed through the course
command service and recorded as self-reported planning data.

The circle view (`view=circle`, chosen with the "Roadmap view" switch, which
works with the arrow keys) is the same graph drawn with round nodes: each
circle shows the course code, the status icon, and a short status text, with
"Self-reported", "In progress", and "Shared" marks, and keeps the full
description as its accessible name. Both views use the same roadmap data,
lines and connectors, tracks (a shared major/minor course still appears
once), selection, highlight, keyboard moves, details pane, and course
actions; only node sizes differ (lines end on the circle outline and get
wider gaps). Switching never reloads or resets anything: a completion
confirmed in either view shows in both at once, a pending preview stays
open, and the view stays on the same course (or shows the whole roadmap
again if it showed all of it).

Motion is restrained and never carries meaning on its own: every status
always shows as an icon and words from the moment the backend confirms it.
A course marked completed draws its check mark in, the courses it unlocks
slide their arrow in, a completed course that a major change no longer
applies turns orange as its dash grows, a minor's branch fades in or out,
courses glide to their new places after a plan change or a switch between
rectangles and circles (a large roadmap fades in as a whole instead), and
the roadmap built by setup appears column by column, prerequisites first.
Each change, whatever caused it, is also listed under "Latest roadmap
update" (before and after statuses with icons, courses added and removed,
each with a way to show it) and announced once to screen readers. With the
system's "reduce motion" setting nothing moves and everything else is the
same. A locked course's details say why: each missing prerequisite with its
own status, a way to show it, and the ones available to take now. A
completion the roadmap cannot undo (a verified record, transfer or exam
credit) says why and opens the history where it is corrected. Slow answers
are safe: a preview that arrives after the student moved on is declined,
a second click never sends a second request, a confirmation on its way
always completes and is shown (or its failure announced), and the keyboard
focus never drops to the page when a course is redrawn or leaves the graph.

The typed client is compiled against `src/api/generated/contract.ts`, which
the backend generates from its OpenAPI document. After any API change,
regenerate it (and the SYNTHETIC test payloads in `src/test/fixtures/`):

```bash
cd backend
.venv/bin/python -m academic_advisor.api.contract ../frontend/src/api/generated/contract.ts
.venv/bin/python -m tests.export_frontend_fixtures
```

`backend/tests/test_api_contract.py` fails while the contract file is stale.

| Command             | Purpose                                                |
| ------------------- | ------------------------------------------------------ |
| `npm test`          | Run the Vitest suite once (`npm run test:watch` to watch) |
| `npm run lint`      | Lint with oxlint, including accessibility rules        |
| `npm run typecheck` | Type-check without building                            |
| `npm run build`     | Type-check, then build to `frontend/dist/`             |
| `npm run preview`   | Serve the built app on <http://127.0.0.1:4173>         |

If the backend uses a non-default host or port, copy `frontend/.env.example` to
`frontend/.env.local` and set `ADVISOR_API_PROXY_TARGET`.

## Repository layout

```text
backend/    Python package academic_advisor (src/) and unittest suite (tests/)
frontend/   React + TypeScript single-page app and Vitest suite
docs/       architecture.md (component boundaries and contracts), database.md (schema)
```

## Updating dependencies

- Backend: edit the ranges in `backend/pyproject.toml`, reinstall without the
  constraints file (`.venv/bin/python -m pip install -e ".[dev]"`), run the
  checks, then refresh the pins: keep the comment header of
  `backend/constraints.txt` and replace the rest with the output of
  `.venv/bin/python -m pip freeze --exclude-editable`.
- Frontend: `npm install <package>@<version>` updates `package-lock.json`;
  commit both files.
