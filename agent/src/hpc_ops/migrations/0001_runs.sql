-- Run records (ADR 0004): each record whole in jsonb, beside the columns the API
-- filters and sorts by. seq keeps the order runs were appended, as the JSONL file does.
CREATE TABLE runs (
    seq           bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    run_id        uuid PRIMARY KEY,
    started_at    timestamptz NOT NULL,
    user_id       text,
    agent_version text,
    outcome       text,
    mode          text NOT NULL,
    question      text NOT NULL,
    record        jsonb NOT NULL
);

CREATE INDEX runs_started_at ON runs (started_at DESC);
CREATE INDEX runs_user_started_at ON runs (user_id, started_at DESC);
