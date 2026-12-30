-- One row per policy change a client asked for. `data` is the whole job as
-- JSON: the request, the values, the form as it was read back, who approved
-- it, the insurer's confirmation, the reply and a log.
CREATE TABLE changes (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    data TEXT NOT NULL
);

-- The agency's own list of who is insured where.
CREATE TABLE policies (
    number TEXT NOT NULL,
    insurer TEXT NOT NULL,
    client TEXT NOT NULL,
    email TEXT NOT NULL,
    line TEXT NOT NULL,
    PRIMARY KEY (insurer, number)
);

-- What staff changed a client's word to, for one insurer's form.
CREATE TABLE corrections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    insurer TEXT NOT NULL,
    field TEXT NOT NULL,
    said TEXT NOT NULL,
    used TEXT NOT NULL,
    made_by TEXT NOT NULL,
    made_at TEXT NOT NULL,
    UNIQUE (insurer, field, said)
);

-- 1 when the mail provider says the sender's address is genuine, 0 when it
-- says it is not, NULL when it does not say.
ALTER TABLE mail ADD COLUMN proven INTEGER;
