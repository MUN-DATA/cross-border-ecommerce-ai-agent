-- Persist completed Agent runs and their structured Trace hierarchy.

CREATE TABLE IF NOT EXISTS agent_runs (
    run_id UUID PRIMARY KEY,
    query TEXT NOT NULL CHECK (char_length(query) BETWEEN 2 AND 2000),
    status VARCHAR(32) NOT NULL CHECK (
        status IN (
            'received',
            'planning',
            'tool_requested',
            'tool_running',
            'observation_ready',
            'completed',
            'failed'
        )
    ),
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    duration_ms DOUBLE PRECISION CHECK (duration_ms >= 0),
    final_answer TEXT,
    error_code VARCHAR(100),
    message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS agent_trace_steps (
    run_id UUID NOT NULL REFERENCES agent_runs(run_id) ON DELETE CASCADE,
    step_number INTEGER NOT NULL CHECK (step_number >= 1),
    decision_type VARCHAR(32) CHECK (
        decision_type IN ('tool_call', 'final_answer')
    ),
    tool_name VARCHAR(100),
    arguments JSONB NOT NULL DEFAULT '{}'::jsonb,
    result JSONB,
    decision_duration_ms DOUBLE PRECISION NOT NULL CHECK (
        decision_duration_ms >= 0
    ),
    tool_duration_ms DOUBLE PRECISION CHECK (tool_duration_ms >= 0),
    status VARCHAR(16) NOT NULL CHECK (status IN ('completed', 'failed')),
    error_code VARCHAR(100),
    PRIMARY KEY (run_id, step_number)
);

CREATE TABLE IF NOT EXISTS agent_trace_attempts (
    run_id UUID NOT NULL,
    step_number INTEGER NOT NULL,
    attempt_number INTEGER NOT NULL CHECK (attempt_number >= 1),
    duration_ms DOUBLE PRECISION NOT NULL CHECK (duration_ms >= 0),
    status VARCHAR(16) NOT NULL CHECK (status IN ('completed', 'failed')),
    error_code VARCHAR(100),
    PRIMARY KEY (run_id, step_number, attempt_number),
    FOREIGN KEY (run_id, step_number)
        REFERENCES agent_trace_steps(run_id, step_number)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_agent_runs_status_started_at
    ON agent_runs(status, started_at DESC);

CREATE INDEX IF NOT EXISTS idx_agent_trace_steps_tool_name
    ON agent_trace_steps(tool_name)
    WHERE tool_name IS NOT NULL;
