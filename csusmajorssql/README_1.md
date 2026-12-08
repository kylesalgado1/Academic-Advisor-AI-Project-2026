# Sacramento State undergraduate majors: Academic Advisor dataset (2026-2027 catalog)

This is a normalized SQLite 3 dataset. It covers every undergraduate bachelor's program page in the current
California State University, Sacramento catalog (**2026-2027**, https://catalog.csus.edu/). For each program it
holds the requirement structure, policy rules, and university-wide GE and graduation requirements. It also holds
details and prerequisite trees for every course those requirements reference, followed recursively.

**Status: partial.** All 144 program pages are loaded. Of these:

- 40 pass every automated check (`verified`).
- 101 contain items flagged for review (`partial`).
- 3 publish no requirement tables.

See `coverage_report.md` for details. Never present a `needs_review = 1` item to a student as settled fact.

## Files

| file | contents |
|---|---|
| `academic_advisor_csus.sqlite` | the populated database (open it directly) |
| `schema.sql` | DDL: tables, constraints, indexes, views (wrapped in a transaction) |
| `data.sql` | every row as `INSERT` statements, in one transaction with deferred foreign-key checks |
| `program_sources.csv` | one row per program: official title, degree, college/department, catalog year, exact requirements URL, status |
| `coverage_report.md` | catalog year, extraction dates, counts, validation results, unresolved issues, continuation manifest |

## Import

```bash
# use the shipped database
sqlite3 academic_advisor_csus.sqlite

# or rebuild it from SQL
sqlite3 rebuilt.sqlite < schema.sql
sqlite3 rebuilt.sqlite < data.sql
```

```python
import sqlite3
con = sqlite3.connect("academic_advisor_csus.sqlite")
con.execute("PRAGMA foreign_keys = ON")   # SQLite enables foreign keys per connection
```

## Stable identifiers

| entity | id format | example |
|---|---|---|
| program | `<edition>:<page slug>` | `2026-2027:bs-in-computer-science` |
| requirement group | `<program_id>/g<n>` (page order) | `2026-2027:bs-in-computer-science/g11` |
| requirement option | `<group_id>/o<seq>` | `2026-2027:bs-in-computer-science/g8/o1` |
| program rule | `<program_id>/r<n>` | `2026-2027:bs-in-computer-science/r3` |
| footnote | `<program_id>/<table occurrence>/fn<marker>` | `2026-2027:ba-in-art/t1/fn1` |
| course | `SUBJ NUMBER` (edition-independent) | `CSC 130` |
| university requirement | `<edition>:<code>` | `2026-2027:GE-1A`, `2026-2027:GR-AI-USH` |

One slug is published at two URLs with different requirements, `ba-political-science-journalism`. Its ids add
the department segment: `...~journalism` and `...~political-science`.

To merge a corrected batch for one program, delete that program's rows by `program_id` and insert the new ones.
Rows from other programs are untouched.

## Schema overview

**Catalog and provenance**
- `catalog_edition`: the edition and how it was identified.
- `source_document`: one row per fetched official page. Holds the URL, page type, HTTP `Last-Modified`,
  retrieval time, and how the extraction was verified. Every program, group, course version, and university
  requirement points to its source.

**Organization and programs**
- `college`, `department` (nested): taken from the catalog's URL hierarchy, which is authoritative. The labels
  used in the program index are kept in `program.index_college` and `program.index_department`.
- `degree_type`: BA, BS, BFA, BM, BSN.
- `major`: degree plus major name, for example BS Business Administration.
- `program`: one page. Holds the kind (`major`, `concentration`, `track`, `blended_bs_ms`, `individualized`,
  `informational`) and the concentration name. It also holds the units statement verbatim and parsed (major
  min/max, total), plus admission, approval, and impaction flags with the verbatim sentences behind them.
  `ge_framework` records which GE pattern the page's own GE table uses. `extraction_status` and
  `verification_note` say whether the program passed the automated checks.

**Program requirements**
- `requirement_group`: a tree (via `parent_group_id`). Each group keeps the official wording (`title`,
  `official_text`) next to its interpreted rule.
  - Selection fields: `selection_type`, `min_courses`/`max_courses`, `min_units`/`max_units`.
  - Course filters for open requirements: subject, number range, level.
  - Units: `modeled_units_*` (computed) and `published_total_units` (printed).
  - Review fields: `interpretation_status`, `needs_review`, `review_reason`.
- `requirement_option`: one row per printed item. `option_type` is COURSE, COURSE_SET (`A & B`),
  COURSE_RANGE, COURSE_SERIES, or TEXT. `role` is INCLUDE or EXCLUDE. `requirement_status` is derived from the
  group path. `ref_program_id` links an alternative published as a separate program page.
- `requirement_option_course`: course codes of an option. `relation` is `primary`, `crosslist`, or
  `set_member`. `course_id` is NULL when the code is not in the 2026-2027 course catalog.
- `footnote` and `requirement_footnote_ref`: table footnotes and the groups or options that cite them, for example
  "Course also satisfies General Education (GE)/Graduation Requirement."
- `program_rule` and `program_rule_course`: policy paragraphs and footnotes typed by `rule_type`, with any
  courses they name. Types: UNITS_SUMMARY, PROGRAM_STATUS, ADMISSION, MIN_GRADE, GPA, RESIDENCY, DOUBLE_COUNT,
  COURSE_EXCLUSION, SUBSTITUTION, UNIT_LIMIT, FOREIGN_LANGUAGE, SEQUENCING, REPEAT, GE_SATISFACTION, OTHER.
  Each rule also keeps parsed values where they were safe to parse: `min_grade`, `min_gpa`, `units_value`.
- `program_university_requirement`: the page's own GE and graduation table rows, as printed. Rows that use the
  current Areas 1-6 pattern are linked to `university_requirement`.

**University-wide requirements** (General Education page and Baccalaureate Degree Requirements page)
- `university_requirement`: a tree with these types:
  - `GE_AREA`: GE-1 … GE-6, sub-areas such as GE-1A, lower/upper-division lists, and GE-UD.
  - `GRADUATION`: GR-AI, GR-COMP, GR-WI, GR-RE, GR-FL, GR-GWAR.
  - `GE_POLICY` and `BACCALAUREATE_POLICY`: policies, with `is_historical` and `applicability_text` (for
    example, overlap rules that apply only to catalog rights from Fall 1992 to Spring 2013).
- `university_requirement_course`: the approved course lists.

**Courses**
- `subject`, `course`: all 5,298 courses in the catalog index.
- `course_version`: per-edition details, extracted for the 2,562 courses in the requirement and prerequisite
  closure. Holds title, units text and range, grading basis, fee and field-trip flags, "Term Typically
  Offered" verbatim, GE designation text, cross-listing text, and notes. Other catalog courses are
  `listed_only`. `description` is intentionally NULL; see `description_url`.
- `course_term_offering`: parsed "Term Typically Offered". This is the catalog's statement only, not a schedule.
- `course_attribute`: GE and graduation designations such as `3B`, `5C`, `RE`, `WI`, `FL`, `AI-USH`.
- `course_crosslist`: cross-listed course pairs.
- `requisite_statement` and `requisite_node`: the official prerequisite or corequisite text and its AND/OR
  expression tree.
- `course_enrollment_note`: "Not currently enrolled in …" restrictions and recommended preparation. These are
  kept apart from prerequisites.

**Validation**
- `unresolved_course_reference`: every code that does not resolve, with the place it was referenced.
- `program_validation`: per-program counts, published vs modeled units, and checks of printed table totals.
- `review_item`: the review queue (`error` / `warning` / `info`) with source URLs.
- Views: `v_program`, `v_program_course`, `v_review_queue`.

## How to read the requirement model

| selection_type | meaning |
|---|---|
| `ALL` | complete everything listed in the group |
| `ONE_OF` | complete exactly one alternative (printed "or" rows) |
| `CHOOSE_COURSES` | complete `min_courses`..`max_courses` of the options (NULL max = "at least") |
| `CHOOSE_UNITS` | complete `min_units`..`max_units` from the options (NULL max = "at least") |
| `CHOOSE_GROUPS` | pick one child group: a concentration, emphasis, track, or course group |
| `OPEN_UNITS` / `OPEN_COURSES` | units or courses defined by a filter or text, with no list (for example "any upper-division CSC course") |
| `POOL` | a list referenced by another requirement; it does not count on its own |
| `CAP` | at most `max_units` from this list may count toward a sibling requirement |
| `INFO` | informational, recommended, or advisory list (not a requirement) |
| `UNRESOLVED` | wording could not be modeled; see `official_text` and `review_reason` |

`context` marks where a table sits: `PROGRAM`, `OPTION` (concentration or track section), `ADMISSION`
(pre-major), `ELECTIVE_LIST`, `INFO`, `ADVISORY` (roadmaps), `RECOMMENDED`.

`requirement_status` on each option summarizes its group path:

| status | meaning |
|---|---|
| `REQUIRED` | mandatory in the major |
| `ADMISSION_REQUIRED` | mandatory pre-major or admission course |
| `REQUIRED_ONE_OF` | one of a printed set of alternatives is mandatory |
| `REQUIRED_IF_OPTION_CHOSEN` | mandatory only within the chosen concentration, track, or group |
| `ELECTIVE_CHOICE` | one of the choices in a selection; **never mandatory by itself** |
| `EXCLUDED` | explicitly does not count (for example "excluding the following") |
| `INFO` | listed for information or recommendation only |
| `UNRESOLVED` | under a group whose rule could not be modeled |

Rules the dataset follows:

- An elective list is never treated as all mandatory. A course in a `CHOOSE_*` group is a choice, and the group's
  count or units say how many to take.
- Each concentration page is its own program. A selector such as "Select one of the following concentrations"
  links the page's own section as a child group, with `option_label` set. Other concentrations appear as TEXT
  options whose `ref_program_id` points to the sibling program. Options that match no section and no sibling
  page are flagged.
- Double counting is never assumed. The dataset supports it only where an official statement says so:
  - a footnote linked to the option (`requirement_footnote_ref` to `footnote`, also stored as a DOUBLE_COUNT
    `program_rule`);
  - a program rule;
  - a university overlap policy (`university_requirement` rows of type `GE_POLICY`; check `is_historical`).
- Meeting a prerequisite grants no degree credit. Requisite trees are only enrollment conditions.
- Unit fields are ranges wherever the page prints a range.

### Prerequisite expressions

| node_type | meaning |
|---|---|
| `AND`, `OR` | boolean operators |
| `COURSE` | a course (`min_grade`, `concurrent_allowed`, `equivalent_allowed`) |
| `PERMISSION` | instructor, chair, or advisor consent |
| `STANDING` | class standing |
| `MAJOR_RESTRICTION` | restricted to a major or program |
| `PLACEMENT` | placement, exam, or portfolio |
| `GPA` | grade point average |
| `UNITS_COMPLETED` | units completed |
| `ADMISSION` | admission to a program |
| `TEXT` | wording that was not understood; kept as text |

A statement is `parsed` only when every clause was understood (1,300 of 1,658 statements). Statements marked
`partial` keep the official text and the understood structure, with a review reason. Ambiguous AND/OR wording is
never guessed.

## Verification status

`program.extraction_status = 'verified'` means all of these automated checks pass:

1. Every group has an interpreted rule.
2. Every option resolves to a catalog course, a structured range, or a sibling program.
3. The modeled units agree with the published major total. Agreement can be exact; equal to the minimum of a
   choice-dependent range; or within a range published for all concentrations.
4. Every printed table or section total adds up.

A person has not reviewed these programs. Everything else is `partial`, and the reasons are listed in
`verification_note` and `review_item`.

## Provenance and data notes

- Pages were fetched from catalog.csus.edu on 2026-11-08 (Pacific). The 2026-2027 edition was confirmed from the
  site header ("2026-2027 University Catalog").
- Every transcription was verified with SHA-256 hashes. A final pass fetched all 144 program pages again and
  confirmed every heading, paragraph, footnote, and course table. That pass recovered 103 rule paragraphs and 6
  course tables nested in list items that the first pass had missed.
- **Copyright.** Course descriptions are not reproduced: `course_version.description` is NULL and
  `description_url` links the official subject page. Narrative program descriptions are not stored either. Only
  sentences that state a rule are kept, and `program_rule.is_excerpt = 1` marks rules excerpted from a longer
  paragraph.
- **Text normalization.** Whitespace was collapsed. Typographic quotes, dashes, and bullets became ASCII, and a few
  accented letters were folded (é → e). Entities such as `&amp;` appear wherever the page itself prints them.
- **GE tables on program pages.** 106 program pages still print the pre-Fall-2025 GE pattern (Areas A-F). The
  General Education page uses Areas 1-6, and says to use archived catalogs for GE requirements before Fall 2025.
  Both are stored as printed. Only Areas 1-6 rows link to `university_requirement`.

## Example queries

All queries below run against the shipped database.

### 1. List all majors

```sql
SELECT m.degree_type_code AS degree, m.name AS major,
       COUNT(p.program_id) AS program_pages,
       GROUP_CONCAT(COALESCE(p.concentration_name, '(no concentration)'), '; ') AS concentrations_or_tracks
FROM major m JOIN program p ON p.major_id = m.major_id
GROUP BY m.major_id
ORDER BY m.name, m.degree_type_code;
```

### 2. Computer Science BS requirements (full tree, page order)

```sql
WITH RECURSIVE tree(group_id, depth, path) AS (
    SELECT group_id, 0, printf('%04d', seq) FROM requirement_group
    WHERE program_id = '2026-2027:bs-in-computer-science' AND parent_group_id IS NULL
    UNION ALL
    SELECT g.group_id, t.depth + 1, t.path || '.' || printf('%04d', g.seq)
    FROM requirement_group g JOIN tree t ON g.parent_group_id = t.group_id
)
SELECT substr('                ', 1, 2 * t.depth) || COALESCE(g.title, g.official_text, '(one of)') AS requirement,
       g.context, g.selection_type, g.min_courses, g.max_courses, g.min_units, g.max_units,
       (SELECT GROUP_CONCAT(oc.course_code || CASE WHEN o.role = 'EXCLUDE' THEN ' (excluded)' ELSE '' END, ', ')
        FROM requirement_option o JOIN requirement_option_course oc ON oc.option_id = o.option_id
        WHERE o.group_id = g.group_id AND oc.relation != 'crosslist') AS courses
FROM tree t JOIN requirement_group g ON g.group_id = t.group_id
ORDER BY t.path;
```

### 3. Mandatory courses separately from elective choices

```sql
SELECT CASE WHEN o.requirement_status IN ('REQUIRED', 'ADMISSION_REQUIRED') THEN 'mandatory'
            WHEN o.requirement_status IN ('REQUIRED_ONE_OF', 'ELECTIVE_CHOICE') THEN 'choice'
            ELSE lower(o.requirement_status) END AS kind,
       o.requirement_status, oc.course_code, cv.title, cv.units_text,
       g.context, COALESCE(g.official_text, g.title) AS rule_text
FROM requirement_option o
JOIN requirement_group g ON g.group_id = o.group_id
JOIN requirement_option_course oc ON oc.option_id = o.option_id AND oc.relation != 'crosslist'
LEFT JOIN course_version cv ON cv.course_id = oc.course_id AND cv.edition_id = '2026-2027'
WHERE g.program_id = '2026-2027:bs-in-computer-science'
ORDER BY kind DESC, g.context, oc.course_code;
```

### 4. A course's prerequisite structure

The AND/OR tree of one statement:

```sql
WITH RECURSIVE t(node_id, depth, path) AS (
    SELECT n.node_id, 0, printf('%04d', n.seq) FROM requisite_node n
    JOIN requisite_statement s ON s.statement_id = n.statement_id
    WHERE s.course_id = 'CSC 130' AND s.kind = 'PREREQUISITE' AND n.parent_node_id IS NULL
    UNION ALL
    SELECT c.node_id, t.depth + 1, t.path || '.' || printf('%04d', c.seq)
    FROM requisite_node c JOIN t ON c.parent_node_id = t.node_id
)
SELECT substr('            ', 1, 2 * t.depth) || n.node_type
       || COALESCE(' ' || n.course_code, '') || COALESCE(' [min grade ' || n.min_grade || ']', '')
       || CASE WHEN n.concurrent_allowed THEN ' [may be concurrent]' ELSE '' END
       || COALESCE(' "' || n.detail_text || '"', '') AS node
FROM t JOIN requisite_node n ON n.node_id = t.node_id
ORDER BY t.path;
```

The official wording, parse status, and enrollment notes:

```sql
SELECT s.kind, s.official_text, s.parse_status, s.review_reason,
       (SELECT GROUP_CONCAT(e.note_type || ': ' || e.related_course_code, '; ')
        FROM course_enrollment_note e WHERE e.course_id = s.course_id) AS enrollment_notes
FROM requisite_statement s WHERE s.course_id = 'CSC 130';
```

The whole chain, recursively. It includes alternatives, so read it as "courses that can appear on the path":

```sql
WITH RECURSIVE chain(required_course, depth) AS (
    SELECT n.course_id, 1 FROM requisite_statement s JOIN requisite_node n USING (statement_id)
    WHERE s.course_id = 'CSC 130' AND s.kind = 'PREREQUISITE' AND n.course_id IS NOT NULL
    UNION
    SELECT n.course_id, c.depth + 1 FROM chain c
    JOIN requisite_statement s ON s.course_id = c.required_course AND s.kind = 'PREREQUISITE'
    JOIN requisite_node n ON n.statement_id = s.statement_id
    WHERE n.course_id IS NOT NULL AND c.depth < 12
)
SELECT required_course, MIN(depth) AS steps_away FROM chain GROUP BY required_course ORDER BY steps_away, required_course;
```

### 5. Courses shared by two majors

```sql
WITH a AS (SELECT course_id, GROUP_CONCAT(DISTINCT requirement_status) AS status FROM v_program_course
           WHERE program_id = '2026-2027:bs-in-computer-science' AND course_id IS NOT NULL AND relation != 'crosslist'
           GROUP BY course_id),
     b AS (SELECT course_id, GROUP_CONCAT(DISTINCT requirement_status) AS status FROM v_program_course
           WHERE program_id = '2026-2027:bs-in-computer-engineering' AND course_id IS NOT NULL AND relation != 'crosslist'
           GROUP BY course_id)
SELECT a.course_id, cv.title, a.status AS in_computer_science, b.status AS in_computer_engineering
FROM a JOIN b USING (course_id)
LEFT JOIN course_version cv ON cv.course_id = a.course_id AND cv.edition_id = '2026-2027'
ORDER BY a.course_id;
```

### 6. Incomplete or unverified requirements

```sql
SELECT p.title, p.extraction_status, r.severity, r.entity_type, r.entity_id, r.reason, r.source_url
FROM review_item r LEFT JOIN program p ON p.program_id = r.program_id
WHERE r.severity IN ('error', 'warning')
ORDER BY CASE r.severity WHEN 'error' THEN 0 ELSE 1 END, p.title, r.entity_id;
```

```sql
-- program-level summary
SELECT p.title, p.extraction_status, v.units_check, v.published_units_min, v.published_units_max,
       v.modeled_units_min, v.modeled_units_max, p.verification_note
FROM program p JOIN program_validation v USING (program_id)
WHERE p.extraction_status != 'verified'
ORDER BY p.extraction_status, p.title;
```

### More

```sql
-- GE and graduation requirements a course is approved for (current pattern)
SELECT ur.code, ur.name, urc.level_label
FROM university_requirement_course urc JOIN university_requirement ur USING (requirement_id)
WHERE urc.course_id = 'POLS 1' ORDER BY ur.code;

-- policy rules of a program, with any courses they name
SELECT r.rule_type, r.official_text, r.min_grade, r.min_gpa,
       (SELECT GROUP_CONCAT(course_code, ', ') FROM program_rule_course rc WHERE rc.rule_id = r.rule_id) AS courses
FROM program_rule r WHERE r.program_id = '2026-2027:bs-in-computer-science' ORDER BY r.seq;

-- sibling concentration pages offered by a selector
SELECT o.official_text AS listed_option, p2.title AS separate_program, p2.url
FROM requirement_option o JOIN requirement_group g USING (group_id) JOIN program p2 ON p2.program_id = o.ref_program_id
WHERE g.program_id = '2026-2027:bachelor-of-music-voice';
```

## Known limitations

- 358 requisite statements are `partial`, mostly because of ambiguous AND/OR wording, placement alternatives, or
  free-text conditions. Their official text is always present.
- Open elective requirements without a catalog filter (for example "electives selected with advisor approval")
  remain text with `needs_review = 1`.
- "Term Typically Offered" is the catalog's statement, not a guaranteed future offering. No offerings were
  inferred from past schedules.
- Blended BS/MS pages are stored as printed. Their graduate-plan structure is only partly modeled.
- Several official pages contradict themselves: the duplicate Political Science and Journalism pages, unit totals
  that disagree with their own tables, and options that name concentrations without a page. These are listed in
  `coverage_report.md` and are not resolved here.
