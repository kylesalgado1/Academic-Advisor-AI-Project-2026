BEGIN;

CREATE SCHEMA IF NOT EXISTS advising;
SET LOCAL search_path TO advising, public;

CREATE TABLE institution (
    institution_id text PRIMARY KEY,
    name text NOT NULL,
    official_url text NOT NULL UNIQUE
);

CREATE TABLE campus (
    campus_id text PRIMARY KEY,
    institution_id text NOT NULL REFERENCES institution,
    name text NOT NULL,
    UNIQUE (institution_id, name)
);

CREATE TABLE catalog_version (
    catalog_version_id text PRIMARY KEY,
    campus_id text NOT NULL REFERENCES campus,
    label text NOT NULL,
    source_url text NOT NULL,
    retrieved_at timestamptz NOT NULL,
    UNIQUE (campus_id, label)
);

CREATE TABLE degree_type (
    degree_type_id text PRIMARY KEY,
    name text NOT NULL UNIQUE
);

CREATE TABLE source_document (
    source_document_id text PRIMARY KEY,
    catalog_version_id text NOT NULL REFERENCES catalog_version,
    source_url text NOT NULL,
    title text NOT NULL,
    media_type text NOT NULL CHECK (media_type IN ('html', 'pdf')),
    retrieved_at timestamptz NOT NULL,
    version_basis text NOT NULL,
    retrieval_method text NOT NULL,
    access_status text NOT NULL CHECK (access_status IN ('retrieved', 'partial', 'inaccessible')),
    UNIQUE (catalog_version_id, source_url),
    UNIQUE (source_document_id, catalog_version_id)
);

CREATE TABLE citation (
    citation_id text PRIMARY KEY,
    catalog_version_id text NOT NULL,
    source_document_id text NOT NULL,
    source_section text NOT NULL,
    pdf_page integer CHECK (pdf_page >= 1),
    supporting_excerpt text,
    evidence_kind text NOT NULL CHECK (evidence_kind IN ('factual_rule', 'short_excerpt', 'locator')),
    FOREIGN KEY (source_document_id, catalog_version_id)
        REFERENCES source_document (source_document_id, catalog_version_id),
    UNIQUE (citation_id, catalog_version_id)
);

CREATE TABLE program (
    program_id text PRIMARY KEY,
    institution_id text NOT NULL REFERENCES institution,
    stable_name text NOT NULL,
    program_kind text NOT NULL CHECK (program_kind IN ('major', 'minor', 'blended', 'pathway')),
    degree_type_id text REFERENCES degree_type,
    UNIQUE (institution_id, stable_name, program_kind)
);

CREATE TABLE program_version (
    program_version_id text PRIMARY KEY,
    program_id text NOT NULL REFERENCES program,
    catalog_version_id text NOT NULL REFERENCES catalog_version,
    official_name text NOT NULL,
    program_url text,
    reported_major_units_min numeric(6,2),
    reported_major_units_max numeric(6,2),
    total_degree_units numeric(6,2),
    extraction_status text NOT NULL CHECK (extraction_status IN ('inventory_only', 'partial', 'complete')),
    requirements_fully_extracted boolean NOT NULL DEFAULT false,
    coverage_note text NOT NULL,
    citation_id text NOT NULL,
    CHECK (reported_major_units_min IS NULL OR reported_major_units_min >= 0),
    CHECK (reported_major_units_max IS NULL OR reported_major_units_max >= reported_major_units_min),
    CHECK (NOT requirements_fully_extracted OR extraction_status = 'complete'),
    FOREIGN KEY (citation_id, catalog_version_id) REFERENCES citation (citation_id, catalog_version_id),
    UNIQUE (program_id, catalog_version_id),
    UNIQUE (program_version_id, catalog_version_id)
);

CREATE TABLE program_variant (
    program_variant_id text PRIMARY KEY,
    catalog_version_id text NOT NULL,
    program_version_id text NOT NULL,
    label text NOT NULL,
    variant_kind text NOT NULL CHECK (variant_kind IN ('concentration', 'track', 'published_variant')),
    classification_status text NOT NULL,
    citation_id text NOT NULL,
    FOREIGN KEY (program_version_id, catalog_version_id) REFERENCES program_version (program_version_id, catalog_version_id),
    FOREIGN KEY (citation_id, catalog_version_id) REFERENCES citation (citation_id, catalog_version_id),
    UNIQUE (program_version_id, label)
);

