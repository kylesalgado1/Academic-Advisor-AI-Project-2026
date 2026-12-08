-- Academic Advisor dataset: California State University, Sacramento — undergraduate majors
-- SQLite 3 schema. Stable text identifiers are used for programs, groups, options and courses so
-- later extraction batches (or catalog editions) can be merged without duplicates.
PRAGMA foreign_keys = ON;

BEGIN TRANSACTION;

-- ---------------------------------------------------------------- catalog & provenance
CREATE TABLE catalog_edition (
    edition_id      TEXT PRIMARY KEY CHECK (edition_id GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9]'),
    label           TEXT NOT NULL,
    institution     TEXT NOT NULL,
    is_current      INTEGER NOT NULL CHECK (is_current IN (0, 1)),
    catalog_url     TEXT NOT NULL,
    evidence_text   TEXT NOT NULL,              -- how the edition was identified on the site
    extracted_at    TEXT NOT NULL               -- ISO-8601 UTC
);

CREATE TABLE source_document (
    source_id           INTEGER PRIMARY KEY,
    edition_id          TEXT NOT NULL REFERENCES catalog_edition(edition_id),
    url                 TEXT NOT NULL,
    doc_type            TEXT NOT NULL CHECK (doc_type IN ('program_page', 'course_subject_page', 'program_index',
                                                          'shared_policy_page', 'navigation', 'sitemap')),
    title               TEXT,
    http_last_modified  TEXT,                   -- ISO-8601 UTC, from the HTTP Last-Modified header
    retrieved_at        TEXT NOT NULL,          -- ISO-8601 UTC
    extraction_method   TEXT NOT NULL,
    verification        TEXT NOT NULL,          -- how the extracted text was verified
    UNIQUE (edition_id, url)
);

-- ---------------------------------------------------------------- organisation
CREATE TABLE college (
    college_id  TEXT PRIMARY KEY,               -- URL slug, e.g. 'engineering-computer-science'
    name        TEXT NOT NULL,
    url         TEXT NOT NULL
);

CREATE TABLE department (
    department_id        TEXT PRIMARY KEY,      -- path below /colleges/, e.g. 'engineering-computer-science/computer-science'
    college_id           TEXT NOT NULL REFERENCES college(college_id),
    parent_department_id TEXT REFERENCES department(department_id),
    name                 TEXT NOT NULL,
    url                  TEXT NOT NULL
);

-- ---------------------------------------------------------------- programs
CREATE TABLE degree_type (
    degree_type_code TEXT PRIMARY KEY CHECK (degree_type_code IN ('BA', 'BS', 'BFA', 'BM', 'BSN')),
    name             TEXT NOT NULL
);

CREATE TABLE major (
    major_id         TEXT PRIMARY KEY,          -- '<edition>:<degree>:<major slug>'
    edition_id       TEXT NOT NULL REFERENCES catalog_edition(edition_id),
    degree_type_code TEXT REFERENCES degree_type(degree_type_code),
    name             TEXT NOT NULL,
    UNIQUE (edition_id, degree_type_code, name)
);

CREATE TABLE program (
    program_id           TEXT PRIMARY KEY,      -- '<edition>:<page slug>'
    edition_id           TEXT NOT NULL REFERENCES catalog_edition(edition_id),
    slug                 TEXT NOT NULL,
    title                TEXT NOT NULL,         -- official page title
    major_id             TEXT REFERENCES major(major_id),
    degree_type_code     TEXT REFERENCES degree_type(degree_type_code),
    program_kind         TEXT NOT NULL CHECK (program_kind IN ('major', 'concentration', 'track', 'blended_bs_ms',
                                                               'individualized', 'informational')),
    concentration_name   TEXT,                  -- concentration / track named in the title
    college_id           TEXT REFERENCES college(college_id),
    department_id        TEXT REFERENCES department(department_id),
    url                  TEXT NOT NULL,
    source_id            INTEGER NOT NULL REFERENCES source_document(source_id),
    units_summary_text   TEXT,                  -- verbatim "Units required for Major ..." statement(s)
    units_parse_note     TEXT,
    major_units_min      REAL,
    major_units_max      REAL,
    total_units_required REAL,
    admission_status     TEXT NOT NULL CHECK (admission_status IN ('open', 'suspended')),
    approval_status      TEXT NOT NULL CHECK (approval_status IN ('approved', 'pending_final_approval')),
    is_impacted          INTEGER NOT NULL CHECK (is_impacted IN (0, 1)),
    ge_framework         TEXT CHECK (ge_framework IN ('NEW_1_6', 'OLD_A_F', 'MIXED', 'NONE')),
    status_evidence_text TEXT,                  -- verbatim statements behind admission/approval/impaction flags
    in_program_index     INTEGER NOT NULL CHECK (in_program_index IN (0, 1)),
    index_degree_type    TEXT,                  -- degree type as filtered in the official /programs/ index
    index_college        TEXT,                  -- college / department as labelled in the /programs/ index
    index_department     TEXT,                  -- (the URL path is authoritative for college_id / department_id)
    discovery_note       TEXT,
    extraction_status    TEXT NOT NULL CHECK (extraction_status IN ('verified', 'partial', 'no_structured_requirements')),
    verification_note    TEXT,
    UNIQUE (edition_id, url),
    CHECK (major_units_min IS NULL OR major_units_max IS NULL OR major_units_min <= major_units_max)
);

