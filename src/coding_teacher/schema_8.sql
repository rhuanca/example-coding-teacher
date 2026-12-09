-- Schema version 8: settings the parent changes on the web pages.
-- Applied after schema_7.sql, in one transaction.
BEGIN;

-- One row per setting; no row means the default (see service.py).
CREATE TABLE settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

PRAGMA user_version = 8;
COMMIT;