CREATE TABLE course (
    course_id text PRIMARY KEY,
    institution_id text NOT NULL REFERENCES institution,
    subject text NOT NULL,
    number text NOT NULL,
    code text NOT NULL,
    UNIQUE (institution_id, code)
);

CREATE TABLE course_version (
    course_version_id text PRIMARY KEY,
    catalog_version_id text NOT NULL REFERENCES catalog_version,
    course_id text NOT NULL REFERENCES course,
    title text,
    units_min numeric(6,2),
    units_max numeric(6,2),
    description_summary text,
    description_status text NOT NULL CHECK (description_status IN ('summary', 'not_extracted')),
    prerequisite_text text,
    prerequisite_status text NOT NULL CHECK (prerequisite_status IN ('published', 'explicit_none', 'not_found', 'not_extracted', 'ambiguous')),
    corequisite_text text,
    corequisite_status text NOT NULL CHECK (corequisite_status IN ('published', 'explicit_none', 'not_found', 'not_extracted', 'ambiguous')),
    enrollment_restrictions text,
    term_availability_text text,
    term_availability_status text NOT NULL CHECK (term_availability_status IN ('published', 'not_found', 'not_extracted')),
    extraction_status text NOT NULL CHECK (extraction_status IN ('details_partial', 'identity_only', 'unresolved_reference')),
    citation_id text NOT NULL,
    CHECK ((units_min IS NULL AND units_max IS NULL) OR (units_min >= 0 AND units_max >= units_min)),
    CHECK (prerequisite_status <> 'published' OR prerequisite_text IS NOT NULL),
    CHECK (corequisite_status <> 'published' OR corequisite_text IS NOT NULL),
    FOREIGN KEY (citation_id, catalog_version_id) REFERENCES citation (citation_id, catalog_version_id),
    UNIQUE (course_id, catalog_version_id),
    UNIQUE (course_version_id, catalog_version_id)
);

CREATE TABLE policy (
    policy_id text PRIMARY KEY,
    catalog_version_id text NOT NULL REFERENCES catalog_version,
    title text NOT NULL,
    policy_kind text NOT NULL,
    summary text NOT NULL,
    original_wording text,
    verification_status text NOT NULL CHECK (verification_status IN ('verified', 'partial', 'conflict', 'ambiguous')),
    citation_id text NOT NULL,
    FOREIGN KEY (citation_id, catalog_version_id) REFERENCES citation (citation_id, catalog_version_id),
    UNIQUE (policy_id, catalog_version_id)
);

CREATE FUNCTION check_catalog_institution() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    catalog_institution text;
    record_institution text;
BEGIN
    SELECT campus.institution_id INTO catalog_institution
    FROM advising.catalog_version catalog
    JOIN advising.campus campus USING (campus_id)
    WHERE catalog.catalog_version_id = NEW.catalog_version_id;
    IF TG_TABLE_NAME = 'course_version' THEN
        SELECT institution_id INTO record_institution FROM advising.course
        WHERE course_id = NEW.course_id;
    ELSE
        SELECT institution_id INTO record_institution FROM advising.program
        WHERE program_id = NEW.program_id;
    END IF;
    IF catalog_institution IS DISTINCT FROM record_institution THEN
        RAISE EXCEPTION 'Catalog and record belong to different institutions';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER course_catalog_institution BEFORE INSERT OR UPDATE ON course_version
FOR EACH ROW EXECUTE FUNCTION check_catalog_institution();
CREATE TRIGGER program_catalog_institution BEFORE INSERT OR UPDATE ON program_version
FOR EACH ROW EXECUTE FUNCTION check_catalog_institution();

