-- V2-5D: sanitized generation, validation, and execution traces.
-- This table is written by the application identity, never by text2sql_reader.

BEGIN;

CREATE TABLE IF NOT EXISTS text_to_sql_traces (
    trace_id UUID PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ NOT NULL,
    duration_ms DOUBLE PRECISION NOT NULL CHECK (duration_ms >= 0),
    question_sha256 CHAR(64) NOT NULL CHECK (char_length(question_sha256) = 64),
    provider_name VARCHAR(150) NOT NULL,
    model_name VARCHAR(150),
    generation_status VARCHAR(16) NOT NULL CHECK (
        generation_status IN ('completed', 'failed')
    ),
    generation_duration_ms DOUBLE PRECISION NOT NULL CHECK (
        generation_duration_ms >= 0
    ),
    generation_attempts INTEGER NOT NULL CHECK (generation_attempts >= 0),
    candidate_decision VARCHAR(16) CHECK (
        candidate_decision IN ('generate', 'abstain')
    ),
    candidate_sql_redacted TEXT,
    candidate_sql_sha256 CHAR(64) CHECK (
        candidate_sql_sha256 IS NULL
        OR char_length(candidate_sql_sha256) = 64
    ),
    candidate_sql_length INTEGER CHECK (candidate_sql_length >= 0),
    validation_decision VARCHAR(16) NOT NULL CHECK (
        validation_decision IN ('allow', 'reject', 'not_run')
    ),
    validation_reason VARCHAR(100),
    execution_status VARCHAR(16) NOT NULL CHECK (
        execution_status IN ('success', 'rejected', 'error', 'not_run')
    ),
    execution_error_code VARCHAR(100),
    row_count INTEGER NOT NULL DEFAULT 0 CHECK (row_count >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_text_to_sql_traces_created_at
    ON text_to_sql_traces(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_text_to_sql_traces_outcomes
    ON text_to_sql_traces(validation_decision, execution_status);

REVOKE ALL ON TABLE text_to_sql_traces FROM PUBLIC;
REVOKE ALL ON TABLE text_to_sql_traces FROM text2sql_reader;
REVOKE ALL ON TABLE text_to_sql_traces FROM text2sql_view_owner;

COMMIT;