-- Program-specific general-education and graduation-requirement tables (as printed on the program page)
CREATE TABLE program_university_requirement (
    program_id                TEXT NOT NULL REFERENCES program(program_id),
    seq                       INTEGER NOT NULL,
    kind                      TEXT NOT NULL CHECK (kind IN ('GE', 'GRADUATION')),
    framework                 TEXT NOT NULL CHECK (framework IN ('NEW_1_6', 'OLD_A_F', 'GRAD')),
    header_text               TEXT,
    label_text                TEXT NOT NULL,
    area_code                 TEXT,
    units_text                TEXT,
    units_min                 REAL,
    units_max                 REAL,
    footnote_text             TEXT,
    university_requirement_id TEXT REFERENCES university_requirement(requirement_id),
    PRIMARY KEY (program_id, seq)
);

-- ---------------------------------------------------------------- shared university requirements
CREATE TABLE university_requirement (
    requirement_id        TEXT PRIMARY KEY,     -- '<edition>:GE-1A', '<edition>:GR-AI-USH', '<edition>:POL-bacc-12'
    edition_id            TEXT NOT NULL REFERENCES catalog_edition(edition_id),
    requirement_type      TEXT NOT NULL CHECK (requirement_type IN ('GE_AREA', 'GE_POLICY', 'GRADUATION',
                                                                    'BACCALAUREATE_POLICY')),
    code                  TEXT,
    name                  TEXT NOT NULL,
    parent_requirement_id TEXT REFERENCES university_requirement(requirement_id),
    seq                   INTEGER NOT NULL,
    min_units             REAL,
    max_units             REAL,
    min_grade             TEXT,
    min_gpa               REAL,
    official_text         TEXT,
    is_historical         INTEGER NOT NULL DEFAULT 0 CHECK (is_historical IN (0, 1)),  -- older catalog rights only
    applicability_text    TEXT,                 -- who the rule applies to, when restricted
    source_id             INTEGER NOT NULL REFERENCES source_document(source_id),
    needs_review          INTEGER NOT NULL DEFAULT 0 CHECK (needs_review IN (0, 1)),
    review_reason         TEXT
);

CREATE TABLE university_requirement_course (
    requirement_id TEXT NOT NULL REFERENCES university_requirement(requirement_id),
    course_code    TEXT NOT NULL,
    course_id      TEXT REFERENCES course(course_id),
    level_label    TEXT,                        -- e.g. 'Lower Division: Select 3 Units'
    units_text     TEXT,
    PRIMARY KEY (requirement_id, course_code)
);

-- ---------------------------------------------------------------- courses
CREATE TABLE subject (
    subject_code TEXT PRIMARY KEY,
    name         TEXT,
    catalog_url  TEXT
);

CREATE TABLE course (
    course_id      TEXT PRIMARY KEY,            -- 'CSC 130' (stable across editions)
    subject_code   TEXT NOT NULL REFERENCES subject(subject_code),
    number         TEXT NOT NULL,
    number_numeric INTEGER NOT NULL,
    number_suffix  TEXT NOT NULL,
    level          TEXT NOT NULL CHECK (level IN ('lower', 'upper', 'graduate', 'other'))
);

