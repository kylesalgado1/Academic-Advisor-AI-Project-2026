SET search_path TO advising, public;

-- 1. Inventory: concentration/route listings are retained separately.
SELECT p.program_id, pv.official_name, p.program_kind, p.degree_type_id,
       v.label AS catalog, pv.extraction_status, pv.requirements_fully_extracted,
       s.source_url
FROM program p
JOIN program_version pv USING (program_id)
JOIN catalog_version v USING (catalog_version_id)
JOIN citation ct ON ct.citation_id = pv.citation_id
JOIN source_document s USING (source_document_id)
WHERE pv.catalog_version_id = 'csus:sacramento:2026-2027'
ORDER BY p.program_kind, pv.official_name;

-- 2. Curriculum tree: keep parent/operator context; do not flatten options.
WITH RECURSIVE requirement_tree AS (
    SELECT n.*, 0 AS depth, ARRAY[n.position] AS sort_path
    FROM rule_set rs JOIN rule_node n USING (rule_set_id, catalog_version_id)
    WHERE rs.program_version_id = 'csus:sacramento:2026-2027:program:computer-science-bs'
      AND rs.rule_type = 'curriculum' AND n.parent_node_id IS NULL
    UNION ALL
    SELECT n.*, tree.depth + 1, tree.sort_path || n.position
    FROM requirement_tree tree JOIN rule_node n ON n.parent_node_id = tree.rule_node_id
)
SELECT tree.rule_node_id, tree.parent_node_id, tree.depth, tree.operator,
       tree.title, c.code, cv.title AS course_title, tree.minimum_credits,
       tree.maximum_credits, tree.minimum_courses, tree.maximum_courses,
       tree.minimum_grade, tree.predicate, tree.verification_status
FROM requirement_tree tree
LEFT JOIN course_version cv USING (course_version_id)
LEFT JOIN course c USING (course_id)
ORDER BY tree.sort_path;

-- 3. Published prerequisite/corequisite statements and structured nodes.
SELECT c.code, cv.prerequisite_status, cv.prerequisite_text,
       cv.corequisite_status, cv.corequisite_text,
       cv.enrollment_restrictions, rs.rule_type, rs.verification_status,
       n.rule_node_id, n.parent_node_id, n.operator, n.title,
       n.timing, n.minimum_grade, n.minimum_courses, n.predicate
FROM course c
JOIN course_version cv USING (course_id)
LEFT JOIN rule_set rs ON rs.course_version_id = cv.course_version_id
    AND rs.rule_type IN ('prerequisite', 'corequisite', 'restriction')
LEFT JOIN rule_node n USING (rule_set_id)
WHERE c.code = 'CSC 28' AND cv.catalog_version_id = 'csus:sacramento:2026-2027'
ORDER BY rs.rule_type, n.rule_node_id;

-- 4. Direct dependency references from structured positive leaves.
-- OR alternatives are potential dependencies, not universal requirements.
SELECT dependent.code AS dependent_course, prerequisite.code AS referenced_course,
       edge.timing, edge.rule_status, edge.rule_set_id, edge.rule_node_id
FROM prerequisite_course_edges edge
JOIN course_version dv ON dv.course_version_id = edge.dependent_course_version_id
JOIN course dependent ON dependent.course_id = dv.course_id
JOIN course_version pv ON pv.course_version_id = edge.prerequisite_course_version_id
JOIN course prerequisite ON prerequisite.course_id = pv.course_id
WHERE prerequisite.code = 'CSC 130'
  AND edge.catalog_version_id = 'csus:sacramento:2026-2027'
ORDER BY dependent.code;

-- 4b. Unresolved mentions supplement, but never replace, dependency logic.
SELECT origin.code, cr.relation, cr.logic_status, cv.prerequisite_text
FROM course_reference cr
JOIN course_version cv ON cv.course_version_id = cr.from_course_version_id
JOIN course origin ON origin.course_id = cv.course_id
JOIN course_version target ON target.course_version_id = cr.to_course_version_id
JOIN course selected ON selected.course_id = target.course_id
WHERE selected.code = 'CSC 130' AND cr.logic_status = 'unresolved'
  AND cr.catalog_version_id = 'csus:sacramento:2026-2027';

-- 5. University GE baseline for a selected major, followed by its exceptions.
SELECT pv.official_name, gc.code, gc.name, gc.minimum_units, gc.division,
       gc.qualification
FROM program_version pv JOIN ge_category gc USING (catalog_version_id)
WHERE pv.program_version_id = 'csus:sacramento:2026-2027:program:computer-science-bs'
ORDER BY gc.code;

SELECT rule_kind, summary, condition, verification_status, citation_id
FROM program_ge_rule
WHERE program_version_id = 'csus:sacramento:2026-2027:program:computer-science-bs';

SELECT title, summary, verification_status
FROM policy
WHERE catalog_version_id = 'csus:sacramento:2026-2027'
  AND policy_kind = 'ge';

-- 6. Explicitly supported overlaps, requiring an actual GE approval row.
SELECT c.code, gc.code AS ge_category, pgr.summary, pgr.condition,
       pgr.citation_id AS program_rule_citation, a.citation_id AS approval_citation
FROM program_ge_rule pgr
JOIN ge_course_approval a
  ON a.catalog_version_id = pgr.catalog_version_id
 AND a.course_version_id = pgr.course_version_id
 AND a.ge_category_id = pgr.ge_category_id
JOIN ge_category gc ON gc.ge_category_id = pgr.ge_category_id
JOIN course_version cv ON cv.course_version_id = pgr.course_version_id
JOIN course c USING (course_id)
WHERE pgr.program_version_id = 'csus:sacramento:2026-2027:program:computer-science-bs'
  AND pgr.rule_kind = 'overlap' AND pgr.verification_status = 'verified'
ORDER BY c.code, gc.code;

-- 7. Adding a minor: entry rules, curriculum and grades plus overlap/GPA policy.
SELECT rs.rule_type, rs.title, rs.verification_status, n.rule_node_id,
       n.parent_node_id, n.operator, n.title AS condition_or_group,
       n.course_version_id, n.minimum_credits, n.minimum_courses,
       n.minimum_grade, n.predicate
FROM rule_set rs JOIN rule_node n USING (rule_set_id, catalog_version_id)
WHERE rs.program_version_id = 'csus:sacramento:2026-2027:program:computer-science-minor'
ORDER BY rs.rule_type, n.rule_node_id;

SELECT title, summary, verification_status
FROM policy
WHERE policy_id IN (
    'csus:sacramento:2026-2027:policy:major-minor-overlap',
    'csus:sacramento:2026-2027:policy:gpa'
);

-- 8. Coverage is explicit; counts of rows are not extraction completeness.
SELECT extraction_status, requirements_fully_extracted, count(*) AS listings
FROM program_version GROUP BY extraction_status, requirements_fully_extracted;

SELECT issue_type, severity, description
FROM extraction_issue
WHERE resolution_status = 'open'
ORDER BY severity, issue_type;