CREATE TABLE rule_set (
    rule_set_id text PRIMARY KEY,
    catalog_version_id text NOT NULL REFERENCES catalog_version,
    program_version_id text,
    course_version_id text,
    policy_id text,
    rule_type text NOT NULL CHECK (rule_type IN ('curriculum', 'admission', 'prerequisite', 'corequisite', 'graduation', 'restriction', 'ge', 'overlap')),
    title text NOT NULL,
    original_wording text,
    verification_status text NOT NULL CHECK (verification_status IN ('verified', 'partial', 'conflict', 'ambiguous')),
    citation_id text NOT NULL,
    CHECK (num_nonnulls(program_version_id, course_version_id, policy_id) = 1),
    FOREIGN KEY (program_version_id, catalog_version_id) REFERENCES program_version (program_version_id, catalog_version_id),
    FOREIGN KEY (course_version_id, catalog_version_id) REFERENCES course_version (course_version_id, catalog_version_id),
    FOREIGN KEY (policy_id, catalog_version_id) REFERENCES policy (policy_id, catalog_version_id),
    FOREIGN KEY (citation_id, catalog_version_id) REFERENCES citation (citation_id, catalog_version_id),
    UNIQUE (rule_set_id, catalog_version_id)
);

CREATE TABLE rule_node (
    rule_node_id text PRIMARY KEY,
    rule_set_id text NOT NULL,
    catalog_version_id text NOT NULL,
    parent_node_id text,
    position integer NOT NULL CHECK (position >= 0),
    operator text NOT NULL CHECK (operator IN ('all', 'any', 'course', 'credits', 'course_count', 'condition', 'unresolved')),
    title text NOT NULL,
    original_wording text,
    course_version_id text,
    minimum_credits numeric(6,2),
    maximum_credits numeric(6,2),
    minimum_courses integer,
    maximum_courses integer,
    minimum_grade text,
    timing text CHECK (timing IN ('before', 'before_or_concurrent', 'concurrent')),
    predicate jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(predicate) = 'object'),
    verification_status text NOT NULL CHECK (verification_status IN ('verified', 'partial', 'conflict', 'ambiguous')),
    citation_id text NOT NULL,
    CHECK (minimum_credits IS NULL OR minimum_credits >= 0),
    CHECK (maximum_credits IS NULL OR maximum_credits >= minimum_credits),
    CHECK (minimum_courses IS NULL OR minimum_courses >= 0),
    CHECK (maximum_courses IS NULL OR maximum_courses >= minimum_courses),
    CHECK ((operator = 'course') = (course_version_id IS NOT NULL)),
    CHECK (operator <> 'credits' OR minimum_credits IS NOT NULL),
    CHECK (operator <> 'course_count' OR minimum_courses IS NOT NULL),
    CHECK (parent_node_id IS NULL OR parent_node_id <> rule_node_id),
    UNIQUE (rule_node_id, rule_set_id, catalog_version_id),
    UNIQUE (rule_set_id, parent_node_id, position),
    FOREIGN KEY (rule_set_id, catalog_version_id) REFERENCES rule_set (rule_set_id, catalog_version_id),
    FOREIGN KEY (parent_node_id, rule_set_id, catalog_version_id)
        REFERENCES rule_node (rule_node_id, rule_set_id, catalog_version_id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (course_version_id, catalog_version_id) REFERENCES course_version (course_version_id, catalog_version_id),
    FOREIGN KEY (citation_id, catalog_version_id) REFERENCES citation (citation_id, catalog_version_id)
);

CREATE UNIQUE INDEX rule_one_root ON rule_node (rule_set_id) WHERE parent_node_id IS NULL;
CREATE INDEX rule_node_parent ON rule_node (parent_node_id);
CREATE INDEX rule_node_course ON rule_node (course_version_id) WHERE course_version_id IS NOT NULL;
CREATE INDEX rule_set_program ON rule_set (program_version_id);
CREATE INDEX rule_set_course ON rule_set (course_version_id);

