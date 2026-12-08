-- Schema version 4: each message to the kid remembers which kind of change it
-- asked for, for the parent's Progress page ("recurring mistakes").
-- Applied after schema_3.sql, in one transaction.
BEGIN;

-- categories: a JSON list, one reviewer category per sent change, in order
-- ("logic", "naming", ...; "own" for a change the parent wrote in an empty
-- slot). NULL for messages sent before version 4.
ALTER TABLE feedback ADD COLUMN categories TEXT;

PRAGMA user_version = 4;
COMMIT;
