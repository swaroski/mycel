-- Other organizations this one works with, and the key each signs with.
CREATE TABLE partners (
    domain TEXT PRIMARY KEY,
    public_key TEXT NOT NULL,
    url TEXT,
    created_at TEXT NOT NULL
);
