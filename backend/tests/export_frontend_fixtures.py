"""Export SYNTHETIC API responses as frontend test fixtures.

    cd backend && .venv/bin/python -m tests.export_frontend_fixtures

The responses come from the real API (routes, services, engines) over the
SYNTHETIC catalog of :mod:`tests.api_fixtures` (``SYN`` codes, catalog years
2091 and 2092, and the SYNTHETIC starting-point examples, two of which the
catalog deliberately does not list), so the frontend tests render payloads
that match the API contract exactly. None of it is Sacramento State catalog
data. Rerun after an API change; ``frontend/src/test/fixtures.ts`` loads the
files.

Five SYNTHETIC students are exported:

* the main student: catalog year, major, minor options, no minor, a planned
  start at SYN 20 ("not sure" for SYNM), "nothing to report" and then one
  self-reported completion of SYN 10, completion, the roadmap, and plan
  changes (major, minor);
* the placement student (the brief's Calculus II case, modeled with SYNM
  30/31): a planned start at SYNM 31 and a documented placement into it,
  with no SYNM 30 credit, through completion, the roadmap, and an edit
  session;
* the review student: one record of every kind of history (self-reported
  and verified coursework, exam credit with a claimed equivalence,
  experience, and a note), stopped at the review step;
* the graph-shapes student, on the separate SYNTHETIC catalog of
  :mod:`tests.graph_shapes_fixtures` (nested AND/OR rules, alternatives that
  are not courses, a rule pending review, a same-term pair, a course shared
  by the major and the minor), with a major and a minor: the roadmap, then
  course commands from a roadmap node (marking an available course
  completed, previewing a reversal that needs consent and cancelling it,
  and a refused preview of a locked course), and the roadmap afterwards.
  That catalog is created only after the other students are exported, so
  their payloads (and the university list) stay as they were.
* the minor-selector student, on the separate SYNTHETIC catalog of
  :mod:`tests.minor_selector_fixtures` (a mathematics-shaped minor with
  verified rules and policies, a statistics-shaped minor pending review that
  a verified policy refuses with the health major, and a minor published
  without rules), with the computing major and no minor: the universities
  and majors to choose from, the minor options and the source citations of
  the minors, previews and confirmations of
  adding the mathematics minor, changing to the statistics minor, and
  removing it, previews of a major switch with each minor, the roadmap
  after every confirmed change, and, with the mathematics minor added again,
  SYNR 40 marked completed from its roadmap node, then a confirmed switch to
  the health major keeping that minor (SYNC 10 stays completed but no longer
  counts: green to orange). Created after the others, for the same reason.
* the chat student, a second minor-selector student created last: advisor
  replies to chat requests (two available courses read by the scripted
  local model; a list with a locked course, an unclear title, and a
  statement the offline model cannot read, all read by the fixed rules),
  the multi-course batch preview of the partial list cancelled, the batch
  preview and confirmation of the two courses with the roadmap after it,
  then "Add a math minor" from chat: its reply, the plan-change preview,
  the confirmation labeled ``chat``, and the roadmap after it.
* the journey student, a third minor-selector student created last, with
  the local model offline throughout (the acceptance journey): the roadmap
  without a minor, adding the mathematics minor (preview, confirmation,
  roadmap, minor options), "I completed SYNR 41" read by the fixed rules,
  its batch preview and confirmation with the roadmap after it, a refused
  request for the locked SYNC 30, an explanation without the model, and
  removing the minor (preview, confirmation, roadmap, minor options).

The local AI advisor's status (``assistant-status-*.json``) is exported for
three SYNTHETIC situations: Ollama not installed, both models installed,
and the chat model missing. No Ollama is contacted: a scripted transport
answers.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from academic_advisor.assistant import AssistantMonitor, OllamaError, OllamaErrorKind
from academic_advisor.config import Settings
from academic_advisor.services.runtime import ServiceRuntime
from tests.advisor_fixtures import FakeChat, statements
from tests.api_fixtures import API, SYNTHETIC_STARTING_POINTS, ApiTestCase, client_for
from tests.graph_shapes_fixtures import build_graph_shapes, enroll_shapes_student
from tests.minor_selector_fixtures import (
    build_minor_selector_catalog,
    enroll_minor_selector_student,
)
from tests.ollama_fixtures import VERSION, RouteTransport, tags

OUTPUT: Final = (
    Path(__file__).resolve().parents[2] / "frontend" / "src" / "test" / "fixtures"
)
#: When the SYNTHETIC source documents count as archived, in exported citations.
ARCHIVED_AT: Final = "2091-01-15T12:00:00.000000Z"
#: When the exported SYNTHETIC assistant statuses were "checked".
STATUS_CHECKED_AT: Final = datetime(2094, 1, 15, 12, 0, tzinfo=UTC)
#: A SYNTHETIC verification statement (what was checked, and when).
VERIFIED: Final = {
    "source": "SYNTHETIC official document checked by the fixture exporter",
    "verified_at": "2091-01-10T00:00:00Z",
}


class _Exporter(ApiTestCase):
    def runTest(self) -> None:  # noqa: N802 - the unittest protocol's name
        """Not a test: this case is driven by :func:`main`."""

    def setUp(self) -> None:
        super().setUp()
        self.runtime = ServiceRuntime.for_database(
            self.database, starting_point_examples=SYNTHETIC_STARTING_POINTS
        )
        self.client = client_for(self.settings, self.runtime)

    def export(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        out["universities"] = self.ok("GET", f"{API}/universities")
        out["majors"] = self.ok("GET", f"{API}/catalogs/{self.e91}/programs?kind=major")
        out.update(self._main_student())
        out.update(self._placement_student())
        out.update(self._review_student())
        out.update(self._shapes_student())
        out.update(self._minor_selector_student())
        out.update(self._chat_student())
        out.update(self._journey_student())
        out.update(self._assistant_statuses())
        return out

    def _begin(self, name: str) -> tuple[dict[str, Any], str]:
        snapshot = self.ok("POST", f"{API}/students", {"display_name": name}, 201)
        return snapshot, f"{API}/students/{snapshot['student_id']}"

    def _plan(self, base: str) -> dict[str, Any]:
        """Catalog year 2091 and the computing major; returns the snapshot."""
        self.ok(
            "PUT",
            f"{base}/onboarding/catalog-year",
            {"university_id": self.university, "catalog_edition_id": self.e91},
        )
        result: dict[str, Any] = self.ok(
            "PUT",
            f"{base}/onboarding/major",
            {"program_edition_id": self.computing_91},
        )["snapshot"]
        return result

    def _main_student(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        out["snapshot_new"], base = self._begin("Synthetic Student")
        out["snapshot_catalog_year"] = self.ok(
            "PUT",
            f"{base}/onboarding/catalog-year",
            {"university_id": self.university, "catalog_edition_id": self.e91},
        )["snapshot"]
        out["minor_options_without_major"] = self.ok(
            "GET", f"{base}/plan/minor-options"
        )
        out["snapshot_major"] = self.ok(
            "PUT",
            f"{base}/onboarding/major",
            {"program_edition_id": self.computing_91},
        )["snapshot"]
        out["minor_options"] = self.ok("GET", f"{base}/plan/minor-options")
        out["snapshot_minor_none"] = self.ok(
            "PUT", f"{base}/onboarding/minor", {"answer": "none"}
        )["snapshot"]
        out["starting_points"] = self.ok("GET", f"{base}/onboarding/starting-points")
        self.ok(
            "PUT",
            f"{base}/onboarding/starting-points/SYN",
            {"answer": "provided", "course_code": "SYN 20"},
        )
        out["snapshot_starting_points"] = self.ok(
            "PUT",
            f"{base}/onboarding/starting-points/SYNM",
            {"answer": "unsure"},
        )["snapshot"]
        out["snapshot_history_none"] = self.ok(
            "PUT", f"{base}/onboarding/history/answer", {"answer": "none"}
        )
        out["snapshot_with_history"] = self.ok(
            "POST",
            f"{base}/onboarding/history/coursework",
            {"course_code": "SYN 10", "grade": "B"},
            201,
        )["snapshot"]
        out["snapshot_complete"] = self.ok("POST", f"{base}/onboarding/complete")
        out["profiles"] = self.ok("GET", f"{API}/students")
        out["roadmap"] = self.ok("GET", f"{base}/roadmap")
        change = {"kind": "change_major", "program_edition_id": self.health_91}
        out["plan_preview"] = self.ok(
            "POST", f"{base}/plan/changes/preview", {"change": change}
        )
        out["plan_outcome"] = self.ok(
            "POST",
            f"{base}/plan/changes/confirm",
            {
                "change": change,
                "expected_progress_version": out["plan_preview"]["progress_version"],
                "idempotency_key": "synthetic-fixture-key-1",
            },
        )
        out["roadmap_after_change"] = self.ok("GET", f"{base}/roadmap")
        self.ok(
            "POST",
            f"{base}/plan/changes/confirm",
            {
                "change": {
                    "kind": "change_major",
                    "program_edition_id": self.computing_91,
                },
                "expected_progress_version": out["plan_outcome"]["progress_version"],
                "idempotency_key": "synthetic-fixture-key-2",
            },
        )
        minor = {"kind": "add_minor", "program_edition_id": self.minor_91}
        out["plan_preview_minor"] = self.ok(
            "POST", f"{base}/plan/changes/preview", {"change": minor}
        )
        out["plan_outcome_minor"] = self.ok(
            "POST",
            f"{base}/plan/changes/confirm",
            {
                "change": minor,
                "expected_progress_version": out["plan_preview_minor"][
                    "progress_version"
                ],
                "idempotency_key": "synthetic-fixture-key-3",
            },
        )
        out["roadmap_with_minor"] = self.ok("GET", f"{base}/roadmap")
        out["snapshot_with_minor"] = self.ok("GET", base)
        return out

    def _placement_student(self) -> dict[str, Any]:
        """Calculus II placement without Calculus I credit (SYNM 31 / SYNM 30)."""
        out: dict[str, Any] = {}
        _, base = self._begin("Synthetic Placement Student")
        out["snapshot_placement_major"] = self._plan(base)
        self.ok(
            "PUT",
            f"{base}/onboarding/starting-points/SYN",
            {"answer": "unsure"},
        )
        out["snapshot_starting_course"] = self.ok(
            "PUT",
            f"{base}/onboarding/starting-points/SYNM",
            {"answer": "provided", "course_code": "SYNM 31"},
        )["snapshot"]
        out["starting_points_chosen"] = self.ok(
            "GET", f"{base}/onboarding/starting-points"
        )
        out["snapshot_placement"] = self.ok(
            "POST",
            f"{base}/onboarding/history/placements",
            {
                "kind": "placement",
                "course_code": "SYNM 31",
                "placement_code": "SYNTHETIC-31",
                "description": "SYNTHETIC placement result: Calculus II",
                "verification": VERIFIED,
            },
            201,
        )["snapshot"]
        out["snapshot_placement_complete"] = self.ok(
            "POST", f"{base}/onboarding/complete"
        )
        out["roadmap_placement"] = self.ok("GET", f"{base}/roadmap")
        out["snapshot_editing"] = self.ok("POST", f"{base}/onboarding/session")
        return out

    def _review_student(self) -> dict[str, Any]:
        """One record of every kind of history, at the review step."""
        _, base = self._begin("Synthetic Review Student")
        self._plan(base)
        history = f"{base}/onboarding/history"
        self.ok(
            "POST",
            f"{history}/coursework",
            {"course_code": "SYN 10", "grade": "A-"},
            201,
        )
        self.ok(
            "POST",
            f"{history}/coursework",
            {
                "course_code": "SYN 11",
                "grade": "B",
                "term": {"season": "fall", "year": 2090},
                "verification": VERIFIED,
            },
            201,
        )
        self.ok(
            "POST",
            f"{history}/external-credits",
            {
                "kind": "ap_exam",
                "exam_name": "SYNTHETIC AP Calculus AB",
                "exam_score": "4",
                "equivalence": {"course_code": "SYNM 30", "status": "claimed"},
            },
            201,
        )
        self.ok(
            "POST",
            f"{history}/experiences",
            {
                "description": "SYNTHETIC self-taught programming projects",
                "subject": "SYN",
            },
            201,
        )
        self.ok(
            "PUT",
            f"{history}/note",
            {"note": "SYNTHETIC note: a summer course whose code I do not know."},
        )
        return {
            "snapshot_review": self.ok(
                "PUT", f"{base}/onboarding/step", {"step": "review"}
            )
        }

    def _shapes_student(self) -> dict[str, Any]:
        """Every graph shape, then course commands sent from roadmap nodes."""
        shapes = build_graph_shapes(self.connection)
        out: dict[str, Any] = {}
        _, base = enroll_shapes_student(self, shapes)
        out["snapshot_shapes"] = self.ok("GET", base)
        out["roadmap_shapes"] = self.ok("GET", f"{base}/roadmap")
        commands = f"{base}/course-commands"
        version = out["roadmap_shapes"]["progress_version"]
        out["command_preview_mark"] = self.ok(
            "POST",
            f"{commands}/preview",
            {
                "operation": "mark_completed",
                "course": {"course_id": shapes.courses["SYNX 20"]},
                "grade": "B",
                "source": "node",
                "expected_progress_version": version,
            },
        )
        confirmation = out["command_preview_mark"]["confirmation"]
        out["command_outcome_mark"] = self.ok(
            "POST",
            f"{commands}/confirm",
            {
                "token": confirmation["token"],
                "idempotency_key": "synthetic-fixture-key-4",
                "expected_progress_version": confirmation["progress_version"],
                "consent": confirmation["consent"],
                "source": "node",
            },
        )
        out["roadmap_shapes_marked"] = self.ok("GET", f"{base}/roadmap")
        out["command_preview_reverse"] = self.ok(
            "POST",
            f"{commands}/preview",
            {
                "operation": "reverse_completion",
                "course": {"course_id": shapes.courses["SYNX 10"]},
                "source": "node",
            },
        )
        out["command_cancel_reverse"] = self.ok(
            "POST",
            f"{commands}/cancel",
            {
                "token": out["command_preview_reverse"]["confirmation"]["token"],
                "source": "node",
            },
        )
        out["command_preview_locked"] = self.ok(
            "POST",
            f"{commands}/preview",
            {
                "operation": "mark_completed",
                "course": {"course_id": shapes.courses["SYNX 40"]},
                "source": "node",
            },
        )
        # Real one-time tokens are random (and these were already used or
        # cancelled above): fixed SYNTHETIC stand-ins of the same length keep
        # the export reproducible.
        for name in ("command_preview_mark", "command_preview_reverse"):
            label = name.removeprefix("command_preview_")
            out[name]["confirmation"]["token"] = f"SYNTHETIC-{label}-token-".ljust(
                43, "0"
            )
        return out

    def _minor_selector_student(self) -> dict[str, Any]:
        """Add, change, and remove the optional minor; a major switch with each."""
        catalog = build_minor_selector_catalog(self.connection)
        self._selector_catalog = catalog
        programs = catalog.programs
        out: dict[str, Any] = {}
        _, base = enroll_minor_selector_student(self, catalog)
        plan = f"{base}/plan"

        def preview(change: dict[str, Any]) -> dict[str, Any]:
            result: dict[str, Any] = self.ok(
                "POST", f"{plan}/changes/preview", {"change": change}
            )
            return result

        def confirm(shown: dict[str, Any], key: str) -> dict[str, Any]:
            result: dict[str, Any] = self.ok(
                "POST",
                f"{plan}/changes/confirm",
                {
                    "change": shown["change"],
                    "expected_progress_version": shown["progress_version"],
                    "idempotency_key": key,
                },
            )
            return result

        out["selector_snapshot"] = self.ok("GET", base)
        out["selector_universities"] = self.ok("GET", f"{API}/universities")
        out["selector_majors"] = self.ok(
            "GET",
            f"{API}/catalogs/{catalog.catalog_edition_id}/programs?kind=major",
        )
        out["selector_roadmap"] = self.ok("GET", f"{base}/roadmap")
        out.update(self._advisor_replies(base))
        out["selector_options"] = self.ok("GET", f"{plan}/minor-options")
        sources = "&".join(
            f"id={item['program_edition']['provenance_id']}"
            for item in out["selector_options"]["minors"]
        )
        out["selector_citations"] = self.ok("GET", f"{API}/citations?{sources}")
        # The SYNTHETIC documents are stored at fixture build time: a fixed
        # SYNTHETIC archive time keeps the export reproducible.
        for citation in out["selector_citations"]["citations"]:
            citation["retrieval"]["document"]["archived_at"] = ARCHIVED_AT
        out["selector_preview_add"] = preview(
            {"kind": "add_minor", "program_edition_id": programs["mathematics"]}
        )
        out["selector_outcome_add"] = confirm(
            out["selector_preview_add"], "synthetic-fixture-key-5"
        )
        out["selector_roadmap_math"] = self.ok("GET", f"{base}/roadmap")
        out["selector_options_math"] = self.ok("GET", f"{plan}/minor-options")
        major = {"kind": "change_major", "program_edition_id": programs["health"]}
        out["selector_preview_major"] = preview(major)
        out["selector_preview_change"] = preview(
            {
                "kind": "change_minor",
                "program_edition_id": programs["statistics"],
                "replaces": programs["mathematics"],
            }
        )
        out["selector_outcome_change"] = confirm(
            out["selector_preview_change"], "synthetic-fixture-key-6"
        )
        out["selector_roadmap_stats"] = self.ok("GET", f"{base}/roadmap")
        out["selector_preview_major_blocked"] = preview(major)
        out["selector_preview_remove"] = preview(
            {"kind": "remove_minor", "program_edition_id": programs["statistics"]}
        )
        out["selector_outcome_remove"] = confirm(
            out["selector_preview_remove"], "synthetic-fixture-key-7"
        )
        out["selector_roadmap_removed"] = self.ok("GET", f"{base}/roadmap")
        # The mathematics minor again, then SYNR 40 marked completed from its node.
        confirm(
            preview(
                {"kind": "add_minor", "program_edition_id": programs["mathematics"]}
            ),
            "synthetic-fixture-key-8",
        )
        commands = f"{base}/course-commands"
        out["selector_command_preview_mark"] = self.ok(
            "POST",
            f"{commands}/preview",
            {
                "operation": "mark_completed",
                "course": {"course_id": catalog.courses["SYNR 40"]},
                "grade": "B",
                "source": "node",
            },
        )
        confirmation = out["selector_command_preview_mark"]["confirmation"]
        out["selector_command_outcome_mark"] = self.ok(
            "POST",
            f"{commands}/confirm",
            {
                "token": confirmation["token"],
                "idempotency_key": "synthetic-fixture-key-9",
                "expected_progress_version": confirmation["progress_version"],
                "consent": confirmation["consent"],
                "source": "node",
            },
        )
        out["selector_roadmap_marked"] = self.ok("GET", f"{base}/roadmap")
        # Then the health major, keeping the mathematics minor (allowed): SYNC 10
        # stays completed but no requirement uses it any more (green to orange),
        # the computing courses leave, and SYNR 30 stays in the minor only.
        out["selector_preview_health"] = preview(major)
        out["selector_outcome_health"] = confirm(
            out["selector_preview_health"], "synthetic-fixture-key-10"
        )
        out["selector_roadmap_health"] = self.ok("GET", f"{base}/roadmap")
        # A fixed SYNTHETIC stand-in for the random one-time token (already used).
        confirmation["token"] = "SYNTHETIC-selector-mark-token-".ljust(43, "0")
        return out

    def _advisor_replies(self, base: str) -> dict[str, Any]:
        """Advisor answers at the selector student's first stage (read-only).

        The local model is a scripted SYNTHETIC stand-in: offline for most
        answers, and one checked wording; no model or network is used.
        """
        state = self.client.app.state  # type: ignore[attr-defined]
        offline = OllamaError(OllamaErrorKind.UNAVAILABLE, "SYNTHETIC: not running")
        url = f"{base}/advisor/messages"
        out: dict[str, Any] = {}

        def ask(name: str, message: str, *replies: Any) -> None:
            state.chat_model = FakeChat(*replies, name="qwen3:8b")
            out[name] = self.ok("POST", url, {"message": message})

        ask("advisor_locked", "Why is SYNC 30 locked?", offline)
        ask(
            "advisor_locked_checked",
            "Why is SYNC 30 locked?",
            statements(
                ("SYNC 30 is locked because SYNC 20 is not completed.", ["F2", "F3"]),
                ("Marking it complete is refused until then.", ["F5"]),
            ),
        )
        ask("advisor_switch", "What changes if I switch to Health Science?", offline)
        ask(
            "advisor_proposal_completed",
            "I completed SYNC 20",
            '{"intent": "mark_completed", "courses": [{"code": "SYNC 20"}]}',
        )
        ask("advisor_proposal_locked", "I completed SYNC 30", offline)
        ask(
            "advisor_proposal_minor",
            "Add a math minor",
            '{"intent": "add_minor", "courses": [], "minor": "math"}',
        )
        ask("advisor_proposal_experience", "I have Python experience", offline)
        state.chat_model = None
        return out

    def _chat_student(self) -> dict[str, Any]:
        """Chat requests previewed and confirmed through the shared services."""
        _, base = enroll_minor_selector_student(self, self._selector_catalog)
        state = self.client.app.state  # type: ignore[attr-defined]
        offline = OllamaError(OllamaErrorKind.UNAVAILABLE, "SYNTHETIC: not running")
        batch = f"{base}/course-commands/batch"
        out: dict[str, Any] = {}

        def say(name: str, message: str, *replies: Any) -> dict[str, Any]:
            state.chat_model = FakeChat(*replies, name="qwen3:8b")
            reply: dict[str, Any] = self.ok(
                "POST", f"{base}/advisor/messages", {"message": message}
            )
            out[name] = reply
            return reply

        def items(reply: dict[str, Any]) -> list[dict[str, Any]]:
            action = reply["proposal"]["action"]
            return [
                {
                    "operation": action["operation"],
                    "course": {k: v for k, v in c.items() if v is not None},
                }
                for c in action["courses"]
            ]

        out["chat_snapshot"] = self.ok("GET", base)
        out["chat_roadmap"] = self.ok("GET", f"{base}/roadmap")
        courses = say(
            "chat_reply_courses",
            "I completed SYNC 20 and SYNG 2",
            '{"intent": "mark_completed", "courses": [{"code": "SYNC 20"}, '
            '{"code": "SYNG 2"}]}',
        )
        partial = say("chat_reply_partial", "I completed SYNC 20 and SYNC 30", offline)
        say("chat_reply_unclear", "I finished SYNTHETIC Programming", offline)
        say("chat_reply_unavailable", "Put down that I wrapped up SYNC 20", offline)
        state.chat_model = None
        shown = self.ok(
            "POST", f"{batch}/preview", {"items": items(partial), "source": "chat"}
        )
        out["chat_batch_cancel"] = self.ok(
            "POST",
            f"{batch}/cancel",
            {"token": shown["confirmation"]["token"], "source": "chat"},
        )
        shown["confirmation"]["token"] = "SYNTHETIC-chat-partial-token-".ljust(43, "0")
        out["chat_batch_preview_partial"] = shown
        preview = self.ok(
            "POST",
            f"{batch}/preview",
            {
                "items": items(courses),
                "source": "chat",
                "expected_progress_version": courses["proposal"]["progress_version"],
            },
        )
        confirmation = preview["confirmation"]
        out["chat_batch_outcome"] = self.ok(
            "POST",
            f"{batch}/confirm",
            {
                "token": confirmation["token"],
                "idempotency_key": "synthetic-chat-fixture-key-1",
                "expected_progress_version": confirmation["progress_version"],
                "consent": confirmation["consent"],
                "source": "chat",
            },
        )
        confirmation["token"] = "SYNTHETIC-chat-batch-token-".ljust(43, "0")
        out["chat_batch_preview"] = preview
        out["chat_roadmap_after"] = self.ok("GET", f"{base}/roadmap")
        minor = say(
            "chat_reply_minor",
            "Add a math minor",
            '{"intent": "add_minor", "courses": [], "minor": "math"}',
        )
        state.chat_model = None
        change = self.ok(
            "POST",
            f"{base}/plan/changes/preview",
            {"change": minor["proposal"]["action"]["change"]},
        )
        out["chat_plan_preview"] = change
        out["chat_plan_outcome"] = self.ok(
            "POST",
            f"{base}/plan/changes/confirm",
            {
                "change": change["change"],
                "expected_progress_version": change["progress_version"],
                "idempotency_key": "synthetic-chat-fixture-key-2",
                "source": "chat",
            },
        )
        out["chat_roadmap_minor"] = self.ok("GET", f"{base}/roadmap")
        return out

    def _journey_student(self) -> dict[str, Any]:
        """The acceptance journey with the local model offline throughout."""
        catalog = self._selector_catalog
        _, base = enroll_minor_selector_student(self, catalog)
        state = self.client.app.state  # type: ignore[attr-defined]
        offline = OllamaError(OllamaErrorKind.UNAVAILABLE, "SYNTHETIC: not running")
        plan = f"{base}/plan"
        batch = f"{base}/course-commands/batch"
        out: dict[str, Any] = {}

        def say(name: str, message: str) -> dict[str, Any]:
            state.chat_model = FakeChat(offline, name="qwen3:8b")
            reply: dict[str, Any] = self.ok(
                "POST", f"{base}/advisor/messages", {"message": message}
            )
            state.chat_model = None
            out[name] = reply
            return reply

        def change(name: str, kind: str, key: str) -> None:
            shown = self.ok(
                "POST",
                f"{plan}/changes/preview",
                {
                    "change": {
                        "kind": kind,
                        "program_edition_id": catalog.programs["mathematics"],
                    }
                },
            )
            out[f"journey_preview_{name}"] = shown
            out[f"journey_outcome_{name}"] = self.ok(
                "POST",
                f"{plan}/changes/confirm",
                {
                    "change": shown["change"],
                    "expected_progress_version": shown["progress_version"],
                    "idempotency_key": key,
                },
            )

        out["journey_snapshot"] = self.ok("GET", base)
        out["journey_roadmap"] = self.ok("GET", f"{base}/roadmap")
        out["journey_options"] = self.ok("GET", f"{plan}/minor-options")
        change("add", "add_minor", "synthetic-journey-fixture-key-1")
        out["journey_roadmap_math"] = self.ok("GET", f"{base}/roadmap")
        out["journey_options_math"] = self.ok("GET", f"{plan}/minor-options")
        course = say("journey_reply_course", "I completed SYNR 41")
        action = course["proposal"]["action"]
        preview = self.ok(
            "POST",
            f"{batch}/preview",
            {
                "items": [
                    {
                        "operation": action["operation"],
                        "course": {"course_id": c["course_id"]},
                    }
                    for c in action["courses"]
                ],
                "source": "chat",
                "expected_progress_version": course["proposal"]["progress_version"],
            },
        )
        confirmation = preview["confirmation"]
        out["journey_batch_outcome"] = self.ok(
            "POST",
            f"{batch}/confirm",
            {
                "token": confirmation["token"],
                "idempotency_key": "synthetic-journey-fixture-key-2",
                "expected_progress_version": confirmation["progress_version"],
                "consent": confirmation["consent"],
                "source": "chat",
            },
        )
        confirmation["token"] = "SYNTHETIC-journey-batch-token-".ljust(43, "0")
        out["journey_batch_preview"] = preview
        out["journey_roadmap_chat"] = self.ok("GET", f"{base}/roadmap")
        say("journey_reply_locked", "I completed SYNC 30")
        say("journey_reply_question", "Why is SYNC 30 locked?")
        change("remove", "remove_minor", "synthetic-journey-fixture-key-3")
        out["journey_roadmap_removed"] = self.ok("GET", f"{base}/roadmap")
        out["journey_options_removed"] = self.ok("GET", f"{plan}/minor-options")
        return out

    def _assistant_statuses(self) -> dict[str, Any]:
        """``GET /health/assistant`` for three SYNTHETIC Ollama situations."""
        state = self.client.app.state  # type: ignore[attr-defined]
        refused = OllamaError(
            OllamaErrorKind.UNAVAILABLE,
            "Ollama is not reachable at http://127.0.0.1:11434 ([Errno 111] "
            "Connection refused).",
        )
        situations = {
            "assistant_status_unavailable": RouteTransport(
                {("GET", "/api/version"): refused, ("GET", "/api/tags"): refused}
            ),
            "assistant_status_available": RouteTransport(
                {
                    ("GET", "/api/version"): VERSION,
                    ("GET", "/api/tags"): tags("qwen3:8b", "embeddinggemma:latest"),
                }
            ),
            "assistant_status_model_missing": RouteTransport(
                {
                    ("GET", "/api/version"): VERSION,
                    ("GET", "/api/tags"): tags("embeddinggemma:latest"),
                }
            ),
        }
        out: dict[str, Any] = {}
        for name, transport in situations.items():
            state.assistant_monitor = AssistantMonitor.from_settings(
                Settings(),
                transport=transport,
                locate=lambda command: None,
                now=lambda: STATUS_CHECKED_AT,
            )
            out[name] = self.ok("GET", f"{API}/health/assistant")
        return out


def main() -> None:
    case = _Exporter()
    case.setUp()
    try:
        payloads = case.export()
    finally:
        case.doCleanups()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for name, payload in payloads.items():
        path = OUTPUT / f"{name.replace('_', '-')}.json"
        path.write_text(
            json.dumps(payload, indent=1, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(f"Wrote {path}")


if __name__ == "__main__":
    main()
