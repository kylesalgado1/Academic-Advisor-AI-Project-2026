SACRAMENTO STATE — 2026–2027 — BATCH 1

STATUS: PARTIAL. NO PROGRAM IS MARKED FULLY EXTRACTED.

Start with requirements.html, coverage.html and validation_report.html.
These files open locally in a browser and need no network or server.

WHAT THIS BATCH CONTAINS

233 discovered undergraduate degree, minor and pathway listings:
  134 bachelor's degree/concentration listings
  93 minor listings
  4 blended BS/MS routes
  2 nursing pathway listings

The central alphabetical program index supplies 232 unique listings.
Musical Theatre is an additional department listing absent from that index.
The index repeats Political Science and Journalism in different departments;
the identical official degree listing is deduplicated. Parenthetical labels
are retained in 74 program_variant records. Their classification as a formal
concentration versus a track is not assumed. The counts above are not a count
of distinct base majors. Nursing pathways and blended routes can overlap
underlying degrees. Umbrella pages and unindexed tracks still need review.

Two programs have detailed but partial requirements:
  Computer Science, BS
  Computer Science, Minor

719 course identities:
  120 records with partial course-description-page details
  593 identities established through GE lists or requirement references
  6 unresolved current course-description references

621 course-to-GE-category approvals across 16 numbered subcategories.
130 rule sets and 448 relational rule nodes.
14 university policies; 11 CS-specific GE overlap/exemption/conflict records.
1,138 RAG chunks. 18 official source documents. 22 open extraction issues.

SOURCE ENTRY POINTS

Institution:
  https://www.csus.edu/college/
Current official program index (labels the catalog 2026–2027):
  https://catalog.csus.edu/programs/
Alphabetical index PDF:
  https://catalog.csus.edu/programs/programs.pdf
Course catalog:
  https://catalog.csus.edu/courses-a-z/
Current GE:
  https://catalog.csus.edu/colleges/academic-affairs/general-education/
Graduation requirements:
  https://catalog.csus.edu/baccalaureate-degree-requirements/

The catalog version is the currently published edition, not a claim about
any student's catalog rights. Source retrieval dates are ISO 8601 UTC.
Current PDFs do not consistently print a catalog year; the database records
their association with the current catalog and flags version-sensitive
inconsistencies. Several direct opens timed out. Official search-retrieved
course sections were used and identified as partial retrievals. A cached
source is not a live course schedule or a registrar decision.

The Sacramento catalog is the only catalog loaded. Delivery locations,
online modalities and satellite sites have not been separately reconciled;
do not interpret this batch as a multi-campus inventory.

FILES

schema.sql              PostgreSQL schema, constraints, indexes and views
seed.sql                Actual populated, transactional, repeatable seed
queries.sql             Runnable examples for all seven requested queries
dataset.json            Normalized table data; authoritative batch export
rag.jsonl               Self-contained chunks with SQL IDs and source evidence
requirements.html       CS rule tables, course details, GE and policy tables
coverage.html           Every discovered listing and extraction status
validation.json         Machine-readable structural validation
validation_report.html  Validation results and unresolved source/coverage issues
manifest.json           Batch identity, row counts and seed SHA-256
tools/dataset_tool.py   Python 3.12+ validation/export tool, standard library only
tests/test_dataset.py   unittest coverage, including invalid and failure cases
tests_result.txt        Recorded test result for this release

LOAD INTO POSTGRESQL

Use PostgreSQL 15 or newer and an existing database in which you can create
a schema. Run schema.sql once in a database without an existing advising
schema containing these tables. It does not drop existing data.

  psql -v ON_ERROR_STOP=1 -d advising_app -f schema.sql
  psql -v ON_ERROR_STOP=1 -d advising_app -f seed.sql
  psql -v ON_ERROR_STOP=1 -d advising_app -f queries.sql

seed.sql uses stable primary keys and ON CONFLICT updates. Re-running the
same seed is supported. It does not delete records omitted from a later
batch. A later correction that removes or reparents rules needs an explicit
reviewed migration; simply importing a different tree is not a deletion
mechanism. The schema rejects cross-catalog foreign keys and cyclic or
disconnected rule trees at transaction completion.

