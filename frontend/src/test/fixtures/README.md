# SYNTHETIC API responses (test fixtures)

These JSON files are real responses of the backend API over its SYNTHETIC
test catalog (`SYN` course codes, catalog years 2091 and 2092, and SYNTHETIC
starting-point examples, two of which the catalog deliberately does not
list). They are not Sacramento State catalog data. Seven SYNTHETIC students
are captured: the main student (setup, roadmap, plan changes), the placement
student (a documented placement into SYNM 31 without SYNM 30 credit), the
review student (one record of every kind of history), the graph-shapes
student on a second SYNTHETIC catalog (`SYNX`/`SYNQ` codes, catalog year
2093: nested AND/OR rules, alternatives that are not courses, a rule pending
review, a same-term pair, and a course shared by the major and the minor),
with course commands sent from roadmap nodes (`command-*.json`) and the
roadmap after a confirmed completion, and the minor-selector student on a
third SYNTHETIC catalog (`SYNC`/`SYNR`/`SYNS` codes, catalog year 2094:
`selector-*.json`), who adds a mathematics-shaped minor with verified rules,
changes to a statistics-shaped minor pending review, previews major switches
with each, removes the minor, adds it again, marks a course completed from
its node, and finally switches to the health-shaped major keeping the minor
(`selector-*-health.json`: a completed course of the old major stays
completed but is no longer applied), and the chat student, a second
minor-selector student (`chat-*.json`), whose chat requests are read by a
scripted local-model stand-in or, with it offline, the fixed phrase rules:
two available courses previewed together and confirmed through the shared
course-command batch endpoints, a partial request with a locked course
(previewed, then cancelled), an unclear course name, a statement nobody
could read with the model offline, and then "Add a math minor" previewed
and confirmed through the plan-change endpoints with `source: chat`. The
advisor replies (`advisor-*.json`) also script the model's reading. The
journey student, a third minor-selector student (`journey-*.json`), walks
the acceptance journey with the local model offline throughout: no minor,
the mathematics minor added (previewed and confirmed), "I completed SYNR 41"
read by the fixed rules, previewed and confirmed through the course-command
batch endpoints, a refused request for the locked SYNC 30, an explanation
without the model, and the minor removed again. `assistant-status-*.json`
are `GET /health/assistant` answers for three SYNTHETIC situations (Ollama
not installed, both models installed, the chat model missing), produced
with a scripted transport instead of a real Ollama. The "Mathematics" and
"Statistics" titles are invented and say nothing about any real program's
requirements.
Regenerate them after an API change:

    cd backend && .venv/bin/python -m tests.export_frontend_fixtures
