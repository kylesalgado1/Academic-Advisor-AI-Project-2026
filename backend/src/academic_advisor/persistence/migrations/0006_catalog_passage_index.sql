-- Migration 0006: the passage index over archived official sources.
--
-- An optional retrieval layer (RAG) quotes archived official catalog pages.
-- It is derived data: every row can be regenerated from the immutable
-- archive (source_document / source_retrieval / source_fetch), and nothing
-- here is a catalog fact. Eligibility, audits, and roadmaps never read it.
--
--   passage_source      one indexed archived page per (university, source,
--                       stated catalog edition): the retrieval it was read
--                       from, the source identity from the fetch log, and the
--                       edition years the page states. A newer archive of
--                       the same source and edition with other bytes replaces
--                       it (delete, then insert), never edits it.
--   passage             immutable, quotable sections of that page: a stable
--                       chunk key, the heading path, the exact normalized
--                       text, its locator, and a SHA-256 of the text so a
--                       corrupted row is detected and never served.
--   passage_fts         FTS5 full-text index over passage (external content,
--                       kept in step by triggers); the lexical baseline.
--   embedding_model     an embedding model identity (name, digest,
--                       dimensions, input format). Vectors of different
--                       identities are never compared.
--   passage_embedding   one unit-length float32 vector per passage and model.
--
-- Structure only: no data. Conventions as in 0001.

