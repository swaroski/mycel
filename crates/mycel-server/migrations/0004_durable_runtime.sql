-- Agents that outlive one objective. `name` is the last segment of the
-- agent's SPIFFE id; `status` is a mycel_swarm::AgentState.
CREATE TABLE agents (
    name TEXT PRIMARY KEY,
    role TEXT NOT NULL,
    status TEXT NOT NULL,
    runs INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_active_at TEXT
);

-- Runtime state that must survive a restart (spawn ledger, learned skills
-- and episodes, the stop switch), one JSON document per key.
CREATE TABLE runtime_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