CREATE TABLE course_version (
    course_id                  TEXT NOT NULL REFERENCES course(course_id),
    edition_id                 TEXT NOT NULL REFERENCES catalog_edition(edition_id),
    detail_status              TEXT NOT NULL CHECK (detail_status IN ('extracted', 'listed_only')),
    title                      TEXT,
    units_text                 TEXT,
    units_min                  REAL,
    units_max                  REAL,
    description                TEXT,            -- intentionally NULL: see description_url (README, copyright)
    description_url            TEXT NOT NULL,
    grading_basis              TEXT,            -- 'Credit/No Credit' when the catalog states it; otherwise NULL
    is_fee_course              INTEGER CHECK (is_fee_course IN (0, 1)),
    field_trip_may_be_required INTEGER CHECK (field_trip_may_be_required IN (0, 1)),
    term_typically_offered     TEXT,            -- verbatim; NULL when not published
    ge_designation_text        TEXT,            -- verbatim
    crosslist_text             TEXT,
    notes_text                 TEXT,
    other_statements_text      TEXT,
    source_id                  INTEGER REFERENCES source_document(source_id),
    PRIMARY KEY (course_id, edition_id),
    CHECK (units_min IS NULL OR units_max IS NULL OR units_min <= units_max)
);

CREATE TABLE course_term_offering (            -- parsed from "Term Typically Offered" (not a schedule guarantee)
    course_id  TEXT NOT NULL,
    edition_id TEXT NOT NULL,
    term       TEXT NOT NULL CHECK (term IN ('Fall', 'Spring', 'Summer', 'Winter')),
    qualifier  TEXT,                            -- 'only', 'even years', 'odd years'
    PRIMARY KEY (course_id, edition_id, term),
    FOREIGN KEY (course_id, edition_id) REFERENCES course_version(course_id, edition_id)
);

CREATE TABLE course_attribute (                -- GE areas / graduation-requirement designations of a course
    course_id      TEXT NOT NULL,
    edition_id     TEXT NOT NULL,
    attribute_code TEXT NOT NULL,               -- '5B', 'RE', 'WI', 'AI-USH', 'AI-USCG', 'AI-CAG', 'FL'
    attribute_text TEXT NOT NULL,
    PRIMARY KEY (course_id, edition_id, attribute_code),
    FOREIGN KEY (course_id, edition_id) REFERENCES course_version(course_id, edition_id)
);

CREATE TABLE course_crosslist (
    course_id             TEXT NOT NULL,
    edition_id            TEXT NOT NULL,
    crosslisted_code      TEXT NOT NULL,
    crosslisted_course_id TEXT REFERENCES course(course_id),
    PRIMARY KEY (course_id, edition_id, crosslisted_code),
    FOREIGN KEY (course_id, edition_id) REFERENCES course_version(course_id, edition_id)
);

CREATE TABLE requisite_statement (
    statement_id  INTEGER PRIMARY KEY,
    course_id     TEXT NOT NULL,
    edition_id    TEXT NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('PREREQUISITE', 'COREQUISITE')),
    official_text TEXT NOT NULL,
    parse_status  TEXT NOT NULL CHECK (parse_status IN ('parsed', 'partial', 'unparsed', 'empty')),
    needs_review  INTEGER NOT NULL CHECK (needs_review IN (0, 1)),
    review_reason TEXT,
    FOREIGN KEY (course_id, edition_id) REFERENCES course_version(course_id, edition_id),
    UNIQUE (course_id, edition_id, kind)
);

CREATE TABLE requisite_node (
    node_id            INTEGER PRIMARY KEY,
    statement_id       INTEGER NOT NULL REFERENCES requisite_statement(statement_id),
    parent_node_id     INTEGER REFERENCES requisite_node(node_id),
    seq                INTEGER NOT NULL,
    node_type          TEXT NOT NULL CHECK (node_type IN ('AND', 'OR', 'COURSE', 'PERMISSION', 'STANDING',
                                                          'MAJOR_RESTRICTION', 'PLACEMENT', 'GPA', 'UNITS_COMPLETED',
                                                          'ADMISSION', 'TEXT')),
    course_code        TEXT,
    course_id          TEXT REFERENCES course(course_id),
    min_grade          TEXT,
    concurrent_allowed INTEGER NOT NULL DEFAULT 0 CHECK (concurrent_allowed IN (0, 1)),
    equivalent_allowed INTEGER NOT NULL DEFAULT 0 CHECK (equivalent_allowed IN (0, 1)),
    detail_text        TEXT,
    CHECK ((node_type = 'COURSE') = (course_code IS NOT NULL))
);

