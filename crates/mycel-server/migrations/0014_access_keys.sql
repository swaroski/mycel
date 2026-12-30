-- Keys that let an outside AI call connected services. Only a hash of the
-- key is kept. `services` is a JSON list of names, or null for all of them.
CREATE TABLE access_keys (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    hash TEXT NOT NULL UNIQUE,
    services TEXT,
    created_at TEXT NOT NULL,
    revoked_at TEXT,
    last_used_at TEXT
);

-- Every call such an AI made. `command` is the exact call, which is what a
-- person approves and what runs. `shape` is the tool as it was when asked.
-- waiting -> approved -> running -> done, failed or unknown; or rejected.
CREATE TABLE calls (
    id TEXT PRIMARY KEY,
    key_id TEXT NOT NULL REFERENCES access_keys(id),
    command TEXT NOT NULL,
    shape TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('waiting', 'approved', 'running', 'done', 'failed', 'unknown', 'rejected')),
    output TEXT,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    finished_at TEXT
);
CREATE INDEX calls_by_key ON calls(key_id, status);
CREATE INDEX calls_by_status ON calls(status);
