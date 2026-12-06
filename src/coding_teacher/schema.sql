-- Schema version 1. db.py applies this when PRAGMA user_version is 0.
-- One transaction, so a crash halfway leaves an empty database, not half a schema.
BEGIN;

CREATE TABLE users (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    role          TEXT NOT NULL CHECK (role IN ('parent', 'kid')),
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE exercises (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    body_md     TEXT NOT NULL,
    source      TEXT NOT NULL CHECK (source IN ('ai', 'pasted', 'book')),
    status      TEXT NOT NULL DEFAULT 'assigned' CHECK (status IN
                ('assigned', 'reviewing', 'review_failed', 'awaiting_parent',
                 'feedback_sent', 'done')),
    round       INTEGER NOT NULL DEFAULT 0,
    assigned_on TEXT NOT NULL DEFAULT (date('now')),
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    done_at     TEXT
);

CREATE TABLE submissions (
    id          INTEGER PRIMARY KEY,
    exercise_id INTEGER NOT NULL REFERENCES exercises (id),
    round       INTEGER NOT NULL,
    code        TEXT NOT NULL,
    filename    TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (exercise_id, round)
);

-- One submission can be reviewed more than once ("ask the AI again").
CREATE TABLE reviews (
    id             INTEGER PRIMARY KEY,
    submission_id  INTEGER NOT NULL REFERENCES submissions (id),
    model          TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending', 'ready', 'failed')),
    parent_summary TEXT,
    s1_json        TEXT,
    s2_json        TEXT,
    error          TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE feedback (
    id             INTEGER PRIMARY KEY,
    exercise_id    INTEGER NOT NULL REFERENCES exercises (id),
    review_id      INTEGER REFERENCES reviews (id),
    round          INTEGER NOT NULL,
    message_to_kid TEXT NOT NULL,  -- JSON list: one text per requested change
    parent_action  TEXT NOT NULL CHECK (parent_action IN ('approved', 'edited', 'own_text')),
    sent_at        TEXT NOT NULL DEFAULT (datetime('now')),
    seen_by_kid_at TEXT
);

-- Ledger for the daily cap on LLM calls, and the only place token counts live.
-- `day` is the server's local date, so the cap resets at the family's midnight.
CREATE TABLE llm_calls (
    id            INTEGER PRIMARY KEY,
    review_id     INTEGER REFERENCES reviews (id),
    day           TEXT NOT NULL DEFAULT (date('now', 'localtime')),
    kind          TEXT NOT NULL CHECK (kind IN ('review', 'generate')),
    model         TEXT NOT NULL,
    input_tokens  INTEGER,
    output_tokens INTEGER,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

PRAGMA user_version = 1;
COMMIT;
