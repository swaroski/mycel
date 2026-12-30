-- How a connected service is signed in to with OAuth 2, and the tokens it
-- gave. `sealed` holds them encrypted, with a key that is not in here.
CREATE TABLE sign_ins (
    service TEXT PRIMARY KEY,
    setup TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('signed_out', 'signed_in', 'again')),
    sealed TEXT,
    changed_at TEXT NOT NULL
);