The SQL has been checked against the exported table columns and foreign-key
data, but has NOT been executed against a PostgreSQL server in this
environment. No database execution test or production deployment is claimed.

VALIDATE OR REGENERATE

From the extracted directory:

  python -m unittest discover -s tests -v
  python tools/dataset_tool.py validate --dataset dataset.json --output-dir .
  python tools/dataset_tool.py export --dataset dataset.json --output-dir .

The exporter rebuilds seed.sql, rag.jsonl, HTML reports, validation.json and
manifest.json from dataset.json. It makes no network, model or embedding
calls. Raw research caches are not needed and are not included.

DATA AND RULE SEMANTICS

program records represent official index listings, not inferred distinct
base majors. program_version attaches each listing to its catalog.
program_variant stores the published parenthetical label; published_variant
means the concentration/track classification still needs confirmation.

course is a stable institution/subject/number identity. course_version is
the catalog-specific record. identity_only verifies a referenced identity
or listing, not its prerequisites, credits, description or availability.
unresolved_reference does not establish that the course currently exists.

prerequisite_status and corequisite_status:
  published       Explicit text was captured.
  explicit_none   An official source explicitly says none. No such claim
                  was established in this batch.
  not_found       No field found in the retrieved course portion; does not
                  prove absence, especially with partial retrieval.
  not_extracted   The course-description field has not been researched.
  ambiguous       Source or interpretation needs resolution.

Descriptions in description_summary are authored summaries, never verbatim
official descriptions. Many descriptions remain not_extracted. Full
descriptive prose is not reproduced. Original functional requirement wording
and short factual evidence are stored separately with source locators.

Rule sets have one program, course or policy owner and exactly one root.
rule_node.parent_node_id preserves nesting. Operators:
  all           Every child condition is necessary.
  any           At least one child; a stated course-count cap also applies.
  course        One course, with grade and timing conditions when stated.
  credits       Accumulate the threshold from eligible distinct selections.
  course_count  Count eligible courses, subject to selector conditions.
  condition     Non-course predicate, e.g. placement, GPA or permission.
  unresolved    Interpretation unavailable; return unknown, never true.

Children of a credits group are OPTIONS, not all required courses.
credits/course_count without child rows use a predicate selector. A selector
with pool_is_complete=false cannot be treated as an exhaustive course list.
Minimum/maximum units on the CS category groups reproduce published table
totals. They are not instructions to count course credits more than once.

timing=before_or_concurrent is distinct from a mandatory corequisite.
ENGR 17 permits either PHYS 11C or MATH 45 concurrently, but not both; its
tree explicitly preserves that condition in two alternative branches.
Negative enrollment restrictions are not positive prerequisite edges.

course_reference captures textual mentions, including unresolved mentions.
It must not be used as a prerequisite graph. Use prerequisite_course_edges
for positive course leaves and retain the parent rule tree: an OR leaf is
a possible dependency, not necessarily a universal requirement.

Typical terms preserve the published wording, including odd/even years and
Not offered. They are not a promise of scheduled sections. Course notes,
department restrictions, instructor decisions and current registration data
can impose additional checks beyond a course's prerequisite field.

GE LIST MEMBERSHIP AND OVERLAP

The 621 rows represent category approvals, not 621 unique courses. Current
numbered GE lists are extracted through Area 6. Three upper-division GE
units come from Area 3A/3B combined, three from Area 4, and three from Area
2/5 combined. The alternative upper-division categories have individual
minimum 0, but their combined pools require 3; summing those rows alone
would miss required units. The total baseline is 43 units.

An approved lab must accompany appropriate science. The source lists some
stand-alone lab courses in the 5A table; membership is preserved without
claiming that a lab alone supplies sufficient lecture credit.

Program overlaps require a course to be both applicable to the student's
major choices and approved for the GE category. Approved overlap can
satisfy multiple requirements, but earned credits are counted once.
The GE overlap policy is different from the major/minor non-overlap rule:
BA majors retain 24 non-overlapping units including 12 upper division; BS
majors retain 36 including 18 upper division. A math or other minor cannot
be added by merely subtracting duplicated courses from its listed units.

CHECKS THAT NEED MORE THAN A SIMPLE SQL QUERY

