-- Services the operator connected, and the tools each said it has. A
-- service's token is never stored here.
CREATE TABLE integrations (
    name TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    tools TEXT NOT NULL,
    created_at TEXT NOT NULL
);
