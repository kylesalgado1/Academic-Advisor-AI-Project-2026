"""Full acceptance, end to end over HTTP, with no Ollama, model, or network.

Every check starts from a database file created by the migrations and goes
through the HTTP API only; all data is SYNTHETIC (no Sacramento State data,
no real student). The local model is offline (a loopback port nothing
listens on) or the SYNTHETIC loopback stand-in of
:mod:`tests.ollama_fixtures` (real HTTP, real client; not a language model).
The same scenarios against a real local Ollama are the opt-in tests in
:mod:`tests.test_live_ollama`.

``StudentJourneyAcceptanceTests`` (the minor-selector SYNTHETIC catalog: a
computing major, a health major, and a verified mathematics minor that may
share a course with the major under a verified policy):

* onboarding from scratch, with every kind of academic start kept apart
  (completed coursework, a documented placement, a planned starting course,
  self-taught experience), persisted in SQL and identical after a reload;
* the minor journey: no minor -> add the mathematics minor (merged graph,
  the shared course once, its units counted once) -> one payload for both
  views -> a chat request previewed, explicitly confirmed, applied, and
  replayed on a duplicate confirmation -> a locked course denied from chat
  and from its node -> the minor removed -> reload: history preserved;
* a major switch from computing to health and back (records preserved,
  green and orange reclassified, statuses restored);
* Ollama offline, hanging, malformed, or failing: every answer is bounded,
  says why, and never changes progress.

``RagAcceptanceTests`` (archived SYNTHETIC official pages -> review ->
publication -> passage index -> local embeddings -> hybrid retrieval ->
verified facts from the SQL audit -> a checked answer whose citations
resolve to verified archived passages; then Ollama offline -> lexical
fallback with the same facts; model output never promotes anything).
"""

from academic_advisor.assistant import (
    EmbeddingIndexer,
    OllamaClient,
    OllamaEmbedder,
)
from tests.acceptance_fixtures import (
    ONBOARDED,
    RECORD_ROWS,
    JourneyCase,
    RagCase,
)
from tests.advisor_fixtures import statements
from tests.api_fixtures import API
from tests.ollama_fixtures import USED_ENDPOINTS, FakeOllama


