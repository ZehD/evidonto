-- evidonto workspace database, schema version 1.
-- Timestamps are ISO 8601 strings in UTC; JSON columns hold objects or arrays.

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sources (
    id          TEXT PRIMARY KEY,
    path        TEXT NOT NULL UNIQUE,
    kind        TEXT NOT NULL,
    media_type  TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    title       TEXT,
    url         TEXT,
    ingested_at TEXT NOT NULL,
    metadata    TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS chunks (
    id          TEXT PRIMARY KEY,
    source_id   TEXT NOT NULL REFERENCES sources (id),
    ordinal     INTEGER NOT NULL,
    text        TEXT NOT NULL,
    span        TEXT NOT NULL,
    token_count INTEGER NOT NULL,
    sha256      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chunks_source ON chunks (source_id, ordinal);

CREATE TABLE IF NOT EXISTS runs (
    id          TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    backend     TEXT,
    model       TEXT,
    params      TEXT NOT NULL DEFAULT '{}',
    stats       TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS proposals (
    id          TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    label       TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    payload     TEXT NOT NULL DEFAULT '{}',
    status      TEXT NOT NULL DEFAULT 'pending',
    confidence  REAL,
    run_id      TEXT REFERENCES runs (id),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_proposals_kind_status ON proposals (kind, status);

CREATE TABLE IF NOT EXISTS citations (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    proposal_id  TEXT NOT NULL REFERENCES proposals (id),
    chunk_id     TEXT NOT NULL,
    quote        TEXT NOT NULL,
    start_offset INTEGER,
    end_offset   INTEGER,
    verified     INTEGER
);

CREATE INDEX IF NOT EXISTS idx_citations_proposal ON citations (proposal_id);
CREATE INDEX IF NOT EXISTS idx_citations_chunk ON citations (chunk_id);

CREATE TABLE IF NOT EXISTS reviews (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    proposal_id TEXT NOT NULL,
    decision    TEXT NOT NULL,
    reviewer    TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    decided_at  TEXT NOT NULL,
    before      TEXT,
    after       TEXT
);

CREATE INDEX IF NOT EXISTS idx_reviews_proposal ON reviews (proposal_id);

CREATE TABLE IF NOT EXISTS competency_questions (
    id          TEXT PRIMARY KEY,
    question    TEXT NOT NULL,
    elements    TEXT NOT NULL DEFAULT '[]',
    sparql      TEXT,
    origin      TEXT NOT NULL DEFAULT 'generated',
    last_result INTEGER,
    checked_at  TEXT,
    created_at  TEXT NOT NULL
);