CREATE FUNCTION check_rule_tree() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    target text;
    root_count integer;
    bad_node text;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.rule_set_id <> OLD.rule_set_id THEN
        RAISE EXCEPTION 'Rule-set identity and node membership are immutable';
    END IF;
    target := COALESCE(NEW.rule_set_id, OLD.rule_set_id);
    IF NOT EXISTS (SELECT 1 FROM advising.rule_set WHERE rule_set_id = target) THEN
        RETURN NULL;
    END IF;
    SELECT count(*) INTO root_count FROM advising.rule_node
    WHERE rule_set_id = target AND parent_node_id IS NULL;
    IF root_count <> 1 THEN
        RAISE EXCEPTION 'Rule set % must have exactly one root', target;
    END IF;
    WITH RECURSIVE reachable AS (
        SELECT rule_node_id FROM advising.rule_node
        WHERE rule_set_id = target AND parent_node_id IS NULL
        UNION
        SELECT child.rule_node_id FROM advising.rule_node child
        JOIN reachable parent ON child.parent_node_id = parent.rule_node_id
    )
    SELECT rule_node_id INTO bad_node FROM advising.rule_node n
    WHERE n.rule_set_id = target AND NOT EXISTS (
        SELECT 1 FROM reachable r WHERE r.rule_node_id = n.rule_node_id
    ) LIMIT 1;
    IF bad_node IS NOT NULL THEN
        RAISE EXCEPTION 'Disconnected or cyclic rule node %', bad_node;
    END IF;
    IF EXISTS (
        SELECT 1 FROM advising.rule_node n
        WHERE n.rule_set_id = target AND (
            (n.operator IN ('all','any') AND NOT EXISTS (
                SELECT 1 FROM advising.rule_node child WHERE child.parent_node_id = n.rule_node_id
            )) OR (n.operator IN ('course','condition','unresolved') AND EXISTS (
                SELECT 1 FROM advising.rule_node child WHERE child.parent_node_id = n.rule_node_id
            ))
        )
    ) THEN
        RAISE EXCEPTION 'Invalid rule node arity in %', target;
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER rule_tree_nodes
AFTER INSERT OR UPDATE OR DELETE ON rule_node DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION check_rule_tree();
CREATE CONSTRAINT TRIGGER rule_tree_sets
AFTER INSERT OR UPDATE ON rule_set DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION check_rule_tree();

CREATE TABLE course_reference (
    course_reference_id text PRIMARY KEY,
    catalog_version_id text NOT NULL,
    from_course_version_id text NOT NULL,
    to_course_version_id text NOT NULL,
    relation text NOT NULL CHECK (relation IN ('prerequisite_mention', 'corequisite_mention', 'restriction_mention')),
    logic_status text NOT NULL CHECK (logic_status IN ('structured', 'unresolved')),
    citation_id text NOT NULL,
    FOREIGN KEY (from_course_version_id, catalog_version_id) REFERENCES course_version (course_version_id, catalog_version_id),
    FOREIGN KEY (to_course_version_id, catalog_version_id) REFERENCES course_version (course_version_id, catalog_version_id),
    FOREIGN KEY (citation_id, catalog_version_id) REFERENCES citation (citation_id, catalog_version_id),
    UNIQUE (from_course_version_id, to_course_version_id, relation)
);

CREATE TABLE course_relationship (
    course_relationship_id text PRIMARY KEY,
    catalog_version_id text NOT NULL,
    course_version_id text NOT NULL,
    related_course_version_id text NOT NULL,
    relationship text NOT NULL,
    credit_limit text NOT NULL,
    citation_id text NOT NULL,
    CHECK (course_version_id <> related_course_version_id),
    FOREIGN KEY (course_version_id, catalog_version_id) REFERENCES course_version (course_version_id, catalog_version_id),
    FOREIGN KEY (related_course_version_id, catalog_version_id) REFERENCES course_version (course_version_id, catalog_version_id),
    FOREIGN KEY (citation_id, catalog_version_id) REFERENCES citation (citation_id, catalog_version_id),
    UNIQUE (course_version_id, related_course_version_id, relationship)
);

CREATE TABLE ge_category (
    ge_category_id text PRIMARY KEY,
    catalog_version_id text NOT NULL REFERENCES catalog_version,
    code text NOT NULL,
    name text NOT NULL,
    minimum_units numeric(6,2) NOT NULL CHECK (minimum_units >= 0),
    division text NOT NULL CHECK (division IN ('lower', 'upper', 'either', 'component')),
    qualification text NOT NULL,
    citation_id text NOT NULL,
    FOREIGN KEY (citation_id, catalog_version_id) REFERENCES citation (citation_id, catalog_version_id),
    UNIQUE (catalog_version_id, code),
    UNIQUE (ge_category_id, catalog_version_id)
);