CREATE TABLE course_enrollment_note (          -- statements that are NOT prerequisites
    course_id           TEXT NOT NULL,
    edition_id          TEXT NOT NULL,
    note_type           TEXT NOT NULL CHECK (note_type IN ('NOT_CURRENTLY_ENROLLED_IN', 'RECOMMENDED_PREPARATION')),
    related_course_code TEXT NOT NULL,
    related_course_id   TEXT REFERENCES course(course_id),
    official_text       TEXT,
    PRIMARY KEY (course_id, edition_id, note_type, related_course_code),
    FOREIGN KEY (course_id, edition_id) REFERENCES course_version(course_id, edition_id)
);

-- ---------------------------------------------------------------- program requirements
CREATE TABLE requirement_group (
    group_id                  TEXT PRIMARY KEY, -- '<program_id>/g<n>'
    program_id                TEXT NOT NULL REFERENCES program(program_id),
    parent_group_id           TEXT REFERENCES requirement_group(group_id),
    seq                       INTEGER NOT NULL,
    group_kind                TEXT NOT NULL CHECK (group_kind IN ('TABLE', 'SECTION', 'SUBSECTION', 'SELECT', 'LABEL',
                                                                  'ALT', 'ALTERNATIVE', 'OPEN', 'CHOICE')),
    context                   TEXT NOT NULL CHECK (context IN ('PROGRAM', 'OPTION', 'ADMISSION', 'ELECTIVE_LIST',
                                                               'INFO', 'ADVISORY', 'RECOMMENDED')),
    title                     TEXT,
    official_text             TEXT,             -- verbatim heading / prompt that defines the group
    selection_type            TEXT NOT NULL CHECK (selection_type IN ('ALL', 'ONE_OF', 'CHOOSE_COURSES', 'CHOOSE_UNITS',
                                                                      'CHOOSE_GROUPS', 'OPEN_UNITS', 'OPEN_COURSES',
                                                                      'POOL', 'CAP', 'INFO', 'UNRESOLVED')),
    min_courses               INTEGER,
    max_courses               INTEGER,
    min_units                 REAL,
    max_units                 REAL,
    units_text                TEXT,
    published_total_units     TEXT,             -- "Total Units" row printed at the end of the table/section
    category                  TEXT,
    section_heading           TEXT,
    option_label              TEXT,             -- wording of the selector option that leads to this group
    course_filter_subject     TEXT,
    course_filter_min_number  INTEGER,
    course_filter_max_number  INTEGER,
    course_filter_level       TEXT,
    elective_pool_group_id    TEXT REFERENCES requirement_group(group_id),
    is_synthetic              INTEGER NOT NULL CHECK (is_synthetic IN (0, 1)),
    modeled_units_min         REAL,
    modeled_units_max         REAL,
    interpretation_status     TEXT NOT NULL CHECK (interpretation_status IN ('modeled', 'partial', 'unresolved')),
    needs_review              INTEGER NOT NULL CHECK (needs_review IN (0, 1)),
    review_reason             TEXT,
    notes                     TEXT,
    source_id                 INTEGER NOT NULL REFERENCES source_document(source_id),
    source_table_ref          TEXT,
    source_row                INTEGER,
    CHECK (min_courses IS NULL OR max_courses IS NULL OR min_courses <= max_courses),
    CHECK (min_units IS NULL OR max_units IS NULL OR min_units <= max_units),
    CHECK (parent_group_id IS NULL OR parent_group_id <> group_id)
);

CREATE TABLE requirement_option (
    option_id          TEXT PRIMARY KEY,        -- '<group_id>/o<seq>'
    group_id           TEXT NOT NULL REFERENCES requirement_group(group_id),
    seq                INTEGER NOT NULL,
    option_type        TEXT NOT NULL CHECK (option_type IN ('COURSE', 'COURSE_SET', 'COURSE_RANGE', 'COURSE_SERIES', 'TEXT')),
    role               TEXT NOT NULL CHECK (role IN ('INCLUDE', 'EXCLUDE')),
    requirement_status TEXT NOT NULL CHECK (requirement_status IN ('REQUIRED', 'REQUIRED_ONE_OF', 'ELECTIVE_CHOICE',
                                                                   'REQUIRED_IF_OPTION_CHOSEN', 'ADMISSION_REQUIRED',
                                                                   'EXCLUDED', 'INFO', 'UNRESOLVED')),
    official_text      TEXT,
    units_text         TEXT,
    units_min          REAL,
    units_max          REAL,
    ref_program_id     TEXT REFERENCES program(program_id),  -- alternative published as a separate program page
    range_subject      TEXT,
    range_min_number   INTEGER,
    range_max_number   INTEGER,
    from_comment_row   INTEGER NOT NULL CHECK (from_comment_row IN (0, 1)),
    needs_review       INTEGER NOT NULL CHECK (needs_review IN (0, 1)),
    review_reason      TEXT,
    source_row         INTEGER,
    UNIQUE (group_id, seq)
);

