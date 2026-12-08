-- Schema version 3: exercises know their place on the learning ladder
-- (curriculum.toml), reviews start with praise and have 0 to 2 changes.
-- Applied after schema_2.sql, in one transaction. Every new column has a
-- default, so old rows stay valid: old exercises have no skill.
BEGIN;

-- skill_id: a skill id from curriculum.toml (NULL: not on the ladder).
-- kind: which kind of exercise (curriculum.KINDS).
-- is_review: a spaced review of a skill he can already do.
-- note: for the parent (what it practises, how to check it).
-- task_json: {"code": ..., "answer": ...} for kinds that come with code.
-- on_own: the parent's "solved on his own?" when it finished (NULL: not asked).
ALTER TABLE exercises ADD COLUMN skill_id TEXT;
ALTER TABLE exercises ADD COLUMN kind TEXT NOT NULL DEFAULT 'make'
    CHECK (kind IN ('predict', 'parsons', 'fix', 'modify', 'make'));
ALTER TABLE exercises ADD COLUMN is_review INTEGER NOT NULL DEFAULT 0 CHECK (is_review IN (0, 1));
ALTER TABLE exercises ADD COLUMN note TEXT NOT NULL DEFAULT '';
ALTER TABLE exercises ADD COLUMN task_json TEXT;
ALTER TABLE exercises ADD COLUMN on_own INTEGER CHECK (on_own IN (0, 1));

ALTER TABLE exercise_drafts ADD COLUMN skill_id TEXT;
ALTER TABLE exercise_drafts ADD COLUMN kind TEXT NOT NULL DEFAULT 'make'
    CHECK (kind IN ('predict', 'parsons', 'fix', 'modify', 'make'));
ALTER TABLE exercise_drafts ADD COLUMN is_review INTEGER NOT NULL DEFAULT 0
    CHECK (is_review IN (0, 1));
ALTER TABLE exercise_drafts ADD COLUMN task_json TEXT;

-- The review's opening line for the kid ("this works well"). Changes stay in
-- s1_json / s2_json; either may now be NULL (a review can have 0 to 2).
ALTER TABLE reviews ADD COLUMN praise TEXT;
ALTER TABLE feedback ADD COLUMN praise TEXT NOT NULL DEFAULT '';

-- The parent's marks on the ladder: a skill he already knows, or a skill
-- whose earlier steps are skipped ("skip to Make").
CREATE TABLE skill_marks (
    skill_id  TEXT PRIMARY KEY,
    mark      TEXT NOT NULL CHECK (mark IN ('known', 'skip_to_make')),
    marked_at TEXT NOT NULL DEFAULT (datetime('now'))
);

PRAGMA user_version = 3;
COMMIT;