CREATE TABLE ge_course_approval (
    ge_course_approval_id text PRIMARY KEY,
    catalog_version_id text NOT NULL,
    ge_category_id text NOT NULL,
    course_version_id text NOT NULL,
    approval_scope text NOT NULL,
    citation_id text NOT NULL,
    FOREIGN KEY (ge_category_id, catalog_version_id) REFERENCES ge_category (ge_category_id, catalog_version_id),
    FOREIGN KEY (course_version_id, catalog_version_id) REFERENCES course_version (course_version_id, catalog_version_id),
    FOREIGN KEY (citation_id, catalog_version_id) REFERENCES citation (citation_id, catalog_version_id),
    UNIQUE (ge_category_id, course_version_id)
);

CREATE TABLE program_ge_rule (
    program_ge_rule_id text PRIMARY KEY,
    catalog_version_id text NOT NULL,
    program_version_id text NOT NULL,
    ge_category_id text,
    course_version_id text,
    rule_kind text NOT NULL CHECK (rule_kind IN ('overlap', 'exemption', 'conflict')),
    condition jsonb NOT NULL CHECK (jsonb_typeof(condition) = 'object'),
    summary text NOT NULL,
    original_wording text,
    verification_status text NOT NULL CHECK (verification_status IN ('verified', 'partial', 'conflict', 'ambiguous')),
    citation_id text NOT NULL,
    FOREIGN KEY (program_version_id, catalog_version_id) REFERENCES program_version (program_version_id, catalog_version_id),
    FOREIGN KEY (ge_category_id, catalog_version_id) REFERENCES ge_category (ge_category_id, catalog_version_id),
    FOREIGN KEY (course_version_id, catalog_version_id) REFERENCES course_version (course_version_id, catalog_version_id),
    FOREIGN KEY (citation_id, catalog_version_id) REFERENCES citation (citation_id, catalog_version_id)
);

CREATE TABLE overlap_policy (
    overlap_policy_id text PRIMARY KEY,
    catalog_version_id text NOT NULL,
    policy_id text NOT NULL,
    left_requirement_type text NOT NULL,
    right_requirement_type text NOT NULL,
    maximum_overlap_units numeric(6,2),
    condition jsonb NOT NULL CHECK (jsonb_typeof(condition) = 'object'),
    citation_id text NOT NULL,
    FOREIGN KEY (policy_id, catalog_version_id) REFERENCES policy (policy_id, catalog_version_id),
    FOREIGN KEY (citation_id, catalog_version_id) REFERENCES citation (citation_id, catalog_version_id)
);

CREATE TABLE extraction_issue (
    extraction_issue_id text PRIMARY KEY,
    catalog_version_id text NOT NULL REFERENCES catalog_version,
    issue_type text NOT NULL,
    severity text NOT NULL CHECK (severity IN ('info', 'warning', 'blocking')),
    affected_record_ids jsonb NOT NULL CHECK (jsonb_typeof(affected_record_ids) = 'array'),
    description text NOT NULL,
    resolution_status text NOT NULL CHECK (resolution_status IN ('open', 'resolved')),
    citation_id text,
    FOREIGN KEY (citation_id, catalog_version_id) REFERENCES citation (citation_id, catalog_version_id)
);

CREATE INDEX program_version_catalog ON program_version (catalog_version_id, extraction_status);
CREATE INDEX course_version_catalog ON course_version (catalog_version_id, extraction_status);
CREATE INDEX citation_source ON citation (source_document_id);
CREATE INDEX course_reference_target ON course_reference (to_course_version_id);
CREATE INDEX ge_approval_course ON ge_course_approval (course_version_id);
CREATE INDEX program_ge_program ON program_ge_rule (program_version_id);

CREATE VIEW prerequisite_course_edges AS
SELECT rs.catalog_version_id, rs.course_version_id AS dependent_course_version_id,
       rn.course_version_id AS prerequisite_course_version_id,
       rn.timing, rn.minimum_grade, rs.rule_set_id, rn.rule_node_id,
       rs.verification_status AS rule_status
FROM rule_set rs JOIN rule_node rn USING (rule_set_id, catalog_version_id)
WHERE rs.rule_type = 'prerequisite' AND rn.operator = 'course';

COMMIT;