CREATE TABLE requirement_option_course (
    option_id   TEXT NOT NULL REFERENCES requirement_option(option_id),
    seq         INTEGER NOT NULL,
    course_code TEXT NOT NULL,
    course_id   TEXT REFERENCES course(course_id),   -- NULL when the code is not in the 2026-2027 course catalog
    relation    TEXT NOT NULL CHECK (relation IN ('primary', 'crosslist', 'set_member')),
    PRIMARY KEY (option_id, seq)
);

CREATE TABLE footnote (
    footnote_id   TEXT PRIMARY KEY,             -- '<program_id>/t<occurrence>/fn<marker>'
    program_id    TEXT NOT NULL REFERENCES program(program_id),
    table_ref     TEXT,
    marker        TEXT NOT NULL,
    official_text TEXT NOT NULL
);

CREATE TABLE requirement_footnote_ref (
    footnote_id TEXT NOT NULL REFERENCES footnote(footnote_id),
    group_id    TEXT REFERENCES requirement_group(group_id),
    option_id   TEXT REFERENCES requirement_option(option_id),
    CHECK ((group_id IS NULL) <> (option_id IS NULL))
);

CREATE TABLE program_rule (
    rule_id               TEXT PRIMARY KEY,     -- '<program_id>/r<seq>'
    program_id            TEXT NOT NULL REFERENCES program(program_id),
    seq                   INTEGER NOT NULL,
    origin                TEXT NOT NULL CHECK (origin IN ('paragraph', 'footnote')),
    footnote_id           TEXT REFERENCES footnote(footnote_id),
    section_heading       TEXT,
    rule_type             TEXT NOT NULL CHECK (rule_type IN ('UNITS_SUMMARY', 'PROGRAM_STATUS', 'ADMISSION', 'MIN_GRADE',
                                                             'GPA', 'RESIDENCY', 'DOUBLE_COUNT', 'COURSE_EXCLUSION',
                                                             'SUBSTITUTION', 'UNIT_LIMIT', 'FOREIGN_LANGUAGE',
                                                             'SEQUENCING', 'REPEAT', 'GE_SATISFACTION', 'OTHER')),
    official_text         TEXT NOT NULL,
    is_excerpt            INTEGER NOT NULL CHECK (is_excerpt IN (0, 1)),  -- functional sentences of a longer paragraph
    min_grade             TEXT,
    min_gpa               REAL,
    units_value           REAL,
    interpretation_status TEXT NOT NULL CHECK (interpretation_status IN ('modeled', 'partial', 'text_only')),
    needs_review          INTEGER NOT NULL CHECK (needs_review IN (0, 1)),
    review_reason         TEXT
);

CREATE TABLE program_rule_course (              -- courses named in a rule's official text
    rule_id     TEXT NOT NULL REFERENCES program_rule(rule_id),
    course_code TEXT NOT NULL,
    course_id   TEXT REFERENCES course(course_id),
    PRIMARY KEY (rule_id, course_code)
);

-- ---------------------------------------------------------------- validation & review
CREATE TABLE unresolved_course_reference (
    course_code    TEXT NOT NULL,
    referenced_by  TEXT NOT NULL,               -- program_id, course_id or university requirement id
    reference_kind TEXT NOT NULL CHECK (reference_kind IN ('program_requirement', 'requisite', 'ge_list', 'crosslist',
                                                           'rule_mention')),
    note           TEXT,
    PRIMARY KEY (course_code, referenced_by, reference_kind)
);

