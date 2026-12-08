# Integration and acceptance testing

How the whole system is checked end to end, which checks need a local
Ollama, and the commands that were actually run with their recorded
results. Everything uses SYNTHETIC catalogs and students in temporary
databases; no check needs the internet or real student data, and nothing in
this repository downloads a model.

## The suites

| Suite | Command (backend commands from `backend/`) | Needs | Runs |
| ----- | ------------------------------------------ | ----- | ---- |
| Backend unit, API, and acceptance tests | `.venv/bin/python -m unittest discover -s tests -t .` | nothing | always |
| Backend acceptance only | `.venv/bin/python -m unittest -v tests.test_acceptance` | nothing | always |
| Frontend tests, incl. the acceptance journey | `npm test` (from `frontend/`) | nothing | always |
| Ollama smoke test | `.venv/bin/python -m academic_advisor.assistant smoke` | a local Ollama with the models | by hand |
| Live end-to-end tests | `ADVISOR_LIVE_OLLAMA_TESTS=1 .venv/bin/python -m unittest -v tests.test_live_ollama` | a local Ollama with the models | opt-in |
| Live-test harness dry run | see [below](#dry-run-of-the-live-harness-without-models) | nothing | by hand; checks wiring, never a model |

In the routine suites the local model is either unreachable (a loopback
port nothing listens on), a scripted stand-in, or `tests/ollama_fixtures.py`:
a SYNTHETIC stand-in of the Ollama HTTP API on 127.0.0.1 (deterministic
hashed-word embeddings and fixed answers that only cite ids they were
given), so the real HTTP client, embedder, retriever, advisor, status check,
and smoke test run without a model. It is not a language model and proves
nothing about one.

## What the acceptance checks cover

| Requirement | Routine checks | With a real model (opt-in) |
| ----------- | -------------- | -------------------------- |
| Onboarding from scratch; academic start kept apart (completed, documented placement, planned start, self-taught experience) | `test_acceptance` `test_onboarding_from_scratch_keeps_every_kind_of_start_apart` | |
| SQL persistence and reload (a new app on the same file) | same test, and the minor journey; frontend `src/acceptance/StudentJourney.test.tsx` (reload with an empty cache) | |
| Minor journey: computing major, no minor -> add the mathematics minor -> merged graph, shared course once -> both views -> chat change -> remove the minor -> reload; history preserved, overlap counted once, Ollama offline | `test_minor_journey_with_chat_changes_and_reload_while_ollama_is_offline`; frontend `StudentJourney.test.tsx` | |
| Rectangle and circle views show the same saved statuses | frontend journey (both views compared with the backend's payload after every change); backend: one roadmap payload, pathway filters change no status | |
| Chat preview, explicit confirm, apply, duplicate confirmation (replayed, never applied twice; a new key on a used token is refused) | minor journey test; frontend journey | `LiveJourneyTests` (the real model reads the request; only the confirmation applies it) |
| Locked (red) course denied from chat, from its node, and in a chat batch | minor journey test; frontend journey | both live journey and RAG tests |
| Major switch computing -> health and back, records preserved, green/orange reclassified | `test_major_switch_preserves_records_and_reclassifies_green_and_orange` | `test_major_switch_with_real_explanations_keeps_every_record` |
| Ollama offline, hanging, malformed, failing, empty: bounded, reported, progress unchanged | `test_ollama_failures_are_bounded_reported_and_change_nothing`; `test_api_assistant_status`; frontend "AI advisor unavailable" tests | the live RAG test ends with Ollama unreachable |
| Official catalog passages -> embeddings -> hybrid retrieval -> SQL audit facts -> grounded answer; every cited passage and fact citation resolves to a verified archive | `RagAcceptanceTests.test_hybrid_rag_answer_cites_verified_passages_then_falls_back_offline` (SQL join passage -> passage source -> retrieval -> fetch `archived`; fact citations `approved`) | `test_real_models_answer_from_verified_passages_and_fall_back_offline` (facts identical to the answer without a model) |
| A model response never promotes a claim (status, invented course or source, uncited credit, extra "verified" field, a course the student did not type); unknown catalog material stays unknown | `RagAcceptanceTests.test_model_output_never_promotes_unverified_claims` | wording is shown only when checked |
| Startup check detects Ollama and the models without delaying or stopping the server | `test_api_assistant_status` `StartupCheckTests`; `test_main` (log configuration) | |
| Mocked unit cases: normal, empty, malformed, error, timeout, model missing, not running, not installed | `test_assistant_status`, `test_assistant_smoke`, `test_assistant_ollama` | |

## Running the real-model checks

Install Ollama and the models yourself first (see the README section
"Setting up the local models"): `ollama pull qwen3:8b` and `ollama pull
embeddinggemma`, then `ollama list` shows both. Start the server with
`ollama serve` only if `ollama list` says it cannot connect. Then, from
`backend/`:

```bash
.venv/bin/python -m academic_advisor.assistant smoke
ADVISOR_LIVE_OLLAMA_TESTS=1 .venv/bin/python -m unittest -v tests.test_live_ollama
```

The live tests read `OLLAMA_BASE_URL`, `OLLAMA_CHAT_MODEL`,
`OLLAMA_EMBED_MODEL`, `OLLAMA_CHAT_TIMEOUT_SECONDS`, and
`OLLAMA_EMBED_TIMEOUT_SECONDS` from the environment (raise the chat limit on
a slow machine: the first answer includes loading the model). They first
run the smoke test and fail with its diagnosis, including the `ollama pull`
commands, if the setup is not ready; they never download anything. A real
model's wording varies, so they assert only what must hold for any model
and print what the model did (its narrative status and statements) for a
person to read: a `checked` wording cites only provided facts and
passages; any other outcome (for example `uncited_statement` or `timeout`)
shows no wording, and the verified facts stay exactly as without a model.

### Dry run of the live harness without models

To check the live tests' wiring on a machine without models, serve the
SYNTHETIC stand-in and point the tests at it. This exercises the plumbing
only; the stand-in names itself `qwen3:8b` and `embeddinggemma` but is not
a model:

```bash
.venv/bin/python -m tests.ollama_fixtures --port 11500      # leave running; Ctrl+C stops it
ADVISOR_LIVE_OLLAMA_TESTS=1 OLLAMA_BASE_URL=http://127.0.0.1:11500 \
    .venv/bin/python -m unittest -v tests.test_live_ollama
```

## Recorded results

Run on 2026-11-07 on the development machine: Oracle Linux 9 (x86_64, 2
vCPUs, 15 GB RAM), Python 3.12.13 (backend virtual environment), Node.js
26.13.0. **Ollama is not installed on this machine** (no `ollama` command;
nothing listens on 127.0.0.1:11434), so no check below ran against a real
model.

| Command | Result |
| ------- | ------ |
| `.venv/bin/python -m unittest discover -s tests -t .` | `Ran 1631 tests in 152.718s`, `OK (skipped=5)`: the 4 live Ollama tests and the opt-in live catalog test are skipped |
| `.venv/bin/python -m unittest -v tests.test_acceptance tests.test_live_ollama` | 6 acceptance tests `ok`, 4 live tests skipped (`Ran 10 tests in 7.164s`) |
| `.venv/bin/ruff check .`, `.venv/bin/ruff format --check .`, `.venv/bin/mypy` | no findings (mypy: `Success: no issues found in 281 source files`) |
| `.venv/bin/python -m academic_advisor.api.contract --check ../frontend/src/api/generated/contract.ts` | `... is up to date.` |
| `.venv/bin/python -m tests.export_frontend_fixtures`, run twice | identical output both times; the 85 existing fixture files byte-identical; 20 new files (`journey-*.json`, `assistant-status-*.json`) |
| `npm test` (frontend) | `Test Files 30 passed (30)`, `Tests 331 passed (331)` |
| `npm run lint`, `npm run typecheck`, `npm run build` | no findings; build succeeded |
| `.venv/bin/python -m academic_advisor.assistant smoke` | exit status 3: `[not_installed] server Ollama is not reachable at http://127.0.0.1:11434 ([Errno 111] Connection refused). No 'ollama' command is on the PATH either.`; models, chat, and embedding `skipped`; `Next:` install from https://ollama.com/download, `ollama pull qwen3:8b`, `ollama pull embeddinggemma` |
| `.venv/bin/python -m academic_advisor.assistant smoke --json --timeout 2` | exit status 3; `"result": "not_installed"` with the same steps and advice as JSON |
| `.venv/bin/python -m academic_advisor.assistant smoke --base-url https://api.example.com` | exit status 2: `Configuration error: OLLAMA_BASE_URL must be a local Ollama address ... Hosted model services are not supported.` (nothing contacted) |
| `ADVISOR_LIVE_OLLAMA_TESTS=1 .venv/bin/python -m unittest tests.test_live_ollama` | exit status 1: all 4 tests fail with the smoke diagnosis above (`Result: not_installed (exit status 3)` and the `ollama pull` commands); nothing downloaded |
| Dry run against the stand-in (commands above) | smoke: all four steps `ok`, exit 0; live tests: 4 `ok` in about 3 s (wiring only, not a model) |
| `python -m academic_advisor` on a scratch database, then `npm run preview` and `curl http://127.0.0.1:4173/api/v1/health/assistant` through the preview proxy | the server started at once and logged `WARNING:  AI advisor unavailable: nothing answers at http://127.0.0.1:11434 and no 'ollama' command was found on this computer's PATH, ... The degree planner works without it (...). Diagnose with: python -m academic_advisor.assistant smoke`; the endpoint answered 200 with `state` `unavailable`, `ollama` `not_installed`, models `unknown` (also with `?refresh=true`); `/api/v1/health` and `/api/v1/health/ready` answered 200 |
| Mutation check of the new code (28 mutations of the status check, smoke test, API route, startup check, launcher logging, version validation, and the advisor pane's status handling) | all 28 detected by the tests (two gaps found on the first run, a whitespace-only chat answer and version validation, were closed with tests) |

### Not run here

- The live end-to-end tests and the smoke test against a real Ollama with
  `qwen3:8b` and `embeddinggemma`: Ollama is not installed on this machine,
  and installing it and downloading the models (several gigabytes) was left
  to the operator. Run the two commands under [Running the real-model
  checks](#running-the-real-model-checks) on a machine with the models and
  add the results here.
- A browser: there is none on this machine, so the frontend was checked with
  Vitest (jsdom) and the built app through `vite preview` and `curl`.
