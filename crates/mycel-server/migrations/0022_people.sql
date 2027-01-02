-- The people who may use this server besides the owner, who has MYCEL_TOKEN.
-- A name is never used again, because the log knows people by it.
CREATE TABLE people (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    role TEXT NOT NULL CHECK (role IN ('reader', 'member', 'manager', 'admin')),
    created_at TEXT NOT NULL,
    joined_at TEXT,
    seen_at TEXT,
    removed_at TEXT
);
-- Links to join and signed-in browsers. Only hashes are kept.
CREATE TABLE people_secrets (
    hash TEXT PRIMARY KEY,
    person TEXT NOT NULL REFERENCES people (id),
    kind TEXT NOT NULL CHECK (kind IN ('invitation', 'session')),
    expires_at TEXT NOT NULL
);
CREATE INDEX people_secrets_by_person ON people_secrets (person);
