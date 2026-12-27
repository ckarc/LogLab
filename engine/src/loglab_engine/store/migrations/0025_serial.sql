-- SPDX-FileCopyrightText: 2026 LabLog contributors
-- SPDX-License-Identifier: AGPL-3.0-only

-- Contest serial numbers: a component of its own, apart from the log.
--
-- * Numbers are handed out here, never worked out from the log: a QSO count
--   and a serial counter are different things. Nothing in this schema reads
--   the log, and a committed number names its QSO by ID only.
-- * A counter per operation and scope (one for the whole contest, or one per
--   band, mode, transmitter or period, as the contest's template says) only
--   ever goes up. Each number is handed out once: the same number twice in
--   one scope is refused here, not only by the code.
-- * A number is reserved for one QSO attempt, then may be marked transmitted
--   (it may have gone out on the air), and ends committed to a QSO or
--   abandoned. An abandoned number is never handed out again.
-- * Reservations and their events are append-only: the full history of every
--   number stays (Principle VII). Every row is made in a live session whose
--   operator may log (Principle XXI).

CREATE SCHEMA serial;
COMMENT ON SCHEMA serial IS 'Contest serial numbers, handed out apart from the log.';

CREATE TABLE serial.counter (
    operation_id uuid NOT NULL REFERENCES workspace.operation,
    scope        text NOT NULL CHECK (length(scope) BETWEEN 1 AND 64),
    next_number  integer NOT NULL CHECK (next_number >= 1),
    PRIMARY KEY (operation_id, scope)
);
COMMENT ON TABLE serial.counter IS
    'The next serial number each scope of an operation hands out; it only goes up.';

CREATE TABLE serial.reservation (
    operation_id uuid NOT NULL,
    attempt      uuid NOT NULL,
    scope        text NOT NULL,
    number       integer NOT NULL CHECK (number >= 1),
    position     text NOT NULL CHECK (length(position) BETWEEN 1 AND 64),
    session_id   uuid NOT NULL REFERENCES log.session,
    reserved_at  timestamptz NOT NULL DEFAULT transaction_timestamp(),
    PRIMARY KEY (operation_id, attempt),
    UNIQUE (operation_id, scope, number),
    FOREIGN KEY (operation_id, scope) REFERENCES serial.counter
);
COMMENT ON TABLE serial.reservation IS
    'One serial number handed out, once, to one QSO attempt at one operating position.';

CREATE TABLE serial.event (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    operation_id uuid NOT NULL,
    attempt      uuid NOT NULL,
    kind         text NOT NULL CHECK (kind IN ('reserved', 'transmitted', 'committed', 'abandoned')),
    qso_id       uuid,
    reason       text CHECK (length(reason) <= 200),
    session_id   uuid NOT NULL REFERENCES log.session,
    at           timestamptz NOT NULL DEFAULT transaction_timestamp(),
    FOREIGN KEY (operation_id, attempt) REFERENCES serial.reservation,
    CHECK ((kind = 'committed') = (qso_id IS NOT NULL))
);
COMMENT ON TABLE serial.event IS
    'What happened to each serial number: reserved, transmitted, committed or abandoned.';

-- Each step happens at most once per number, a number ends only once, and a
-- QSO carries at most one number.
CREATE UNIQUE INDEX event_once ON serial.event (operation_id, attempt, kind);
CREATE UNIQUE INDEX event_one_end ON serial.event (operation_id, attempt)
    WHERE kind IN ('committed', 'abandoned');
CREATE UNIQUE INDEX event_one_number_per_qso ON serial.event (qso_id)
    WHERE kind = 'committed';

CREATE FUNCTION serial.check_session() RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NOT log.session_live(NEW.session_id)
        OR NOT log.operator_may((SELECT operator_id FROM log.session WHERE id = NEW.session_id), 'log') THEN
        RAISE EXCEPTION 'only an operator signed in to log handles serial numbers (Principle XXI)'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION serial.counter_up() RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.operation_id <> OLD.operation_id OR NEW.scope <> OLD.scope
        OR NEW.next_number <= OLD.next_number THEN
        RAISE EXCEPTION 'a serial number counter only goes up'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER reservation_session BEFORE INSERT ON serial.reservation
    FOR EACH ROW EXECUTE FUNCTION serial.check_session();
CREATE TRIGGER event_session BEFORE INSERT ON serial.event
    FOR EACH ROW EXECUTE FUNCTION serial.check_session();
CREATE TRIGGER counter_up BEFORE UPDATE ON serial.counter
    FOR EACH ROW EXECUTE FUNCTION serial.counter_up();

CREATE TRIGGER counter_no_delete BEFORE DELETE ON serial.counter
    FOR EACH ROW EXECUTE FUNCTION log.refuse_change();
CREATE TRIGGER reservation_append_only BEFORE UPDATE OR DELETE ON serial.reservation
    FOR EACH ROW EXECUTE FUNCTION log.refuse_change();
CREATE TRIGGER event_append_only BEFORE UPDATE OR DELETE ON serial.event
    FOR EACH ROW EXECUTE FUNCTION log.refuse_change();
CREATE TRIGGER counter_no_truncate BEFORE TRUNCATE ON serial.counter
    FOR EACH STATEMENT EXECUTE FUNCTION log.refuse_change();
CREATE TRIGGER reservation_no_truncate BEFORE TRUNCATE ON serial.reservation
    FOR EACH STATEMENT EXECUTE FUNCTION log.refuse_change();
CREATE TRIGGER event_no_truncate BEFORE TRUNCATE ON serial.event
    FOR EACH STATEMENT EXECUTE FUNCTION log.refuse_change();