class StudentJourneyAcceptanceTests(JourneyCase):
    def test_onboarding_from_scratch_keeps_every_kind_of_start_apart(self) -> None:
        self.onboard()
        self.assertEqual(
            self.academic_history(),
            {
                "starting_points": [("SYNR 31", "planned")],
                "coursework": [
                    ("SYNC 10", "A", "self_reported_completed"),
                    ("SYNR 30", "B", "institution_verified_completed"),
                    ("SYNG 1", "A", "self_reported_completed"),
                    ("SYNE 5", "B", "self_reported_completed"),
                ],
                "placements": [("placement", "SYNR 40", "placement_or_permission")],
                "experiences": [("SYNC 30", "experience_only")],
                "external_credits": [],
            },
        )
        nodes = self.nodes()
        self.assertEqual(
            {code: node["status"] for code, node in nodes.items()}, ONBOARDED
        )
        # A planned start is a plan, a placement is not credit, experience is
        # neither: none of them completed anything.
        completed = {code for code, node in nodes.items() if node["completed"]}
        self.assertEqual(completed, {"SYNC 10", "SYNR 30", "SYNG 1", "SYNE 5"})
        self.assertTrue(nodes["SYNC 10"]["self_reported"])
        self.assertFalse(nodes["SYNR 30"]["self_reported"])
        self.assertEqual(nodes["SYNC 30"]["status"], "locked")
        self.assertNotIn("SYNR 31", nodes)  # planned, but no requirement names it

        # SQL persistence: a restarted server reads the very same state.
        snapshot = self.ok("GET", self.base)
        roadmap = self.roadmap()
        with self.reloaded() as restarted:
            self.assertEqual(restarted.get(self.base).json(), snapshot)
            self.assertEqual(restarted.get(f"{self.base}/roadmap").json(), roadmap)

    def test_minor_journey_with_chat_changes_and_reload_while_ollama_is_offline(
        self,
    ) -> None:
        self.onboard()
        before_minor = self.academic_history()
        status = self.ok("GET", f"{API}/health/assistant")
        self.assertEqual(status["state"], "unavailable")
        self.assertTrue(status["message"].startswith("AI advisor unavailable"))

        # 1. Add the mathematics minor: one merged graph.
        outcome = self.change_plan(
            {
                "kind": "add_minor",
                "program_edition_id": self.selector.programs["mathematics"],
            }
        )
        self.assertFalse(outcome["replayed"])
        roadmap = self.roadmap()
        nodes = {n["course_code"]: n for n in roadmap["roadmap"]["nodes"]}
        codes = [n["course_code"] for n in roadmap["roadmap"]["nodes"]]
        self.assertEqual(len(codes), len(set(codes)), "each course appears once")
        shared = nodes["SYNR 30"]
        self.assertTrue(shared["shared"])
        self.assertEqual(shared["pathways"], ["major", "minor"])
        self.assertEqual(
            sorted((link["scope"], link["use"]) for link in shared["links"]),
            [("major", "primary"), ("minor", "shared_by_policy")],
        )
        self.assertEqual(nodes["SYNR 31"]["status"], "available")
        self.assertFalse(nodes["SYNR 31"]["completed"])
        # The documented placement satisfies SYNR 40's rule without credit.
        self.assertEqual(nodes["SYNR 40"]["status"], "available")
        self.assertFalse(nodes["SYNR 40"]["completed"])
        self.assertEqual(nodes["SYNR 40"]["eligibility_result"]["bases"], ["placement"])
        self.assertEqual(nodes["SYNR 41"]["status"], "locked")
        # The shared course's units are counted once.
        overall = roadmap["progress"]["overall"]
        self.assertEqual(overall["shared_courses"], [shared["course_id"]])
        self.assertEqual(overall["distinct_units"]["certain_x100"], 900)
        self.assertEqual(overall["double_counted_units_x100"], 300)
        self.assertEqual(overall["requirement_uses"], 4)
        self.assertEqual(overall["courses_counting"], 3)

        # 2. Both views: one payload; the highlight filters change no status.
        ids = {n["course_id"] for n in roadmap["roadmap"]["nodes"]}
        pathways = {p["filter"]: p for p in roadmap["pathways"]}
        self.assertEqual(set(pathways["all"]["members"]), ids)
        self.assertEqual(pathways["shared"]["members"], [shared["course_id"]])
        self.assertLessEqual(set(pathways["minor"]["members"]), ids)
        for pathway in roadmap["pathways"]:
            self.assertNotIn("status", pathway)

        # 3. A chat request read by the fixed rules (the model is offline).
        reply = self.ask("I completed SYNR 40")
        self.assertEqual(reply["interpretation"]["reader"], "rules")
        self.assertEqual(reply["interpretation"]["model"], "unavailable")
        proposal = reply["proposal"]
        self.assertEqual(proposal["status"], "ready")
        self.assertFalse(proposal["committed"])
        self.assertFalse(
            self.nodes()["SYNR 40"]["completed"], "a proposal writes nothing"
        )
        preview = self.ok(
            "POST",
            f"{self.base}/course-commands/batch/preview",
            {
                "items": self.batch_items(proposal["action"]),
                "source": "chat",
                "expected_progress_version": proposal["progress_version"],
            },
        )
        self.assertEqual([i["status"] for i in preview["items"]], ["ready"])
        self.assertEqual(preview["proposed_by"], "assistant")
        self.assertEqual(
            [
                (c["course_code"], c["before"], c["after"])
                for c in preview["status_changes"]
            ],
            [("SYNR 40", "available", "counts")],
        )
        self.assertFalse(
            self.nodes()["SYNR 40"]["completed"], "a preview writes nothing"
        )
        key = self.key()
        confirm_url = f"{self.base}/course-commands/batch/confirm"
        applied = self.ok("POST", confirm_url, self.confirmation(preview, key))
        self.assertFalse(applied["replayed"])
        after_chat = self.records()
        self.assertEqual(after_chat[2]["SYNR 40"], "counts")
        # A duplicate confirmation replays; a new key on the used token is refused.
        replayed = self.ok("POST", confirm_url, self.confirmation(preview, key))
        self.assertTrue(replayed["replayed"])
        self.assertEqual(replayed["status_changes"], [])
        self.fails(
            "POST",
            confirm_url,
            self.confirmation(preview, self.key()),
            status=409,
            code="confirmation_already_used",
        )
        self.assertEqual(self.records(), after_chat)

        # 4. A locked course: refused from chat and from its node.
        locked = self.ask("I completed SYNC 30")["proposal"]
        self.assertEqual(locked["status"], "refused")
        self.assertIsNone(locked["action"])
        self.assertIn("locked", locked["message"])
        node = self.ok(
            "POST",
            f"{self.base}/course-commands/preview",
            {
                "operation": "mark_completed",
                "course": {"course_id": self.nodes()["SYNC 30"]["course_id"]},
            },
        )
        self.assertEqual(
            (node["decision"]["verdict"], node["decision"]["code"]),
            ("refused", "course_locked"),
        )
        self.assertIsNone(node["confirmation"])
        forced = self.ok(
            "POST",
            f"{self.base}/course-commands/batch/preview",
            {
                "items": [
                    {
                        "operation": "mark_completed",
                        "course": {"course_id": self.nodes()["SYNC 30"]["course_id"]},
                    }
                ],
                "source": "chat",
            },
        )
        self.assertEqual([i["status"] for i in forced["items"]], ["refused"])
        self.assertIsNone(forced["confirmation"])
        explanation = self.ask("Why is SYNC 30 locked?")["explanation"]
        self.assertEqual(explanation["narrative_status"], "unavailable")
        self.assertTrue(
            any("Not met for SYNC 30" in f["text"] for f in explanation["facts"])
        )
        self.assertEqual(self.records(), after_chat)

        # 5. Remove the minor: the chat completion stays, now not applied.
        self.change_plan(
            {
                "kind": "remove_minor",
                "program_edition_id": self.selector.programs["mathematics"],
            }
        )
        removed = self.nodes()
        self.assertTrue(removed["SYNR 40"]["completed"])
        self.assertEqual(removed["SYNR 40"]["status"], "not_applicable")
        self.assertFalse(removed["SYNR 30"]["shared"])
        self.assertEqual(removed["SYNR 30"]["status"], "counts")
        history = self.academic_history()
        self.assertEqual(
            history["coursework"],
            [*before_minor["coursework"], ("SYNR 40", None, "self_reported_completed")],
        )
        for kind in ("starting_points", "placements", "experiences"):
            self.assertEqual(history[kind], before_minor[kind])
        overall = self.roadmap()["progress"]["overall"]
        self.assertEqual(overall["double_counted_units_x100"], 0)
        self.assertEqual(overall["distinct_units"]["certain_x100"], 900)

        # 6. Reload: a restarted server shows exactly the same.
        roadmap = self.roadmap()
        snapshot = self.ok("GET", self.base)
        with self.reloaded() as restarted:
            self.assertEqual(restarted.get(f"{self.base}/roadmap").json(), roadmap)
            self.assertEqual(restarted.get(self.base).json(), snapshot)

    def test_major_switch_preserves_records_and_reclassifies_green_and_orange(
        self,
    ) -> None:
        self.onboard()
        computing = self.course_statuses()
        history = self.academic_history()
        explanation = self.ask("What changes if I switch to Health Science?")[
            "explanation"
        ]
        self.assertEqual(explanation["topic"], "major_switch")
        self.assertEqual(explanation["narrative_status"], "unavailable")
        self.assertEqual(
            self.course_statuses(), computing, "an explanation writes nothing"
        )

        self.change_plan(
            {
                "kind": "change_major",
                "program_edition_id": self.selector.programs["health"],
            }
        )
        health = self.nodes()
        self.assertEqual(self.academic_history(), history)
        # Completed computing courses stay completed but no longer count
        # (orange); general education still counts (green).
        for code in ("SYNC 10", "SYNR 30", "SYNE 5"):
            with self.subTest(code=code):
                self.assertTrue(health[code]["completed"])
                self.assertEqual(health[code]["status"], "not_applicable")
                self.assertEqual(health[code]["color"], "orange")
        self.assertEqual(health["SYNG 1"]["status"], "counts")
        self.assertEqual(health["SYNG 1"]["color"], "green")
        self.assertEqual(health["SYNP 10"]["status"], "available")
        self.assertEqual(health["SYNP 20"]["status"], "locked")
        self.assertNotIn("SYNC 30", health)

        self.change_plan(
            {
                "kind": "change_major",
                "program_edition_id": self.selector.programs["computing"],
            }
        )
        self.assertEqual(self.course_statuses(), computing)
        self.assertEqual(self.academic_history(), history)

    def test_ollama_failures_are_bounded_reported_and_change_nothing(self) -> None:
        self.onboard()
        before = self.records()
        fake = FakeOllama().start()
        self.addCleanup(fake.stop)
        self.use_ollama(fake.base_url, timeout=0.5)
        expected = {
            "hang": "timeout",
            "malformed": "malformed_output",
            "error": "service_error",
            "empty": "empty_output",
        }
        for mode, narrative in expected.items():
            with self.subTest(mode=mode):
                fake.mode = mode
                explanation = self.ask("Why is SYNC 30 locked?")["explanation"]
                self.assertEqual(explanation["narrative_status"], narrative)
                self.assertEqual(explanation["narrative"], [])
                self.assertTrue(explanation["facts"])
                reply = self.ask("I completed SYNC 20")
                self.assertEqual(reply["interpretation"]["reader"], "rules")
                self.assertEqual(reply["proposal"]["status"], "ready")
                self.assertFalse(reply["proposal"]["committed"])
                evidence = self.ok("GET", f"{self.base}/evidence?q=SYNC%2030")
                self.assertEqual(evidence["mode"], "lexical")
                self.assertEqual(self.records(), before)
        fake.mode = "ok"
        status = self.ok("GET", f"{API}/health/assistant?refresh=true")
        self.assertEqual(status["state"], "available")
        fake.stop()
        down = self.ok("GET", f"{API}/health/assistant?refresh=true")
        self.assertEqual(
            (down["state"], down["ollama"]), ("unavailable", "not_installed")
        )
        self.assertEqual(self.ask("I completed SYNC 20")["proposal"]["status"], "ready")
        self.assertEqual(self.records(), before)
        self.assertLessEqual(fake.paths(), USED_ENDPOINTS)


