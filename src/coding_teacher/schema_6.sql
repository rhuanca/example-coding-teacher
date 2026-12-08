-- Schema version 6: pictures in the messages to the kid (visuals.py).
-- Applied after schema_5.sql, in one transaction.
BEGIN;

-- visuals: a JSON list, one entry per sent change, in order: the picture the
-- parent kept for that change, or null. NULL for messages sent before version 6.
-- (Exercise value tables live in exercises.task_json as "trace".)
ALTER TABLE feedback ADD COLUMN visuals TEXT;

PRAGMA user_version = 6;
COMMIT;
