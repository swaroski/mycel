-- Computers that run the connector, one per service. Only hashes of the
-- pairing code and of the computer's key are kept.
CREATE TABLE connectors (
    service TEXT PRIMARY KEY,
    code_hash TEXT,
    code_ends INTEGER,
    hash TEXT UNIQUE,
    paired_at TEXT,
    last_seen_at TEXT
);
