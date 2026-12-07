-- Schema version 2: exercises the AI suggested, waiting for the parent.
-- Applied after schema.sql (version 1), in one transaction.
BEGIN;

CREATE TABLE exercise_drafts (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    body_md     TEXT NOT NULL,
    note        TEXT NOT NULL,  -- for the parent: what the exercise practises
    model       TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'added', 'discarded')),
    exercise_id INTEGER REFERENCES exercises (id),
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

PRAGMA user_version = 2;
COMMIT;
