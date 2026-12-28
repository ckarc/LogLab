-- SPDX-FileCopyrightText: 2026 LabLog contributors
-- SPDX-License-Identifier: AGPL-3.0-only

-- The database announces every change to the log, so the Engine can tell every
-- signed-in client at once (Principle II).
--
-- * Every change to a QSO is a changeset, and erasing pretend QSOs is a
--   pretend_erasure, so announcing those two covers every way the log can
--   change: the API, an import, the command line, a background sync.
-- * PostgreSQL delivers a notification only once its transaction commits, and
--   never if it rolls back, so nothing is announced before it is logged.
-- * The announcement carries no QSO data. A client reads the log for itself,
--   with its own operator's permissions (Principle XXI).

CREATE FUNCTION log.announce_change() RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    PERFORM pg_notify('loglab_log_changed', '');
    RETURN NULL;
END;
$$;

CREATE TRIGGER changeset_announce AFTER INSERT ON log.changeset
    FOR EACH STATEMENT EXECUTE FUNCTION log.announce_change();
CREATE TRIGGER pretend_erasure_announce AFTER INSERT ON log.pretend_erasure
    FOR EACH STATEMENT EXECUTE FUNCTION log.announce_change();
