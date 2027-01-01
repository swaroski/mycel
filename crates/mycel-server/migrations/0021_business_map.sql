-- What the files of checked answers say about the business: the things they
-- name, and what connects them. `name_key` is the name without case, signs and
-- legal form, so that ACME LTD and Acme Ltd. are one supplier. Nothing is
-- removed when a later file leaves it out. `last_seen` shows how old it is.
CREATE TABLE things (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    name_key TEXT NOT NULL,
    name TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);
CREATE INDEX things_by_name ON things (name_key);
CREATE TABLE relations (
    from_id TEXT NOT NULL REFERENCES things (id),
    relation TEXT NOT NULL,
    to_id TEXT NOT NULL REFERENCES things (id),
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    -- Where it was read last.
    solve TEXT NOT NULL,
    place TEXT NOT NULL,
    PRIMARY KEY (from_id, relation, to_id)
);
CREATE INDEX relations_by_end ON relations (to_id);
