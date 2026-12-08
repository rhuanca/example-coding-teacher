-- Schema version 7: level projects, one milestone at a time (curriculum.milestones).
-- Applied after schema_6.sql, in one transaction.
BEGIN;

-- A project milestone: the level whose project it is, and the milestone number
-- (1, 2, ...). Its skill_id is NULL: a project practises the whole level.
ALTER TABLE exercises ADD COLUMN project_level TEXT;
ALTER TABLE exercises ADD COLUMN milestone INTEGER;
ALTER TABLE exercise_drafts ADD COLUMN project_level TEXT;
ALTER TABLE exercise_drafts ADD COLUMN milestone INTEGER;

-- Projects the parent marked as not needed (as "known" for skills).
CREATE TABLE project_marks (
    level_id  TEXT PRIMARY KEY,
    marked_at TEXT NOT NULL DEFAULT (datetime('now'))
);

PRAGMA user_version = 7;
COMMIT;
