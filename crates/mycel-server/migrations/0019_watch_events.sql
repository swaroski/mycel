-- What each event did to a watched plan, with the numbers of the best plan at
-- that moment, so that a watch shows how things developed.
CREATE TABLE watch_events (
    id INTEGER PRIMARY KEY,
    watch TEXT NOT NULL REFERENCES watches (id) ON DELETE CASCADE,
    solve TEXT NOT NULL,
    at TEXT NOT NULL,
    state TEXT NOT NULL,
    detail TEXT NOT NULL,
    metrics TEXT NOT NULL
);
CREATE INDEX watch_events_by_watch ON watch_events (watch, id);
