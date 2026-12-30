-- What a person decided about calls to one tool of a connected service.
-- `shape` is a hash of the tool as it was then, and `arguments` its arguments
-- as it named them. An allow rule rests while the tool no longer has that shape.
CREATE TABLE rules (
    id TEXT PRIMARY KEY,
    service TEXT NOT NULL,
    tool TEXT NOT NULL,
    effect TEXT NOT NULL CHECK (effect IN ('allow', 'ask', 'refuse')),
    limits TEXT NOT NULL,
    shape TEXT NOT NULL,
    arguments TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    made_by TEXT NOT NULL,
    made_at TEXT NOT NULL,
    approval_id TEXT,
    uses INTEGER NOT NULL DEFAULT 0,
    last_used_at TEXT
);
CREATE INDEX rules_by_tool ON rules(service, tool);
