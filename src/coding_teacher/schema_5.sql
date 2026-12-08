-- Schema version 5: the kid's own answers to Predict and Order-the-lines
-- exercises, which are checked on the server (no AI, no parent step).
-- Applied after schema_4.sql, in one transaction.
BEGIN;

-- kid_answer: JSON.
--   Predict: {"prediction": "...", "ran_same": true | false | null}
--     ran_same: his answer to "Did your computer print the same?"
--   Order the lines: {"tries": [[2, 0, 1], ...], "shown": false}
--     each try is the line index he put at each position; shown: the right
--     order was shown after the last try.
ALTER TABLE exercises ADD COLUMN kid_answer TEXT;

PRAGMA user_version = 5;
COMMIT;