CREATE TABLE passage_source (
    passage_source_id INTEGER PRIMARY KEY AUTOINCREMENT,
    university_id INTEGER NOT NULL REFERENCES university (university_id),
    source_retrieval_id INTEGER NOT NULL REFERENCES source_retrieval (source_retrieval_id),
    source_key TEXT NOT NULL CHECK (
        typeof(source_key) = 'text'
        AND length(source_key) BETWEEN 1 AND 64
        AND source_key NOT GLOB '*[^a-z0-9-]*'
        AND source_key NOT GLOB '-*'
        AND source_key NOT GLOB '*-'
    ),
    source_kind TEXT NOT NULL CHECK (
        source_kind IN ('program_page', 'course_descriptions', 'general_education')
    ),
    program_kind TEXT CHECK (program_kind IN ('major', 'minor')),
    program_key TEXT CHECK (
        program_key IS NULL OR (
            typeof(program_key) = 'text'
            AND length(program_key) BETWEEN 1 AND 64
            AND program_key NOT GLOB '*[^a-z0-9-]*'
            AND program_key NOT GLOB '-*'
            AND program_key NOT GLOB '*-'
        )
    ),
    subject_code TEXT CHECK (
        subject_code IS NULL OR (
            typeof(subject_code) = 'text'
            AND length(subject_code) BETWEEN 1 AND 10
            AND subject_code NOT GLOB '*[^A-Z]*'
        )
    ),
    -- The edition exactly as the page states it, and the years it names.
    stated_catalog_edition TEXT NOT NULL CHECK (
        typeof(stated_catalog_edition) = 'text'
        AND length(stated_catalog_edition) BETWEEN 1 AND 200
        AND stated_catalog_edition = trim(stated_catalog_edition)
        AND stated_catalog_edition NOT GLOB ('*[' || char(9, 10, 13) || ']*')
    ),
    edition_start_year INTEGER NOT NULL CHECK (
        typeof(edition_start_year) = 'integer'
        AND edition_start_year BETWEEN 1900 AND 2200
    ),
    edition_end_year INTEGER NOT NULL CHECK (
        typeof(edition_end_year) = 'integer'
        AND edition_end_year BETWEEN edition_start_year + 1 AND edition_start_year + 5
    ),
    page_heading TEXT NOT NULL CHECK (
        typeof(page_heading) = 'text'
        AND length(page_heading) BETWEEN 1 AND 300
        AND page_heading = trim(page_heading)
        AND page_heading NOT GLOB ('*[' || char(9, 10, 13) || ']*')
    ),
    -- SHA-256 of the archived bytes the passages were read from.
    document_sha256 TEXT NOT NULL CHECK (
        typeof(document_sha256) = 'text'
        AND length(document_sha256) = 64
        AND document_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    normalizer_version TEXT NOT NULL CHECK (
        typeof(normalizer_version) = 'text'
        AND length(normalizer_version) BETWEEN 1 AND 32
        AND normalizer_version NOT GLOB '*[^a-z0-9.-]*'
    ),
    passage_count INTEGER NOT NULL CHECK (
        typeof(passage_count) = 'integer' AND passage_count BETWEEN 0 AND 20000
    ),
    indexed_at TEXT NOT NULL CHECK (
        strftime('%Y-%m-%dT%H:%M:%fZ', indexed_at) IS indexed_at
        AND datetime(indexed_at, '+0 seconds') IS replace(substr(indexed_at, 1, 19), 'T', ' ')
    ),
    UNIQUE (university_id, source_key, edition_start_year, edition_end_year),
    CONSTRAINT passage_source_program_identity CHECK (
        (source_kind = 'program_page') = (program_kind IS NOT NULL)
        AND (program_kind IS NULL) = (program_key IS NULL)
    ),
    CONSTRAINT passage_source_subject_identity CHECK (
        (source_kind = 'course_descriptions') = (subject_code IS NOT NULL)
    )
);
CREATE INDEX passage_source_by_retrieval ON passage_source (source_retrieval_id);
CREATE INDEX passage_source_by_edition
    ON passage_source (edition_start_year, edition_end_year);

-- A passage must cite a retrieval of its own university that states the
-- recorded edition and holds the recorded bytes.
CREATE TRIGGER passage_source_validate_insert
BEFORE INSERT ON passage_source
BEGIN
    SELECT RAISE(ABORT, 'a passage_source must match its retrieval (university, edition, and content)')
    WHERE NOT EXISTS (
        SELECT 1
        FROM source_retrieval AS sr
        JOIN source_document AS sd ON sd.source_document_id = sr.source_document_id
        WHERE sr.source_retrieval_id = NEW.source_retrieval_id
          AND sr.university_id = NEW.university_id
          AND sr.stated_catalog_edition IS NEW.stated_catalog_edition
          AND sd.sha256 = NEW.document_sha256
    );
END;

CREATE TRIGGER passage_source_immutable
BEFORE UPDATE ON passage_source
BEGIN
    SELECT RAISE(ABORT, 'passage_source rows are immutable; replace the source instead');
END;

CREATE TABLE passage (
    passage_id INTEGER PRIMARY KEY AUTOINCREMENT,
    passage_source_id INTEGER NOT NULL REFERENCES passage_source (passage_source_id),
    -- Stable chunk id: <university>:<source>:<YYYY-YYYY>:<16 hex of a content hash>.
    passage_key TEXT NOT NULL UNIQUE CHECK (
        typeof(passage_key) = 'text'
        AND length(passage_key) BETWEEN 30 AND 220
        AND passage_key NOT GLOB '*[^a-z0-9:-]*'
    ),
    ordinal INTEGER NOT NULL CHECK (
        typeof(ordinal) = 'integer' AND ordinal BETWEEN 1 AND 20000
    ),
    -- JSON array of the headings above the passage, page heading first.
    heading_path_json TEXT NOT NULL CHECK (
        typeof(heading_path_json) = 'text'
        AND length(heading_path_json) <= 4000
        AND json_valid(heading_path_json)
        AND json_type(heading_path_json) = 'array'
    ),
    heading_text TEXT NOT NULL CHECK (
        typeof(heading_text) = 'text' AND length(heading_text) BETWEEN 1 AND 2000
    ),
    body_text TEXT NOT NULL CHECK (
        typeof(body_text) = 'text' AND length(body_text) BETWEEN 1 AND 4000
    ),
    locator TEXT NOT NULL CHECK (
        typeof(locator) = 'text'
        AND length(locator) BETWEEN 1 AND 1000
        AND locator = trim(locator)
    ),
    -- SHA-256 of heading_text || char(10) || body_text, checked on every read.
    text_sha256 TEXT NOT NULL CHECK (
        typeof(text_sha256) = 'text'
        AND length(text_sha256) = 64
        AND text_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    UNIQUE (passage_source_id, ordinal)
);

CREATE TRIGGER passage_immutable
BEFORE UPDATE ON passage
BEGIN
    SELECT RAISE(ABORT, 'passages are immutable; replace the source instead');
END;

CREATE VIRTUAL TABLE passage_fts USING fts5(
    heading_text,
    body_text,
    content = 'passage',
    content_rowid = 'passage_id',
    tokenize = 'porter unicode61 remove_diacritics 2'
);

CREATE TRIGGER passage_fts_after_insert
AFTER INSERT ON passage
BEGIN
    INSERT INTO passage_fts (rowid, heading_text, body_text)
    VALUES (NEW.passage_id, NEW.heading_text, NEW.body_text);
END;

CREATE TRIGGER passage_fts_after_delete
AFTER DELETE ON passage
BEGIN
    INSERT INTO passage_fts (passage_fts, rowid, heading_text, body_text)
    VALUES ('delete', OLD.passage_id, OLD.heading_text, OLD.body_text);
END;

CREATE TABLE embedding_model (
    embedding_model_id INTEGER PRIMARY KEY AUTOINCREMENT,
    -- The model name as the local runtime reports it, e.g. embeddinggemma:latest.
    model_name TEXT NOT NULL CHECK (
        typeof(model_name) = 'text'
        AND length(model_name) BETWEEN 1 AND 200
        AND model_name NOT GLOB '*[^A-Za-z0-9._:/-]*'
    ),
    -- The runtime's content digest of the model weights.
    model_digest TEXT NOT NULL CHECK (
        typeof(model_digest) = 'text'
        AND length(model_digest) BETWEEN 1 AND 200
        AND model_digest NOT GLOB '*[^A-Za-z0-9:._-]*'
    ),
    dimensions INTEGER NOT NULL CHECK (
        typeof(dimensions) = 'integer' AND dimensions BETWEEN 8 AND 8192
    ),
    -- How passage text is turned into model input, e.g. plain/1.
    input_format TEXT NOT NULL CHECK (
        typeof(input_format) = 'text'
        AND length(input_format) BETWEEN 1 AND 64
        AND input_format NOT GLOB '*[^a-z0-9./-]*'
    ),
    created_at TEXT NOT NULL CHECK (
        strftime('%Y-%m-%dT%H:%M:%fZ', created_at) IS created_at
        AND datetime(created_at, '+0 seconds') IS replace(substr(created_at, 1, 19), 'T', ' ')
    ),
    UNIQUE (model_name, model_digest, dimensions, input_format)
);

CREATE TABLE passage_embedding (
    passage_id INTEGER NOT NULL REFERENCES passage (passage_id),
    embedding_model_id INTEGER NOT NULL REFERENCES embedding_model (embedding_model_id),
    -- The passage's text_sha256 when it was embedded.
    text_sha256 TEXT NOT NULL CHECK (
        typeof(text_sha256) = 'text'
        AND length(text_sha256) = 64
        AND text_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    -- Unit-length vector, little-endian float32, 4 bytes per dimension.
    vector BLOB NOT NULL CHECK (
        typeof(vector) = 'blob' AND length(vector) BETWEEN 32 AND 32768
    ),
    created_at TEXT NOT NULL CHECK (
        strftime('%Y-%m-%dT%H:%M:%fZ', created_at) IS created_at
        AND datetime(created_at, '+0 seconds') IS replace(substr(created_at, 1, 19), 'T', ' ')
    ),
    PRIMARY KEY (passage_id, embedding_model_id)
);
CREATE INDEX passage_embedding_by_model ON passage_embedding (embedding_model_id);

CREATE TRIGGER passage_embedding_validate_insert
BEFORE INSERT ON passage_embedding
BEGIN
    SELECT RAISE(ABORT, 'a passage_embedding must match its model dimensions and passage text')
    WHERE NOT EXISTS (
        SELECT 1 FROM embedding_model
        WHERE embedding_model_id = NEW.embedding_model_id
          AND dimensions * 4 = length(NEW.vector)
    )
    OR NOT EXISTS (
        SELECT 1 FROM passage
        WHERE passage_id = NEW.passage_id AND text_sha256 = NEW.text_sha256
    );
END;
