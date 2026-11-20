-- Evidence store. Same SQL on local Postgres and AlloyDB.

CREATE TABLE IF NOT EXISTS cases (
    case_id        TEXT PRIMARY KEY,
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

CREATE INDEX IF NOT EXISTS cases_agent_created ON cases (agent_id, created_at);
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
    resolution   TEXT,                     -- refunded | rejected
    created_at   TIMESTAMPTZ NOT NULL
);
