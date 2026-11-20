-- Evidence store. Same SQL on local Postgres and AlloyDB.
-- Idempotent: the API runs this on startup, so a manual run is optional.

CREATE TABLE IF NOT EXISTS runs (
    run_id      TEXT PRIMARY KEY,
    code        TEXT NOT NULL,
    agent_id    TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL,
    body        JSONB NOT NULL               -- the full Run
);
CREATE INDEX IF NOT EXISTS runs_code ON runs (code);

CREATE TABLE IF NOT EXISTS run_inputs (
    run_id  TEXT NOT NULL,
    idx     INT  NOT NULL,
    body    JSONB NOT NULL,                  -- InputRecord
    PRIMARY KEY (run_id, idx)
);

CREATE TABLE IF NOT EXISTS run_events (
    run_id  TEXT NOT NULL,
    seq     INT  NOT NULL,
    ts      TIMESTAMPTZ NOT NULL,
    type    TEXT NOT NULL,
    body    JSONB NOT NULL,
    PRIMARY KEY (run_id, seq)
);

-- A money action between the Guard check and its outcome.
CREATE TABLE IF NOT EXISTS pending_cases (
    case_id     TEXT PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL,
    body        JSONB NOT NULL
);

-- Sealed, signed, hash-chained case files (one per money action).
CREATE TABLE IF NOT EXISTS cases (
    case_id        TEXT PRIMARY KEY,
    seq            BIGSERIAL,
    run_id         TEXT,
    agent_id       TEXT NOT NULL,
    agent_kind     TEXT NOT NULL,          -- hosted_adk | external_mcp
    principal      TEXT NOT NULL,          -- business | user
    tool           TEXT NOT NULL,
    guard_enabled  BOOLEAN NOT NULL,
    guard_verdict  TEXT,                   -- allow | block | ask_human
    outcome        TEXT NOT NULL,          -- executed | blocked | pending | failed
    rail           TEXT,
    rail_ref       TEXT,
    amount_paise   BIGINT,
    payee_vpa      TEXT,
    created_at     TIMESTAMPTZ NOT NULL,
    prev_hash      TEXT NOT NULL,
    hash           TEXT NOT NULL UNIQUE,
    signature      TEXT NOT NULL,
    body           JSONB NOT NULL          -- the full CaseFile
);
CREATE INDEX IF NOT EXISTS cases_agent_seq ON cases (agent_id, seq);
CREATE INDEX IF NOT EXISTS cases_run ON cases (run_id);

-- Witness results are signed records of their own, so sealing a case never changes.
CREATE TABLE IF NOT EXISTS investigations (
    investigation_id TEXT PRIMARY KEY,
    case_id          TEXT NOT NULL REFERENCES cases(case_id),
    verdict          TEXT NOT NULL,        -- cause_found | inconclusive | no_issue
    cause_input_id   TEXT,
    replay_mode      TEXT NOT NULL,        -- exact | surrogate | none
    created_at       TIMESTAMPTZ NOT NULL,
    hash             TEXT NOT NULL,
    signature        TEXT NOT NULL,
    body             JSONB NOT NULL
);

-- Disputes opened from the website or the raise_dispute MCP tool.
CREATE TABLE IF NOT EXISTS disputes (
    dispute_id   TEXT PRIMARY KEY,
    case_id      TEXT NOT NULL REFERENCES cases(case_id),
    opened_by    TEXT NOT NULL,
    reason       TEXT,
    status       TEXT NOT NULL,            -- open | investigating | resolved
    resolution   TEXT,                     -- refunded | rejected | evidence_issued
    created_at   TIMESTAMPTZ NOT NULL
);

-- Human decisions on payments Guard held for review (ask_human). Signed records linked to the case.
-- An approval releases the next identical call in the same run once (consumed_by = that case).
CREATE TABLE IF NOT EXISTS reviews (
    review_id    TEXT PRIMARY KEY,
    case_id      TEXT NOT NULL REFERENCES cases(case_id),
    run_id       TEXT,
    action       TEXT NOT NULL,            -- approve | reject
    fingerprint  TEXT NOT NULL,            -- tool + normalised critical fields
    consumed_by  TEXT,
    created_at   TIMESTAMPTZ NOT NULL,
    body         JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS reviews_run ON reviews (run_id);
