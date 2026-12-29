-- Problems a person or another agent handed to a solver, with the whole
-- result as the solver wrote it.
CREATE TABLE solves (
    id TEXT PRIMARY KEY,
    solver TEXT NOT NULL,
    objective TEXT NOT NULL,
    -- running, failed, or the solver's own verdict: solved, unverified,
    -- infeasible, needs_input or too_large
    status TEXT NOT NULL,
    result TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
