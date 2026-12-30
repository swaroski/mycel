-- A plan that is kept under watch. New facts arrive at an address of its own,
-- and `plan` is the solve a person put in force. `latest` holds the newest
-- facts. `running` is the solve that looks at an event now.
CREATE TABLE watches (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    solver TEXT NOT NULL,
    plan TEXT NOT NULL,
    latest TEXT NOT NULL,
    running TEXT,
    token_hash TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'waiting',
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    last_at TEXT
);
