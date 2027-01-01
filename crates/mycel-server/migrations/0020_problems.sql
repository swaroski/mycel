-- Something that has to be dealt with, found in a checked answer or written
-- down by a person. `data` holds the whole problem as JSON, with its history.
-- `fingerprint` is the same each time the same problem is found again.
CREATE TABLE problems (
    id TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL UNIQUE,
    version INTEGER NOT NULL,
    state TEXT NOT NULL,
    solver TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX problems_by_solver ON problems (solver, state);