class RagAcceptanceTests(RagCase):
    def test_hybrid_rag_answer_cites_verified_passages_then_falls_back_offline(
        self,
    ) -> None:
        fake = FakeOllama().start()
        self.addCleanup(fake.stop)
        embedder = OllamaEmbedder(
            OllamaClient(fake.base_url, timeout_seconds=5), "embeddinggemma"
        )
        run = EmbeddingIndexer(self.store, embedder).run()
        self.assertIsNone(run.stopped)
        self.assertGreater(run.embedded, 0)
        self.assertEqual(run.remaining, 0)
        self.use_ollama(fake.base_url)
        roadmap = self.get("/roadmap")
        records = self.connection.execute(RECORD_ROWS).fetchone()

        # The blocked (red) course, explained from SQL facts and passages.
        node = self.node("SYN 20")
        self.assertEqual(node["status"], "locked")
        evidence = self.get("/evidence?q=prerequisite%20SYN%2020")
        self.assertEqual((evidence["status"], evidence["mode"]), ("found", "hybrid"))
        self.assertIsNone(evidence["fallback_reason"])
        explanation = self.ask("Why can't I take SYN 20 yet?")["explanation"]
        self.assertEqual(explanation["subjects"], ["SYN 20"])
        self.assertEqual(explanation["retrieval"]["mode"], "hybrid")
        self.assertEqual(explanation["narrative_status"], "checked", explanation)
        status_fact = next(
            f for f in explanation["facts"] if f["kind"] == "course_status"
        )
        self.assertIn(node["label"], status_fact["text"])
        provided = {f["key"] for f in explanation["facts"]} | {
            s["key"] for s in explanation["sources"]
        }
        cited = {key for st in explanation["narrative"] for key in st["sources"]}
        self.assertTrue(cited)
        self.assertLessEqual(cited, provided)
        self.assertTrue(any(key.startswith("S") for key in cited))
        self.assert_cited_from_verified_archives(explanation)

        # Ollama goes offline: lexical fallback, the same verified facts.
        fake.stop()
        offline = self.ask("Why can't I take SYN 20 yet?")["explanation"]
        self.assertEqual(offline["narrative_status"], "unavailable")
        self.assertEqual(offline["retrieval"]["mode"], "lexical")
        self.assertEqual(offline["retrieval"]["fallback_reason"], "ollama_unavailable")
        self.assertEqual(offline["facts"], explanation["facts"])
        self.assertTrue(offline["sources"])
        self.assert_cited_from_verified_archives(offline)
        self.assertEqual(self.get("/roadmap"), roadmap)
        self.assertEqual(self.connection.execute(RECORD_ROWS).fetchone(), records)
        self.assertLessEqual(fake.paths(), USED_ENDPOINTS)

    def test_model_output_never_promotes_unverified_claims(self) -> None:
        fake = FakeOllama().start()
        self.addCleanup(fake.stop)
        self.use_ollama(fake.base_url)
        roadmap = self.get("/roadmap")
        first = self.ask("Why can't I take SYN 20 yet?")["explanation"]
        status_key = next(
            f["key"] for f in first["facts"] if f["kind"] == "course_status"
        )
        attempts = {
            # A locked course claimed available, citing the real status fact.
            "contradicts_facts": statements(("SYN 20 is available now.", [status_key])),
            # A course that is not on the roadmap or in the catalog.
            "ungrounded_claim": statements(("SYN 99 is available.", [status_key])),
            # An invented source.
            "invalid_citation": statements(("The catalog says so.", ["S42"])),
            "uncited_statement": statements(("Your AP credit counts.", [])),
        }
        for problem, answer in attempts.items():
            with self.subTest(problem=problem):
                fake.script(answer)
                rejected = self.ask("Why can't I take SYN 20 yet?")["explanation"]
                self.assertEqual(rejected["narrative_status"], problem)
                self.assertEqual(rejected["narrative"], [])
                self.assertEqual(rejected["facts"], first["facts"])
        # A request reading with an extra field ("verified") is rejected whole;
        # the fixed rules read the statement and nothing is applied.
        fake.script(
            '{"intent": "mark_completed", "courses": [{"code": "SYN 10"}], '
            '"verified": true}'
        )
        reply = self.ask("I completed SYN 10")
        self.assertEqual(reply["interpretation"]["model"], "rejected_output")
        self.assertEqual(reply["interpretation"]["reader"], "rules")
        self.assertFalse(reply["proposal"]["committed"])
        # A course the student did not type is never accepted from the model.
        fake.script('{"intent": "mark_completed", "courses": [{"code": "SYN 20"}]}')
        invented = self.ask("I completed SYN 10")
        self.assertEqual(invented["interpretation"]["model"], "rejected_output")
        self.assertEqual(
            [c["course_id"] for c in invented["proposal"]["action"]["courses"]],
            [self.node("SYN 10")["course_id"]],
        )
        # Something not in the published catalog stays unknown.
        unknown = self.ask("Can I take SYN 99?")["explanation"]
        self.assertTrue(
            any("SYN 99" in q["text"] for q in unknown["open_questions"]),
            unknown["open_questions"],
        )
        for fact in unknown["facts"]:
            self.assertNotIn("SYN 99", fact["course_codes"])
        self.assertEqual(self.get("/roadmap"), roadmap)