CREATE TABLE program_validation (
    program_id              TEXT PRIMARY KEY REFERENCES program(program_id),
    groups_total            INTEGER NOT NULL,
    groups_needing_review   INTEGER NOT NULL,
    options_total           INTEGER NOT NULL,
    course_refs_total       INTEGER NOT NULL,
    course_refs_unresolved  INTEGER NOT NULL,
    rules_total             INTEGER NOT NULL,
    rules_needing_review    INTEGER NOT NULL,
    published_units_text    TEXT,
    published_units_min     REAL,
    published_units_max     REAL,
    modeled_units_min       REAL,
    modeled_units_max       REAL,
    units_check             TEXT NOT NULL CHECK (units_check IN ('match', 'match_minimum', 'within', 'overlap',
                                                                 'mismatch', 'not_computable')),
    units_variant           TEXT,               -- which roots were summed for the comparison
    table_unit_checks       INTEGER NOT NULL,   -- tables/sections with a printed unit total that could be checked
    table_unit_mismatches   INTEGER NOT NULL,
    notes                   TEXT
);

CREATE TABLE review_item (
    review_id   INTEGER PRIMARY KEY,
    entity_type TEXT NOT NULL CHECK (entity_type IN ('program', 'requirement_group', 'requirement_option', 'program_rule',
                                                     'requisite_statement', 'course', 'university_requirement')),
    entity_id   TEXT NOT NULL,
    program_id  TEXT REFERENCES program(program_id),
    severity    TEXT NOT NULL CHECK (severity IN ('error', 'warning', 'info')),
    reason      TEXT NOT NULL,
    source_url  TEXT
);

-- ---------------------------------------------------------------- indexes
CREATE INDEX ix_program_major        ON program(major_id);
CREATE INDEX ix_program_department   ON program(department_id);
CREATE INDEX ix_group_program        ON requirement_group(program_id);
CREATE INDEX ix_group_parent         ON requirement_group(parent_group_id);
CREATE INDEX ix_option_group         ON requirement_option(group_id);
CREATE INDEX ix_option_status        ON requirement_option(requirement_status);
CREATE INDEX ix_optcourse_course     ON requirement_option_course(course_id);
CREATE INDEX ix_optcourse_code       ON requirement_option_course(course_code);
CREATE INDEX ix_reqnode_statement    ON requisite_node(statement_id);
CREATE INDEX ix_reqnode_parent       ON requisite_node(parent_node_id);
CREATE INDEX ix_reqnode_course       ON requisite_node(course_id);
CREATE INDEX ix_reqstmt_course       ON requisite_statement(course_id, edition_id);
CREATE INDEX ix_rule_program         ON program_rule(program_id);
CREATE INDEX ix_review_program       ON review_item(program_id);
CREATE INDEX ix_review_entity        ON review_item(entity_type, entity_id);
CREATE INDEX ix_unireq_course        ON university_requirement_course(course_id);
CREATE INDEX ix_rulecourse_course    ON program_rule_course(course_id);
CREATE INDEX ix_unresolved_code      ON unresolved_course_reference(course_code);
CREATE INDEX ix_course_subject       ON course(subject_code);

-- ---------------------------------------------------------------- convenience views
-- One row per program with its major and organisational context.
CREATE VIEW v_program AS
SELECT p.program_id, p.title, p.degree_type_code, m.name AS major_name, p.concentration_name, p.program_kind,
       c.name AS college, d.name AS department, p.major_units_min, p.major_units_max, p.total_units_required,
       p.admission_status, p.approval_status, p.is_impacted, p.extraction_status, p.url
FROM program p
LEFT JOIN major m ON m.major_id = p.major_id
LEFT JOIN college c ON c.college_id = p.college_id
LEFT JOIN department d ON d.department_id = p.department_id;

-- Every course a program references, with its requirement status (derived from the group path).
CREATE VIEW v_program_course AS
SELECT g.program_id, o.requirement_status, oc.course_code, oc.course_id, cv.title AS course_title,
       cv.units_text, g.context, g.group_id, g.title AS group_title, g.official_text AS group_rule_text,
       g.selection_type, g.min_courses, g.max_courses, g.min_units, g.max_units,
       o.option_id, o.option_type, oc.relation, o.needs_review AS option_needs_review
FROM requirement_option o
JOIN requirement_group g ON g.group_id = o.group_id
JOIN program p ON p.program_id = g.program_id
JOIN requirement_option_course oc ON oc.option_id = o.option_id
LEFT JOIN course_version cv ON cv.course_id = oc.course_id AND cv.edition_id = p.edition_id;

-- Items that need human review, with their official source.
CREATE VIEW v_review_queue AS
SELECT r.severity, r.entity_type, r.entity_id, r.program_id, p.title AS program_title, r.reason, r.source_url
FROM review_item r LEFT JOIN program p ON p.program_id = r.program_id;

COMMIT;
