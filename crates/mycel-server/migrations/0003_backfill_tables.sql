-- A database created before automations and knowledge joined 0001 is marked
-- as migrated but lacks both tables. Same definitions as 0001; a no-op on
-- any database that already has them.
CREATE TABLE IF NOT EXISTS automations (
    id TEXT PRIMARY KEY,
    objective TEXT NOT NULL,
    interval_seconds INTEGER NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