Nested AND/OR rules; placement and AP equivalence; grades and GPA scopes;
concurrent enrollment; instructor approvals; additional-course counts;
cross-listed duplicate credit; repeatability and variable-unit allocations;
matching distinct courses to elective groups; lab/lecture pairing; GE area
and discipline distribution; residency; major/minor non-overlap; catalog
rights; and transfer certification require an evaluator with a student's
record and authoritative approvals. This dataset does not include a student
transcript, an eligibility evaluator, or certified graduation conclusions.

Use three outcomes: satisfied, unsatisfied and unknown. Unknown source data,
manual approvals, unresolved predicates and conflicting policies must remain
unknown. Do not let a successful SQL join become an eligibility decision.

RAG INGESTION

Every line has the requested fields, plus source_evidence, sql_record_ids,
and (where relevant) a structured rule_tree and rule_set_ids. Keep the
catalog_version_id filter mandatory. Keep all conditions within a rule
chunk; arbitrary splitting could separate an approval or exclusion from
the rule it modifies. Prefix text clearly labels the batch as partial.

Program inventory and identity-only course chunks can answer discovery
questions; they cannot answer eligibility or graduation questions. Retrieve
the relevant policy and issue chunks along with course/program chunks.
Source excerpts are separate from generated summaries. Embeddings are not
included; rag.jsonl is ready for your chosen retrieval ingestion process.

VALIDATION AND OPEN ISSUES

27 unittest tests pass. No duplicate primary/natural keys, broken relational
references, cross-catalog references, or malformed rule trees were found.
Nominal CS curriculum categories sum to 78–81 units. Course-count and
variable-credit allocation are not fully audited against a student plan.
The 21-unit minor is 12 fixed units plus 9 approved electives; the latter
requires six upper-division units and faculty approval.

No potential cycle was found among extracted strict-prerequisite edges.
MATH 29B and MATH 29M form a concurrent-enrollment cycle; that is not
automatically an invalid prerequisite cycle. Unparsed and unextracted rules
limit cycle coverage. No absence-of-cycles claim is made for the full school.

Six unresolved course-description references:
  MATH 11, CSC 121, ART 97, ART 142, CSC 296Z, MATH 9.
These are referenced identities, not fabricated course descriptions.

Major source conflicts and gaps:
  - CS heading: 78 major units; detailed table: 78–81.
  - CS GE table: legacy A–F areas, while current GE uses Areas 1–6.
  - Upper-division GE entry: 34 units in the GE page, 45 in the degree page.
  - CPE 138 lists CSC 35; cross-listed CSC 138 does not list it separately.
  - CS minor still names ELM; current availability/replacement unverified.
  - CHEM 1E is a CS science option but restricts enrollment to engineering.
  - CSC 190/192 exclusion-range suffix handling needs confirmation.
  - Musical Theatre minor needs reconciliation with the central index.
  - All course descriptions and elective pools are not fully extracted.
  - Transfer exceptions, second-degree rules, university admission details,
    approved WI/RE/American Institutions lists and substitutions are partial.

REMAINING WORK / BATCH CHECKLIST

[done] Identify institution and current catalog edition.
[done] Extract and deduplicate central undergraduate degree/minor/pathway index.
[done] Preserve one additional department-only minor discovery.
[done] Populate CS major/minor curriculum and entry/grade rule structures.
[done] Capture current numbered GE course-list membership.
[done] Store source locators, functional wording, retrieval dates and statuses.
[done] Produce populated SQL, RAG records, human tables and validation.
[open] Resolve source conflicts; complete CS descriptions, elective enumeration
       and prerequisite/corequisite closure, including missing referenced codes.
[open] Independently reconcile all departments, campuses and concentration/track
       labels. Do not call the 233 discovered listings a certified full inventory.
[open] Fully extract the other 231 inventory listings.
[open] Complete university admission, transfer, residency, second-degree,
       graduation-designation and program-specific overlap exceptions.
[open] Run PostgreSQL integration tests in the target database.

Continue from dataset.json and manifest.json. Preserve existing IDs; add new
catalogs with new catalog_version IDs and new source snapshot IDs. Never
overwrite one catalog's rules with a different catalog's requirements.
